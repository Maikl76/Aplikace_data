@echo off
rem Vytvori balicek teto verze aplikace pro server: soubor ftvs-verze-....zip
rem (ve Stazenych souborech, nebo tam, kam ukazete: vytvorit-balicek.bat E:\ ).
rem Nese presne verzi, kterou tu mate po poslednim spustit.bat, a k ni knihovny.
rem Na serveru ho pretahnete na aktualizovat-server.bat (docs/server.md).
cd /d "%~dp0"

if not exist .venv (
  echo Aplikace tu jeste neni zalozena - spustte nejdriv zalozit.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat || goto chyba
python server\balicek.py %*
pause
exit /b 0

:chyba
echo.
echo Neco se nepovedlo. Poslete snimek teto obrazovky.
pause
exit /b 1
