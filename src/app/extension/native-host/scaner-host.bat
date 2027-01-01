@echo off
REM Template only. install-host.ps1 generates the real launcher under
REM %LOCALAPPDATA%\SCANER\native-host and registers that one.
py "%~dp0scaner_host.py" %*
