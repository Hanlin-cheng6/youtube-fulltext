set toolDir to "@@TOOL_DIR@@"
set label to "com.han.youtube-fulltext"
set uidNow to do shell script "id -u"

-- 检查 launchd 是否已托管该服务
set checkCmd to "launchctl print gui/" & uidNow & "/" & label & " >/dev/null 2>&1 && echo yes || echo no"
set managed to do shell script checkCmd

if managed is "no" then
	-- 首次：注册为后台服务（service.sh 内有授权兜底）
	do shell script "cd " & quoted form of toolDir & " && ./service.sh install"
else
	-- 已托管：确保服务在跑
	do shell script "cd " & quoted form of toolDir & " && ./service.sh start"
end if

-- 服务就绪后打开浏览器
delay 2
do shell script "open http://127.0.0.1:8765"
