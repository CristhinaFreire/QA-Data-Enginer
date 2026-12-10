@echo off
rem QA Local - MVP 1.2 - versao portatil. Instalacao local, sem administrador.
rem Cria o ambiente Python DENTRO desta pasta, instala as dependencias fixadas e prepara a execucao local.
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
echo.
echo  Engenharia de Dados ^| QA Local - MVP 1.2 - versao portatil
echo  Instalacao em: %CD%
echo.

set "PYBASE="
if defined QA_PORTATIL_PYTHON if exist "%QA_PORTATIL_PYTHON%" set PYBASE="%QA_PORTATIL_PYTHON%"
if not defined PYBASE (
  py -3.13 -c "import sys; raise SystemExit(0 if sys.maxsize > 2**32 else 1)" >nul 2>nul && set "PYBASE=py -3.13"
)
if not defined PYBASE (
  python -c "import sys; raise SystemExit(0 if sys.version_info[:2]==(3,13) and sys.maxsize > 2**32 else 1)" >nul 2>nul && set "PYBASE=python"
)
if not defined PYBASE (
  echo  ERRO: Python 3.13 de 64 bits nao encontrado.
  echo  Instale o Python 3.13 ^(https://www.python.org/downloads/windows/^) e execute este arquivo de novo.
  echo  Se ele estiver instalado em local fora do PATH, defina antes:  set QA_PORTATIL_PYTHON=C:\caminho\python.exe
  goto :erro
)

if exist ".venv\Scripts\python.exe" (
  echo  Ambiente Python ja existe nesta pasta: sera reaproveitado.
) else (
  echo  Criando o ambiente Python em .venv ...
  %PYBASE% -m venv ".venv"
  if errorlevel 1 goto :erro
)

if exist "dependencias\*.whl" (
  echo  Instalando as dependencias a partir da pasta "dependencias" ^(sem internet^) ...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-index --find-links "dependencias" -r "requirements-travado.txt"
) else (
  echo  Pasta "dependencias" ausente: instalando do repositorio oficial ^(exige internet^) ...
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "requirements-travado.txt"
)
if errorlevel 1 goto :erro

".venv\Scripts\python.exe" -B "portatil\preparar.py"
if errorlevel 1 goto :erro
echo.
if not defined QA_PORTATIL_SEM_PAUSA pause
exit /b 0

:erro
echo.
echo  A instalacao NAO foi concluida. Nada fora desta pasta foi alterado.
if not defined QA_PORTATIL_SEM_PAUSA pause
exit /b 1
