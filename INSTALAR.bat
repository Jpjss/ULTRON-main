@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
title Instalacao do ULTRON
set "PYTHONUTF8=1"
set "PIP_DEFAULT_TIMEOUT=120"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "PY=.venv\Scripts\python.exe"
if /i "%~1"=="--verificar-camera" goto verificar_camera
set "HF_HOME=%CD%\.venv\hf"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_DOWNLOAD_TIMEOUT=120"
if exist ".venv\Lib\site-packages\playwright\driver\package\.local-browsers" set "PLAYWRIGHT_BROWSERS_PATH=0"

echo [1/5] Preparando Python 3.12 de 64 bits...
if not exist "main.py" goto incompleto
if not exist "requirements.txt" goto incompleto
if exist "%PY%" goto validar
py -3.12 -c "import sys; assert sys.maxsize > 2**32" >nul 2>&1
if errorlevel 1 goto tentar_python
py -3.12 -m venv .venv || goto erro
goto validar

:tentar_python
python -c "import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize > 2**32" >nul 2>&1
if errorlevel 1 goto falta_python
python -m venv .venv || goto erro

:validar
"%PY%" -c "import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize > 2**32" || goto falta_python
echo [2/5] Instalando dependencias e navegadores...
"%PY%" -m pip install -r requirements.txt || goto erro
call :camera || goto erro
"%PY%" -m playwright install chromium firefox || goto erro

echo [3/5] Instalando reconhecimento de fala, voz e palavra de ativacao...
"%PY%" -m pip install faster-whisper==1.2.1 openwakeword==0.6.0 kokoro==0.9.4 soundfile "spacy>=3.8,<3.9" transformers==4.57.6 huggingface-hub==0.36.2 || goto erro
"%PY%" -c "from importlib.metadata import version; version('en-core-web-sm')" >nul 2>&1
if errorlevel 1 (
    "%PY%" -m pip install "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl" || goto erro
)
"%PY%" -m pip check || goto erro

echo [4/5] Preparando modelos Whisper Small, Kokoro e Hey Jarvis...
"%PY%" -m core.install_voice download || goto erro
"%PY%" -c "from huggingface_hub import hf_hub_download; from core.ultron_voice import load_config; voice=load_config()['kokoro_voice']; [hf_hub_download('hexgrad/Kokoro-82M', f) for f in ('config.json','kokoro-v1_0.pth',*['voices/'+name+'.pt' for name in sorted({voice,'pm_alex','pf_dora','pm_santa','am_michael'})])]" || goto erro
"%PY%" -c "from core.wake_word import is_ready, install_and_download; ok,msg=(True,'Hey Jarvis OK') if is_ready() else install_and_download(); print(msg); raise SystemExit(int(not ok))" || goto erro

echo [5/5] Testando os modelos locais. Aguarde...
set "HF_HUB_OFFLINE=1"
"%PY%" -c "from core.wake_word import WAKE_MODEL; from openwakeword.model import Model; Model(wakeword_models=[WAKE_MODEL], inference_framework='onnx')" || goto erro
"%PY%" -c "from providers.tts_kokoro import KokoroTTS; voice=KokoroTTS(); voice._init(); assert any(len(r.audio) for r in voice._generate('Ultron online.'))" || goto erro
"%PY%" -m core.install_voice apply || goto erro
echo Instalacao concluida. Para abrir o ULTRON, execute na pasta do projeto:
echo .venv\Scripts\python.exe main.py
echo Configure sua chave Gemini no aplicativo.
popd
if /i not "%~1"=="--sem-pausa" pause
exit /b 0

:verificar_camera
call :camera || goto erro
popd
exit /b 0

:camera
echo Verificando suporte a webcam USB e integrada sem capturar imagens...
"%PY%" -m core.check_cameras
exit /b %errorlevel%

:incompleto
echo Coloque INSTALAR.bat na raiz do projeto completo, junto ao main.py.
goto erro
:falta_python
echo Instale o Python 3.12 de 64 bits com o Python Launcher e confira a pasta .venv.
echo https://www.python.org/downloads/windows/
:erro
echo Instalacao incompleta. Confira a mensagem acima e execute novamente.
popd
if /i not "%~1"=="--sem-pausa" pause
exit /b 1
