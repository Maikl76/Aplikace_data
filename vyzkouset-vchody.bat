@echo off
rem Zkouska dvou vchodu na tomto pocitaci (docs/server.md):
rem   http://localhost:8000  vnitrni vchod - cela aplikace, jako v laboratori
rem   http://localhost:8001  vnejsi vchod - jen nastaveni, prihlaseni heslem a kodem z telefonu
rem Nic se neinstaluje ani nemeni. Ukonceni: Ctrl+C nebo zavrete okno.
rem S pripisem sit (vyzkouset-vchody.bat sit) i pro telefon ve stejne siti.
cd /d "%~dp0"

if not exist .venv (
  echo Aplikace tu jeste neni zalozena - spustte nejdriv zalozit.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat || goto chyba

rem Kdyby od posledniho spusteni pribyla zmena databaze (kod z telefonu).
python manage.py migrate || goto chyba

if /i "%~1"=="sit" (
  echo Adresa tohoto pocitace pro telefon je radek IPv4:
  ipconfig | findstr /c:"IPv4"
  python server\zkouska.py --sit
) else (
  python server\zkouska.py
)
exit /b 0

:chyba
echo.
echo Neco se nepovedlo. Poslete snimek teto obrazovky.
pause
exit /b 1
