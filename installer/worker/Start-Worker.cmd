@echo off
setlocal
wsl.exe --exec bash -lic "exec python3 -I ~/.local/share/orbit-worker/setup_worker.py --start"
set "rc=%errorlevel%"
if not "%rc%"=="0" (
  echo Check WSL and run Installer.cmd if necessary.
  pause
)
exit /b %rc%
