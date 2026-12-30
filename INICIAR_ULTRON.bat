@echo off
setlocal EnableExtensions DisableDelayedExpansion
title ULTRON
pushd "%~dp0" || (
    echo Nao foi possivel acessar a pasta do ULTRON.
    pause
    exit /b 1
)
set "PYTHONUTF8=1"
if not exist "main.py" (
    echo Coloque este arquivo na pasta do projeto junto ao main.py.
    goto erro
)
if not exist ".venv\Scripts\pythonw.exe" (
    echo Python do projeto nao encontrado. Execute INSTALAR.bat primeiro.
    goto erro
)
start "" ".venv\Scripts\pythonw.exe" "main.py"
if errorlevel 1 (
    echo Nao foi possivel iniciar o ULTRON.
    goto erro
)
popd
exit /b 0

:erro
popd
pause
exit /b 1
