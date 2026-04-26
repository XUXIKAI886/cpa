@echo off
setlocal
set "ROOT=%~dp0"
python "%ROOT%scripts\run_cli_proxy_api_with_guard.py" %*
