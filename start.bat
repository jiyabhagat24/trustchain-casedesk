@echo off
rem Double-click this file. The first run sets the project up; every run starts whichever part is not already running.
cd /d "%~dp0"

where node >nul 2>nul || (echo Node.js is missing. Install it with:  winget install OpenJS.NodeJS.LTS & echo Then open start.bat again. & pause & exit /b 1)
set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WinGet\Links"
where opa >nul 2>nul || (echo OPA is missing. Install it with:  winget install --id open-policy-agent.opa --exact --source winget & echo Then open start.bat again. & pause & exit /b 1)

if not exist .env copy .env.example .env >nul
if not exist .venv\Scripts\python.exe echo First run: setting up Python...
if not exist .venv\Scripts\python.exe py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist .venv\Scripts\python.exe (echo Python is missing. Install it with:  winget install Python.Python.3.13 & echo Then open start.bat again. & pause & exit /b 1)
.venv\Scripts\python.exe -c "import fastapi, uvicorn, httpx, openai, multipart, dotenv, pypdfium2, PIL" 2>nul || .venv\Scripts\python.exe -m pip install -r requirements.txt || (echo Python packages could not be installed. Check your internet connection. & pause & exit /b 1)
if not exist web\node_modules\next echo First run: setting up the web page...
cd web
if not exist node_modules\next call npm install
cd ..
if not exist web\node_modules\next (echo Web packages could not be installed. Check your internet connection. & pause & exit /b 1)

netstat -ano | findstr /C:"127.0.0.1:11434 " | findstr LISTENING >nul || if exist .ollama\app\ollama.exe start "Local AI - keep open" cmd /k "set OLLAMA_MODELS=%~dp0.ollama\models&& .ollama\app\ollama.exe serve"
netstat -ano | findstr /C:"127.0.0.1:8181 " | findstr LISTENING >nul || start "Rules - keep open" cmd /k opa run --server --watch --addr 127.0.0.1:8181 policy
netstat -ano | findstr /C:"127.0.0.1:8000 " | findstr LISTENING >nul || start "Engine - keep open" cmd /k .venv\Scripts\python.exe -m uvicorn engine.api:app --env-file .env
netstat -ano | findstr /C:"127.0.0.1:3000 " | findstr LISTENING >nul || start "Web page - keep open" /d web cmd /k npm run dev

echo Waiting for the page to start (this can take a minute)...
powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{Invoke-WebRequest http://127.0.0.1:3000 -UseBasicParsing -TimeoutSec 60|Out-Null;break}catch{Start-Sleep 2}}"
start http://127.0.0.1:3000
