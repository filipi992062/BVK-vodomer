#!/bin/bash
# Test scraper.js přímo proti Browserless – BEZ restartu Home Assistanta.
# Spouštět v SSH add-onu HA (obsahuje curl a jq).
#
#   bash /homeassistant/custom_components/bvk_water_meter/test_bvk.sh          # aktuální + minulý měsíc
#   MONTHS=24 bash /homeassistant/custom_components/bvk_water_meter/test_bvk.sh # historie 24 měsíců
#
# Volitelně: BROWSERLESS_URL=http://db21ed7f-browserless-chrome:3000 BROWSERLESS_TOKEN=...

set -euo pipefail

JS="$(dirname "$0")/scraper.js"
URL="${BROWSERLESS_URL:-http://172.30.33.6:3000}"
QS="timeout=150000"
[ -n "${BROWSERLESS_TOKEN:-}" ] && QS="$QS&token=$BROWSERLESS_TOKEN"
N="${MONTHS:-2}"

# Seznam měsíců [[rok,měsíc],...] od (aktuální − N + 1) do aktuálního
Y=$(date +%Y); M=$((10#$(date +%m)))
MONTHS_JSON=$(jq -nc --argjson y "$Y" --argjson m "$M" --argjson n "$N" \
  '[range($n-1; -1; -1) as $k | (($y*12 + $m - 1 - $k)) | [(./12|floor), (.%12 + 1)]]')

read -rp "BVK e-mail: " BVK_USER
read -rsp "BVK heslo: " BVK_PASS
echo

echo "→ POST $URL/chromium/function, měsíce: $MONTHS_JSON (trvá cca 20–60 s)…"
jq -n --rawfile code "$JS" --arg u "$BVK_USER" --arg p "$BVK_PASS" --argjson months "$MONTHS_JSON" \
  '{code: $code, context: {username: $u, password: $p, months: $months}}' \
| curl -sS --max-time 180 -X POST "$URL/chromium/function?$QS" \
    -H 'Content-Type: application/json' --data-binary @- \
| jq '{ok, error, value, reading_time, meter_number,
       daily_count: (.daily // [] | length),
       daily_first: (.daily // [] | first), daily_last3: (.daily // [] | .[-3:]),
       monthly_count: (.monthly // [] | length), monthly_last3: (.monthly // [] | .[-3:]),
       warnings, log}'
