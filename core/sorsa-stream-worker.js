/* Sorsan yhteinen Firebase-yhteys kaikille saman selaimen välilehdille (SharedWorker).
   Selain sallii samaan palvelimeen vain 6 yhtäaikaista HTTP/1.1-yhteyttä. Jokainen avoin näkymä (Pitwall, Driver,
   Coach, Standings) piti omaa striimiään, joten muutaman välilehden jälkeen uudet yhteydet jäivät jonoon ja
   näkymä näytti "Yhteys katkesi". Nyt sama polku striimataan kerran ja jaetaan kaikille välilehdille. */
const S = {};   // url -> { es, state, ports: Map(port -> viimeisin elonmerkki), ok, txt }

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
const send = (s, m) => { for (const p of s.ports.keys()) { try { p.postMessage(m) } catch (e) { s.ports.delete(p) } } };
function status(s, url, ok, txt) { s.ok = ok; s.txt = txt; send(s, { url, status: ok, txt }) }
function open(url) {
  const s = S[url], es = new EventSource(url); s.es = es;
  const on = type => ev => { const m = JSON.parse(ev.data); if (!m) return; s.state = apply(s.state, type, m.path, m.data); if (s.ok !== true) status(s, url, true, 'Yhteys päällä'); send(s, { url, type, path: m.path, data: m.data }) };
  es.addEventListener('put', on('put'));
  es.addEventListener('patch', on('patch'));
  es.addEventListener('auth_revoked', () => status(s, url, false, 'Avain ei kelpaa'));
  es.addEventListener('cancel', () => status(s, url, false, 'Ei oikeutta: kisaa ei ole tai avain on väärä'));
  es.onerror = () => status(s, url, false, 'Yhteys katkesi, yritetään uudelleen…');
}
function drop(url, port) {
  const s = S[url]; if (!s) return; s.ports.delete(port);
  if (!s.ports.size) { s.es && s.es.close(); delete S[url] }
}
function sub(port, url) {
  let s = S[url];
  if (!s) { s = S[url] = { ports: new Map(), state: null, ok: null, txt: '' }; open(url) }
  s.ports.set(port, Date.now());
  if (s.state !== null) port.postMessage({ url, type: 'put', path: '/', data: s.state });   // uusi tai palaava välilehti saa nykytilan heti
  if (s.ok !== null) port.postMessage({ url, status: s.ok, txt: s.txt });
}
onconnect = e => {
  const port = e.ports[0];
  port.onmessage = m => {
    const { op, url, urls } = m.data || {};
    if (op === 'sub') sub(port, url);
    else if (op === 'unsub') drop(url, port);
    else if (op === 'ping') {
      // Elonmerkki kertoo välilehden tilaukset. Jos välilehti on pudotettu (selain jäädytti taustavälilehden),
      // se liitetään takaisin ja saa nykytilan, joten näkymä ei jää hiljaa vanhaan dataan.
      for (const u of urls || []) { const s = S[u]; if (s && s.ports.has(port)) s.ports.set(port, Date.now()); else sub(port, u) }
    }
  };
  port.start();
  port.postMessage({ hello: 1 });
};
/* Suljetut välilehdet pois, ja striimi kiinni kun kukaan ei kuuntele. Raja on väljä (3 min), koska selain ajaa
   taustavälilehden ajastimia harvoin (Chrome kerran minuutissa); suljettu välilehti ilmoittaa itse lähdöstään (pagehide). */
setInterval(() => { const now = Date.now(); for (const [url, s] of Object.entries(S)) for (const [p, t] of s.ports) if (now - t > 180000) drop(url, p) }, 10000);
