@echo off
rem QA Local - MVP 1.2 - versao portatil. Inicia a aplicacao nesta maquina (somente 127.0.0.1).
rem Uso: INICIAR.bat            (porta 8765)
rem      INICIAR.bat 8865       (outra porta, se a 8765 estiver ocupada)
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo  A aplicacao ainda nao foi instalada nesta pasta. Execute INSTALAR.bat primeiro.
  if not defined QA_PORTATIL_SEM_PAUSA pause
  exit /b 1
)
set "ARGS="
if not "%~1"=="" set "ARGS=--porta %~1"
if defined QA_PORTATIL_SEM_NAVEGADOR set "ARGS=%ARGS% --sem-navegador"
".venv\Scripts\python.exe" -B "portatil\servidor_local.py" %ARGS%
set "CODIGO=%ERRORLEVEL%"
if not "%CODIGO%"=="0" if not defined QA_PORTATIL_SEM_PAUSA pause
exit /b %CODIGO%
