@echo off
rem Zkouska dvou vchodu na tomto pocitaci (docs/server.md):
rem   http://localhost:8000  vnitrni vchod - cela aplikace, jako v laboratori
rem   http://localhost:8001  vnejsi vchod - jen nastaveni, prihlaseni heslem a kodem z telefonu
rem Nic se neinstaluje ani nemeni. Ukonceni: Ctrl+C nebo zavrete okno.
rem Aplikace spustena pres spustit.bat musi byt zavrena (pouziva stejnou adresu).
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

set VCHODY_SIT=
if /i "%~1"=="sit" set VCHODY_SIT=--sit
if defined VCHODY_SIT (
  echo Adresa tohoto pocitace pro telefon je radek IPv4:
  ipconfig | findstr /c:"IPv4"
)
python server\zkouska.py %VCHODY_SIT%
rem 2 = adresa je obsazena (program to sam vysvetlil), 1 = jina chyba
if errorlevel 2 goto obsazeno
if errorlevel 1 goto chyba
exit /b 0

:obsazeno
pause
exit /b 1

:chyba
echo.
echo Neco se nepovedlo. Poslete snimek teto obrazovky.
pause
exit /b 1
