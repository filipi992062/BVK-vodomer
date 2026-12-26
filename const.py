"""Konstanty integrace BVK Water Meter."""
from datetime import timedelta

DOMAIN = "bvk_water_meter"

CONF_BROWSERLESS_URL = "browserless_url"
CONF_BROWSERLESS_TOKEN = "browserless_token"
CONF_ENERGY_BACKFILL_MONTHS = "energy_backfill_months"

DEFAULT_NAME = "BVK Vodoměr"
# Hostname add-onu Browserless (ha addons info → hostname). IP 172.30.33.x se může změnit.
DEFAULT_BROWSERLESS_URL = "http://db21ed7f-browserless-chrome:3000"
DEFAULT_SCAN_INTERVAL = timedelta(hours=6)
# Kolik měsíců denní historie naimportovat do statistik při prvním běhu.
# Ověřeno 19.12.2026: portál má denní data nejméně od 12/2022; měsíce bez dat se přeskočí.
# Jeden měsíc ≈ 0,1 s (fetch ve stejné session), 48 měsíců ≈ 5 s.
DEFAULT_ENERGY_BACKFILL_MONTHS = 48
MAX_ENERGY_BACKFILL_MONTHS = 120

# Timeout jednoho scrapu v Browserless [ms] – přepisuje TIMEOUT add-onu (výchozí 60000)
BROWSERLESS_TIMEOUT_MS = 150_000
# Timeout HTTP požadavku z HA [s] – o něco delší než Browserless
HTTP_TIMEOUT_S = 180

# Pokles stavu u total_increasing HA vyhodnotí jako reset/výměnu měřidla.
NOISE_DECREASE_M3 = 0.01
# Větší pokles = kandidát na výměnu vodoměru (ověřeno: 10/2026 stav 1326 → 10 m³);
# přijme se až po potvrzení dalším odečtem s jiným časem.
METER_REPLACEMENT_MIN_DROP_M3 = 1.0

# Po tolika po sobě jdoucích odmítnutých přihlášeních se pokusy pozastaví až do restartu HA
# (opakované špatné heslo každých 6 h může vést k zablokování účtu na portálu).
MAX_LOGIN_FAILURES = 2
LOGIN_FAILED_PREFIX = "Přihlášení selhalo"
