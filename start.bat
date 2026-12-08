@echo off
rem Double-click this file. It starts whichever of the three parts is not already running.
cd /d "%~dp0"
if not exist .env copy .env.example .env >nul

netstat -ano | findstr /C:"127.0.0.1:11434 " | findstr LISTENING >nul || if exist .ollama\app\ollama.exe start "Local AI - keep open" cmd /k "set OLLAMA_MODELS=%~dp0.ollama\models&& .ollama\app\ollama.exe serve"
netstat -ano | findstr /C:"127.0.0.1:8181 " | findstr LISTENING >nul || start "Rules - keep open" cmd /k opa run --server --watch --addr 127.0.0.1:8181 policy
netstat -ano | findstr /C:"127.0.0.1:8000 " | findstr LISTENING >nul || start "Engine - keep open" cmd /k .venv\Scripts\python.exe -m uvicorn engine.api:app --env-file .env
netstat -ano | findstr /C:"127.0.0.1:3000 " | findstr LISTENING >nul || start "Web page - keep open" cmd /k npm --prefix web run dev

echo Waiting for the page to start (this can take a minute)...
powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{Invoke-WebRequest http://127.0.0.1:3000 -UseBasicParsing -TimeoutSec 60|Out-Null;break}catch{Start-Sleep 2}}"
start http://127.0.0.1:3000
