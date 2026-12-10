@echo off
rem QA Local - MVP 1.2 - versao portatil. Encerra a aplicacao iniciada a partir DESTA pasta.
rem Nao encerra nenhum outro programa: pede a propria aplicacao que pare.
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo  A aplicacao nao esta instalada nesta pasta.
  if not defined QA_PORTATIL_SEM_PAUSA pause
  exit /b 1
)
".venv\Scripts\python.exe" -B "portatil\parar.py"
set "CODIGO=%ERRORLEVEL%"
if not defined QA_PORTATIL_SEM_PAUSA timeout /t 3 >nul
exit /b %CODIGO%
