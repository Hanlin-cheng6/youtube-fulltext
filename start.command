#!/bin/bash
set -e
cd "$(dirname "$0")"

# python.org 官方安装包在 macOS 上常缺根证书，导致 pip 报 CERTIFICATE_VERIFY_FAILED。
# 若系统证书文件存在就指过去；其他平台没有该文件则保持默认。
if [ -f /etc/ssl/cert.pem ]; then
  export SSL_CERT_FILE=/etc/ssl/cert.pem
fi

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

if [ ! -f ".venv/.ready" ]; then
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
  touch .venv/.ready
fi

# --prepare-only: 只准备环境，供 launchd 的 service.sh 调用，不启动服务
if [ "${1:-}" = "--prepare-only" ]; then
  echo "环境就绪"
  exit 0
fi

exec .venv/bin/python app.py
