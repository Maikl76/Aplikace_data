#!/usr/bin/env bash
# Snímky (a videa) průvodce genetikou ze smyšlených dat.
#
#   bash demo/navod/vyrobit.sh revize                 snímky kapitoly → static/navod/genetika/*.webp
#   bash demo/navod/vyrobit.sh revize zprava --video  více kapitol, navíc videa s titulky
#   bash demo/navod/vyrobit.sh vse --video            všechny kapitoly
#
# Videa: $NAVOD_VEN/genetika-<pořadí>-<kapitola>.mp4 (výchozí: dočasná složka).
# Vše běží nad dočasnou databází (ukázková instance: bootstrap_demo + karty z repozitáře
# + demo/navod/priprava.py), která po skončení zaniká. Skutečná data se nepoužijí.
# Potřebuje Python prostředí aplikace, Node s Playwrightem a ffmpeg (libwebp, libx264).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
KAPITOLY=()
VIDEO=0
for arg in "$@"; do
  case "$arg" in
    --video) VIDEO=1 ;;
    vse) mapfile -t KAPITOLY < <(python -c 'import json, pathlib
for p in sorted(pathlib.Path("apps/genetics/navod").glob("*.json"),
                key=lambda p: json.loads(p.read_text(encoding="utf-8"))["poradi"]):
    print(p.stem)') ;;
    *) [ -f "apps/genetics/navod/$arg.json" ] || { echo "Kapitola $arg neexistuje."; exit 1; }
       KAPITOLY+=("$arg") ;;
  esac
done
[ ${#KAPITOLY[@]} -gt 0 ] || { echo "Zadejte kapitolu (např. revize) nebo vse."; exit 1; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/navod.XXXXXX")"
PORT="${NAVOD_PORT:-8777}"
OUT="$ROOT/static/navod/genetika"
VEN="${NAVOD_VEN:-$WORK}"

klic() { python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'; }
udaj() { python -c "import json, sys; print(json.load(open(sys.argv[1], encoding='utf-8')).get('$2', '$3'))" \
  "apps/genetics/navod/$1.json"; }
export DJANGO_SETTINGS_MODULE=config.settings.dev DEMO_MODE=1 LLM_BACKGROUND=0
# AI je „zapnutá“ (panel návrhů v revizi), model ale nikam nevolá – návrh připraví priprava.py.
# Kapitola s "ai": false (zpráva) běží s vypnutou AI: souhrn napíše šablona.
export LLM_BASE_URL=http://127.0.0.1:9/v1
export IDENTITY_ENCRYPTION_KEY="$(klic)" GENETICS_ENCRYPTION_KEY="$(klic)"
export NAVOD_HESLO="$(python -c 'import secrets; print(secrets.token_urlsafe(18))')"
export NAVOD_URL="http://127.0.0.1:$PORT"

zastavit() {
  if [ -f "$WORK/server.pid" ]; then
    kill "$(cat "$WORK/server.pid")" 2>/dev/null || true
    rm -f "$WORK/server.pid"
  fi
}
trap zastavit EXIT

spustit() {   # server nad kopií připravené databáze kapitoly
  cp "$WORK/$1.sqlite3" "$WORK/$1-$2.sqlite3"
  DATABASE_URL="sqlite:///$WORK/$1-$2.sqlite3" python manage.py runserver "127.0.0.1:$PORT" \
    --noreload > "$WORK/server-$1-$2.log" 2>&1 &
  echo $! > "$WORK/server.pid"
  curl -s --retry 40 --retry-connrefused --retry-delay 1 -o /dev/null "$NAVOD_URL/ucet/prihlaseni/" \
    || { echo "Server nenaběhl – viz $WORK/server-$1-$2.log"; exit 1; }
}

echo "Připravuji ukázková data ($WORK)…"
export LLM_ENABLED=1
(
  export DATABASE_URL="sqlite:///$WORK/zaklad.sqlite3"
  python manage.py migrate --noinput -v 0
  python manage.py bootstrap_demo --subjects 12 --sessions 2
  python manage.py nacist_navrhy_karet
  python manage.py nacist_clanky
  python manage.py ukazkova_genetika
) > "$WORK/priprava.log" 2>&1 || { echo "Příprava selhala – viz $WORK/priprava.log"; exit 1; }

mkdir -p "$OUT" "$VEN"
for K in "${KAPITOLY[@]}"; do
  echo "== $K"
  if [ "$(udaj "$K" ai True)" = "False" ]; then export LLM_ENABLED=0; else export LLM_ENABLED=1; fi
  export NAVOD_KAPITOLA="$K" NAVOD_CILE="$WORK/$K-cile.json"
  cp "$WORK/zaklad.sqlite3" "$WORK/$K.sqlite3"
  DATABASE_URL="sqlite:///$WORK/$K.sqlite3" python manage.py shell < demo/navod/priprava.py

  spustit "$K" snimky
  node demo/navod/navod.js --kapitola "$K" --rezim snimky --ven "$WORK/$K-png"
  zastavit
  rm -f "$OUT/$K"-*.webp
  for f in "$WORK/$K-png"/*.png; do
    ffmpeg -y -loglevel error -i "$f" -c:v libwebp -quality 90 -compression_level 6 \
      "$OUT/$(basename "${f%.png}").webp"
  done

  if [ "$VIDEO" = 1 ]; then
    spustit "$K" video
    node demo/navod/navod.js --kapitola "$K" --rezim video --ven "$WORK/$K-video"
    zastavit
    CIL="$VEN/genetika-$(udaj "$K" poradi 0)-$K.mp4"
    ffmpeg -y -loglevel error -ss 0.3 -i "$WORK/$K-video/$K.webm" -c:v libx264 -preset slow \
      -crf 24 -pix_fmt yuv420p -movflags +faststart "$CIL"
    echo "Video: $CIL"
  fi
done
echo "Snímky: $OUT"
