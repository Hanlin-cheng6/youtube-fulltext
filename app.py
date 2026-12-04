from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_file
import webbrowser

import core

APP_DIR = Path(__file__).resolve().parent
PORT = 8765
SETTINGS_PATH = APP_DIR / "settings.json"
QUEUE_PATH = APP_DIR / "queue.json"
QUEUE_LOCK = threading.Lock()

app = Flask(__name__)
app.json.ensure_ascii = False


# ---------------------------------------------------------------------------
# Chrome 插件要跨域访问本机服务：只放行插件来源与本地页面
# ---------------------------------------------------------------------------
@app.before_request
def _cors_preflight():
    if request.method == "OPTIONS":
        return app.make_default_options_response()


@app.after_request
def _cors_headers(resp):
    origin = request.headers.get("Origin", "")
    if origin.startswith("chrome-extension://") or origin in {
        "http://127.0.0.1:8765",
        "http://localhost:8765",
    }:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Vary"] = "Origin"
    return resp


def load_saved_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_saved_settings(data: dict) -> dict:
    current = load_saved_settings()
    current.update(data or {})
    SETTINGS_PATH.write_text(
        json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return current


def merged_settings(incoming: dict | None) -> dict:
    """界面/插件传来的设置覆盖本机已保存设置；插件一键时无需重复传 API Key。"""
    result = load_saved_settings()
    result.update(incoming or {})
    return result


# ---------------------------------------------------------------------------
# 待转链接队列：插件同步时只入队不跳页，一键转文字时统一取走
# ---------------------------------------------------------------------------
def load_queue() -> list[dict]:
    try:
        data = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    return data if isinstance(data, list) else []


def save_queue(items: list[dict]) -> None:
    QUEUE_PATH.write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def queue_add(raw_urls) -> list[dict]:
    """按 video_id 去重入队；已在队列里的不重复添加。"""
    if isinstance(raw_urls, str):
        raw_urls = [line for line in re.split(r"[\n,]+", raw_urls) if line.strip()]
    with QUEUE_LOCK:
        items = load_queue()
        seen = {x.get("id") for x in items}
        for raw in raw_urls or []:
            video_id = core.normalize_video_id(str(raw))
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            items.append(
                {
                    "id": video_id,
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "source": str(raw),
                }
            )
        save_queue(items)
    return items


@app.route("/api/queue")
def api_queue_get():
    items = load_queue()
    return jsonify({"items": items, "count": len(items)})


@app.route("/api/queue/add", methods=["POST"])
def api_queue_add():
    payload = request.get_json(silent=True) or {}
    items = queue_add(payload.get("urls") or payload.get("url") or [])
    return jsonify({"items": items, "count": len(items)})


@app.route("/api/queue/clear", methods=["POST"])
def api_queue_clear():
    with QUEUE_LOCK:
        save_queue([])
    return jsonify({"ok": True, "count": 0})


@app.route("/api/queue/remove", methods=["POST"])
def api_queue_remove():
    payload = request.get_json(silent=True) or {}
    video_id = core.normalize_video_id(str(payload.get("id") or ""))
    with QUEUE_LOCK:
        items = [x for x in load_queue() if x.get("id") != video_id]
        save_queue(items)
    return jsonify({"items": items, "count": len(items)})


@app.route("/")
def index():
    return send_file(APP_DIR / "index.html")


@app.route("/api/settings", methods=["GET", "POST"])
def api_settings():
    if request.method == "POST":
        return jsonify({"ok": True, "settings": save_saved_settings(request.get_json(silent=True) or {})})
    return jsonify({"settings": load_saved_settings()})


@app.route("/api/obsidian/vaults")
def api_obsidian_vaults():
    return jsonify({"vaults": core.detect_obsidian_vaults()})


@app.route("/api/history")
def api_history():
    """转换记忆库：主题、链接、转换时间（精确到分钟）。"""
    return jsonify({"records": core.load_history(APP_DIR)})


@app.route("/api/network")
def api_network():
    """让界面显示实际检测到的代理，避免用户猜端口。"""
    return jsonify(
        {
            "system_proxy": core.detect_system_proxy(),
            "env_proxy": os.environ.get("HTTPS_PROXY")
            or os.environ.get("https_proxy")
            or None,
        }
    )


@app.route("/api/probe", methods=["POST"])
def api_probe():
    payload = request.get_json(silent=True) or {}
    urls = payload.get("urls") or []
    settings = merged_settings(payload.get("settings") or {})
    if isinstance(urls, str):
        urls = [line for line in urls.splitlines() if line.strip()]

    items: list[dict] = []
    seen: set[str] = set()
    for raw in urls:
        video_id = core.normalize_video_id(str(raw))
        if not video_id:
            items.append(
                {
                    "id": None,
                    "source": raw,
                    "title": "无法识别的链接",
                    "error": "invalid_url",
                }
            )
            continue
        if video_id in seen:
            continue
        seen.add(video_id)
        try:
            result = core.probe_one(video_id, settings=settings)
            result["source"] = raw
            items.append(result)
        except Exception as exc:
            message = core.clean_error(exc)
            items.append(
                {
                    "id": video_id,
                    "source": raw,
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "title": video_id,
                    "error": message,
                    "reason": core.error_reason(message),
                }
            )
    return jsonify({"items": items})


@app.route("/api/run", methods=["POST"])
def api_run():
    payload = request.get_json(silent=True) or {}
    items = payload.get("items") or []
    settings = merged_settings(payload.get("settings") or {})
    if not items:
        return jsonify({"error": "no_items"}), 400

    job_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    job_dir = core.create_job(job_id, items, settings, APP_DIR)
    thread = threading.Thread(
        target=core.run_job,
        args=(job_id, items, settings, job_dir),
        daemon=True,
    )
    thread.start()
    return jsonify({"job_id": job_id, "job_dir": str(job_dir)})


@app.route("/api/one-click", methods=["POST"])
def api_one_click():
    """Chrome 插件用：探测 + 建任务 + 开跑，一次请求完成。"""
    payload = request.get_json(silent=True) or {}
    urls = payload.get("urls") or payload.get("url") or []
    if isinstance(urls, str):
        urls = [line for line in re.split(r"[\n,]+", urls) if line.strip()]
    # 插件一键模式：没显式传链接时，取队列里收集好的全部链接
    use_queue = bool(payload.get("use_queue")) or not urls
    queued = load_queue() if use_queue else []
    if queued:
        urls = [x.get("url") or x.get("source") or x.get("id") for x in queued]
    settings = merged_settings(payload.get("settings") or {})
    settings.setdefault("model_size", "large-v3-turbo")

    items: list[dict] = []
    errors: list[str] = []
    seen: set[str] = set()
    for raw in urls:
        video_id = core.normalize_video_id(str(raw))
        if not video_id:
            errors.append(f"无法识别的链接：{raw}")
            continue
        if video_id in seen:
            continue
        seen.add(video_id)
        try:
            info = core.probe_one(video_id, settings=settings)
        except Exception as exc:
            message = core.clean_error(exc)
            errors.append(f"{video_id}: {core.error_reason(message)}")
            continue
        items.append(
            {
                "id": video_id,
                "url": info.get("url") or f"https://www.youtube.com/watch?v={video_id}",
                "title": info.get("title") or video_id,
                "duration_text": info.get("duration_text"),
                "lang": "auto",
                "mode": "prefer",
            }
        )
    if not items:
        return jsonify({"error": "no_valid_videos", "details": errors}), 400

    job_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    job_dir = core.create_job(job_id, items, settings, APP_DIR)
    status = core.load_status(job_dir)
    core.append_log(status, "一键模式：探测完成，自动开始整理")
    core.save_status(job_dir, status)
    threading.Thread(
        target=core.run_job,
        args=(job_id, items, settings, job_dir),
        daemon=True,
    ).start()
    # 队列已被取走处理，清空避免下次一键重复转同一批
    if queued:
        with QUEUE_LOCK:
            save_queue([])
    return jsonify(
        {
            "job_id": job_id,
            "items": items,
            "errors": errors,
            "job_dir": str(job_dir),
            "queued_count": len(queued),
        }
    )


@app.route("/api/obsidian/sync/<job_id>", methods=["POST"])
def api_obsidian_sync(job_id: str):
    """手动补同步：改了库路径或上次失败时可重试，不必重跑转写。"""
    job_dir = APP_DIR / "outputs" / job_id
    if not job_dir.exists():
        return jsonify({"error": "job_not_found"}), 404
    status = core.load_status(job_dir)
    settings = dict(status.get("settings") or {})
    payload = request.get_json(silent=True) or {}
    settings.update(payload.get("settings") or {})
    result = core.sync_to_obsidian(job_dir, status, settings)
    status["obsidian_sync"] = result
    core.save_status(job_dir, status)
    return jsonify(result)


@app.route("/api/status/<job_id>")
def api_status(job_id: str):
    job_dir = APP_DIR / "outputs" / job_id
    if not job_dir.exists():
        return jsonify({"error": "job_not_found"}), 404
    try:
        return jsonify(core.load_status(job_dir))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/files/<job_id>")
def api_files(job_id: str):
    job_dir = APP_DIR / "outputs" / job_id
    if not job_dir.exists():
        return jsonify({"error": "job_not_found"}), 404

    groups = []
    # 每个视频子文件夹为一组（排除缓存 clips）
    for sub in sorted(job_dir.iterdir()):
        if not sub.is_dir() or sub.name == "clips":
            continue
        files = [
            {"name": f.name, "size": f.stat().st_size, "rel": f"{sub.name}/{f.name}"}
            for f in sorted(sub.iterdir())
            if f.is_file()
        ]
        if files:
            groups.append({"name": sub.name, "files": files})

    root_files = [
        {"name": f.name, "size": f.stat().st_size, "rel": f.name}
        for f in sorted(job_dir.iterdir())
        if f.is_file() and f.name != "status.json"
    ]
    return jsonify({"groups": groups, "root_files": root_files})


@app.route("/api/download/<job_id>/<path:filename>")
def api_download(job_id: str, filename: str):
    # 允许子文件夹路径（如 01_标题_id/全文.md），但禁止路径穿越
    parts = Path(filename).parts
    if ".." in parts or Path(filename).is_absolute():
        return jsonify({"error": "invalid_filename"}), 400
    path = APP_DIR / "outputs" / job_id / filename
    if not path.is_file():
        return jsonify({"error": "file_not_found"}), 404
    return send_file(path, as_attachment=True, download_name=path.name)


@app.route("/api/zip/<job_id>")
def api_zip(job_id: str):
    """把整个任务结果打包成 zip：按视频分文件夹 + 汇总文件。"""
    import io
    import zipfile

    job_dir = APP_DIR / "outputs" / job_id
    if not job_dir.exists():
        return jsonify({"error": "job_not_found"}), 404

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(job_dir.rglob("*")):
            if not path.is_file():
                continue
            if path.name == "status.json":
                continue
            # 跳过 ASR 缓存与音频片段
            rel = path.relative_to(job_dir)
            if rel.parts and rel.parts[0] == "clips":
                continue
            zf.write(path, rel)
    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"YouTube全文_{job_id}.zip",
    )


if __name__ == "__main__":
    url = f"http://127.0.0.1:{PORT}"
    print(f"YouTube 全文整理工具已启动：{url}")
    # 后台服务模式（macOS launchd / Windows 计划任务）：不自动弹浏览器
    if os.environ.get("YT_NO_BROWSER") != "1":
        print("关闭窗口或按 Ctrl+C 即可停止。")
        webbrowser.open(url)
    else:
        print("后台服务模式。macOS 用 ./service.sh status，Windows 用 service.ps1 status 查看状态。")
    app.run(host="127.0.0.1", port=PORT, threaded=True, debug=False)
