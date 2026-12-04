#!/bin/bash
# 把 launcher.applescript 模板中的路径替换为本机实际路径，编译成桌面 App。
set -e
cd "$(dirname "$0")"

TOOL_DIR="$(pwd)"
APP_NAME="YouTube全文整理.app"
APP_PATH="$HOME/Desktop/$APP_NAME"

if [ ! -f launcher.applescript ]; then
  echo "找不到 launcher.applescript，请在项目根目录运行本脚本。"
  exit 1
fi

sed "s|@@TOOL_DIR@@|$TOOL_DIR|g" launcher.applescript > .launcher.generated.applescript
rm -rf "$APP_PATH"
osacompile -o "$APP_PATH" .launcher.generated.applescript
rm -f .launcher.generated.applescript

echo "已生成：$APP_PATH"
echo "双击它会启动后台服务并打开浏览器；服务常驻 launchd，不占终端窗口。"
