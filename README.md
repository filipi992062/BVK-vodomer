# BVK Vodoměr – návod na instalaci

26\. 12. 2026 · Pavel Filipi

## Přehled

Integrace `bvk_water_meter` každých 6 hodin přečte stav vodoměru z portálu Brněnských vodáren a kanalizací (zis.bvk.cz → eMIS) a uloží ho do Home Assistanta jako senzory a jako denní statistiku pro Energy dashboard.

Portál potřebuje JavaScript a přihlášení, proto ho Home Assistant neotevírá sám. Stránky prochází bezhlavý prohlížeč Chromium v add-onu **Browserless**; integrace mu jen pošle skript `scraper.js` a přihlašovací údaje a zpět dostane data.

Ověřeno 25.12.2026: Home Assistant OS 18.5, Core 2026.12.2, Browserless 2.66.1, integrace 3.0.3.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/architektura-dark.svg">
  <img alt="Home Assistant pošle skript add-onu Browserless, ten projde zis.bvk.cz a eMIS a vrátí JSON" src="docs/architektura-light.svg" width="100%">
</picture>

Home Assistant pošle add-onu Browserless skript a přihlašovací údaje; prohlížeč projde zis.bvk.cz a eMIS a vrátí stav vodoměru a denní řady jako JSON.

## Požadavky a podpůrné programy

Bez add-onu Browserless integrace nefunguje; ostatní add-ony jen usnadňují instalaci a test.

| Součást | K čemu slouží | Nutnost |
| --- | --- | --- |
| Home Assistant OS nebo Supervised | provoz add-onů (Browserless) | nutné pro postup v tomto návodu |
| Recorder (výchozí součást HA) | ukládání denních statistik pro Energy | nutné (integrace na něm závisí) |
| Účet na [zis.bvk.cz](https://zis.bvk.cz/) s odběrným místem s dálkovým odečtem | zdroj dat; stav vodoměru je v aplikaci eMIS | nutné |
| Add-on **Browserless Chrome** (repozitář alexbelgium, složka `browserless_chrome`) | bezhlavý prohlížeč, který portál otevře a přečte | nutné |
| Add-on **Terminal & SSH** | spuštění testu `test_bvk.sh` (obsahuje `curl` a `jq`), příkazy `ha` | doporučené |
| Add-on File editor, Studio Code Server nebo Samba share | nahrání souborů, úprava `configuration.yaml` a `secrets.yaml` | stačí jeden |

Home Assistant Container nebo Core add-ony nemá. Browserless jde spustit jako samostatný Docker kontejner `ghcr.io/browserless/chromium` (port 3000) a jeho adresu zadat do `browserless_url`; tato varianta s integrací testovaná není.

## Krok 1: Add-on Browserless Chrome

Add-on musí běžet trvale; integrace ho volá při každém odečtu přes interní síť Home Assistanta.

1. V Nastavení otevři obchod s add-ony, v menu ⋮ zvol **Repozitáře** a přidej `https://github.com/alexbelgium/hassio-addons`.
2. Najdi add-on **Browserless Chrome** a nainstaluj ho.
3. Zapni **Spustit při startu** a **Watchdog**, pak add-on spusť.
4. V záložce Protokol zkontroluj, že se spustil bez chyb (poslouchá na portu 3000).
5. V terminálu (add-on Terminal & SSH) zjisti interní adresu:

```bash
ha apps info db21ed7f_browserless_chrome | grep -E "^(version|hostname|ip_address)"
```

Integrace používá hostname `db21ed7f-browserless-chrome`, který se nemění. IP adresa (např. `172.30.33.6`) se po restartu může změnit; potřebuje ji jen testovací skript.

Po každé aktualizaci add-onu spusť test z kroku 4. Aktualizace z 2.47.0 na 2.66.1 (mezi 17. a 25.12.2026) se časově kryla s výpadkem přihlášení u starších verzí integrace.

## Krok 2: Nahrání integrace

Složka `bvk_water_meter` z archivu `bvk_water_meter_v3.0.3.zip` patří do `custom_components` v konfigurační složce Home Assistanta.

1. Nahraj ZIP do konfigurační složky (Samba share `config`, File editor nebo Studio Code Server).
2. V terminálu ho rozbal; konfigurační složka je v add-onu Terminal & SSH na cestě `/homeassistant`:

```bash
cd /homeassistant
mkdir -p custom_components
unzip -o bvk_water_meter_v3.0.3.zip -d custom_components/
ls custom_components/bvk_water_meter
```

Výsledek musí obsahovat 8 souborů:

```
custom_components/bvk_water_meter/
├── __init__.py
├── const.py
├── coordinator.py
├── manifest.json
├── scraper.js
├── sensor.py
├── stats.py
└── test_bvk.sh
```

Soubory nesmí ležet o úroveň hlouběji (např. `custom_components/bvk_water_meter/bvk_water_meter/`); Home Assistant by integraci nenašel.

## Krok 3: Přihlašovací údaje a konfigurace

E-mail a heslo k portálu patří do `secrets.yaml`, nastavení senzoru do `configuration.yaml`.

**secrets.yaml** – hodnoty v uvozovkách, aby speciální znaky v hesle nerozbily YAML:

```yaml
bvk_username: "tvuj.email@example.cz"
bvk_password: "tvoje heslo"
```

**configuration.yaml** – blok patří pod `sensor:` na nejvyšší úrovni. Když už `sensor:` existuje, přidej jen položku `- platform: …` do jeho seznamu:

```yaml
sensor:
  - platform: bvk_water_meter
    name: "BVK Vodoměr"
    username: !secret bvk_username
    password: !secret bvk_password
    browserless_url: "http://db21ed7f-browserless-chrome:3000"
    scan_interval: 21600
```

| Klíč | Povinný | Výchozí hodnota | Význam |
| --- | --- | --- | --- |
| `username` | ano | – | e-mail účtu na zis.bvk.cz |
| `password` | ano | – | heslo k účtu |
| `name` | ne | `BVK Vodoměr` | základ názvů a ID entit |
| `browserless_url` | ne | `http://db21ed7f-browserless-chrome:3000` | adresa Browserless |
| `browserless_token` | ne | – | token, pokud ho Browserless vyžaduje |
| `scan_interval` | ne | `21600` s (6 h) | interval odečtu |
| `energy_backfill_months` | ne | `48` | kolik měsíců historie naimportovat při prvním běhu (1–120) |

Blok nesmí být odsazený pod `template:` ani jinou sekcí; Home Assistant pak hlásí `Invalid config for 'template'` a senzor nevznikne. Konfiguraci před restartem ověř příkazem `ha core check` (musí skončit bez chyby).

Volitelně, pro podrobnější protokol:

```yaml
logger:
  logs:
    custom_components.bvk_water_meter: info
```

## Krok 4: Test spojení

Skript `test_bvk.sh` pošle do Browserless stejný `scraper.js`, jaký používá integrace, takže spojení i přihlášení ověříš bez restartu Home Assistanta.

```bash
bash /homeassistant/custom_components/bvk_water_meter/test_bvk.sh
```

- Skript se zeptá na e-mail a heslo (heslo se při psaní nezobrazuje); běh trvá 20–60 s.
- Spouštěj ho vždy přes `bash`: soubory rozbalené ze ZIPu nemají právo spuštění a přímé spuštění skončí chybou `Permission denied`.
- Výchozí adresa Browserless ve skriptu je `http://172.30.33.6:3000`. Má-li add-on jinou IP (krok 1), zadej ji: `BROWSERLESS_URL=http://<ip_address>:3000 bash …`
- Token: `BROWSERLESS_TOKEN=<token> bash …`; delší historie: `MONTHS=24 bash …`

Úspěšný test vrátí `"ok": true`, stav vodoměru v `value` (m³), čas odečtu v `reading_time` a počty denních a měsíčních záznamů. V logu jsou důležité tyto řádky:

| Řádek logu | Správný výsledek |
| --- | --- |
| `formulář: … e-mail pole [délka]=X (čekáno X)` | obě délky souhlasí (vypisují se jen délky, nikdy hodnoty) |
| `odesílám login (tlačítko Vstoupit)` | login se odesílá tlačítkem, ne Enterem |
| `síť: POST / → 302 location=/Default.aspx set-cookie=.ASPXAUTH tlačítko=btnLogin` | portál přihlásil |
| `eMIS načten` a `denní záznamy: …` | data z vodoměru se stáhla |

Řádek `načtení: … 403 /WebResource.axd … WebForms.js CHYBÍ` je od 25.12.2026 běžný a verzi 3.0.3 nevadí.

## Krok 5: Restart a kontrola

Po restartu Home Assistanta proběhne první odečet na pozadí (start HA nezdržuje) a do několika minut se naplní entity.

1. Restartuj Home Assistant: `ha core restart` nebo Nastavení → Systém → Restartovat.
2. V protokolu (Nastavení → Systém → Protokoly, filtr `bvk`) hledej řádek ve tvaru `BVK: stav 31.669 m³ (odečet 24.12.2026 22:54), denních záznamů …, do statistik … dní`. Je na úrovni info, viz volitelný `logger` v kroku 3.
3. Ve Vývojářských nástrojích → Stavy zkontroluj `sensor.bvk_vodomer` a jeho atributy `reading_time` a `last_error` (při úspěchu prázdný).

Portál zveřejňuje odečet jednou denně; odečty z testů (16.12. a 24.12.2026) měly shodně čas 22:54. Hodnota senzoru se proto během dne nemění, i když integrace portál čte každých 6 hodin.

## Krok 6: Energy dashboard

Po prvním úspěšném odečtu integrace uloží denní spotřebu jako externí statistiku a zpětně ji doplní za posledních `energy_backfill_months` měsíců (výchozí 48).

1. Otevři Nastavení → Řídicí panely → Energie.
2. V části **Spotřeba vody** zvol **Přidat zdroj vody**.
3. Vyber statistiku **BVK Vodoměr – denní spotřeba (portál BVK)** a ulož.

- ID statistiky je `bvk_water_meter:spotreba_<e-mail>` (e-mail převedený na malá písmena a podtržítka); najdeš ho i v atributu `energy_statistic_id` senzoru `sensor.bvk_vodomer`.
- Statistika má jednu hodnotu na den, zapsanou v 00:00 místního času. V hodinovém pohledu se proto celá denní spotřeba ukáže v první hodině dne.
- Nepřidávej zároveň senzor `sensor.bvk_vodomer` jako další zdroj vody; spotřeba by se započítala dvakrát.

## Entity a atributy

Integrace vytvoří šest senzorů; ID níže platí pro výchozí `name: "BVK Vodoměr"`.

| Entita | Jednotka | Obsah |
| --- | --- | --- |
| `sensor.bvk_vodomer` | m³ | stav vodoměru (rostoucí součet) |
| `sensor.bvk_vodomer_spotreba_tento_tyden` | m³ | spotřeba od pondělí aktuálního týdne |
| `sensor.bvk_vodomer_spotreba_tento_mesic` | m³ | spotřeba od 1. dne měsíce |
| `sensor.bvk_vodomer_spotreba_tento_rok` | m³ | spotřeba od 1. ledna |
| `sensor.bvk_vodomer_prumerna_denni_spotreba` | L/den | průměr za dny aktuálního měsíce s daty; v atributech i průměr 7 a 30 dní |
| `sensor.bvk_vodomer_porovnani_s_minulym_mesicem` | % | spotřeba tohoto měsíce proti stejným dnům minulého měsíce |

Atributy senzoru `sensor.bvk_vodomer`:

| Atribut | Význam |
| --- | --- |
| `reading_time` | čas odečtu podle portálu |
| `meter_number` | číslo vodoměru |
| `last_success` | poslední úspěšné načtení |
| `last_error` | poslední chyba (při úspěchu prázdné) |
| `pending_meter_replacement` | nepotvrzený pokles stavu (možná výměna vodoměru) |
| `energy_statistic_id` | ID statistiky pro Energy dashboard |

Pokles stavu o víc než 1 m³ integrace přijme až po dalším odečtu s jiným časem; do té doby zůstává v `pending_meter_replacement`. Tak se zpracuje výměna vodoměru (např. 10/2026 stav 1326 → 10 m³), aniž by jedna chybná hodnota rozbila statistiky.

## Řešení potíží

Většinu chyb ukáže atribut `last_error` senzoru `sensor.bvk_vodomer` nebo protokol; přesné místo selhání pak odhalí test z kroku 4.

| Příznak nebo hláška | Příčina | Řešení |
| --- | --- | --- |
| Entita `sensor.bvk_vodomer` neexistuje, v protokolu `Invalid config for 'template'` | blok integrace je odsazený pod `template:` | přesuň ho pod `sensor:` na nejvyšší úrovni, `ha core check`, restart |
| Entita neexistuje, žádná chyba | složka integrace chybí nebo je o úroveň hlouběji | zkontroluj strukturu z kroku 2, restart |
| `Browserless nedostupný: …` nebo `Timeout 180 s při volání Browserless` | add-on neběží nebo je špatná `browserless_url` | spusť add-on, ověř hostname (krok 1) |
| `Browserless HTTP` `<kód>` | Browserless požadavek odmítl (např. chybí token) | zkontroluj `browserless_token` |
| `Přihlášení selhalo … (portál: …)` | portál odmítl e-mail nebo heslo | oprav `secrets.yaml`, restartuj HA |
| `Přihlášení selhalo … (portál nevrátil hlášku …)`, v testu `tlačítko=imgLangCS.x` | formulář odešla vlajka jazyka místo tlačítka Vstoupit (verze starší než 3.0.3 odesílaly login Enterem) | aktualizuj integraci na 3.0.3 a výš |
| `Přihlašování pozastaveno …` a oznámení **BVK Vodoměr: přihlášení selhalo** | dvě odmítnutá přihlášení po sobě; integrace dál nezkouší, aby se účet nezablokoval | oprav údaje, restartuj HA |
| `Odkaz na odběrná místa (btnCPSelect) nenalezen`, `LinkEmis neobsahuje URL s tokenem` nebo `Hodnota odometru v HTML nenalezena` | portál změnil stránky | spusť test a ulož celý výstup pro úpravu `scraper.js` |
| `Permission denied` při spuštění testu | skript nemá právo spuštění | spouštěj `bash /homeassistant/…/test_bvk.sh` |
| Energy dashboard neukazuje vodu | první odečet ještě nedoběhl nebo zdroj není přidaný | počkej na řádek `BVK: stav …` v protokolu, pak krok 6 |

Při kopírování příkazů do terminálu se občas ztratí první znaky (např. `mod +x` místo `chmod +x`); když shell hlásí `command not found`, zkontroluj začátek řádku.

## Bezpečnost a aktualizace

Heslo k portálu patří jen do `secrets.yaml` a port Browserless by neměl být dostupný z celé sítě.

- **Heslo:** nesdílej snímky obrazovky `secrets.yaml` ani konfigurace s heslem. Integrace heslo nikdy nezapisuje do protokolu; diagnostika vypisuje jen délky vyplněných polí.
- **Ochrana účtu:** po dvou odmítnutých přihlášeních po sobě integrace přestane portál zkoušet až do restartu HA a zobrazí trvalé oznámení.
- **Port 3000:** Browserless spustí kód od kohokoli, kdo se k jeho portu dostane. Integrace i test používají interní síť HA, takže mapování portu 3000 v záložce Síť add-onu můžeš smazat. Pokud v add-onu nastavíš token (proměnná prostředí `TOKEN`), doplň ho do `browserless_token`.
- **Aktualizace integrace:** nahraď celou složku `custom_components/bvk_water_meter` novou verzí a restartuj HA. Uložené statistiky zůstanou.
- **Aktualizace Browserless:** po každé aktualizaci spusť test z kroku 4. Mezi 17. a 25.12.2026 se add-on aktualizoval z 2.47.0 na 2.66.1. Ve stejném období začal portál odpovídat na `/WebResource.axd` chybou 403 a verze integrace do 3.0.2 se přestaly přihlašovat; opraveno ve verzi 3.0.3.
- **Odinstalace:** smaž blok `- platform: bvk_water_meter` z `configuration.yaml`, složku integrace a restartuj HA. Historie statistik zůstane v databázi.

### Zdroje

- [alexbelgium/hassio-addons](https://github.com/alexbelgium/hassio-addons) – repozitář add-onu Browserless Chrome (složka `browserless_chrome`)
- [Browserless CHANGELOG](https://github.com/browserless/chrome/blob/master/CHANGELOG.md) – změny verzí 2.47–2.65, obraz `ghcr.io/browserless/chromium`
- [Portál ZIS BVK](https://zis.bvk.cz/) – zákaznický portál, ze kterého integrace čte data
