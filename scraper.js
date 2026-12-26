// BVK Water Meter – scraper pro Browserless v2, endpoint /chromium/function
// Browserless v2 vyžaduje ES modul ("export default"), parametry: { page, context }.
//
// Vstup  (context): { username, password, months?: [[rok, měsíc], ...] }
//   months = měsíce, pro které se stáhne denní spotřeba (výchozí: aktuální + předchozí)
// Výstup: { ok: true, value, reading_time, meter_number,
//           daily:   [{ date: "YYYY-MM-DD", liters }],
//           monthly: [{ month: "YYYY-MM", m3 }],      // měsíční přehled (minulý + letošní rok)
//           warnings: [...], empty_months: ["YYYY-MM"], log }
//         { ok: false, error, url, log }   – chyba se vrací jako data, ne HTTP 500
//
// Ověřeno živě 17.–19.12.2026:
//  - zis.bvk.cz volí jazyk podle Accept-Language → vynucuje se čeština, selektory bez textů
//  - Site_Energie.aspx?Affichage=ConsoJour&Annee=Y&Mois=M → tabulka *TableTableau, "dd.mm.yyyy | hodnota";
//    jednotka podle hlavičky: "(v l)" = celá čísla, "(v m³)" = "1,268" (měsíce s vyšší spotřebou)
//  - Site_Energie.aspx?Affichage=ConsoMois&Annee=Y → tabulka *TableTableau, "leden 2025 | 11,600" (m³)
//  - součty denních hodnot = měsíční přehled (±1 l zaokrouhlení), i v měsíci výměny vodoměru

export default async function ({ page, context }) {
  const T = 45000; // timeout jednotlivých kroků [ms]
  const log = [];
  const step = (msg) => log.push(`${new Date().toISOString()} ${msg}`);

  const EMAIL = 'input[name$="LoginDialog1$edEmail"]';
  const PASS = 'input[name$="LoginDialog1$edPassword"]';
  // Tlačítko "Vstoupit". Enter spoléhá na WebForm_FireDefaultButton z /WebResource.axd; když ten skript
  // chybí, prohlížeč odešle formulář prvním submit tlačítkem = vlajkou jazyka (imgLangCS) → jen přepnutí jazyka.
  const LOGIN_BTN = '#btnLogin, input[name$="LoginDialog1$btnLogin"]';
  const MENU_CP = 'a[href*="btnCPSelect"]'; // __doPostBack('ctl00$ctl00$MainMenu1$btnCPSelect','')
  const CP_ROW = 'tr[onclick*="gvConsumptionPlaces"]'; // __doPostBack('...gvConsumptionPlaces','Show$N')

  const clickAndWait = async (fnInPage, arg) => {
    await Promise.all([
      page.waitForNavigation({ waitUntil: 'networkidle2', timeout: T }),
      page.evaluate(fnInPage, arg),
    ]);
  };

  const diag = async () => {
    try {
      const d = await page.evaluate(() => ({
        lang: navigator.language,
        menu: [...document.querySelectorAll('a[href*="MainMenu1"]')]
          .map((a) => a.textContent.trim())
          .filter(Boolean)
          .slice(0, 12),
      }));
      step(`diag: navigator.language=${d.lang}, menu=${JSON.stringify(d.menu)}`);
    } catch (_) {}
  };

  // Výchozí měsíce: aktuální + předchozí (podle času Browserless, Evropa/Praha se neřeší –
  // integrace v HA posílá months explicitně)
  const defaultMonths = () => {
    const n = new Date();
    const y = n.getFullYear();
    const m = n.getMonth() + 1;
    return [m === 1 ? [y - 1, 12] : [y, m - 1], [y, m]];
  };

  try {
    const { username, password } = context || {};
    if (!username || !password) throw new Error('V context chybí username/password');
    const months =
      Array.isArray(context.months) && context.months.length ? context.months : defaultMonths();

    await page.setExtraHTTPHeaders({ 'Accept-Language': 'cs-CZ,cs;q=0.9' });

    // Dialogy alert()/confirm() by stránku zablokovaly – zapsat hlášku a zavřít
    const dialogs = [];
    page.on('dialog', async (dlg) => {
      dialogs.push(dlg.message());
      try {
        await dlg.dismiss();
      } catch (_) {}
    });

    // 1) Přihlášení
    step('načítám https://zis.bvk.cz/');
    const loadIssues = [];
    const onLoadResp = (r) => {
      try {
        const u = new URL(r.url());
        if (u.hostname === 'zis.bvk.cz' && r.status() >= 400) loadIssues.push(`${r.status()} ${u.pathname}`);
      } catch (_) {}
    };
    const onLoadFail = (rq) => {
      try {
        const u = new URL(rq.url());
        const f = rq.failure();
        if (u.hostname === 'zis.bvk.cz') loadIssues.push(`selhalo ${u.pathname} (${(f && f.errorText) || '?'})`);
      } catch (_) {}
    };
    page.on('response', onLoadResp);
    page.on('requestfailed', onLoadFail);
    await page.goto('https://zis.bvk.cz/', { waitUntil: 'networkidle2', timeout: T });
    await page.waitForSelector(EMAIL, { timeout: T });
    page.off('response', onLoadResp);
    page.off('requestfailed', onLoadFail);
    try {
      const wf = await page.evaluate(() => typeof window.WebForm_FireDefaultButton);
      step(`načtení: zdroje zis.bvk.cz ${loadIssues.length ? 's chybou: ' + loadIssues.join(', ') : 'bez chyb'} | WebForms.js ${wf === 'function' ? 'načten' : 'CHYBÍ'}`);
    } catch (_) {}
    await page.type(EMAIL, username);
    await page.type(PASS, password);
    // Diagnostika prostředí a formuláře – jen délky hodnot, nikdy hodnoty samotné
    try {
      const d = await page.evaluate(
        ({ sel, lenU, lenP }) => {
          const f = (s) =>
            [...document.querySelectorAll(s)].map(
              (e) => `${e.value.length}${e.offsetParent === null ? ' skryté' : ''}`,
            );
          const a = document.activeElement;
          return (
            `UA=${navigator.userAgent} | webdriver=${navigator.webdriver} | okno=${innerWidth}x${innerHeight}` +
            ` | e-mail pole [délka]=${f(sel[0]).join(';') || 'nenalezeno'} (čekáno ${lenU})` +
            ` | heslo pole [délka]=${f(sel[1]).join(';') || 'nenalezeno'} (čekáno ${lenP})` +
            ` | fokus=${a ? a.id || a.name || a.tagName : '-'}`
          );
        },
        { sel: [EMAIL, PASS], lenU: username.length, lenP: password.length },
      );
      step(`formulář: ${d}`);
    } catch (e) {
      step(`formulář: diagnostika selhala (${e.message})`);
    }

    // Diagnostika přihlášení: odpovědi serveru (bez těl a hodnot cookies)
    const net = [];
    const onResp = async (r) => {
      try {
        const u = new URL(r.url());
        const method = r.request().method();
        const status = r.status();
        if (u.hostname !== 'zis.bvk.cz' || !(method === 'POST' || (status >= 300 && status < 400))) return;
        const h = r.headers();
        const cookies = (h['set-cookie'] || '')
          .split('\n')
          .map((c) => c.split('=')[0].trim())
          .filter(Boolean);
        let extra = '';
        if (method === 'POST') {
          const rq = r.request();
          let pd = rq.postData();
          if (pd === undefined && typeof rq.fetchPostData === 'function') pd = await rq.fetchPostData().catch(() => undefined);
          if (typeof pd === 'string') {
            const keys = [...new URLSearchParams(pd).keys()].filter((k) => /btn|imgLang/i.test(k));
            extra += ` tlačítko=${keys.map((k) => k.split('$').pop()).join(',') || '(žádné)'}`;
          }
        }
        if (method === 'POST' && (status < 300 || status >= 400)) {
          const body = await r.text().catch(() => '');
          const redirect = body.match(/\|pageRedirect\|\|([^|]*)\|/);
          const err = body.match(/\|error\|(\d+)\|([^|]*)\|/);
          extra += redirect
            ? ` pageRedirect=${decodeURIComponent(redirect[1])}`
            : err
              ? ` error=${err[1]} ${err[2].slice(0, 120)}`
              : ` tělo=${body.length} B${/edPassword/.test(body) ? ' (opět login formulář)' : ''}`;
        }
        net.push(
          `${method} ${u.pathname} → ${status}` +
            (h.location ? ` location=${h.location}` : '') +
            (cookies.length ? ` set-cookie=${cookies.join(',')}` : '') +
            extra,
        );
      } catch (_) {}
    };
    page.on('response', onResp);

    const hasBtn = !!(await page.$(LOGIN_BTN));
    step(hasBtn ? 'odesílám login (tlačítko Vstoupit)' : 'odesílám login (Enter – tlačítko Vstoupit nenalezeno)');
    await Promise.all([
      page
        .waitForNavigation({ waitUntil: 'networkidle2', timeout: T })
        .catch(() => step('po loginu nenastala navigace')),
      // DOM click (ne myš): nezávisí na překrytí cookie lištou ani na WebForms.js
      hasBtn ? page.$eval(LOGIN_BTN, (b) => b.click()) : page.keyboard.press('Enter'),
    ]);
    await new Promise((res) => setTimeout(res, 500)); // dokončit zpracování odpovědí
    page.off('response', onResp);
    for (const n of net) step(`síť: ${n}`);
    try {
      // Puppeteer: page.cookies() (starší) nebo browserContext().cookies() (novější); jen názvy
      const all =
        typeof page.cookies === 'function'
          ? await page.cookies('https://zis.bvk.cz/')
          : await page.browserContext().cookies();
      const names = all.filter((c) => /zis\.bvk\.cz$/.test(c.domain.replace(/^\./, ''))).map((c) => c.name);
      step(`cookies zis.bvk.cz: ${names.join(', ') || '(žádné)'}`);
    } catch (e) {
      step(`cookies: nelze zjistit (${e.message})`);
    }

    if (!/Default\.aspx/i.test(page.url()) && (await page.$(EMAIL))) {
      // Hláška portálu: #status v <div class="warning"> u login formuláře, validátory ASP.NET, alert()
      const shown = await page
        .evaluate(() =>
          [...document.querySelectorAll(
            '#status, .warning, .validation-summary-errors, [id*="LoginDialog1"] [class*="error" i], span[style*="color:Red"]',
          )]
            .map((e) => e.textContent.replace(/\s+/g, ' ').trim())
            .filter((t, i, a) => t && a.indexOf(t) === i) // bez prázdných a duplicit (#status je uvnitř .warning)
            .join(' | '),
        )
        .catch(() => '');
      const hint = [shown, ...dialogs].filter(Boolean).join(' | ').slice(0, 200);
      step(`login odmítnut, hláška portálu: ${hint || '(žádná)'}`);
      // Text začínající "Přihlášení selhalo" rozpoznává koordinátor (ochrana proti zablokování účtu)
      throw new Error(
        'Přihlášení selhalo – login formulář je stále zobrazen' +
          (hint ? ` (portál: ${hint})` : ' (portál nevrátil hlášku – viz log; zkontroluj jméno/heslo)'),
      );
    }
    step(`přihlášeno, url=${page.url()}`);

    // 2) Menu "Má odběrná místa"
    if (!(await page.$(MENU_CP))) {
      await diag();
      throw new Error('Odkaz na odběrná místa (btnCPSelect) nenalezen');
    }
    await clickAndWait((sel) => document.querySelector(sel).click(), MENU_CP);
    step(`seznam odběrných míst, url=${page.url()}`);

    // 3) Řádek s chytrým měřením (buňka s obrázkem bez .hide/.hidden), jinak první řádek
    await page.waitForSelector(CP_ROW, { timeout: T });
    const pick = await page.evaluate((rowSel) => {
      const rows = [...document.querySelectorAll(rowSel)];
      const isSmart = (tr) =>
        [...tr.querySelectorAll('td')].some(
          (td) =>
            !td.classList.contains('hide') &&
            !td.classList.contains('hidden') &&
            td.querySelector('img, input[type="image"]'),
        );
      const idx = rows.findIndex(isSmart);
      return { total: rows.length, index: idx >= 0 ? idx : 0, smartFound: idx >= 0 };
    }, CP_ROW);
    step(`řádky: ${pick.total}, vybrán index ${pick.index} (chytré měření rozpoznáno: ${pick.smartFound})`);
    await clickAndWait(
      ({ rowSel, index }) => document.querySelectorAll(rowSel)[index].click(),
      { rowSel: CP_ROW, index: pick.index },
    );
    step(`detail odběrného místa, url=${page.url()}`);

    // 4) LinkEmis – první href = URL s tokenem; přímé otevření vede na Site.aspx
    await page.waitForSelector('a.LinkEmis', { timeout: T });
    const href = await page.$eval('a.LinkEmis', (a) => a.href);
    if (!href || !href.startsWith('https://')) throw new Error('LinkEmis neobsahuje URL s tokenem');
    step(`LinkEmis: ${href.split('?')[0]}`); // token se nelogovat
    await page.goto(href, { waitUntil: 'networkidle2', timeout: T, referer: page.url() });

    // 5) Site.aspx – odometr
    await page.waitForSelector('.OdometerIndex', { timeout: T });
    step(`eMIS načten, url=${page.url().split('?')[0]}`);
    const html = await page.content();
    const m = html.match(/if\s*\(\s*val\s*>\s*(\d+(?:\.\d+)?)\s*\)/);
    if (!m) throw new Error('Hodnota odometru v HTML nenalezena');
    const title = await page
      .$eval('.OdometerIndex .jqplot-title', (el) => el.textContent)
      .catch(() => '');
    const dateRe = /(\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2})/;
    const d =
      title.match(dateRe) ||
      html.match(/Poslední odečet z[\s\S]{0,200}?(\d{2}\.\d{2}\.\d{4}\s+\d{2}:\d{2})/);
    const meterNumber = await page
      .$eval('#ctl00_PHTitre_LabelTitreSite', (el) => el.textContent.trim())
      .catch(() => null);

    // 6) Denní a měsíční spotřeba – fetch() ve stejné session (relativní URL vůči /eMIS.SE_BVK/)
    const currentYear = months.reduce((a, [y]) => Math.max(a, y), 0);
    const series = await page.evaluate(
      async ({ months, currentYear }) => {
        const CZ = ['leden', 'únor', 'březen', 'duben', 'květen', 'červen', 'červenec',
          'srpen', 'září', 'říjen', 'listopad', 'prosinec'];
        const pad = (n) => String(n).padStart(2, '0');
        const num = (s) => Number(String(s).replace(/[\s\u00a0]/g, '').replace(',', '.'));
        const getTable = async (qs) => {
          const r = await fetch(`Site_Energie.aspx?${qs}`, { credentials: 'include' });
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const doc = new DOMParser().parseFromString(await r.text(), 'text/html');
          const t = doc.querySelector('table[id$="TableTableau"]');
          if (!t) return null;
          const rows = [...t.rows].map((tr) => [...tr.cells].map((c) => c.textContent.trim()));
          return { header: rows[0] || [], rows: rows.slice(1) };
        };
        const daily = [];
        const monthly = [];
        const warnings = [];
        const empty = []; // měsíce bez dat (např. před instalací chytrého vodoměru)

        for (const [y, mo] of months) {
          try {
            const t = await getTable(`Affichage=ConsoJour&Annee=${y}&Mois=${mo}`);
            if (!t || !t.rows.length) { empty.push(`${y}-${pad(mo)}`); continue; }
            const factor = /m³|m3/i.test(t.header.join(' ')) ? 1000 : 1; // hlavička "(v l)"
            for (const [label, val] of t.rows) {
              let dd, mm, yy;
              let p = label.match(/^(\d{1,2})\.(\d{1,2})\.(\d{4})$/);
              if (p) [, dd, mm, yy] = p;
              else if ((p = label.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/))) [, mm, dd, yy] = p;
              else continue;
              const v = num(val);
              if (!Number.isFinite(v)) continue;
              daily.push({ date: `${yy}-${pad(mm)}-${pad(dd)}`, liters: Math.round(v * factor) });
            }
          } catch (e) {
            warnings.push(`denní ${y}-${pad(mo)}: ${e.message}`);
          }
        }

        try {
          const t = await getTable(`Affichage=ConsoMois&Annee=${currentYear}`);
          if (!t) warnings.push('měsíční přehled: tabulka nenalezena');
          else {
            const factor = /\(v l\)/i.test(t.header.join(' ')) ? 0.001 : 1; // hlavička "(v m³)"
            for (const [label, val] of t.rows) {
              const p = label.toLowerCase().match(/^(\S+)\s+(\d{4})$/);
              const idx = p ? CZ.indexOf(p[1]) : -1;
              const v = num(val);
              if (idx < 0 || !Number.isFinite(v)) continue;
              monthly.push({ month: `${p[2]}-${pad(idx + 1)}`, m3: Math.round(v * factor * 1000) / 1000 });
            }
          }
        } catch (e) {
          warnings.push(`měsíční přehled: ${e.message}`);
        }
        return { daily, monthly, warnings, empty };
      },
      { months, currentYear },
    );
    step(
      `denní záznamy: ${series.daily.length} (${months.length} měs.), měsíční: ${series.monthly.length}` +
        (series.empty.length ? `, bez dat: ${series.empty.join(' ')}` : ''),
    );

    return {
      ok: true,
      value: parseFloat(m[1]),
      reading_time: d ? d[1] : null,
      meter_number: meterNumber,
      daily: series.daily,
      monthly: series.monthly,
      warnings: series.warnings,
      empty_months: series.empty,
      log,
    };
  } catch (e) {
    let url = null;
    try {
      url = page.url();
    } catch (_) {}
    return { ok: false, error: String((e && e.message) || e), url, log };
  }
}
