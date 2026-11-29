#!/usr/bin/env bash
# Snímky (a video) průvodce genetikou ze smyšlených dat.
#
#   bash demo/navod/vyrobit.sh revize            snímky kapitoly → static/navod/genetika/*.webp
#   bash demo/navod/vyrobit.sh revize --video    navíc video s titulky → $NAVOD_VEN/genetika-revize.mp4
#
# Vše běží nad dočasnou databází (ukázková instance: bootstrap_demo + karty z repozitáře
# + demo/navod/priprava.py), která po skončení zaniká. Skutečná data se nepoužijí.
# Potřebuje Python prostředí aplikace, Node s Playwrightem a ffmpeg (libwebp, libx264).
set -euo pipefail

KAPITOLA="${1:?Zadejte kapitolu, např.: bash demo/navod/vyrobit.sh revize}"
VIDEO="${2:-}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/navod.XXXXXX")"
PORT="${NAVOD_PORT:-8777}"
OUT="$ROOT/static/navod/genetika"
VEN="${NAVOD_VEN:-$WORK}"
cd "$ROOT"
[ -f "apps/genetics/navod/$KAPITOLA.json" ] || { echo "Kapitola $KAPITOLA neexistuje."; exit 1; }

klic() { python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'; }
export DJANGO_SETTINGS_MODULE=config.settings.dev DEMO_MODE=1
# AI je „zapnutá“, aby se ukázal panel návrhů; model nikam nevolá (návrh připraví priprava.py).
export LLM_ENABLED=1 LLM_BASE_URL=http://127.0.0.1:9/v1
export IDENTITY_ENCRYPTION_KEY="$(klic)" GENETICS_ENCRYPTION_KEY="$(klic)"
export NAVOD_HESLO="$(python -c 'import secrets; print(secrets.token_urlsafe(18))')"
export NAVOD_CILE="$WORK/cile.json" NAVOD_URL="http://127.0.0.1:$PORT"

zastavit() {
  if [ -f "$WORK/server.pid" ]; then
    kill "$(cat "$WORK/server.pid")" 2>/dev/null || true
    rm -f "$WORK/server.pid"
  fi
}
trap zastavit EXIT

spustit() {   # server nad kopií připravené databáze
  cp "$WORK/zaklad.sqlite3" "$WORK/$1.sqlite3"
  DATABASE_URL="sqlite:///$WORK/$1.sqlite3" python manage.py runserver "127.0.0.1:$PORT" \
    --noreload > "$WORK/server-$1.log" 2>&1 &
  echo $! > "$WORK/server.pid"
  curl -s --retry 40 --retry-connrefused --retry-delay 1 -o /dev/null "$NAVOD_URL/ucet/prihlaseni/" \
    || { echo "Server nenaběhl – viz $WORK/server-$1.log"; exit 1; }
}

echo "Připravuji ukázková data ($WORK)…"
export DATABASE_URL="sqlite:///$WORK/zaklad.sqlite3"
{
  python manage.py migrate --noinput -v 0
  python manage.py bootstrap_demo --subjects 12 --sessions 2
  python manage.py nacist_navrhy_karet
  python manage.py nacist_clanky
  python manage.py ukazkova_genetika
} > "$WORK/priprava.log" 2>&1 || { echo "Příprava selhala – viz $WORK/priprava.log"; exit 1; }
python manage.py shell < demo/navod/priprava.py
unset DATABASE_URL

spustit snimky
node demo/navod/navod.js --kapitola "$KAPITOLA" --rezim snimky --ven "$WORK/png"
zastavit
mkdir -p "$OUT"
for f in "$WORK"/png/*.png; do
  ffmpeg -y -loglevel error -i "$f" -c:v libwebp -quality 90 -compression_level 6 \
    "$OUT/$(basename "${f%.png}").webp"
done
echo "Snímky: $OUT"

if [ "$VIDEO" = "--video" ]; then
  spustit video
  node demo/navod/navod.js --kapitola "$KAPITOLA" --rezim video --ven "$WORK/video"
  zastavit
  mkdir -p "$VEN"
  ffmpeg -y -loglevel error -ss 0.3 -i "$WORK/video/$KAPITOLA.webm" -c:v libx264 -preset slow \
    -crf 24 -pix_fmt yuv420p -movflags +faststart "$VEN/genetika-$KAPITOLA.mp4"
  echo "Video: $VEN/genetika-$KAPITOLA.mp4"
fi
