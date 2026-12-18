@echo off
setlocal
cd /d "%~dp0"
title Compilando Conversor de Imagenes

rem --- Buscar Python (launcher "py" o "python") ---
set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" where python >nul 2>nul && set PY=python
if "%PY%"=="" (
    echo No se encontro Python. Instalalo desde https://www.python.org/downloads/
    echo y marca la opcion "Add python.exe to PATH" durante la instalacion.
    pause
    exit /b 1
)

echo [1/4] Creando entorno virtual...
if not exist .venv %PY% -m venv .venv
if errorlevel 1 goto :error
call .venv\Scripts\activate.bat

echo [2/4] Instalando dependencias (Pillow y PyInstaller)...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 goto :error

echo [3/4] Generando icono...
python make_icon.py
if errorlevel 1 goto :error

echo [4/4] Empaquetando el .exe...
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name ConversorDeImagenes ^
  --icon icono.ico ^
  --add-data "icono.ico;." ^
  --exclude-module numpy --exclude-module unittest --exclude-module pydoc ^
  app.py
if errorlevel 1 goto :error

echo.
echo ==============================================================
echo  LISTO!  Tu programa esta en:  dist\ConversorDeImagenes.exe
echo ==============================================================
explorer dist
pause
exit /b 0

:error
echo.
echo *** Hubo un error durante la compilacion. Revisa los mensajes de arriba. ***
pause
exit /b 1
