@echo off
rem Zapne hlas asistentky na tomto pocitaci: nainstaluje knihovny pro prepis reci
rem a cteni nahlas, jednou stahne modely (asi 0,6 GB) a vyzkousi je.
rem Rec se prepisuje v tomto pocitaci - nahravka nikam neodchazi a neuklada se.
cd /d "%~dp0"

if not exist .venv (
  echo Aplikace tu jeste neni zalozena - spustte nejdriv zalozit.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat || goto chyba

echo Instaluji knihovny pro hlas - muze to trvat nekolik minut...
python -m pip install --quiet -r requirements\hlas.txt || goto chyba
echo Stahuji modely reci a zkousim je - poprve to trva dele...
python manage.py pripravit_hlas --zapnout || goto chyba
echo.
echo Hotovo. Zavrete okno aplikace a spustte ji znovu pres spustit.bat.
echo Hlas pak zapnete v panelu Asistentky tlacitkem Zapnout hlas.
pause
exit /b 0

:chyba
echo.
echo Hlas se nepodarilo pripravit. Poslete snimek teto obrazovky.
pause
exit /b 1
