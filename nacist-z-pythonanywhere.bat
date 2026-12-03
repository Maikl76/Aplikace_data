@echo off
rem Nacte do teto lokalni verze kopii cele aplikace z PythonAnywhere (zkusebni provoz).
rem 1. Na PythonAnywhere: Nastaveni - Prenos nastaveni - Stahnout kopii cele aplikace.
rem 2. Zavrete okna aplikace (spustit.bat, Denni udrzba, Sledovana slozka).
rem 3. Dvojklik na tento soubor, nebo na nej pretahnete stazeny soubor ftvs-kopie-....zip.
rem Puvodni databaze, nahrane soubory a .env se nejdriv zazalohuji (Zalohy-FTVS).
rem Novou verzi aplikace tento soubor nestahuje - to dela spustit.bat.
cd /d "%~dp0"

if not exist .venv (
  echo Aplikace tu jeste neni zalozena - spustte nejdriv zalozit.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat || goto chyba

echo Nacitam kopii aplikace z PythonAnywhere.
echo Okna aplikace musi byt zavrena: spustit.bat, Denni udrzba, Sledovana slozka.
python manage.py nacist_kopii %* || goto chyba

echo.
echo Aplikaci spustte jako obvykle souborem spustit.bat
pause
exit /b 0

:chyba
echo.
echo Neco se nepovedlo - zprava je vyse. Rika i to, jestli se neco zmenilo
echo a kde je pripadne zaloha puvodniho stavu (slozka Zalohy-FTVS).
pause
exit /b 1
