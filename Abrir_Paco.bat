@echo off
REM Abre la interfaz grafica del Asistente Paco (doble clic en este archivo).
cd /d "%~dp0"
set "PY=%USERPROFILE%\Documents\AsistentePaco\.venv312\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
echo Usando: %PY%
echo Abriendo Asistente Paco... (la ventana aparece tras la autocomprobacion)
"%PY%" -m prototype %*
echo.
echo La aplicacion se ha cerrado. Si hubo un error, esta arriba.
pause
