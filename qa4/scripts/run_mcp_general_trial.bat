@echo off
REM Run general-QA MCP trial. Args read from trial_args.txt next to this file. Log: qa4\logs\mcp_general_trial.log
set "QA4_ROOT=G:\copypan\qa4"
set "BACKEND=%QA4_ROOT%\backend"
set "QA4_ENV_FILE=%BACKEND%\.env"
set "QA4_LLM_MODE=live"
set "QA4_RETRIEVAL_MODE=live"
set "QA4_FAKE_LLM=0"
set "PYTHONIOENCODING=utf-8"
set "ARGS="
if exist "%~dp0trial_args.txt" set /p ARGS=<"%~dp0trial_args.txt"
cd /d "%BACKEND%"
echo started %date% %time% args=%ARGS% > "%QA4_ROOT%\logs\mcp_general_trial.log"
"%BACKEND%\.venv\Scripts\python.exe" -m tools.mcp_general_trial %ARGS% >> "%QA4_ROOT%\logs\mcp_general_trial.log" 2>&1
echo finished %date% %time% >> "%QA4_ROOT%\logs\mcp_general_trial.log"
