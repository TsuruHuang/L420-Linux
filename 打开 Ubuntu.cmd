@echo off
setlocal
pushd "%~dp0" || exit /b 1
python -m scripts.open_ubuntu
if errorlevel 1 pause
popd
