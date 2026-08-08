-- Logger.app launcher
-- Starts the Flask server (if not already running) and opens the browser.
-- Place this .app anywhere — it finds the logger folder relative to itself.

on run
	-- Find the logger folder (sibling of this .app, or parent directory)
	set appPath to POSIX path of (path to me)
	set loggerDir to do shell script "dirname " & quoted form of appPath

	-- Check if already running
	set isRunning to do shell script "lsof -ti:8080 | head -1 || true"

	if isRunning is "" then
		-- Start the server in the background, log output to ~/Library/Logs/logger.log
		set logFile to (POSIX path of (path to home folder)) & "Library/Logs/logger.log"
		do shell script "cd " & quoted form of loggerDir & " && /usr/bin/python3 app.py >> " & quoted form of logFile & " 2>&1 &"

		-- Wait for the server to be ready (up to 8 seconds)
		set ready to false
		repeat 16 times
			delay 0.5
			set status to do shell script "curl -s -o /dev/null -w \"%{http_code}\" http://localhost:8080 || true"
			if status is "200" then
				set ready to true
				exit repeat
			end if
		end repeat

		if not ready then
			display alert "Logger" message "Server didn't start in time. Check ~/Library/Logs/logger.log for details." as warning
			return
		end if
	end if

	-- Open in default browser
	open location "http://localhost:8080"
end run
