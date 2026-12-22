@echo off
setlocal
pushd "%~dp0" || exit /b 1
wsl.exe --exec bash -lic "exec python3 -I ./setup_worker.py --windows"
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" (
  echo Orbit Worker setup stopped. Check WSL, Python 3.10+ and README.txt.
  pause
)
exit /b %rc%
