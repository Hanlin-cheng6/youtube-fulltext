from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"

MODEL_CACHE: dict[tuple[str, str], Any] = {}
STATUS_LOCK = threading.Lock()
HISTORY_LOCK = threading.Lock()


def normalize_video_id(value: str) -> str | None:
    if not value:
        return None
    s = value.strip()
    patterns = [
        r"(?:https?://)?(?:www\.)?youtu\.be/([A-Za-z0-9_-]{11})",
        r"(?:https?://)?(?:www\.)?youtube\.com/watch\?(?:[^#]*&)?v=([A-Za-z0-9_-]{11})",
        r"(?:https?://)?(?:www\.)?youtube\.com/shorts/([A-Za-z0-9_-]{11})",
        r"(?:https?://)?(?:www\.)?youtube\.com/embed/([A-Za-z0-9_-]{11})",
        r"(?:https?://)?(?:www\.)?youtube\.com/live/([A-Za-z0-9_-]{11})",
    ]
    for pattern in patterns:
        m = re.search(pattern, s)
        if m:
            return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    return None


def clean_error(exc: BaseException | str) -> str:
    text = str(exc)
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:500]


def error_reason(error: str | None) -> str:
    if not error:
        return ""
    e = clean_error(error).lower()
    if "502 bad gateway" in e:
        return "代理返回 502 Bad Gateway：代理无法连到 YouTube"
    if "tunnel connection failed" in e:
        return "代理隧道建立失败"
    if "unexpected_eof" in e or ("ssl" in e and "eof" in e):
        return "SSL 连接被提前关闭"
    if "429" in e or "too many requests" in e:
        return "YouTube 限流（429）"
    if "timed out" in e or "timeout" in e:
        return "连接超时"
    return clean_error(error)[:180]


def format_duration(seconds: int | None) -> str:
    if not seconds:
        return "-"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:d}:{s:02d}"


def _lang_match(code: str | None, wanted: str | None) -> bool:
    c = (code or "").lower()
    w = (wanted or "").lower()
    if not w or w == "auto":
        return True
    if c == w:
        return True
    base = w.split("-")[0]
    return c == base or c.startswith(base + "-")


def _proxy_settings(settings: dict | None) -> tuple[str, str]:
    settings = settings or {}
    mode = settings.get("proxy_mode") or "system"
    url = (settings.get("proxy_url") or "").strip()
    return mode, url


def detect_system_proxy() -> str | None:
    """读取系统代理设置，作为“跟随系统”模式的真实代理来源。

    某些运行环境（沙箱、CI、虚拟桌面）会注入与本机实际代理不同的 HTTP_PROXY，
    导致连接失败。这里直接向操作系统查询真实代理，避免被环境变量误导。
    macOS 用 scutil；Windows 用注册表 Internet Settings；两者失败时返回 None。
    """
    if IS_WINDOWS:
        return _detect_windows_proxy()
    try:
        out = subprocess.run(
            ["scutil", "--proxy"], capture_output=True, text=True, timeout=4
        ).stdout

        def field(name: str) -> str | None:
            # scutil 的输出每行带缩进，必须允许前导空白
            m = re.search(rf"^\s*{name}\s*:\s*(\S+)\s*$", out, re.M)
            return m.group(1) if m else None

        if (
            field("HTTPSEnable") == "1"
            and field("HTTPSProxy")
            and field("HTTPSPort")
        ):
            return f"http://{field('HTTPSProxy')}:{field('HTTPSPort')}"
        if field("HTTPEnable") == "1" and field("HTTPProxy") and field("HTTPPort"):
            return f"http://{field('HTTPProxy')}:{field('HTTPPort')}"
    except Exception:
        pass
    return None


def _detect_windows_proxy() -> str | None:
    """从 Windows 注册表读取当前用户的 IE/系统代理（多数科学上网工具写这里）。"""
    try:
        import winreg  # type: ignore[import-not-found]

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        )
        try:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
        finally:
            winreg.CloseKey(key)
        if not enabled or not server:
            return None
        server = str(server).strip()
        # 常见格式："127.0.0.1:7890" 或 "http=127.0.0.1:7890;https=127.0.0.1:7890"
        if server.startswith("http://") or server.startswith("https://"):
            return server
        if "=" in server or ";" in server:
            parts = dict(
                part.split("=", 1)
                for part in server.split(";")
                if "=" in part
            )
            server = parts.get("https") or parts.get("http") or ""
        if server and not server.startswith(("http://", "https://")):
            return f"http://{server}"
    except Exception:
        pass
    return None


def effective_proxy(settings: dict | None) -> str | None:
    """返回本次任务实际使用的代理 URL；None 表示直连。"""
    mode, url = _proxy_settings(settings)
    if mode == "direct":
        return None
    if mode == "custom":
        return url or None
    detected = detect_system_proxy()
    if detected:
        return detected
    return None


def ydl_proxy_opts(settings: dict | None) -> dict[str, Any]:
    # 客户端兼容回退：优先 android 客户端，失败时回退 web 客户端。
    opts: dict[str, Any] = {
        "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
        "retries": 3,
        "socket_timeout": 30,
    }
    proxy = effective_proxy(settings)
    if proxy:
        opts["proxy"] = proxy
    elif (_proxy_settings(settings)[0] == "direct"):
        opts["proxy"] = ""
    return opts


def make_transcript_api(settings: dict | None):
    from requests import Session
    from youtube_transcript_api import YouTubeTranscriptApi

    session = Session()
    # 关闭 trust_env，避免运行环境中注入的代理覆盖这里显式设置的代理。
    session.trust_env = False
    proxy = effective_proxy(settings)
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}
    return YouTubeTranscriptApi(http_client=session)


def _srt_time(seconds: float) -> str:
    seconds = float(seconds or 0)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    whole = int(seconds)
    ms = int(round((seconds - whole) * 1000))
    if ms >= 1000:
        whole += 1
        ms = 0
    return f"{h:02d}:{m:02d}:{whole % 60:02d},{ms:03d}"


def clean_text(value: str | None, clean_annotations: bool = True) -> str:
    s = html.unescape(value or "")
    s = re.sub(r"<[^>]+>", "", s)
    if clean_annotations:
        s = re.sub(
            r"\[(?:music|applause|laughter|cheering|audience|silence|inaudible|background[^\]]*|intro[^\]]*|outro[^\]]*)\]",
            "",
            s,
            flags=re.IGNORECASE,
        )
    return re.sub(r"\s+", " ", s).strip()


def build_srt(raw_segments: list[dict], clean_annotations: bool = True) -> str:
    blocks: list[str] = []
    for seg in raw_segments:
        text = clean_text(seg.get("text"), clean_annotations)
        if not text:
            continue
        start = float(seg.get("start") or 0)
        end = start + float(seg.get("duration") or 0)
        blocks.append(f"{len(blocks) + 1}\n{_srt_time(start)} --> {_srt_time(end)}\n{text}\n")
    return "\n".join(blocks)


def probe_one(video_id: str, settings: dict | None = None) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "extract_flat": False,
    }
    opts.update(ydl_proxy_opts(settings))
    with YoutubeDL(opts) as ydl:
        # process=False 只解析元数据，跳过格式选择与后处理。
        # 探测阶段不需要视频/音频格式，用 skip_download 仍会触发格式选择，
        # 某些视频（如只有少数格式）会报 "Requested format is not available"。
        info = ydl.extract_info(
            f"https://www.youtube.com/watch?v={video_id}",
            download=False,
            process=False,
        )
    manual = sorted((info.get("subtitles") or {}).keys())
    auto = sorted((info.get("automatic_captions") or {}).keys())
    return {
        "id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "title": info.get("title") or video_id,
        "duration": info.get("duration"),
        "duration_text": format_duration(info.get("duration")),
        "uploader": info.get("uploader") or "",
        "manual_subtitles": manual,
        "auto_subtitles": auto,
        "all_subtitles": sorted(set(manual + auto)),
        "error": None,
    }


def fetch_subtitle(
    video_id: str,
    wanted_lang: str,
    clean_annotations: bool = True,
    settings: dict | None = None,
) -> dict[str, Any]:
    api = make_transcript_api(settings)
    transcript_list = list(api.list(video_id))
    available = [
        {
            "code": getattr(t, "language_code", ""),
            "language": getattr(t, "language", ""),
            "generated": bool(getattr(t, "is_generated", False)),
        }
        for t in transcript_list
    ]
    manual = [
        t for t in transcript_list
        if not getattr(t, "is_generated", False) and _lang_match(getattr(t, "language_code", ""), wanted_lang)
    ]
    generated = [
        t for t in transcript_list
        if getattr(t, "is_generated", False) and _lang_match(getattr(t, "language_code", ""), wanted_lang)
    ]
    candidates = manual or generated
    if not candidates:
        return {
            "ok": False,
            "error": f"no_subtitle_for_{wanted_lang}",
            "available": available,
        }

    chosen = candidates[0]
    # auto 模式：字幕列表首项可能是 bn/fil 等小语种“翻译字幕”，并非口播原文。
    # 优先挑英语字幕（手动 > 自动），避免把译文字幕误当原文。
    if not wanted_lang or wanted_lang == "auto":
        def prefer_english(pool: list) -> Any | None:
            for t in pool:
                code = (getattr(t, "language_code", "") or "").lower()
                if code in ("en", "en-us", "en-gb"):
                    return t
            return None

        english = prefer_english(manual) or prefer_english(generated)
        if english:
            chosen = english
    fetched = chosen.fetch()
    raw = fetched.to_raw_data()
    lines: list[str] = []
    seen: str | None = None
    for seg in raw:
        text = clean_text(seg.get("text"), clean_annotations)
        if text and text != seen:
            lines.append(text)
            seen = text
    return {
        "ok": True,
        "text": "\n".join(lines),
        "srt": build_srt(raw, clean_annotations),
        "source": "manual_caption" if not getattr(chosen, "is_generated", False) else "auto_caption",
        "language_code": getattr(chosen, "language_code", wanted_lang),
        "available": available,
    }


def _get_model(size: str, device: str):
    from faster_whisper import WhisperModel

    key = (size, device)
    if key not in MODEL_CACHE:
        compute = "int8" if device == "cpu" else "float16"
        MODEL_CACHE[key] = WhisperModel(size, device=device, compute_type=compute)
    return MODEL_CACHE[key]


def _whisper_lang(lang: str | None) -> str | None:
    if not lang or lang == "auto":
        return None
    mapping = {
        "zh-Hans": "zh",
        "zh-Hant": "zh",
        "zh-CN": "zh",
        "zh-TW": "zh",
        "cmn": "zh",
    }
    return mapping.get(lang, lang)


def transcribe_audio(
    video_id: str,
    wanted_lang: str,
    job_dir: Path,
    model_size: str = "small",
    device: str = "cpu",
    clean_annotations: bool = True,
    settings: dict | None = None,
    progress_cb=None,
) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    clips = job_dir / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    audio_path = clips / f"{video_id}.mp3"
    cache_path = clips / f"{video_id}.transcript.json"

    if not audio_path.exists():
        def download_hook(d: dict) -> None:
            if not progress_cb:
                return
            if d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                pct = min(100, int(done / total * 100)) if total else 0
                progress_cb("download", pct, f"下载音频 {pct}%")
            elif d.get("status") == "finished":
                progress_cb("download", 100, "音频下载完成")

        opts = {
            "format": "bestaudio/best",
            "outtmpl": str(clips / f"{video_id}.%(ext)s"),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    # 64k 足够 ASR 使用，2 小时音频体积减半
                    "preferredquality": "64",
                }
            ],
            "quiet": True,
            "no_warnings": True,
            "progress_hooks": [download_hook],
        }
        opts.update(ydl_proxy_opts(settings))
        with YoutubeDL(opts) as ydl:
            ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
    if not audio_path.exists():
        return {"ok": False, "error": "audio_download_failed"}

    # 缓存命中：同一 job 重跑不重复转写
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            raw = cached["raw"]
            language = cached.get("language")
            if progress_cb:
                progress_cb("asr", 100, "使用已缓存的转写结果")
            lines: list[str] = []
            seen: str | None = None
            for seg in raw:
                text = clean_text(seg.get("text"), clean_annotations)
                if text and text != seen:
                    lines.append(text)
                    seen = text
            return {
                "ok": True,
                "text": "\n".join(lines),
                "srt": build_srt(raw, clean_annotations),
                "source": "asr",
                "language_code": language or _whisper_lang(wanted_lang) or "auto",
                "model": model_size,
            }
        except Exception:
            cache_path.unlink(missing_ok=True)

    model = _get_model(model_size, device)
    segments, info = model.transcribe(
        str(audio_path),
        language=_whisper_lang(wanted_lang),
        vad_filter=True,
        condition_on_previous_text=False,
    )
    total_duration = float(getattr(info, "duration", 0) or 0)
    raw: list[dict[str, Any]] = []
    for seg in segments:
        raw.append(
            {
                "start": seg.start,
                "duration": max(0.0, seg.end - seg.start),
                "text": seg.text,
            }
        )
        if progress_cb and total_duration > 0:
            pct = min(99, int(seg.end / total_duration * 100))
            progress_cb("asr", pct, f"语音转写 {pct}%")
        # 长视频每 200 段落盘一次，避免中途丢失全部结果
        if len(raw) % 200 == 0:
            cache_path.write_text(
                json.dumps(
                    {"raw": raw, "language": getattr(info, "language", None)},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
    language = getattr(info, "language", None) or _whisper_lang(wanted_lang) or "auto"
    cache_path.write_text(
        json.dumps({"raw": raw, "language": language}, ensure_ascii=False),
        encoding="utf-8",
    )
    if progress_cb:
        progress_cb("asr", 100, "语音转写完成")

    lines: list[str] = []
    seen: str | None = None
    for seg in raw:
        text = clean_text(seg.get("text"), clean_annotations)
        if text and text != seen:
            lines.append(text)
            seen = text
    return {
        "ok": True,
        "text": "\n".join(lines),
        "srt": build_srt(raw, clean_annotations),
        "source": "asr",
        "language_code": language,
        "model": model_size,
    }


def _split_for_translation(text: str, max_chars: int = 3500) -> list[str]:
    """按段落把长文本切成适合单次 API 请求的块，尽量不切断句子。"""
    paragraphs = (text or "").split("\n")
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for para in paragraphs:
        if current and size + len(para) > max_chars:
            chunks.append("\n".join(current))
            current, size = [], 0
        current.append(para)
        size += len(para) + 1
    if current:
        chunks.append("\n".join(current))
    return [c for c in chunks if c.strip()]


def is_english_language(code: str | None) -> bool:
    """判断是否为需要翻译的英文内容。"""
    return bool(code) and (code or "").lower().startswith("en")


def translate_to_chinese(
    text: str,
    api_key: str,
    job_dir: Path | None = None,
    cache_key: str | None = None,
    progress_cb=None,
    settings: dict | None = None,
) -> dict[str, Any]:
    """调用 DeepSeek API 把英文字幕翻译成中文，支持分块、缓存、进度回报。"""
    import requests

    if not api_key:
        return {"ok": False, "error": "missing_api_key"}
    if not text or not text.strip():
        return {"ok": False, "error": "empty_text"}

    base_url = (settings or {}).get("translate_base_url") or "https://api.deepseek.com"
    model = (settings or {}).get("translate_model") or "deepseek-chat"
    endpoint = base_url.rstrip("/") + "/chat/completions"

    # 命中缓存直接返回（长视频翻译很贵，中断后可续）
    cache_path = None
    if job_dir and cache_key:
        cache_path = job_dir / "clips" / f"{cache_key}.translation.txt"
        if cache_path.exists():
            cached = cache_path.read_text(encoding="utf-8")
            if cached.strip():
                return {"ok": True, "text": cached, "cached": True, "chunks": 0}

    chunks = _split_for_translation(text)
    if not chunks:
        return {"ok": False, "error": "empty_text"}

    # DeepSeek 国内可直连；关闭 trust_env 避免系统代理把国内请求绕出去失败
    session = requests.Session()
    session.trust_env = False
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    system_prompt = (
        "你是专业的字幕翻译助手。把用户提供的英文视频字幕准确翻译成中文简体中文。"
        "要求：忠实原意、口语自然、保留专有名词；保留原文的换行与段落结构；"
        "只输出译文，不要任何解释、注释或额外标题。"
    )

    results: list[str] = []
    for i, chunk in enumerate(chunks, 1):
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": chunk},
            ],
            "temperature": 0.2,
            "stream": False,
        }
        last_error = None
        for attempt in range(1, 4):
            try:
                resp = session.post(endpoint, json=payload, headers=headers, timeout=180)
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}: {clean_error(resp.text)[:160]}")
                data = resp.json()
                translated = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
                if not translated or not translated.strip():
                    raise RuntimeError("API returned empty translation")
                results.append(translated.strip())
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    import time as _time

                    _time.sleep(2 * attempt)
        if last_error is not None:
            return {
                "ok": False,
                "error": f"translate_failed_at_chunk_{i}/{len(chunks)}: {core_error_short(last_error)}",
            }
        if progress_cb:
            progress_cb("translate", i, len(chunks))

    translated_text = "\n\n".join(results)
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(translated_text, encoding="utf-8")
    return {"ok": True, "text": translated_text, "chunks": len(chunks)}


def load_status(job_dir: Path) -> dict[str, Any]:
    path = job_dir / "status.json"
    return json.loads(path.read_text(encoding="utf-8"))


def save_status(job_dir: Path, status: dict[str, Any]) -> None:
    path = job_dir / "status.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def append_log(status: dict[str, Any], message: str) -> None:
    logs = status.setdefault("logs", [])
    logs.append(message)
    status["logs"] = logs[-200:]


def core_error_short(exc: BaseException) -> str:
    return error_reason(clean_error(exc)) or clean_error(exc)[:100]


def make_progress_cb(job_dir: Path, index: int, total: int, video_id: str):
    """生成节流过的进度回调，供长视频下载/转写实时回报。"""
    state = {"last_pct": -1, "last_phase": None}

    def cb(phase: str, pct: int, message: str) -> None:
        if (
            phase == state["last_phase"]
            and pct < state["last_pct"] + 2
            and pct != 100
        ):
            return
        state["last_phase"] = phase
        state["last_pct"] = pct

        def update() -> None:
            status = load_status(job_dir)
            status["progress"] = {
                "video_id": video_id,
                "phase": phase,
                "pct": pct,
                "message": f"[{index}/{total}] {message}",
                "index": index,
                "total": total,
            }
            save_status(job_dir, status)

        with STATUS_LOCK:
            update()

    return cb


def create_job(job_id: str, items: list[dict], settings: dict, root: Path) -> Path:
    job_dir = root / "outputs" / job_id
    (job_dir / "clips").mkdir(parents=True, exist_ok=True)
    status = {
        "job_id": job_id,
        "state": "queued",
        "done": 0,
        "total": len(items),
        "items": items,
        "settings": settings,
        "results": [],
        "logs": ["任务已创建"],
    }
    save_status(job_dir, status)
    return job_dir


def safe_filename(name: str | None, max_len: int = 42) -> str:
    """把标题转成安全的文件夹名片段，保留中文，去掉文件系统禁止字符。"""
    s = re.sub(r'[/\\:*?"<>|#%&\r\n\t]', "", name or "")
    s = re.sub(r"[|]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        s = s[:max_len].rstrip() + "…"
    return s or "未命名"


def video_folder_name(index: int, rec: dict[str, Any]) -> str:
    """每个视频一个文件夹：序号 + 标题 + 视频ID，保证唯一且能对上标题。"""
    title = safe_filename(rec.get("title"))
    return f"{index:02d}_{title}_{rec['id']}"


def _write_video_files(job_dir: Path, rec: dict[str, Any], index: int) -> str:
    """按标题建子文件夹写入单个视频产物，返回文件夹名。"""
    video_id = rec["id"]
    title = rec.get("title") or video_id
    source_label = {
        "manual_caption": "YouTube 手动字幕",
        "auto_caption": "YouTube 自动字幕",
        "asr": "本地语音识别",
    }.get(rec.get("source"), rec.get("source") or "-")
    folder = video_folder_name(index, rec)
    video_dir = job_dir / folder
    video_dir.mkdir(parents=True, exist_ok=True)

    md = [
        f"# {title}",
        "",
        f"- URL: {rec.get('url')}",
        f"- 时长: {rec.get('duration_text') or '-'}",
        f"- 字幕/口播语言: {rec.get('language_code') or '-'}",
        f"- 内容来源: {source_label}",
        f"- 识别模型: {rec.get('model') or '-'}",
        "",
        "## 全文",
        "",
        rec.get("text") or "",
        "",
    ]
    (video_dir / "全文.md").write_text("\n".join(md), encoding="utf-8")
    if rec.get("translation"):
        cn = [
            f"# {title}（中文翻译）",
            "",
            f"- 原文语言: {rec.get('language_code') or '-'}",
            f"- 翻译服务: DeepSeek ({rec.get('translate_model') or 'deepseek-chat'})",
            "",
            "## 全文（中文）",
            "",
            rec["translation"],
            "",
        ]
        (video_dir / "全文_中文.md").write_text("\n".join(cn), encoding="utf-8")
    if rec.get("srt"):
        (video_dir / "字幕.srt").write_text(rec["srt"], encoding="utf-8")
    (video_dir / "视频信息.txt").write_text(
        "\n".join(
            [
                f"标题: {title}",
                f"视频ID: {video_id}",
                f"URL: {rec.get('url')}",
                f"时长: {rec.get('duration_text') or '-'}",
                f"字幕/口播语言: {rec.get('language_code') or '-'}",
                f"内容来源: {source_label}",
                f"识别模型: {rec.get('model') or '-'}",
            ]
        ),
        encoding="utf-8",
    )
    rec["folder"] = folder
    return folder


# ---------------------------------------------------------------------------
# 转换记忆库：记录已转换过的视频主题、链接、转换时间（精确到分钟）
# ---------------------------------------------------------------------------

HISTORY_FILENAME = "history.json"


def history_path(root: Path) -> Path:
    return root / HISTORY_FILENAME


def load_history(root: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(history_path(root).read_text(encoding="utf-8"))
    except Exception:
        return []
    records = data.get("records") if isinstance(data, dict) else data
    return records if isinstance(records, list) else []


def append_history(root: Path, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """成功转换的视频写入记忆库；同一 video_id 只保留一条，更新时间与次数。"""
    successful = [
        rec for rec in (results or [])
        if rec.get("text") and rec.get("id")
    ]
    if not successful:
        return load_history(root)
    converted_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    with HISTORY_LOCK:
        records = load_history(root)
        index = {r.get("id"): r for r in records if isinstance(r, dict)}
        for rec in successful:
            video_id = rec["id"]
            entry = index.get(video_id) or {
                "id": video_id,
                "url": rec.get("url") or f"https://www.youtube.com/watch?v={video_id}",
                "title": rec.get("title") or video_id,
                "converted_at": converted_at,
                "times": 0,
            }
            entry["title"] = rec.get("title") or entry.get("title") or video_id
            entry["url"] = rec.get("url") or entry.get("url")
            entry["converted_at"] = converted_at
            entry["times"] = int(entry.get("times") or 0) + 1
            index[video_id] = entry
        records = sorted(index.values(), key=lambda r: r.get("converted_at") or "", reverse=True)
        path = history_path(root)
        path.write_text(
            json.dumps({"records": records}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return records


# ---------------------------------------------------------------------------
# Obsidian 同步：把中文全文写成笔记，放到库内独立子目录，不碰用户已有文件
# ---------------------------------------------------------------------------

OBSIDIAN_SUBDIR = "YouTube全文整理"


def obsidian_config_path() -> Path:
    """Obsidian 配置文件位置随平台不同：macOS 在 ~/Library，Windows 在 %APPDATA%。"""
    if IS_WINDOWS:
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(appdata) / "obsidian" / "obsidian.json"
    return Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json"


def detect_obsidian_vaults() -> list[dict[str, Any]]:
    """读取本机 Obsidian 的库列表（obsidian.json），供界面选择同步目标。"""
    path = obsidian_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    vaults = data.get("vaults") or {}
    result: list[dict[str, Any]] = []
    for vault_id, info in vaults.items():
        raw_path = (info or {}).get("path")
        if not raw_path:
            continue
        p = Path(str(raw_path)).expanduser()
        result.append(
            {
                "id": vault_id,
                "path": str(p),
                "name": p.name,
                "open": bool((info or {}).get("open")),
                "exists": p.is_dir(),
            }
        )
    # 当前打开的库排在最前面，方便默认选中
    result.sort(key=lambda x: (not x["open"], x["name"].lower()))
    return result


def resolve_obsidian_vault(settings: dict | None) -> Path | None:
    """优先用界面里显式指定的库；否则用 Obsidian 当前打开的库。"""
    settings = settings or {}
    custom = str(settings.get("obsidian_vault") or "").strip()
    if custom:
        p = Path(custom).expanduser()
        return p if p.is_dir() else None
    vaults = detect_obsidian_vaults()
    for v in vaults:
        if v.get("open") and v.get("exists"):
            return Path(v["path"])
    for v in vaults:
        if v.get("exists"):
            return Path(v["path"])
    return None


def _obsidian_frontmatter(rec: dict[str, Any]) -> str:
    def q(value: Any) -> str:
        return str(value or "").replace("\\", "\\\\").replace('"', '\\"')

    return "\n".join(
        [
            "---",
            f'title: "{q(rec.get("title"))}"',
            f'url: "{q(rec.get("url"))}"',
            f'video_id: "{q(rec.get("id"))}"',
            f'date: "{datetime.now().strftime("%Y-%m-%d")}"',
            f'language: "{q(rec.get("language_code"))}"',
            f'source: "{q(rec.get("source"))}"',
            "tags:",
            "  - youtube",
            "  - 全文整理",
            "---",
            "",
        ]
    )


def sync_to_obsidian(
    job_dir: Path, status: dict[str, Any], settings: dict | None
) -> dict[str, Any]:
    """把任务的中文全文写成 Obsidian 笔记；只新建/更新本工具自己的子目录。"""
    settings = settings or {}
    if not settings.get("obsidian_sync", True):
        return {"ok": False, "skipped": True, "reason": "disabled"}
    vault = resolve_obsidian_vault(settings)
    if not vault:
        return {"ok": False, "error": "未找到可用的 Obsidian 库，请在网页里手动指定库路径"}
    folder = vault / OBSIDIAN_SUBDIR / datetime.now().strftime("%Y-%m-%d")
    written: list[dict[str, str]] = []
    for rec in status.get("results") or []:
        translation = (rec.get("translation") or "").strip()
        if not translation:
            continue  # 没有中文译文的视频不写笔记
        title = rec.get("title") or rec.get("id")
        filename = safe_filename(f"{title}_{rec['id']}", 70) + ".md"
        dest = folder / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            _obsidian_frontmatter(rec) + translation + "\n", encoding="utf-8"
        )
        written.append({"path": str(dest), "title": title})
    return {
        "ok": True,
        "vault": str(vault),
        "folder": str(folder),
        "files": written,
    }


def combine_results(job_dir: Path, status: dict[str, Any]) -> Path:
    results = status.get("results") or []
    lines = [
        "# YouTube 视频全文汇总",
        "",
        f"生成时间: {status.get('finished_at') or '-'}",
        f"视频数量: {len(results)}",
        "",
        "## 文件夹对照表",
        "",
    ]
    for i, rec in enumerate(results, 1):
        lines.append(
            f"{i}. {rec.get('folder') or rec.get('id')} ← {rec.get('title') or rec['id']}"
        )
    lines.append("")
    for rec in results:
        lines.extend(
            [
                "=" * 72,
                f"## {rec.get('title') or rec['id']}",
                f"文件夹: {rec.get('folder') or rec['id']}",
                f"URL: {rec.get('url')}",
                f"时长: {rec.get('duration_text') or '-'}",
                f"语言: {rec.get('language_code') or '-'}",
                f"来源: {rec.get('source') or '-'}",
                "",
                "--- 原文 ---",
                "",
                rec.get("text") or "(无内容)",
                "",
            ]
        )
        if rec.get("translation"):
            lines.extend(["--- 中文翻译 ---", "", rec["translation"], ""])
    out = job_dir / "all_transcripts.txt"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def run_job(job_id: str, items: list[dict], settings: dict, job_dir: Path) -> None:
    status = load_status(job_dir)
    status["state"] = "running"
    save_status(job_dir, status)

    total = len(items)
    for index, item in enumerate(items, 1):
        video_id = item["id"]
        lang = item.get("lang") or "auto"
        mode = item.get("mode") or "prefer"
        status = load_status(job_dir)
        append_log(status, f"[{index}/{total}] {video_id} 开始，语言={lang}，模式={mode}")
        status["current"] = video_id
        save_status(job_dir, status)

        rec: dict[str, Any] = {
            "id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": item.get("title") or video_id,
            "duration_text": item.get("duration_text"),
            "requested_lang": lang,
            "source": None,
            "language_code": None,
            "text": None,
            "srt": None,
            "model": None,
            "error": None,
        }

        subtitle = None
        if mode in ("prefer", "caption_only"):
            # 字幕抓取偶发网络抖动，重试 3 次，避免误入昂贵的音频转写
            subtitle = None
            for attempt in range(1, 4):
                try:
                    subtitle = fetch_subtitle(
                        video_id,
                        lang,
                        bool(settings.get("clean_annotations", True)),
                        settings=settings,
                    )
                    if subtitle.get("ok"):
                        break
                    if attempt == 3:
                        append_log(status, f"[{index}/{total}] 未找到目标语言字幕：{lang}")
                except Exception as exc:
                    if attempt == 3:
                        append_log(
                            status,
                            f"[{index}/{total}] 字幕抓取失败（重试3次）：{core_error_short(exc)}",
                        )
                    else:
                        append_log(
                            status,
                            f"[{index}/{total}] 字幕抓取第{attempt}次失败，重试中：{core_error_short(exc)}",
                        )
                        import time as _time

                        _time.sleep(2)
            if subtitle and subtitle.get("ok"):
                rec.update(
                    {
                        "source": subtitle["source"],
                        "language_code": subtitle["language_code"],
                        "text": subtitle["text"],
                        "srt": subtitle["srt"],
                    }
                )
                append_log(status, f"[{index}/{total}] 字幕命中：{subtitle['source']}")

        if not rec["text"] and mode == "caption_only":
            rec["error"] = "no_subtitle_in_requested_language"

        if not rec["text"] and mode != "caption_only":
            append_log(status, f"[{index}/{total}] 进入音频转写（{settings.get('model_size', 'small')}）")
            try:
                result = transcribe_audio(
                    video_id,
                    lang,
                    job_dir,
                    model_size=settings.get("model_size") or "small",
                    device=settings.get("device") or "cpu",
                    clean_annotations=bool(settings.get("clean_annotations", True)),
                    settings=settings,
                    progress_cb=make_progress_cb(job_dir, index, total, video_id),
                )
                if result.get("ok"):
                    rec.update(
                        {
                            "source": "asr",
                            "language_code": result["language_code"],
                            "text": result["text"],
                            "srt": result["srt"],
                            "model": result["model"],
                        }
                    )
                else:
                    rec["error"] = result.get("error") or "transcribe_failed"
            except Exception as exc:
                rec["error"] = f"{type(exc).__name__}: {exc}"
                append_log(status, f"[{index}/{total}] 转写失败：{rec['error']}")

        # 自动翻译：开启开关且配置了 API key 时，把非中文内容翻成中文
        if (
            rec["text"]
            and settings.get("translate")
            and settings.get("translate_api_key")
            and not (rec.get("language_code") or "").lower().startswith("zh")
        ):
            append_log(
                status,
                f"[{index}/{total}] 开始翻译成中文（语言={rec.get('language_code')}）",
            )
            save_status(job_dir, status)

            def translate_progress(phase: str, done: int, total_chunks: int) -> None:
                st = load_status(job_dir)
                pct = int(done / total_chunks * 100) if total_chunks else 0
                st["progress"] = {
                    "video_id": video_id,
                    "phase": "translate",
                    "pct": pct,
                    "message": f"[{index}/{total}] 翻译中 {done}/{total_chunks} 段",
                    "index": index,
                    "total": total,
                }
                save_status(job_dir, st)

            tr = translate_to_chinese(
                rec["text"],
                settings["translate_api_key"],
                job_dir=job_dir,
                cache_key=video_id,
                progress_cb=translate_progress,
                settings=settings,
            )
            # 翻译期间进度回调已更新磁盘状态，这里重新载入再记日志，避免覆盖
            status = load_status(job_dir)
            if tr.get("ok"):
                rec["translation"] = tr["text"]
                rec["translate_model"] = (settings.get("translate_model") or "deepseek-chat")
                append_log(
                    status,
                    f"[{index}/{total}] 翻译完成（{tr.get('chunks', '缓存')} 段）"
                    + ("，命中缓存" if tr.get("cached") else ""),
                )
            else:
                append_log(status, f"[{index}/{total}] 翻译失败：{tr.get('error')}（原文仍保留）")
            save_status(job_dir, status)

        if rec["text"]:
            _write_video_files(job_dir, rec, index)
        status = load_status(job_dir)
        status.setdefault("results", []).append(rec)
        status["done"] = index
        save_status(job_dir, status)

    from datetime import datetime

    status = load_status(job_dir)
    status["state"] = "done"
    status["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    combine_results(job_dir, status)

    # 写入转换记忆库：主题 + 链接 + 精确到分钟的转换时间
    append_history(job_dir.parent.parent, status.get("results") or [])

    # 自动把中文全文同步到 Obsidian（只写工具自己的子目录）
    sync_result = sync_to_obsidian(job_dir, status, settings)
    status["obsidian_sync"] = sync_result
    if sync_result.get("ok"):
        count = len(sync_result.get("files", []))
        if count:
            append_log(
                status,
                f"已同步 {count} 篇中文笔记到 Obsidian：{sync_result.get('folder')}",
            )
        else:
            append_log(status, "本次没有中文译文，未写入 Obsidian")
    elif not sync_result.get("skipped"):
        append_log(status, f"Obsidian 同步失败：{sync_result.get('error')}")

    append_log(status, "全部处理完成")
    save_status(job_dir, status)
