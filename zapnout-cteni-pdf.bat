@echo off
rem Zapne cteni PDF clanku Doclingem na tomto pocitaci: tabulky zustanou tabulkami
rem a naskenovany clanek se precte (OCR). Nainstaluje knihovny, jednou stahne modely
rem (vcetne knihoven asi 1-2 GB) a vyzkousi je. PDF se cte v tomto pocitaci.
cd /d "%~dp0"

if not exist .venv (
  echo Aplikace tu jeste neni zalozena - spustte nejdriv zalozit.bat
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat || goto chyba

echo Instaluji knihovny pro cteni PDF - muze to trvat i 10 minut...
python -m pip install --quiet -r requirements\docling.txt || goto chyba
echo Stahuji modely a zkousim cteni - poprve to trva dele...
python manage.py pripravit_cteni_pdf --zapnout || goto chyba
echo.
echo Hotovo. Zavrete okno aplikace a spustte ji znovu pres spustit.bat.
echo Clanky, ktere pak zpracuje AI, precte Docling - tabulky i sken.
pause
exit /b 0

:chyba
echo.
echo Cteni PDF se nepodarilo pripravit. Poslete snimek teto obrazovky.
pause
exit /b 1
