@echo off
echo ============================================
echo Building MeshShare Desktop Application v5.0
echo ============================================

echo.
echo [1/4] Installing dependencies...
pip install pyinstaller requests urllib3

echo.
echo [2/4] Building executable...
pyinstaller --onefile --windowed --name MeshShare --icon icon.ico meshshare_app.py

echo.
echo [3/4] Copying files...
copy dist\MeshShare.exe .
copy wireguard-installer.exe .

echo.
echo [4/4] Building installer...
makensis installer.nsi

echo.
echo ============================================
echo Build Complete!
echo Output: MeshShare_Setup.exe
echo ============================================
pause