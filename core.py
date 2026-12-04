from __future__ import annotations

import html
import json
import re
import threading
from pathlib import Path
from typing import Any

MODEL_CACHE: dict[tuple[str, str], Any] = {}
STATUS_LOCK = threading.Lock()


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
    """读取 macOS 系统代理设置，作为“跟随系统”模式的真实代理来源。

    某些运行环境（沙箱、CI、虚拟桌面）会注入与本机实际代理不同的 HTTP_PROXY，
    导致连接失败。这里直接向 macOS 系统查询真实代理，避免被环境变量误导。
    """
    try:
        import subprocess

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
                rec.get("text") or "(无内容)",
                "",
            ]
        )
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
    append_log(status, "全部处理完成")
    save_status(job_dir, status)
