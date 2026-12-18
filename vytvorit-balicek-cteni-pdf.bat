@echo off
rem Vytvori balicek pro cteni PDF clanku Doclingem na serveru: soubor ftvs-cteni-pdf-....zip
rem (ve Stazenych souborech, nebo tam, kam ukazete: vytvorit-balicek-cteni-pdf.bat E:\ ).
rem Nese knihovny Doclingu a jeho modely (asi 1-2 GB) - staci jednou, verze ho pak nenesou.
rem Na tomto pocitaci je nejdriv nainstaluje, stahne modely a vyzkousi (potrebuje internet).
rem Na serveru ho pretahnete na zapnout-cteni-pdf.bat ve slozce serveru (docs/server.md).
cd /d "%~dp0"

if not exist .venv (
  echo Aplikace tu jeste neni zalozena - spustte nejdriv zalozit.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat || goto chyba

echo Instaluji knihovny pro cteni PDF - poprve to muze trvat i 10 minut...
python -m pip install --quiet -r requirements\docling.txt || goto chyba
echo Stahuji modely a zkousim cteni...
python manage.py pripravit_cteni_pdf || goto chyba
echo Balim knihovny a modely pro server...
python server\balicek.py --cteni-pdf %* || goto chyba
pause
exit /b 0

:chyba
echo.
echo Balicek se nepodarilo vytvorit. Poslete snimek teto obrazovky.
pause
exit /b 1
