set toolDir to "@@TOOL_DIR@@"
set portCheck to "lsof -nP -iTCP:8765 -sTCP:LISTEN > /dev/null 2>&1 && echo running || echo stopped"
set portState to do shell script portCheck

if portState is "stopped" then
	set cmdText to "cd " & quoted form of toolDir & " && .venv/bin/python app.py"
	tell application "Terminal"
		activate
		do script cmdText
	end tell
	delay 3
end if

do shell script "open http://127.0.0.1:8765"
