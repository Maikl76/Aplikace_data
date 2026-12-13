@echo off
rem Prvni instalace serveru z rozbaleneho balicku (docs/server.md).
rem Spustte pravym tlacitkem - Spustit jako spravce (kvuli brane Windows).
rem Dalsi verze uz se nahravaji souborem aktualizovat-server.bat ve slozce serveru.
cd /d "%~dp0.."

where python >nul 2>nul || (
  echo Python neni nainstalovany. Stahnete ho z https://www.python.org/downloads/
  echo a pri instalaci zaskrtnete "Add python.exe to PATH" a instalaci pro vsechny uzivatele.
  pause
  exit /b 1
)
python server\sprava.py instalovat %*
pause
