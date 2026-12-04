#!/bin/bash
# YouTube 全文整理工具 · 后台服务管理（launchd）
# 用法: ./service.sh install|start|stop|restart|status|logs|uninstall
set -u

LABEL="com.han.youtube-fulltext"
# 项目目录按脚本自身位置推断，换机器/改目录都不用改这里
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="8765"
PYTHON="${DIR}/.venv/bin/python"
PLIST_TPL="${DIR}/${LABEL}.plist.template"
PLIST_SRC="${DIR}/${LABEL}.plist"
PLIST_DST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
LOG_OUT="${HOME}/Library/Logs/youtube-fulltext.out.log"
LOG_ERR="${HOME}/Library/Logs/youtube-fulltext.err.log"
UID_NOW="$(id -u)"

usage() {
  echo "用法: ./service.sh install|start|stop|restart|status|logs|uninstall"
  echo ""
  echo "  install   安装并注册为开机自启后台服务（不占终端窗口）"
  echo "  start     启动服务（已安装时）"
  echo "  stop      停止服务并取消自启"
  echo "  restart   重启服务"
  echo "  status    查看服务与端口状态"
  echo "  logs      查看运行日志"
  echo "  uninstall 卸载服务（删除 plist）"
}

# 从被别的程序调起的 shell 里 bootstrap 会报 "Input/output error"（不在图形会话）。
# 走 Authorization Services 授权以 root 注册即可绕开，实测可行。
admin_bootstrap() {
  local tmp
  tmp="$(mktemp /tmp/youtube-fulltext-bootstrap.XXXXXX)"
  cat > "${tmp}" <<EOS
#!/bin/sh
launchctl bootout gui/$UID_NOW/$LABEL 2>/dev/null
launchctl bootstrap gui/$UID_NOW "$PLIST_DST"
launchctl enable gui/$UID_NOW/$LABEL
EOS
  chmod +x "${tmp}"
  osascript -e "do shell script \"${tmp}\" with administrator privileges" >/dev/null 2>&1
  rm -f "${tmp}"
  # 以是否真的注册上为准，不看 osascript 退出码
  launchctl print "gui/$UID_NOW/$LABEL" >/dev/null 2>&1
}

# 确保 venv 和依赖就绪（venv 被清理过的情况也能自愈）
ensure_env() {
  if [ ! -f "${PYTHON}" ]; then
    echo "未发现虚拟环境，正在重建…"
    ( cd "${DIR}" && bash ./start.command --prepare-only ) || {
      echo "✗ 环境准备失败"; exit 1;
    }
  fi
}

render_plist() {
  if [ ! -f "${PLIST_TPL}" ]; then
    echo "✗ 找不到模板 ${PLIST_TPL}"
    exit 1
  fi
  sed -e "s|__PROJECT_DIR__|${DIR}|g" \
      -e "s|__PYTHON_BIN__|${PYTHON}|g" \
      -e "s|__HOME__|${HOME}|g" \
      "${PLIST_TPL}" > "${PLIST_SRC}"
  plutil -lint "${PLIST_SRC}" >/dev/null || { echo "✗ 生成的 plist 语法不合法"; exit 1; }
}

install() {
  ensure_env

  # 先清掉占着端口的临时进程，否则 launchd 起来会 EADDRINUSE 反复重启
  OLD_PID="$(lsof -ti tcp:${PORT} 2>/dev/null)"
  if [ -n "${OLD_PID}" ]; then
    echo "端口 ${PORT} 被进程 ${OLD_PID} 占用，先停止它…"
    kill ${OLD_PID} 2>/dev/null
    sleep 2
  fi

  render_plist
  cp "${PLIST_SRC}" "${PLIST_DST}"
  launchctl bootout "gui/${UID_NOW}/${LABEL}" 2>/dev/null

  if launchctl bootstrap "gui/${UID_NOW}" "${PLIST_DST}" 2>/dev/null; then
    echo "✓ 已注册到 launchd"
  elif admin_bootstrap; then
    echo "✓ 已注册到 launchd（经系统授权弹窗）"
  else
    echo ""
    echo "✗ 自动注册未成功。"
    echo "  请在你自己打开的「终端 App」里执行："
    echo "      cd \"${DIR}\" && ./service.sh install"
    echo "  plist 已放在 ${PLIST_DST}，重启或重新登录后系统也会自动加载它。"
    exit 1
  fi

  launchctl enable "gui/${UID_NOW}/${LABEL}" 2>/dev/null
  launchctl kickstart -k "gui/${UID_NOW}/${LABEL}" 2>/dev/null
  sleep 3
  status
}

start()    { ensure_env; launchctl kickstart -k "gui/${UID_NOW}/${LABEL}" && sleep 2 && status; }
stop()     { launchctl bootout "gui/${UID_NOW}/${LABEL}" && echo "已停止（并取消开机自启；plist 仍在 ${PLIST_DST}）"; }
restart()  { launchctl kickstart -k "gui/${UID_NOW}/${LABEL}" && sleep 2 && status; }

status() {
  if launchctl print "gui/${UID_NOW}/${LABEL}" >/dev/null 2>&1; then
    echo "● 已托管（launchd 后台服务，开机自启）"
    launchctl print "gui/${UID_NOW}/${LABEL}" 2>/dev/null | grep -E "state =|pid =|last exit code" | head -4
  else
    echo "○ 未托管 —— 运行 ./service.sh install 安装"
  fi
  local code
  code="$(curl -s --noproxy '*' -m 3 -o /dev/null -w "%{http_code}" "http://127.0.0.1:${PORT}/")"
  if [ "${code}" = "200" ]; then
    echo "● http://127.0.0.1:${PORT} 响应正常（200）"
  else
    echo "○ http://127.0.0.1:${PORT} 无响应（${code}）"
  fi
}

logs() {
  echo "=== 标准输出（最近 30 行）==="
  tail -n 30 "${LOG_OUT}" 2>/dev/null || echo "无日志"
  echo "=== 错误输出（最近 30 行）==="
  tail -n 30 "${LOG_ERR}" 2>/dev/null || echo "无日志"
}

case "${1:-}" in
  install)   install ;;
  start)     start ;;
  stop)      stop ;;
  restart)   restart ;;
  status)    status ;;
  logs)      logs ;;
  uninstall) launchctl bootout "gui/${UID_NOW}/${LABEL}" 2>/dev/null; rm -f "${PLIST_DST}"; echo "已卸载自启（plist 已删除）" ;;
  *)         usage; exit 1 ;;
esac
