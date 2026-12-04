from __future__ import annotations

import os
import threading
import uuid
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_file
import webbrowser

import core

APP_DIR = Path(__file__).resolve().parent
PORT = 8765

app = Flask(__name__)
app.json.ensure_ascii = False


@app.route("/")
def index():
    return send_file(APP_DIR / "index.html")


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
    settings = payload.get("settings") or {}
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
    settings = payload.get("settings") or {}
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
    # launchd 后台服务模式：不自动弹浏览器，避免每次开机自启都弹窗
    if os.environ.get("YT_NO_BROWSER") != "1":
        print("关闭窗口或按 Ctrl+C 即可停止。")
        webbrowser.open(url)
    else:
        print("后台服务模式（launchd）。用 ./service.sh status 查看状态。")
    app.run(host="127.0.0.1", port=PORT, threaded=True, debug=False)
