/* Sorsa: yhteinen ydin kaikille näkymille.
   Firebase-yhteys, kisan luonti, säännöt pohjista, muotoilut ja kuskien päättely.
   Ei riippuvuuksia. Ladataan <script src="core/sorsa-core.js"> ennen näkymän omaa koodia. */
(function () {
  const DB = 'https://sorsa-pitwall-default-rtdb.europe-west1.firebasedatabase.app';
  const KEY_RE = /^[a-z0-9-]{3,40}-[a-z0-9]{10}$/;

  /* ---------- avain ja polut ---------- */
  function keyFrom(text) {
    const m = String(text || '').match(/k=([a-z0-9-]+)/) || String(text || '').trim().match(/^([a-z0-9-]+)$/);
    return m && KEY_RE.test(m[1]) ? m[1] : '';
  }
  const KEY = keyFrom(location.hash);
  /* kisan linkin vaihto samassa välilehdessä (osoiteriville liitetty uusi #k=): ladataan sivu uudelleen, ettei uusi osoite näytä vanhaa kisaa */
  addEventListener('hashchange', () => { if (keyFrom(location.hash) !== KEY) location.reload() });
  /* d = Pitwallin data, s = osuusajat (Coach), p = ajavan auton live-data (Planner). Polku 's:sec' osoittaa s-osaan. */
  const url = (path, key) => { const m = String(path || '').match(/^([sp]):(.*)$/); const part = m ? m[1] : 'd', p = m ? m[2] : path; return `${DB}/e/${key || KEY}/${part}${p ? '/' + p : ''}.json` };

  async function req(method, path, data, key) {
    const r = await fetch(url(path, key), { method, body: data === undefined ? undefined : JSON.stringify(data) });
    if (!r.ok) throw new Error(r.status === 401 ? 'Ei oikeutta (tarkista avain)' : 'HTTP ' + r.status);
    return r.json();
  }
  const get = (p, k) => req('GET', p, undefined, k);
  const put = (p, d, k) => req('PUT', p, d, k);
  const patch = (p, d, k) => req('PATCH', p, d, k);

  /* Kellon korjaus: Bridget leimaavat datan palvelimen ajassa. Selaimen kello voi olla pielessä (kymmeniä sekunteja),
     joten erotus opitaan saapuvista aikaleimoista (pienin viive viimeisistä näytteistä). now() = palvelimen aika. */
  let SKEW = 0; const SK = [];
  function learn(path, data) {
    const t = path === '/session' || /^\/bridges\/[^/]+$/.test(path) ? data && data.ts : /^\/session\/ts$/.test(path) ? data : null;
    if (typeof t !== 'number' || t < 1e9) return;
    SK.push(Date.now() / 1000 - t); if (SK.length > 30) SK.shift();
    SKEW = SK.length >= 3 ? Math.min(...SK) : 0;
  }
  const now = () => Date.now() / 1000 - SKEW, Sorsa_now = now;
  /* Firebase-striimi: pitää yllä objektia polun alla ja kutsuu cb(state, event) jokaisen muutoksen jälkeen. */
  function apply(obj, type, path, data) {
    /* patch: avaimet voivat olla polkuja (Firebasen monipolkupäivitys, esim. rows/3/prog; Bridge 3.17 lähettää kentän muutoksina) */
    const setIn = (base, key, v) => { const ks = String(key).split('/').filter(Boolean); let o = base;
      for (let i = 0; i < ks.length - 1; i++) { if (!o[ks[i]] || typeof o[ks[i]] !== 'object') o[ks[i]] = {}; o = o[ks[i]] }
      const kk = ks[ks.length - 1]; if (v === null) { if (Array.isArray(o) && /^\d+$/.test(kk)) o[kk] = undefined; else delete o[kk] } else o[kk] = v };
    const parts = path.split('/').filter(Boolean);
    if (!parts.length) {
      if (type === 'patch') { obj = obj && typeof obj === 'object' ? obj : {}; for (const [k, v] of Object.entries(data || {})) setIn(obj, k, v); return obj }
      return data;
    }
    obj = obj && typeof obj === 'object' ? obj : {};
    let o = obj;
    for (let i = 0; i < parts.length - 1; i++) { if (!o[parts[i]] || typeof o[parts[i]] !== 'object') o[parts[i]] = {}; o = o[parts[i]] }
    const k = parts[parts.length - 1];
    if (type === 'patch') { if (!o[k] || typeof o[k] !== 'object') o[k] = {}; for (const [kk, v] of Object.entries(data || {})) setIn(o[k], kk, v) }
    else if (data === null) delete o[k]; else o[k] = data;
    return obj;
  }
  /* Yhteinen yhteys välilehtien kesken (SharedWorker): selain sallii samaan palvelimeen vain 6 HTTP/1.1-yhteyttä,
     joten useampi avoin Sorsa-näkymä jätti uudet striimit jonoon ("Yhteys katkesi"). Ilman SharedWorkeria (Android) oma yhteys. */
  const CORE_DIR = (document.currentScript && document.currentScript.src || '').replace(/[^/]*$/, '');
  let SW = null, SWOK = false;
  const swSubs = {};   // url -> [{ apply, status }]
  function sharedWorker() {
    if (SW !== null) return SW;
    SW = false;
    try {
      if (!window.SharedWorker || !CORE_DIR || /^(localhost|127\.0\.0\.1)$/.test(location.hostname) && !/sorsa\.test/.test(location.host)) return SW;
      const w = new SharedWorker(CORE_DIR + 'sorsa-stream-worker.js?v=3', { name: 'sorsa-stream-3' });
      w.port.onmessage = e => { const m = e.data || {}; if (m.hello) { SWOK = true; return }
        for (const sub of swSubs[m.url] || []) { if (m.status !== undefined) sub.status(m.status, m.txt); else sub.apply(m) } };
      w.port.start(); SW = w;
      // elonmerkki tilauksineen: työntekijä liittää takaisin, jos se on ehtinyt pudottaa jäädytetyn välilehden
      const ping = () => { try { w.port.postMessage({ op: 'ping', urls: Object.keys(swSubs) }) } catch (e) {} };
      setInterval(ping, 10000);
      document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') ping() });
      addEventListener('pageshow', ping); document.addEventListener('resume', ping);
      addEventListener('pagehide', () => { for (const u of Object.keys(swSubs)) try { w.port.postMessage({ op: 'unsub', url: u }) } catch (e) {} });
    } catch (e) { SW = false }
    return SW;
  }
  /* Sivuille annetaan näkymä tilasta: kenttä, kuskit, pitit ja pysähdykset kopioina, jotta sivujen normalisointi
     (keepField, fixSwaps, mergeStops) ei muuta striimin omaa tilaa. 3.17: kenttä tulee muutoksina riveihin (rows/3/prog),
     joten tilan rivit on pidettävä täsmälleen palvelimen järjestyksessä. Korjaa samalla 3.16:n vian, jossa uusi
     avaimella kirjattu kuskinvaihto ei näkynyt ennen sivun uudelleenlatausta (lista oli jo muutettu taulukoksi). */
  const VIEWK = ['field', 'drivers', 'pits', 'stops'];
  const clone = o => typeof structuredClone === 'function' ? structuredClone(o) : JSON.parse(JSON.stringify(o));
  function view(st) {
    if (!st || typeof st !== 'object' || Array.isArray(st)) return st;
    const v = { ...st };
    for (const k of VIEWK) if (st[k] && typeof st[k] === 'object') v[k] = clone(st[k]);
    return fieldRows(v);
  }
  /* Bridge 3.17: kenttä autoittain (field.cars.n125) → rows sijaintijärjestyksessä, kuten 3.16:n taulukko */
  function fieldRows(st) {
    const f = st && st.field;
    if (f && f.cars && typeof f.cars === 'object' && !Array.isArray(f.rows)) {
      const rows = Object.values(f.cars).filter(r => r && r.num != null).sort((a, b) => (a.pos || 999) - (b.pos || 999));
      st.field = { ...f, rows };
      delete st.field.cars;
    }
    return st;
  }
  /* 3.17: ratakartan sijainnit (2 s välein) ovat omassa polussaan p/pos, ja niitä ladataan vain, kun kartta näkyy.
     Vanhempi Bridge kirjoittaa d/pos, joka tulee päästriimin mukana: käytetään tuoreinta. */
  let POSV = null, POSES = null, POSLAST = 0;
  function posFeed(visible, onUpd) {
    if (!KEY) return;
    const tick = () => {
      if (document.visibilityState !== 'hidden' && visible()) {
        POSLAST = Date.now();
        if (!POSES) POSES = stream('p:pos', st => { POSV = st; onUpd && onUpd() });
      } else if (POSES && Date.now() - POSLAST > 20000) { try { POSES.close() } catch (e) {} POSES = null; POSV = null }
    };
    tick(); setInterval(tick, 2000);
  }
  function livePos(st) { const a = POSV, b = st && st.pos; return a && a.ts && (!b || !b.ts || a.ts >= b.ts) ? a : (b || a) }
  function stream(path, cb, onStatus, key) {
    const u = url(path, key), w = sharedWorker();
    if (w) {
      let state = null, closed = false, direct = null;
      const sub = {
        apply: m => { if (closed) return; learn(m.path, m.data); state = apply(state, m.type, m.path, m.data); cb(view(state), { type: m.type, path: m.path }) },
        status: (ok, txt) => { if (!closed && onStatus) onStatus(ok, txt) }
      };
      (swSubs[u] = swSubs[u] || []).push(sub);
      w.port.postMessage({ op: 'sub', url: u });
      // jos työntekijä ei käynnisty (esim. tiedosto puuttuu), oma yhteys
      setTimeout(() => { if (!SWOK && !closed && !direct) { swSubs[u] = (swSubs[u] || []).filter(x => x !== sub); direct = directStream(u, cb, onStatus) } }, 4000);
      return { close() { closed = true; if (direct) direct.close(); swSubs[u] = (swSubs[u] || []).filter(x => x !== sub); if (!swSubs[u].length) { delete swSubs[u]; try { w.port.postMessage({ op: 'unsub', url: u }) } catch (e) {} } } };
    }
    return directStream(u, cb, onStatus);
  }
  function directStream(u, cb, onStatus) {
    let state = null;
    const es = new EventSource(u);
    const on = type => e => { const m = JSON.parse(e.data); if (!m) return; learn(m.path, m.data); state = apply(state, type, m.path, m.data); onStatus && onStatus(true, 'Yhteys päällä'); cb(view(state), { type, path: m.path }) };
    es.addEventListener('put', on('put'));
    es.addEventListener('patch', on('patch'));
    es.addEventListener('auth_revoked', () => onStatus && onStatus(false, 'Avain ei kelpaa'));
    es.addEventListener('cancel', () => onStatus && onStatus(false, 'Ei oikeutta: kisaa ei ole tai avain on väärä'));
    es.onerror = () => onStatus && onStatus(false, 'Yhteys katkesi, yritetään uudelleen…');
    return es;
  }

  /* ---------- kisan luonti ---------- */
  function slugify(s) {
    return String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'kisa';
  }
  function suffix(n = 10) {
    const a = 'abcdefghijkmnpqrstuvwxyz23456789', b = new Uint32Array(n);
    crypto.getRandomValues(b);
    return [...b].map(x => a[x % a.length]).join('');
  }
  /* Luo kisan: e/{avain}/c vaatii tiimin pääkoodin (Firebasen säännöt vertaavat sitä), sitten asetukset. */
  async function createEvent({ code, slug, config }) {
    const key = slugify(slug) + '-' + suffix();
    const r = await fetch(`${DB}/e/${key}/c.json`, { method: 'PUT', body: JSON.stringify({ code: String(code || ''), ts: Date.now() }) });
    if (r.status === 401) throw new Error('Pääkoodi on väärä');
    if (!r.ok) throw new Error('Kisan luonti epäonnistui (HTTP ' + r.status + ')');
    await put('config', { ...config, created: Date.now() }, key);
    return key;
  }

  /* ---------- pohjat ja säännöt ---------- */
  const ROOT = (document.currentScript && document.currentScript.src || '').replace(/core\/sorsa-core\.js.*$/, '');
  /* Sivuston versio (?v=...): vanhaksi jäänyt avoin sivu pyytää päivittämään itsensä, ettei se kirjoita kisaan vanhalla tallennustavalla. */
  const VER = ((document.currentScript && document.currentScript.src || '').match(/[?&]v=([\d.]+)/) || [])[1] || null;
  function versionWatch() {
    if (!VER || !ROOT || !/^https?:/.test(ROOT)) return;
    const chk = async () => {
      if (document.visibilityState === 'hidden' || document.getElementById('verNote')) return;
      try {
        const v = (await (await fetch(ROOT + 'core/version.json?' + Date.now(), { cache: 'no-store' })).json()).v;
        if (!(vnum(v) > vnum(VER))) return;
        const d = document.createElement('div'); d.id = 'verNote'; d.setAttribute('role', 'status');
        d.style.cssText = 'display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:8px max(2vw,16px);background:var(--panel2);border-bottom:2px solid var(--warn);font-size:15px';
        d.innerHTML = `<b>Sorsa on päivittynyt (${esc(v)}). Tämä sivu on vanha versio ${VER}: päivitä se ennen kuin muutat suunnitelmaa.</b><button type="button" class="ghost" style="min-height:36px">Päivitä sivu</button>`;
        d.querySelector('button').onclick = () => { const u = new URL(location.href); u.searchParams.set('pv', v); location.replace(u) };   // uusi osoite ohittaa välimuistin
        const h = document.querySelector('header.top'); if (h) h.after(d); else document.body.prepend(d);
      } catch (e) { /* ei verkkoa: yritetään myöhemmin */ }
    };
    setTimeout(chk, 4000); setInterval(chk, 600000); document.addEventListener('visibilitychange', chk);
  }
  const TEMPLATES = [['rt24h', 'Rengas Turku 24h'], ['clicra', 'Clicra Endurance'], ['vapaa', 'Vapaa kisa'], ['iec-barcelona', 'IEC Barcelona 6 h (LMP2)']];
  async function template(id) {
    const r = await fetch(ROOT + 'templates/' + id + '.json');
    if (!r.ok) throw new Error('Pohjaa ei löytynyt');
    return r.json();
  }
  const DEFAULT_RULES = { classes: { source: 'iracing', list: [] }, drivers: { unit: 'laps', limits: [] }, coach: { usLimit: 1.10, pushDelta: 0.25 } };
  /* swapMode: 'auto' = Bridge kirjaa kuskinvaihdot iRacingin kuljettajanimestä (online), 'manual' = Pitwallin napista (LAN).
     Oletus kisatyypin mukaan, mutta asetuksista voi valita kumman tahansa. */
  const rulesOf = cfg => { const r = cfg && cfg.rules || {}; return { ...DEFAULT_RULES, swapMode: cfg && cfg.type === 'online' ? 'auto' : 'manual', ...r, coach: { ...DEFAULT_RULES.coach, ...(r.coach || {}) } } };
  /* Ratakartta: Bridgen tekemä (trackmap/{TrackID}) tai repon valmis kartta core/tracks/{TrackID}.json. */
  const _maps = {};
  function trackMap(st, cb) {
    const tid = st && st.session && st.session.tid, m = tid != null && st.trackmap && st.trackmap[tid];
    if (m && Array.isArray(m.pts) && m.pts.length === 1000) return m;
    // vanha Bridge (ei TrackID:tä): valmis kartta vain, jos radan nimi täsmää
    const id = tid != null ? tid : /okayama/i.test(st && st.session && st.session.track_name || '') ? 166 : null;
    if (id == null) return null;
    if (!(id in _maps)) { _maps[id] = null; fetch(ROOT + 'core/tracks/' + id + '.json').then(r => r.ok ? r.json() : null).then(j => { _maps[id] = j; if (j && cb) cb() }).catch(() => {}) }
    return _maps[id];
  }
  /* Ajosuunta kartasta: SVG:n y kasvaa alaspäin, joten positiivinen pinta-ala = myötäpäivään. */
  function trackDir(M) {
    const p = M && M.pts; if (!p || p.length < 3) return '';
    let a = 0; for (let i = 0; i < p.length; i++) { const q = p[(i + 1) % p.length]; a += p[i][0] * q[1] - q[0] * p[i][1] }
    return a > 0 ? 'myötäpäivään' : 'vastapäivään';
  }
  /* Ero kahden kenttärivin välillä: {t: sekunnit} tai {l: kierrokset}. a edellä, b takana. */
  function gap(a, b) {
    if (!a || !b) return null;
    if (a.prog - b.prog >= 1) return { l: Math.floor(a.prog - b.prog) };
    /* iRacingin F2Time päivittyy vain ajanottopisteissä: pitin jälkeen se on vanha (ero näkyi 0,0:na tai pitin mittaisena).
       Käytetään sitä vain, kun se täsmää radan sijainnista laskettuun eroon; muuten ero sijainnista ja kierrosajasta. */
    const L = a.avg3 || a.last || b.avg3 || b.last || 500, est = Math.max(0, (a.prog - b.prog) * L);
    if (a.f2 != null && b.f2 != null && !a.onPit && !b.onPit) { const d = b.f2 - a.f2; if (d >= 0 && Math.abs(d - est) < Math.max(2, est * 0.2)) return { t: d } }
    return { t: est };
  }
  const gapTxt = d => !d ? '' : d.l != null ? `+${d.l} krs` : '+' + d.t.toFixed(1);
  /* Arvioitu kierrosmäärä seuraavaan pittiin: oma auto bensasta, muut edellisen stintin pituudesta. */
  function pitIn(st, r) {
    if (r.onPit) return 0;
    const c = st && st.cars && st.cars[r.num], own = st && st.config && st.config.cars && st.config.cars[r.num];
    if (own && c && c.fuel != null && c.fpl) return Math.max(0, Math.floor(lapFrac(c) + c.fuel / c.fpl));
    const p = rivalPit(st, r);
    return p && !p.fin ? p.in : null;
  }
  /* Yksi demo kaikkiin näkymiin: IEC Round1, Barcelona 6 h 19.12.2026 (HY/LMP2/GT3, #125 HAVU), tilanne n. 5 h kohdalla.
     Data on tuotettu ajamalla kisan kahden Bridgen lokit Bridge 3.16:n läpi (tools/make_demo.py), joten se on sitä, mitä Bridge lähettää:
     pittihistoria, kuskinvaihdot, kentän pitit ja stintit. Aikaleimat ovat suhteessa tilannehetkeen (s; selaimen kirjaukset ms). */
  async function demoState() {
    const d = await fetch(ROOT + 'demo/iec-barcelona.json').then(r => r.json()), info = d._demo || {};
    const tpl = await template(info.template || 'iec-barcelona').catch(() => ({}));
    const now = Sorsa_now();
    const shift = o => Array.isArray(o) ? o.map(shift) : o && typeof o === 'object' ? Object.fromEntries(Object.entries(o).map(([k, v]) => [k, k === 'ts' && typeof v === 'number' ? (Math.abs(v) > 1e6 ? now * 1000 + v : now + v) : shift(v)])) : o;
    const st = shift(d);
    st.config = { name: 'Demo: ' + (info.name || 'IEC Round1'), type: tpl.type || 'online', raceLen: tpl.raceLen, rules: tpl.rules || {}, pitcal: tpl.pitcal, cars: info.cars || {} };
    st.demo = { name: info.name, situation: info.situation, own: info.own || Object.keys(st.config.cars)[0] };
    delete st._demo;
    for (const b of Object.values(st.bridges || {})) if (b && b.v) b.v = BRIDGE_VERSION;   // demossa ei päivityskehotusta
    fieldRows(st); keepField(st); mergeStops(st); fixSwaps(st);
    return st;
  }
  const BRIDGE_VERSION = '3.28';   // uusin julkaistu Sorsa Bridge; vanhemmista varoitetaan Pitwallissa
  const vnum = v => String(v || '0').split('.').map(Number).reduce((a, x, i) => a + (x || 0) / Math.pow(100, i), 0);
  const isOnline = cfg => !!(cfg && cfg.type === 'online');

  /* Luokka: sääntöjen numerovälit tai iRacingin oma luokka. */
  function classOf(rules, num, iracingClass) {
    const c = rules.classes || {};
    if (c.source === 'numbers') {
      const n = parseInt(num, 10);
      const hit = (c.list || []).find(x => n >= x.from && n <= x.to);
      if (hit) return hit.name;
    }
    return iracingClass || '';
  }
  const classInfo = (rules, name) => ((rules.classes && rules.classes.list) || []).find(x => x.name === name) || {};
  const classNames = rules => ((rules.classes && rules.classes.list) || []).map(x => x.name);
  /* Pakollinen tankkaus ja renkaat joka pitissä (luokan asetus). */
  /* Luokan väri: Asetusten väri ensin, muuten iRacingin tyyli (Hypercar keltainen, LMP2 sininen, GT3 punainen),
     muut luokat järjestyksessä vapaista väreistä. Väri ei ole koskaan ainoa tunniste (luokan nimi näkyy aina). */
  const CLS_STD = [[/hyper|gtp|lmh|lmdh|^hy$/i, '#ffd60a'], [/lmp2|^p2$/i, '#2f80ff'], [/gt3/i, '#ff3b30']];
  const CLS_FREE = ['#d9541e', '#9aa5ad', '#ff9f40', '#3ddc84', '#7fdbff', '#ff7aa8'];
  function classColor(rules, name, rows) {
    const c = classInfo(rules || {}, name).color; if (c) return c.toLowerCase() === '#c58bff' ? '#d9541e' : c;   // vanha oletusvioletti ei erotu sinisestä (puna-vihersokeus)
    const std = CLS_STD.find(([re]) => re.test(name || '')); if (std) return std[1];
    const all = [...new Set((rows || []).map(r => r.cls))].filter(n => !CLS_STD.some(([re]) => re.test(n || '')));
    return CLS_FREE[Math.max(0, all.indexOf(name)) % CLS_FREE.length];
  }
  /* Luokan muoto kartalle, selitteisiin ja numerolaattoihin: luokat erottuvat ilman väriäkin. Järjestys Asetuksista, muuten kentästä. */
  const SHAPES = ['ympyrä', 'neliö', 'kolmio', 'vinoneliö', 'kuusikulmio', 'risti'];
  function classShape(rules, name, rows) {
    const cn = classNames(rules || {}), inF = [...new Set((rows || []).map(r => r.cls).filter(Boolean))].sort((a, b) => String(a).localeCompare(String(b)));
    const all = inF.length ? [...cn.filter(x => inF.includes(x)), ...inF.filter(x => !cn.includes(x))] : cn;
    return Math.max(0, all.indexOf(name)) % SHAPES.length;
  }
  function mark(sh, x, y, r, at) {
    const pg = p => `<polygon points="${p.map(q => (x + q[0] * r).toFixed(1) + ',' + (y + q[1] * r).toFixed(1)).join(' ')}" stroke-linejoin="round" ${at}/>`;
    return sh === 1 ? pg([[-.88, -.88], [.88, -.88], [.88, .88], [-.88, .88]]) : sh === 2 ? pg([[0, -1.2], [1.12, .85], [-1.12, .85]]) : sh === 3 ? pg([[0, -1.28], [1.28, 0], [0, 1.28], [-1.28, 0]])
      : sh === 4 ? pg([[-.55, -1], [.55, -1], [1.1, 0], [.55, 1], [-.55, 1], [-1.1, 0]]) : sh === 5 ? pg([[-.4, -1.1], [.4, -1.1], [.4, -.4], [1.1, -.4], [1.1, .4], [.4, .4], [.4, 1.1], [-.4, 1.1], [-.4, .4], [-1.1, .4], [-1.1, -.4], [-.4, -.4]])
      : `<circle cx="${x}" cy="${y}" r="${r}" ${at}/>`;
  }
  const classIcon = (rules, name, rows) => `<svg class="cicon" viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" style="vertical-align:-2px;margin-right:4px">${mark(classShape(rules, name, rows), 8, 8, 5.6, `fill="${classColor(rules, name, rows)}"`)}</svg>`;
  /* Kaavioiden ja karttojen tekstit: piirretään aina viimeisenä (viivojen päälle, taustan värinen reunus) ja sijoitetaan niin, etteivät ne mene
     toistensa tai merkkien päälle. L: tärkein ensin, { x, y, t, r = merkin säde, b = lihava, keep = näytetään, vaikka tila loppuu, side = 'r'|'l'|'t'|'b' ensisijainen paikka }.
     o: { fs, ink, halo, W, H, obs: [[x0,y0,x1,y1]] }. Se, mikä ei mahdu, jää pois (arvo näkyy vihjeessä tai taulukossa). */
  function labels(L, o) {
    const box = (o.obs || []).slice(), fs0 = o.fs || 12, out = [];
    const hit = b => box.reduce((s, q) => s + Math.max(0, Math.min(b[2], q[2]) - Math.max(b[0], q[0])) * Math.max(0, Math.min(b[3], q[3]) - Math.max(b[1], q[1])), 0);
    for (const l of L) {
      const fs = l.fs || fs0, w = String(l.t).length * fs * (l.b ? .61 : .55) + 2, h = fs, d = (l.r || 0) + fs * .4, c = {
        r: [l.x + d, l.y - h / 2], l: [l.x - d - w, l.y - h / 2], t: [l.x - w / 2, l.y - d - h], b: [l.x - w / 2, l.y + d],
        tr: [l.x + d * .7, l.y - d * .7 - h], tl: [l.x - d * .7 - w, l.y - d * .7 - h], br: [l.x + d * .7, l.y + d * .7], bl: [l.x - d * .7 - w, l.y + d * .7] };
      const cand = [...new Set([l.side || 'r', 'r', 'l', 't', 'b', 'tr', 'tl', 'br', 'bl'])].map(k => c[k]); let best = null;
      for (const [x, y] of cand) { const b = [x, y, x + w, y + h], outS = o.W ? Math.max(0, -x) + Math.max(0, x + w - o.W) + Math.max(0, -y) + Math.max(0, y + h - (o.H || 1e9)) : 0, s = hit(b) + outS * 1e3; if (!best || s < best.s - .01) best = { s, b }; if (s < .01) break }
      if (best.s > .01 && !l.keep) continue;
      if (o.W) { const dx = Math.max(0, -best.b[0]) - Math.max(0, best.b[2] - o.W); best.b[0] += dx; best.b[2] += dx }
      box.push(best.b);
      /* nimi jäi lähemmäs toista kohtaa kuin omaansa: ohut viiva omaan kohtaan (o.own(x, y) = lähin kohta) */
      if (o.own && l.id != null) { const cx = best.b[0] + w / 2, cy = best.b[1] + h / 2; if (o.own(cx, cy) !== l.id || o.over && o.over(best.b, l.id)) out.push(`<line x1="${cx.toFixed(1)}" y1="${cy.toFixed(1)}" x2="${l.x.toFixed(1)}" y2="${l.y.toFixed(1)}" stroke="${o.ink || 'var(--ink)'}" stroke-width="1.5"/>`) }
      out.push(`<text x="${(best.b[0] + w / 2).toFixed(1)}" y="${(best.b[1] + h * .82).toFixed(1)}" text-anchor="middle" font-size="${fs.toFixed(1)}" font-weight="${l.b ? 700 : 500}" fill="${l.ink || o.ink || 'var(--ink)'}" stroke="${o.halo || 'var(--panel)'}" stroke-width="${(fs * .3).toFixed(1)}" stroke-linejoin="round" paint-order="stroke">${esc(l.t)}</text>`);
    }
    return out.join('');
  }
  /* Kuskien värit samat joka näkymässä: järjestys Asetusten autoista ja kuskilistoista. Ensin sininen ja oranssi (puna-vihersokeus), nimi aina näkyvissä. */
  /* värit valittu niin, että ne erottuvat myös puna-vihersokeana (OKLab-ero lasketusti suurin ensimmäisille) ja musta teksti näkyy päällä; ei violettia sinisen rinnalla */
  /* järjestys: neljä peräkkäistä (yhden auton kuskit) erottuvat toisistaan mahdollisimman hyvin */
  const DRVPAL = ['#6fb8ff', '#ff9f5a', '#a5ffff', '#b47887', '#7f8c99', '#f0d23c', '#d0d5da', '#c8892b', '#3c87ff', '#e1ff1e', '#87d2c3', '#5a963c', '#5a96c3', '#d2f0a5', '#ffb3e6', '#d29687'];
  function driverColors(st, extra) {
    const m = {}; let i = 0; const add = n => { if (n && !(n in m)) m[n] = DRVPAL[i++ % DRVPAL.length] }, C = (st && st.config) || {};
    Object.values(C.cars || {}).forEach(c => ((c && c.drivers) || []).forEach(add)); Object.values((C.plan && C.plan.cars) || {}).forEach(q => { ((q && q.order) || []).forEach(add); ((q && q.spotters) || []).forEach(add) }); (extra || []).forEach(add); return m;
  }
  /* sama väri viivana: vaalealla pohjalla tummennettuna */
  const drvLine = c => document.documentElement.dataset.theme === 'light' ? `color-mix(in srgb, ${c} 62%, #000)` : c;
  const mandatoryStop = (rules, cls) => !!classInfo(rules, cls).fullStop;
  /* Kuskien ajorajat: rivi kuskimäärän mukaan, muuten oletusrivi (drivers: 0). Palauttaa kierroksina. */
  function driverLimits(rules, nDrivers, lapTime, raceS, lapsTotal) {
    const d = rules.drivers || {}, L = d.limits || [];
    const row = L.find(x => +x.drivers === nDrivers) || L.find(x => !+x.drivers) || {};
    /* percent = osuus luokan voittajan kierroksista: lapsTotal (kisan aikana luokan kärjen ennuste, ennen kisaa pitit vähennettynä), muuten kisan pituus / oma kierrosaika */
    const laps = lapsTotal > 0 ? lapsTotal : raceS > 0 ? raceS / (lapTime || 120) : 0;
    const conv = v => v == null || v === '' ? Infinity : d.unit === 'minutes' ? Math.floor(v * 60 / (lapTime || 120)) : d.unit === 'percent' ? (laps > 0 ? Math.floor(v / 100 * laps) : Infinity) : +v;
    return { lc: conv(row.cons), lt: conv(row.total), unit: d.unit || 'laps' };
  }

  /* ---------- kuskit ---------- */
  /* Kuski kierroksella n kuskinvaihtolistasta [{lap,name}]. */
  function driverAt(swaps, n, fallback) {
    const a = (Array.isArray(swaps) ? swaps : Object.values(swaps || {})).filter(Boolean).filter(s => (s.lap ?? 0) <= n).sort((x, y) => x.lap - y.lap);
    return a.length ? a[a.length - 1].name : fallback;
  }
  /* 3.40: kuka ajaa autoa kierroksella n: oma auto kuskinvaihdoista, kilpailija RacePalmiin merkityistä vaihdoista (jos asetus on käytössä), muuten iRacingin nimi. */
  const rivalDrv = st => !!(st && st.config && st.config.rules && st.config.rules.rivalDrv);
  function carDriver(st, num, n, fallback) { const own = !!(st && st.config && st.config.cars && st.config.cars[num]), sw = st && st.drivers && st.drivers[num] && st.drivers[num].swaps; return sw && (own || rivalDrv(st)) ? driverAt(sw, n, fallback) : fallback }
  /* Kilpailijan kuskit: [{name, from, to, laps, cur}] kierroksittain; ennen ensimmäistä merkintää kuski ei ole tiedossa. */
  function carStints(st, num, laps) {
    const raw = rivalDrv(st) && st.drivers && st.drivers[num] && st.drivers[num].swaps, a = (Array.isArray(raw) ? raw : Object.values(raw || {})).filter(s => s && s.name).sort((x, y) => (x.lap || 0) - (y.lap || 0) || (x.ts || 0) - (y.ts || 0)), out = [];
    a.forEach((s, i) => { const to = i + 1 < a.length ? a[i + 1].lap : laps; if (i + 1 < a.length && to <= s.lap) return; const p = out[out.length - 1]; if (p && p.name === s.name) { p.to = to; p.laps = to - p.from } else out.push({ name: s.name, from: s.lap || 0, to, laps: Math.max(0, to - (s.lap || 0)), ts: s.ts }) });
    if (out.length) out[out.length - 1].cur = true; return out;
  }

  /* ---------- muotoilut ---------- */
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const lap = (t, d = 3) => !(t > 0) ? '–' : (t >= 60 ? Math.floor(t / 60) + ':' + (t % 60).toFixed(d).padStart(d + 3, '0') : t.toFixed(d));
  const hms = s => { if (!(s >= 0)) return '--:--:--'; s = Math.floor(s); return Math.floor(s / 3600) + ':' + String(Math.floor(s / 60) % 60).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0') };
  const dec = (v, d = 2) => v.toFixed(d).replace('.', ',');
  const sgn = (v, d = 2) => (v > 0 ? '+' : v < 0 ? '−' : '±') + dec(Math.abs(v), d);
  const med = a => { const s = [...a].sort((x, y) => x - y), n = s.length; return n ? (n % 2 ? s[n >> 1] : (s[n / 2 - 1] + s[n / 2]) / 2) : NaN };
  const mean = a => a.length ? a.reduce((x, y) => x + y, 0) / a.length : NaN;
  const num = v => { const x = parseFloat(String(v ?? '').replace(',', '.')); return isNaN(x) ? null : x };

  /* ---------- linkit näkymien välillä ---------- */
  /* Sorsan julkinen osoite (GitHub Pages). Ainoa paikka, jossa GitHub-käyttäjänimi on; Bridgen tarjoilemasta Plannerista linkit menevät tänne. */
  const HOME = 'https://thiimu.github.io/sorsa-pitwall/';
  const PUBLIC = /\.github\.io$/.test(location.hostname) ? ROOT : HOME;
  const link = (path) => PUBLIC + path + (KEY ? '#k=' + KEY : '');
  /* Yhteinen näkymävalitsin kaikkiin näkymiin, aina samassa järjestyksessä. */
  /* Kisan linkillä Planner on Pitwallin Stint plan -näkymän Taktiikka-paneeli; ilman kisaa erillinen sivu. */
  /* Työjärjestys: suunnittele, aja, analysoi | näytöt muille. ?view=kisa avaa Pitwallin aina; pelkkä kisalinkki avaa ennen kisaa Plannerin ja kisassa Pitwallin. */
  const VIEWS = [[KEY ? '?view=plan' : 'planner/', 'Planner'], [KEY ? '?view=kisa' : '', 'Pitwall'], ['coach/', 'Coach'], ['standings/', 'Standings'], ['driver/', 'Driver']];
  /* Julkinen kisa katsojille: oma avain, jonne johtava Bridge kopioi vain ajanoton. Palauttaa julkisen avaimen. */
  async function createPublic(cfg) {
    if (!KEY) throw new Error('Ei kisaa');
    const key = slugify(((cfg && cfg.name) || 'kisa') + '-julkinen').slice(0, 40) + '-' + suffix();
    const r = await fetch(`${DB}/e/${key}/c.json`, { method: 'PUT', body: JSON.stringify({ ts: Date.now(), pub: true }) }); if (!r.ok) throw new Error('HTTP ' + r.status);
    await fetch(`${DB}/e/${key}/d/config.json`, { method: 'PUT', body: JSON.stringify({ name: (cfg && cfg.name) || 'Kisa', type: (cfg && cfg.type) || 'lan', rules: { classes: rulesOf(cfg).classes || null }, pub: true }) });
    await put('config/pub', key);
    return key;
  }
  function nav(cur, el) {
    if (!el) return;
    /* sama näkymävalitsin jokaisen sivun ylimpänä, aina samankokoisena (sivun oma yläpalkki sen alla) */
    let bar = document.querySelector('.sbar');
    if (!bar) { bar = document.createElement('div'); bar.className = 'sbar'; document.body.prepend(bar) }
    bar.appendChild(el); bar.hidden = !!el.hidden;
    el.innerHTML = VIEWS.map(([p, n], i) => `${i === 3 ? '<span class="navsep" aria-hidden="true"></span>' : ''}<a href="${link(p)}"${p === cur ? ' aria-current="page"' : ''}>${n}</a>`).join('');
  }
  /* ---------- päätöstuki ---------- */
  /* Kulutuksen yläraja: 90 %:n kvantiili viimeisistä 12 kierroksesta (pittikierrokset pois). Turvallinen, ei optimistinen. */
  /* Pitti (pits, kierros ajettuna) ja pysähdys (stops, kierros varikkotiellä) kirjautuvat Bridgeltä peräkkäisillä kierrosnumeroilla: yhdistetään kierroksen tarkkuudella. */
  const stopOf = (st, num, lap) => { const x = (st.stops && st.stops[num]) || {}; return x['l' + lap] || x['l' + (lap + 1)] || null };
  const pitOf = (st, num, lap) => { const x = (st.pits && st.pits[num]) || {}; return x['l' + lap] || x['l' + (lap - 1)] || null };
  /* Auton mitattu vauhti ja kulutus suunnitelmaan: mediaani enintään 10 kierroksesta tai 60 minuutista, vähintään 5 kierrosta (yli 5 min radalla 3).
     Kaikki kierrokset mukana (myös offtrack); pois vain kierros 1, pitin sisään- ja ulostulokierrokset ja yli 107 % mediaanista.
     Alkaa alusta kuskin tai kuivan/märän vaihtuessa; siihen asti kuskin aiempi arvo, ja jos sitä ei ole, auton edellinen arvo. */
  const MEAS = new Map();
  function measured(st, num) {
    const LP = (st.laps && st.laps[num]) || {}, ks = Object.keys(LP), sw0 = (st.drivers && st.drivers[num] && st.drivers[num].swaps) || [], sw = (Array.isArray(sw0) ? sw0 : Object.values(sw0)).filter(Boolean).slice().sort((a, b) => a.lap - b.lap);
    const pit = [...Object.values((st.pits && st.pits[num]) || {}), ...Object.values((st.stops && st.stops[num]) || {})], lk = ks.reduce((m, k) => Math.max(m, +k.slice(1) || 0), 0);
    const key = num + '|' + ks.length + '|' + lk + '|' + ((LP['l' + lk] || {}).t || 0) + '|' + pit.length + '|' + sw.map(s => s.lap + s.name).join(), hit = MEAS.get(num); if (hit && hit.key === key && hit.ref === LP) return hit.v;
    const pl = new Set(); pit.forEach(p => { if (p && p.lap != null) { pl.add(p.lap); pl.add(p.lap + 1) } });
    const who = n => { let d = ''; for (const s of sw) if (s.lap < n) d = s.name; return d };
    const L = ks.map(k => ({ n: +k.slice(1), ...(LP[k] || {}) })).filter(l => l.n >= 2 && l.ok !== false && l.t > 0 && !pl.has(l.n)).sort((a, b) => a.n - b.n).map(l => ({ ...l, d: who(l.n) }));
    const done = v => { MEAS.set(num, { key, ref: LP, v }); return v }; if (!L.length) return done(null);
    const last = L[L.length - 1], drv = sw.length ? sw[sw.length - 1].name : last.d, min = med(L.slice(-20).map(l => l.t)) > 300 ? 3 : 5, wet = l => l.wet == null ? null : !!l.wet, sameW = l => wet(l) == null || wet(last) == null || wet(l) === wet(last);
    const win = G => { const m = med(G.slice(-20).map(l => l.t)), A = G.filter(l => l.t <= m * 1.07), out = []; let s = 0; for (let i = A.length - 1; i >= 0 && out.length < 10 && (s < 3600 || out.length < min); i--) { out.push(A[i]); s += A[i].t } return out };
    let i = L.length; while (i > 0 && L[i - 1].d === drv && sameW(L[i - 1])) i--;
    let W = win(L.slice(i)), basis = 'nyt';
    if (W.length < min) { W = win(L.filter(l => l.d === drv && sameW(l))); basis = 'kuski' }
    if (W.length < min) { W = win(L.filter(l => l.d === drv)); basis = 'kuski' }   // rata kastui tai kuivui: aiempi arvo, kunnes uusia kierroksia on tarpeeksi
    if (W.length < min) { W = win(L); basis = 'auto' }
    if (W.length < min) return done({ n: W.length, min, lt: null, fpl: null, d: drv });
    const F = W.map(l => l.fuel).filter(x => x > 0);
    return done({ n: W.length, min, lt: med(W.map(l => l.t)), fpl: F.length >= min ? med(F) : null, nf: F.length, d: drv, basis });
  }
  const inRace = st => { const s = (st && st.session) || {}; return !!(s.type && /race/i.test(s.type) && (s.state == null || s.state >= 4)) };
  /* Oma arvo: kisan aikana käsin syötetty arvo voittaa mitatun, kunnes se vapautetaan (config/cars/{auto}/own/{arvo} = aikaleima). */
  const ownVal = (st, num, k) => { const c = st.config && st.config.cars && st.config.cars[num]; return c && c.own && c.own[k] && +c[k] > 0 && inRace(st) ? +c[k] : null };
  /* Kulutus per kierros: oma arvo (kisan aikana) > mitattu (measured) > Bridgen keskiarvo riittävästä määrästä > fb (asetus) > arvio.
     Kisan alun 1–2 kierrosta antavat liian pienen kulutuksen. */
  function fuelPerLap(st, num, fb) {
    const c = (st.cars && st.cars[num]) || {}, own = ownVal(st, num, 'fpl'), m = measured(st, num);
    if (own) return own;
    if (m && m.fpl) return m.fpl;
    if (c.fpl > 0 && (c.nFpl || 0) >= (m && m.min || 5)) return c.fpl;
    return fb > 0 ? fb : (c.fpl || c.fplEst || null);
  }
  /* Luokan kärjen ennustettu kierrosmäärä maaliin (kuskirajan %-yksikkö): kärjen kierrokset + jäljellä oleva aika / kärjen kierrosaika. */
  function leaderLaps(st, num, remain) {
    const rows = (st.field && st.field.rows) || [], me = rows.find(r => String(r.num) === String(num)); if (!me || !(remain >= 0)) return null;
    const lead = rows.filter(r => r.cls === me.cls).sort((a, b) => (a.pos || 999) - (b.pos || 999))[0], lt = lead && (lead.avg3 || lead.last);
    return lead && lead.laps > 0 && lt > 0 ? lead.laps + remain / lt : null;
  }
  function fuelHi(st, num) {
    const L = Object.entries((st.laps && st.laps[num]) || {}).filter(([k, v]) => v && v.fuel > 0 && +k.slice(1) > 0).sort((a, b) => +a[0].slice(1) - +b[0].slice(1)).map(([, v]) => v.fuel).slice(-12);
    if (L.length < 3) return null;
    const s = L.slice().sort((a, b) => a - b), q = (s.length - 1) * 0.9, i = Math.floor(q);
    return s[i] + (s[Math.min(s.length - 1, i + 1)] - s[i]) * (q - i);
  }
  /* Pitti-ikkuna: aikaisin kierros, jolla pitti ei lisää pysähdyksiä, ja viimeisin, johon bensa (yläraja) ja kuskin ajoraja riittävät. */
  const lapFrac = c => c && c.pct != null ? Math.min(0.999, Math.max(0, c.pct)) : 0;   // meneillään olevasta kierroksesta ajettu osa
  /* Montako kierrosta meneillään olevan kierroksen alusta bensa riittää (1 = pitti tämän kierroksen lopussa). null = riittää maaliin tai ei tietoa. */
  function fuelCall(st, c, fpl) {
    if (!c || c.fuel == null || !(fpl > 0)) return null;
    const p = lapFrac(c), lf = c.fuel / fpl, ss = (st && st.session) || {}, lt = c.avg3 || c.avg5 || c.estLap;
    if (ss.state >= 6) return null;
    if (ss.remain != null && lt > 0 && (!ss.type || /race/i.test(ss.type))) { const rem = Math.max(0, ss.remain - Math.max(0, Sorsa_now() - (ss.ts || Sorsa_now()))); if (lf >= Math.ceil(p + rem / lt) - p) return null }
    return Math.floor(p + lf - 0.05);
  }
  function pitWindow(st, num, o) {
    const c = (st.cars && st.cars[num]) || {}, fpl = fuelPerLap(st, num, o.fpl);
    if (c.fuel == null || !fpl || !(o.lt > 0) || !(o.remain > 0)) return null;
    const hi = Math.max(fpl, fuelHi(st, num) || fpl * 1.03), laps = c.laps || 0, p = lapFrac(c);   // kaikki kierrokset lasketaan meneillään olevan kierroksen alusta
    const fuelLaps = Math.floor(p + c.fuel / hi), tank = c.tank || o.tank, stintLen = tank ? Math.max(1, Math.floor(tank / hi)) : null;
    const fin = v => typeof v === 'number' && isFinite(v), Lr = p + o.remain / o.lt, drv = Math.min(fin(o.consLeft) ? o.consLeft : 1e9, fin(o.totLeft) ? o.totLeft : 1e9);
    if (Lr <= fuelLaps && Lr <= drv) return { finish: true, fuelLaps };
    const latest = laps + Math.max(0, Math.min(fuelLaps, drv));
    const N = stintLen ? Math.max(1, Math.ceil((Lr - fuelLaps) / stintLen)) : 1;
    const earliest = stintLen ? laps + Math.max(0, Math.ceil(Lr - N * stintLen)) : laps;
    return { earliest: Math.min(earliest, latest), latest, stops: N, fuelLaps, by: fuelLaps <= drv ? 'bensa' : 'ajoraja' };
  }
  /* Auton stinttien pituudet pysähdyksistä (kenttädata: kaikki autot). */
  function stints(st, num) {
    const L = Object.values((st.stops && st.stops[num]) || {}).filter(s => s && s.lap > 1).map(s => s.lap).sort((a, b) => a - b);
    const out = []; let p = 0; L.forEach(l => { if (l - p > 2) out.push(l - p); p = l });
    return { laps: out, last: p };
  }
  /* Kilpailijan seuraava pitti: stinttien mediaani, väli pienimmästä suurimpaan. */
  function rivalPit(st, r) {
    if (!r) return null;
    if (r.onPit) return { now: true };
    let ls = stints(st, r.num).laps, same = false; if (!ls.length && r.prevStint > 0) ls = [r.prevStint];
    /* ennen ensimmäistä pittiä: saman automallin muiden autojen stintit (eri autoilla eri tankki ja kulutus) */
    if (!ls.length && r.car) { (((st.field && st.field.rows) || []).filter(x => x && x.car === r.car && String(x.num) !== String(r.num))).forEach(x => { const l = stints(st, x.num).laps; if (l.length) ls.push(...l); else if (x.prevStint > 0) ls.push(x.prevStint) }); same = ls.length > 0 }
    if (!ls.length) return null;
    /* lyhyet stintit (splash, rangaistus, turva-auton pitti) eivät kerro täyden stintin pituutta */
    const top = Math.max(...ls); if (ls.length > 1) ls = ls.filter(l => l >= 0.5 * top);
    const done = r.stint || 0, m = med(ls), f = v => Math.max(0, Math.round(v - done));
    /* fin: kisa loppuu ennen ennustettua pittiä → auto ei enää pittaa */
    const ss = (st && st.session) || {}, lt = r.avg3 || r.last; let fin = ss.state >= 5;
    if (!fin && ss.remain != null && lt > 0 && ss.type && /race/i.test(ss.type)) { const rem = Math.max(0, ss.remain - Math.max(0, Sorsa_now() - (ss.ts || Sorsa_now()))); fin = (r.laps || 0) + f(m) >= Math.ceil((r.prog || r.laps || 0) + rem / lt) }
    return { in: f(m), lo: f(Math.min(...ls)), hi: f(Math.max(...ls)), n: ls.length, same, fin };
  }
  /* Pitin kesto kilpailijalle: sen omien pysähdysten mediaani (pit lane + seisonta). */
  function pitDur(st, num) {
    const v = Object.values((st.stops && st.stops[num]) || {}).filter(s => s && s.lap > 1 && s.loss > 0 && s.stall > 0).map(s => s.loss + s.stall);
    return v.length ? med(v) : null;
  }
  /* 3.21: mihin auto palaa pitistä. at = kierroksia ennen pittiä (0 = tämän kierroksen lopussa) tai { t } = sekuntia lähtöön, kun auto on jo varikolla.
     loss = pitin ajanhukka (pit lane + palvelu). Kaikki autot siirretään omalla vauhdillaan paluuhetkeen; muiden ennustetut pitit sitä ennen vähennetään.
     → { pos, cpos, cAhead, cBehind } : luokan naapurit, ajat sekunteina omalla vauhdilla.
     IEC-kisan 207 pitillä (ei turva-autoa): luokkasija oikein ±1 67 %, ±2 80 %, paluuhetki mediaanina 4 s päässä. Turva-auton aikana ennuste ei päde.
     Liikennettä paluukohdassa ei näytetä: samoilla piteillä ennuste ei osunut (korrelaatio 0,25). */
  const paceOf = r => { const b = r.best > 0 ? r.best : null, a = r.avg3 || r.last || b; return a > 0 ? (b ? Math.min(a, 1.07 * b) : a) : null };
  function rejoin(st, num, at, loss) {
    const rows = ((st && st.field && st.field.rows) || []).filter(r => r && !r.away), me = rows.find(r => String(r.num) === String(num)), P = me && paceOf(me);
    if (!P || me.prog == null || !(loss >= 0)) return null;
    const box = typeof at === 'object', n = box ? 0 : at, frac = me.prog - Math.floor(me.prog), te = box ? Math.max(0, at.t) : (1 - frac) * P + n * P + loss, mine = box ? me.prog + 0.002 : Math.floor(me.prog) + 1 + n;
    const durs = Object.keys(st.stops || {}).map(k => pitDur(st, k)).filter(v => v > 0), typ = durs.length ? med(durs) : loss;
    const L = rows.filter(r => r !== me).map(r => {
      const p = paceOf(r) || P, rp = rivalPit(st, r), dur = pitDur(st, r.num) || typ; let x = r.prog + te / p;
      if (r.onPit) x -= Math.max(0, dur - (r.pitT || 0)) / p;   // molemmat pitissä: järjestys säilyy, joten vähennetään koko pitti
      else if (rp && !rp.now && !rp.fin) { const ln = r.laps + Math.max(1, rp.in); if (x > ln) x -= dur / p }
      return { r, x } });
    return { pos: 1 + L.filter(o => o.x > mine).length, cpos: 1 + L.filter(o => o.x > mine && o.r.cls === me.cls).length, cAhead: (o => o ? { num: String(o.r.num), t: (o.x - mine) * P } : null)(L.filter(o => o.r.cls === me.cls && o.x > mine).sort((a, b) => a.x - b.x)[0]), cBehind: (o => o ? { num: String(o.r.num), t: (mine - o.x) * P } : null)(L.filter(o => o.r.cls === me.cls && o.x <= mine).sort((a, b) => b.x - a.x)[0]) };
  }
  /* Ero pittien jälkeen: nykyinen ero + oma pitti - kilpailijan pitti - vauhtiero kierroksilta ennen kilpailijan pittiä.
     gap > 0 = kilpailija edellä. Positiivinen tulos = kilpailija on yhä edellä. */
  function afterPits(gapNow, ourPit, theirPit, paceDiff, lapsToTheirs) {
    if (gapNow == null || ourPit == null || theirPit == null) return null;
    return gapNow + ourPit - theirPit - (paceDiff || 0) * (lapsToTheirs || 0);
  }
  /* 3.38: suunniteltu pitti voi olla kierroksen kauempana kuin 0,05 krs varalla laskettu bensa, kun stintti on mitoitettu tankin mukaan. Jos nykyinen
     kulutus riittää taktiikan pittiin (2 % vara), hälytys tulee taktiikan pittikierroksella. num = auto, fpl = mitattu kulutus. */
  function planCall(st, num, c, fpl) {
    const n = fuelCall(st, c, fpl); if (n == null) return null;
    const q = (((st.config || {}).plan || {}).cars || {})[num] || {}, k = Object.values((st.pits && st.pits[num]) || {}).filter(e => e && e.stintLaps > 0).length, L = +((q.stints || [])[k]) || 0, d = L - (c.stint || 0), p = lapFrac(c);
    if (!(d > n) || c.stint == null) return n; const res = +((st.config.cars || {})[num] || {}).res; return (c.fuel - (res >= 0 ? res : 0.3)) / Math.max(0.05, d - p) >= fpl * 0.98 ? d : n;
  }
  /* Yhteiset hälytykset tiimin autoille (Standings, kuskinäkymä). Taso 3 = toimi nyt, 2 = varoitus, 1 = tieto. */
  function alerts(st, onlyCar, o = {}) {
    const out = [], now = Sorsa_now(), R = rulesOf(st && st.config), rows = (st && st.field && st.field.rows) || [];
    Object.keys((st && st.config && st.config.cars) || {}).filter(n => !onlyCar || n === String(onlyCar)).forEach(num => {
      const c = (st.cars && st.cars[num]) || {}, me = rows.find(r => String(r.num) === num), fpl = fuelPerLap(st, num, st.config.cars[num] && st.config.cars[num].fpl);
      const fc = o.call ? o.call(num) : planCall(st, num, c, fpl);
      if (fc != null && !c.onPit) { if (fc <= 1) out.push({ lv: 3, car: num, t: 'Pittiin tällä kierroksella', k: 'fuel' }); else if (fc === 2) out.push({ lv: 2, car: num, t: 'Pitti seuraavalla kierroksella', k: 'fuel' }) }
      /* incident-raja: iRacingin palvelimen raja, jos siellä on raja; "unlimited" (0) ei ohita Asetusten rajaa (esim. sarjan sääntö). Varoitus vain kisassa */ const ss0 = (st && st.session) || {}, lim = ss0.incLim > 0 ? ss0.incLim : R.incidentLimit; if (lim > 0 && c.inc != null && (!ss0.type || /race/i.test(ss0.type))) { if (c.inc >= lim) out.push({ lv: 3, car: num, t: `Incident-raja täynnä (${c.inc}/${lim})`, k: 'inc' }); else if (c.inc >= lim * 0.8) out.push({ lv: 2, car: num, t: `Incidentit ${c.inc}/${lim}`, k: 'inc' }) }
      const sw = ((st.drivers && st.drivers[num] && st.drivers[num].swaps) || []).filter(Boolean).slice().sort((a, b) => a.lap - b.lap), cur = sw[sw.length - 1];
      const nD = ((st.config.cars[num] || {}).drivers || []).length || 1, L = driverLimits(R, nD, c.avg3 || c.avg5 || 120, (st.session && st.session.len > 0 && st.session.len < 604800 ? st.session.len : (st.config && st.config.raceLen) || 0)), laps = c.laps != null ? c.laps : me ? me.laps : 0;
      if (cur && isFinite(L.lc)) { const left = L.lc - Math.max(0, laps - cur.lap); if (left <= 0) out.push({ lv: 3, car: num, t: `${cur.name}: ajoraja täynnä, vaihto tässä pitissä`, k: 'drv' }); else if (left <= 3) out.push({ lv: 2, car: num, t: `${cur.name}: ${left} krs ajorajaan`, k: 'drv' }) }
      if (me) { const cl = rows.filter(r => r.cls === me.cls), i = cl.indexOf(me);
        [[cl[i - 1], 'Edellä'], [cl[i + 1], 'Takana']].forEach(([r, w]) => { if (r && r.onPit) out.push({ lv: 1, car: num, t: `${w} #${r.num} pitissä`, k: 'rival' }) }) }
      const br = Object.values(st.bridges || {}).some(b => b && String(b.car) === num && b.driving && now - (b.ts || 0) < 30);
      if (KEY && me && st.session && now - (st.session.ts || 0) < 60 && !br) out.push({ lv: 2, car: num, t: 'Ei ajavaa Bridgeä', k: 'bridge' });
    });
    return out.sort((a, b) => b.lv - a.lv);
  }
  /* Viimeksi avatut kisat tähän selaimeen (aloitussivulle). */
  function remember(name) {
    if (!KEY) return;
    try {
      const L = JSON.parse(localStorage.getItem('sorsa-recent') || '[]').filter(x => x && x.key !== KEY);
      L.unshift({ key: KEY, name: name || KEY, ts: Date.now() });
      localStorage.setItem('sorsa-recent', JSON.stringify(L.slice(0, 8)));
    } catch (e) {}
  }
  function recent() { try { return JSON.parse(localStorage.getItem('sorsa-recent') || '[]') } catch (e) { return [] } }
  function forget(key) { try { localStorage.setItem('sorsa-recent', JSON.stringify(recent().filter(x => x.key !== key))) } catch (e) {} }
  const linkFor = (path, key) => PUBLIC + path + '#k=' + key;

  /* Turva-auto ja varikon tila. iRacingin caution (SessionFlags) tai Pitwallista merkitty järjestäjän turva-auto (sc.on).
     Turva-auton alkaessa varikko oletetaan suljetuksi (sarjajärjestäjä ilmoittaa avauksen chatissa, SDK ei näe sitä), kunnes
     joku merkitsee sen auki (Pitwall, Driver tai ratin varikkonappi; pitlane.open, ts uudempi kuin turva-auton alku). */
  let SC_T0 = null;
  function pitState(st) {
    const fl = +((st && st.session && st.session.flags) || 0), scIR = !!(fl & 0xC000), man = !!(st && st.sc && st.sc.on);
    const sc = scIR || man, pl = (st && st.pitlane) || {};
    /* turva-auton alku: Bridge 3.18 kertoo sen (session.scT). Vanhempi Bridge: sivu näkee alun vasta avautuessaan, jolloin
       30 min sisällä tehty merkintä kuuluu tähän turva-autoon (muuten myöhemmin avattu sivu näyttäisi varikon kiinni) */
    const pl0 = (st && st.pitlane) || {}, scT = st && st.session && st.session.scT;
    if (sc && SC_T0 == null) SC_T0 = man && !scIR ? (st.sc.ts || Sorsa_now()) : (pl0.ts && Sorsa_now() - pl0.ts < 1800 ? pl0.ts : Sorsa_now());
    if (!sc) SC_T0 = null;
    const t0 = scIR && typeof scT === 'number' ? scT : man && st.sc.ts ? Math.min(SC_T0 || st.sc.ts, st.sc.ts) : SC_T0;
    const ir = st && st.session && typeof st.session.pitsOpen === 'boolean' ? st.session.pitsOpen : null;   // iRacingin oma tila (Bridge 3.18)
    const openMark = !!(pl.open && (pl.ts || 0) >= (t0 || 0) - 1);
    const manClosed = sc ? !openMark : pl.open === false;
    const closed = ir === false || manClosed;
    /* why: miksi kiinni. iracing = iRacing sulki, merkitty = joku merkitsi kiinni, oletus = turva-auto ja aukeamista ei ole vielä merkitty */
    const why = !closed ? null : ir === false ? 'iracing' : pl.open === false && (pl.ts || 0) >= (t0 || 0) - 1 ? 'merkitty' : 'oletus';
    return { sc, scIR, manual: man, closed, since: t0, ir, why, by: pl.by || null, at: pl.ts || null, mark: pl.open == null ? null : !!pl.open };
  }
  /* Järjestäjän varikon tila (pit open / closed) kaikille saman kisan tiimeille: kuka tahansa voi merkitä (Pitwall, Driver, ratin nappi).
     by = kuka merkitsi (näkyy kaikille). Palauttaa uuden tilan, jotta sivu voi näyttää sen heti. */
  function setPitlane(st, open, by, w) {
    const v = { open: !!open, ts: Sorsa_now(), by: String(by || '').slice(0, 60) || null, ...(w ? { w } : {}) };
    if (st) st.pitlane = v;
    return KEY ? put('pitlane', v).then(() => v) : Promise.resolve(v);
  }
  /* Kuskinvaihdon kierros: Bridge 3.15 kirjaa vaihdon kierrokselle 0, koska iRacing antaa vaihdon hetkellä autolle tyhjän
     kierrosmäärän. Automaattisesti kirjatulle vaihdolle, jonka kierros on 0, lasketaan kierros kirjausajasta: radan kellonaika
     sillä hetkellä (session tod ja ts) verrataan kierrosten valmistumisen kellonaikoihin (laps/{auto}/l{n}.tod). */
  function fixSwaps(st) {
    const D = st && st.drivers, ss = (st && st.session) || {};
    if (!D || typeof D !== 'object') return st;
    for (const [num, d] of Object.entries(D)) {
      const raw = d && d.swaps; if (!raw) continue;
      const list = (Array.isArray(raw) ? raw : Object.values(raw)).filter(s => s && typeof s === 'object');
      if (!list.some(s => s.auto && !s.lap && s.ts)) {        // 3.16 kirjaa vaihdot avaimilla (objekti): aina järjestetty taulukko
        if (!Array.isArray(raw)) D[num] = { ...d, swaps: list.sort((a, b) => (a.lap || 0) - (b.lap || 0) || (a.ts || 0) - (b.ts || 0)) };
        continue;
      }
      if (ss.tod == null || !ss.ts) { D[num] = { ...d, swaps: list.sort((a, b) => (a.lap || 0) - (b.lap || 0)) }; continue }
      const L = Object.entries((st.laps && st.laps[num]) || {}).map(([k, v]) => [parseInt(k.slice(1)), v && v.tod]).filter(([n, t]) => n > 0 && typeof t === 'number').sort((a, b) => a[0] - b[0]);
      if (L.length < 2) continue;
      const out = list.map(s => {
        if (!(s.auto && !s.lap && s.ts)) return s;
        const tod = ss.tod - (ss.ts - s.ts / 1000);            // radan kellonaika kirjaushetkellä (kello kulkee 1:1)
        let n = 0; for (const [k, t] of L) if (t <= tod) n = k;
        return n > 1 ? { ...s, lap: n, lapFix: true } : s;
      }).sort((a, b) => (a.lap || 0) - (b.lap || 0) || (a.ts || 0) - (b.ts || 0));
      D[num] = { ...d, swaps: out };
    }
    return st;
  }
  /* Tiimin auton pittilista täydennetään pysähdyksistä (stops). Bridge 3.15 ei kirjaa pittiä kuskinvaihdossa (lähtevän kuskin
     Bridge lakkaa ajamasta, tulevan aloittaa vasta pitin jälkeen) eikä Bridgen uudelleenkäynnistystä edeltäviä pittejä
     kentän riville. Pysähdyksissä ne näkyvät, joten puuttuva pitti lisätään ja pittimäärä ja edellinen stintti korjataan. */
  function mergeStops(st) {
    if (st && st.pitsfuel && typeof st.pitsfuel === 'object') {   // 3.16: tulevan kuskin Bridge kirjaa vaihdon tankkauksen erikseen
      for (const [num, F] of Object.entries(st.pitsfuel)) for (const [k, f] of Object.entries(F || {})) {
        const P = st.pits && st.pits[num], e = P && P[k];
        if (e && e.fuelAdded == null && f && f.fuelAdded != null) { st.pits = { ...st.pits, [num]: { ...P, [k]: { ...e, fuelAdded: f.fuelAdded } } } }
      }
    }
    if (st && st.pitsx && typeof st.pitsx === 'object') {       // 3.16: muun tiimin koneen kirjaama pitti, jos ajava kone ei kirjannut
      for (const [num, X] of Object.entries(st.pitsx)) for (const [k, e] of Object.entries(X || {})) {
        const P = (st.pits && st.pits[num]) || {};
        if (e && !P[k]) { const f = st.pitsfuel && st.pitsfuel[num] && st.pitsfuel[num][k]; st.pits = { ...(st.pits || {}), [num]: { ...P, [k]: { ...e, fuelAdded: e.fuelAdded ?? (f ? f.fuelAdded : null) } } } }
      }
    }
    if (!st || !st.stops || typeof st.stops !== 'object') return reconcile(st);
    let pitsAll = st.pits, cars = st.cars, field = st.field, rows = field && Array.isArray(field.rows) ? field.rows : null, touched = false;
    for (const [num, so] of Object.entries(st.stops)) {
      const stops = Object.values(so || {}).filter(s => s && s.lap > 1).sort((a, b) => a.lap - b.lap);
      if (!stops.length) continue;
      const P = { ...((pitsAll && pitsAll[num]) || {}) }, have = Object.values(P).filter(p => p && p.lap != null);
      let add = 0;
      for (const s of stops) if (!have.some(p => Math.abs(p.lap - s.lap) <= 1)) { P['l' + s.lap] = { lap: s.lap, synth: true, ts: s.ts }; have.push(P['l' + s.lap]); add++ }
      const list = have.slice().sort((a, b) => a.lap - b.lap);
      list.forEach((p, i) => { if (p.synth) p.stintLaps = p.lap - (i ? list[i - 1].lap : 0) });
      const n = list.filter(p => p.stintLaps > 0 || p.synth).length, last = list[list.length - 1], prev = last && last.stintLaps;
      if (add) { pitsAll = { ...(pitsAll || {}), [num]: P }; touched = true }
      const c = cars && cars[num];
      if (c && (add || (c.pits != null && c.pits < n))) { cars = { ...cars, [num]: { ...c, pits: n, prevStint: prev != null ? prev : c.prevStint } }; touched = true }
      if (rows) { const k = rows.findIndex(r => r && String(r.num) === String(num)), r = rows[k];
        if (r && (add || (r.pits != null && r.pits < n))) { rows = rows.slice(); rows[k] = { ...r, pits: Math.max(n, r.pits || 0), prevStint: prev != null ? prev : r.prevStint }; touched = true } }
    }
    if (touched) { st.pits = pitsAll; st.cars = cars; if (rows) st.field = { ...field, rows } }
    return reconcile(st);
  }
  /* Yksi totuus kaikille näkymille:
     - pit loss hylätään, jos se on fysikaalisesti mahdoton (suurempi kuin varikkotien ajoaika + 15 s): sisään- tai ulosajokierros
       ajettiin turva-auton perässä tai pittiä edeltäneet kierrokset olivat hitaita. Alkuperäinen arvo jää kenttään lossX.
     - tiimin auton kierrokset, stintti ja pittimäärä: kentän rivi ja auton oma rivi (päivittyy 2 s välein) voivat olla
       eri hetkestä. Käytetään tuoreempaa (enemmän kierroksia) molemmissa, ettei kortti ja taulukko näytä eri lukuja. */
  const LOSS_SLACK = 15;
  function lossOk(s) { return !!s && s.loss != null && s.loss > 0 && !(s.pitroad > 0 && s.stall != null && s.loss > s.pitroad - s.stall + LOSS_SLACK) }
  function reconcile(st) {
    if (!st) return st;
    if (st.stops && typeof st.stops === 'object') for (const so of Object.values(st.stops)) for (const s of Object.values(so || {})) {
      if (s && s.loss != null && !lossOk(s)) { s.lossX = s.loss; s.loss = null }
    }
    const f = st.field, rows = f && Array.isArray(f.rows) ? f.rows : null, cars = st.cars;
    if (!rows || !cars || typeof cars !== 'object') return st;
    let R = rows, C = cars, ch = false;
    for (const [num, c] of Object.entries(cars)) {
      if (!c || c.laps == null) continue;
      const k = R.findIndex(r => r && String(r.num) === String(num)), r = R[k];
      if (!r || r.laps == null) continue;
      let r2 = r, c2 = c;
      if (c.laps > r.laps) r2 = { ...r, laps: c.laps, stint: c.stint != null ? c.stint : r.stint };   // prog jää kentän arvoksi: erot radalla lasketaan kaikille autoille samasta hetkestä
      else if (r.laps > c.laps) {
        /* auton oma rivi on vanhempi kuin kenttä (linjan ylitys tai Bridge pudonnut): sijainti kentästä ja bensa arvioituna siihen asti.
           Jos auto on käynyt pitissä lukeman jälkeen, bensa arvioidaan täydestä tankista. fuelEst = arvio (yli kierroksen vanha lukema). */
        const frac = r.prog != null ? Math.min(0.999, Math.max(0, r.prog - r.laps)) : 0, pos0 = c.laps + lapFrac(c), d = r.laps + frac - pos0, fpl = c.fpl || c.fplEst;
        c2 = { ...c, laps: r.laps, pct: frac, onPit: d > 1 ? !!r.onPit : c.onPit, stint: r.stint != null ? r.stint : c.stint };
        if (c.fuel != null && fpl > 0) { const pitted = d > 1 && r.stint != null && r.stint + 0.5 < d;
          c2.fuel = pitted ? (c.tank ? Math.max(0, c.tank - (r.stint + frac) * fpl) : c.fuel) : Math.max(0, c.fuel - d * fpl); if (d > 1) c2.fuelEst = true }
      }
      const n = Math.max(r.pits || 0, c.pits || 0);
      if ((r2.pits || 0) !== n) r2 = { ...r2, pits: n };
      if ((c2.pits || 0) !== n) c2 = { ...c2, pits: n };
      if (r2 !== r) { if (R === rows) R = rows.slice(); R[k] = r2; ch = true }
      if (c2 !== c) { if (C === cars) C = { ...cars }; C[num] = c2; ch = true }
    }
    if (ch) { st.field = { ...f, rows: R }; st.cars = C }
    return st;
  }
  /* Kentän autot, joissa ei ole kuskia (kuskin vaihto, yhteyskatko): iRacing antaa niille -1-arvot, ja Bridge (3.15 ja
     vanhemmat) pudottaa ne listalta. Pidetään viimeisin tunnettu rivi listalla merkinnällä away, kunnes auto palaa.
     Muistetaan sivun uudelleenlatauksen yli (sama kisa ja sessio). */
  const KEEPF = {};
  function keepField(st) {
    const f = st && st.field; if (!f || !Array.isArray(f.rows)) return st;
    const sn = (st.session && st.session.sn) != null ? st.session.sn : '', key = 'sorsa-field-' + KEY + '-' + sn;
    let k = KEEPF[key];
    if (!k) { try { k = JSON.parse(localStorage.getItem(key) || '{}') } catch (e) { k = {} } KEEPF[key] = k }
    const seen = new Set();
    for (const r of f.rows) if (r && r.num != null) { seen.add(String(r.num)); k[r.num] = r }
    const now = Date.now();
    if (!k._s || now - k._s > 30000) { k._s = now; try { localStorage.setItem(key, JSON.stringify(k)) } catch (e) {} }
    const away = Object.entries(k).filter(([n, r]) => n !== '_s' && r && !seen.has(n))
      .map(([, r]) => ({ ...r, away: true, onPit: false, pitT: null, f2: null }));
    if (!away.length) return st;
    const rows = f.rows.concat(away).sort((a, b) => (b.prog || 0) - (a.prog || 0)).map((r, i) => ({ ...r, pos: i + 1 }));
    st.field = { ...f, rows };
    return st;
  }
  /* Yhteyden ja datan tila yhdellä tekstillä (yläpalkit). conn = striimin tila {ok, txt, seen}.
     "Yhteys päällä" yksin ei kerro, tuleeko dataa: Bridgen elonmerkki (10 s välein) ja session aika (10 s välein) kertovat. */
  function liveState(st, conn) {
    const now = Sorsa_now(), all = Object.values((st && st.bridges) || {}).filter(b => b && b.ts), br = all.filter(b => !b.passive);
    const fresh = br.filter(b => now - b.ts < 35), last = br.reduce((a, b) => (!a || b.ts > a.ts ? b : a), null);
    const pas = all.filter(b => b.passive && now - b.ts < 35);
    const who = b => [b.car ? '#' + b.car : '', b.user || ''].filter(Boolean).join(' ') || 'Bridge';   // koneen nimeä ei näytetä
    const ago = s => s < 120 ? Math.round(s) + ' s' : s < 7200 ? Math.round(s / 60) + ' min' : Math.round(s / 3600) + ' h';
    if (!conn || !conn.ok) return conn && conn.seen
      ? { k: 'off', txt: 'Ei yhteyttä palvelimeen', short: 'Ei yhteyttä', tip: ((conn && conn.txt) || 'Yhteys katkesi.') + ' Sivu yrittää yhdistää uudelleen itse.' }
      : { k: 'wait', txt: 'Yhdistetään…', short: 'Yhdistetään…', tip: 'Avataan yhteyttä palvelimeen.' };
    if (!fresh.length) return { k: 'warn', txt: 'Ei dataa Bridgeltä', short: 'Ei Bridgeä',
      tip: 'Yhteys palvelimeen on päällä, mutta yksikään Bridge ei ole lähettänyt 35 sekuntiin: Bridge tai iRacing on kiinni, tai rigillä ei ole nettiä.' +
        (last ? ` Viimeksi ${who(last)} ${ago(now - last.ts)} sitten.` : ' Tähän kisaan ei ole vielä yhdistetty Bridgeä.') +
        (pas.length ? ` Ei kisan sessiossa: ${pas.map(b => who(b) + ' (' + b.passive + ')').join(', ')}.` : '') };
    const list = fresh.map(b => who(b) + (b.lead ? ' (lähettää kentän)' : '')).join(', ');
    if (fresh.every(b => b.ir === false)) return { k: 'warn', txt: 'iRacing kiinni', short: 'iRacing kiinni', tip: `Bridge on käynnissä (${list}), mutta iRacing ei ole auki.` };
    const ss = (st && st.session) || {}, age = ss.ts ? now - ss.ts : null;
    if (age != null && age > 35) return { k: 'warn', txt: `Data jäässä (${ago(age)})`, short: `Jäässä ${ago(age)}`,
      tip: `Bridge vastaa (${list}), mutta session data ei ole päivittynyt ${ago(age)}. Jos tila jatkuu, käynnistä johtavan koneen Bridge uudelleen.` };
    if (fresh.some(b => b.replay)) return { k: 'on', txt: 'Toisto', short: 'Toisto', tip: `Bridge toistaa lokia (${list}): data ei ole oikeasta kisasta.` };
    return { k: 'on', txt: 'Live', short: 'Live', tip: 'Data tulee: ' + list };
  }
  /* 3.22: yhteysvahti: yhden koneen tila. Ketju iRacing → Bridge → pilvi; kerrotaan ensimmäinen kohta, jossa on vika. k: ok | warn | off */
  const hm = ts => new Date(ts * 1000).toLocaleTimeString('fi-FI', { hour: '2-digit', minute: '2-digit' });
  const weakNet = b => (b.q != null && b.q < 98) || (b.png != null && b.png > 150);
  function netState(b, now) {
    now = now || Sorsa_now(); const age = now - (b.ts || 0), dur = s => s < 120 ? Math.round(s) + ' s' : Math.round(s / 60) + ' min';
    if (age > 35) return { k: 'off', t: `hiljeni klo ${hm(b.ts)}`, fix: 'Bridge kiinni, kone sammunut tai netti poikki' };
    if (b.passive) return { k: 'warn', t: 'ei kisan sessiossa, ei lähetä', fix: b.passive };
    if (b.ir === false) return { k: 'warn', t: 'Bridge toimii, iRacing kiinni', fix: 'simulaattori on suljettu tai kaatunut' };
    if (b.qage > 30) return { k: 'warn', t: `lähetys jumittaa ${dur(b.qage)}`, fix: `${b.err ? b.err + ', ' : ''}${b.queue || 0} tietoa odottaa` };
    if (b.rej && now - b.rej.ts < 600) return { k: 'warn', t: 'pilvi hylkäsi tietoa', fix: `${b.rej.n} kpl, viimeksi ${b.rej.p} klo ${hm(b.rej.ts)}` };
    if (weakNet(b)) return { k: 'warn', t: 'iRacing-yhteys heikko', fix: `ping ${b.png} ms, laatu ${String(b.q).replace('.', ',')} %` };
    return { k: 'ok', t: b.replay ? 'toisto' : b.driving ? 'ajaa' : b.spectator ? 'katsoja' : 'iRacing auki', fix: '' };
  }
  /* sama vika usealla koneella yhtä aikaa: syy on yhteinen (paikan netti tai palvelin), ei yksittäinen rigi */
  function netCommon(st, now) {
    now = now || Sorsa_now(); const B = Object.values((st && st.bridges) || {}).filter(b => b && b.ts && now - b.ts < 1800 && !b.passive), on = B.filter(b => now - b.ts < 35 && b.ir !== false);
    const w = on.filter(weakNet), off = B.filter(b => now - b.ts >= 35).sort((a, b) => b.ts - a.ts), same = off.filter(b => off[0].ts - b.ts < 45);
    if (same.length >= 2 && same.length > on.length) return `${same.length} konetta hiljeni yhtä aikaa klo ${hm(same[0].ts)}: syy on todennäköisesti yhteinen netti, ei yksittäinen rigi.`;
    if (w.length >= 2 && w.length > on.length / 2) return `iRacing-yhteys on heikko ${w.length}/${on.length} koneella: syy on todennäköisesti yhteinen netti tai iRacingin palvelin.`;
    return '';
  }
  /* tila näkyviin: pallon muoto (täysi / rengas / neliö) ja teksti, ei pelkkä väri */
  function liveUI(dot, el, s, short) {
    if (dot) { dot.classList.toggle('on', s.k === 'on'); dot.classList.toggle('warn', s.k === 'warn' || s.k === 'wait'); dot.classList.toggle('off', s.k === 'off') }
    if (el) { el.textContent = short ? s.short || s.txt : s.txt; el.title = s.tip || '' }
  }
  window.Sorsa = { measured, ownVal, inRace, VER, versionWatch, now, hm, netState, netCommon, rejoin, paceOf, fuelCall, planCall, lapFrac, setPitlane, reconcile, lossOk, posFeed, livePos, fieldRows, pitState, fixSwaps, mergeStops, keepField, classColor, driverColors, drvLine, classShape, classIcon, mark, labels, liveState, liveUI, createPublic, DB, KEY, KEY_RE, keyFrom, url, get, put, patch, stream, apply, slugify, suffix, createEvent, TEMPLATES, template, BRIDGE_VERSION, vnum, demoState, trackMap, trackDir, gap, gapTxt, pitIn, rulesOf, isOnline, classOf, classInfo, classNames, mandatoryStop, driverLimits, driverAt, carDriver, carStints, rivalDrv, fuelPerLap, stopOf, pitOf, leaderLaps, esc, lap, hms, dec, sgn, med, mean, num, link, linkFor, nav, alerts, fuelHi, pitWindow, stints, rivalPit, pitDur, afterPits, remember, recent, forget, VIEWS, ROOT, HOME: PUBLIC };
})();
