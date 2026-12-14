/* Sorsan yhteinen Firebase-yhteys kaikille saman selaimen välilehdille (SharedWorker).
   Selain sallii samaan palvelimeen vain 6 yhtäaikaista HTTP/1.1-yhteyttä. Jokainen avoin näkymä (Pitwall, Driver,
   Coach, Standings) piti omaa striimiään, joten muutaman välilehden jälkeen uudet yhteydet jäivät jonoon ja
   näkymä näytti "Yhteys katkesi". Nyt sama polku striimataan kerran ja jaetaan kaikille välilehdille. */
const S = {};   // url -> { es, state, ports: Map(port -> viimeisin elonmerkki), ok, txt }

function apply(obj, type, path, data) {
  const parts = path.split('/').filter(Boolean);
  if (!parts.length) {
    if (type === 'patch') { obj = obj && typeof obj === 'object' ? obj : {}; for (const [k, v] of Object.entries(data || {})) { if (v === null) delete obj[k]; else obj[k] = v } return obj }
    return data;
  }
  obj = obj && typeof obj === 'object' ? obj : {};
  let o = obj;
  for (let i = 0; i < parts.length - 1; i++) { if (!o[parts[i]] || typeof o[parts[i]] !== 'object') o[parts[i]] = {}; o = o[parts[i]] }
  const k = parts[parts.length - 1];
  if (type === 'patch') { if (!o[k] || typeof o[k] !== 'object') o[k] = {}; for (const [kk, v] of Object.entries(data || {})) { if (v === null) delete o[k][kk]; else o[k][kk] = v } }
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
onconnect = e => {
  const port = e.ports[0], mine = new Set();
  port.onmessage = m => {
    const { op, url } = m.data || {};
    if (op === 'sub') {
      let s = S[url];
      if (!s) { s = S[url] = { ports: new Map(), state: null, ok: null, txt: '' }; open(url) }
      s.ports.set(port, Date.now()); mine.add(url);
      if (s.state !== null) port.postMessage({ url, type: 'put', path: '/', data: s.state });   // uusi välilehti saa nykytilan heti
      if (s.ok !== null) port.postMessage({ url, status: s.ok, txt: s.txt });
    } else if (op === 'unsub') { drop(url, port); mine.delete(url) }
    else if (op === 'ping') { for (const u of mine) if (S[u]) S[u].ports.set(port, Date.now()) }
  };
  port.start();
  port.postMessage({ hello: 1 });
};
/* suljetut välilehdet (ei elonmerkkiä 40 s): pois, ja striimi kiinni kun kukaan ei kuuntele */
setInterval(() => { const now = Date.now(); for (const [url, s] of Object.entries(S)) for (const [p, t] of s.ports) if (now - t > 40000) drop(url, p) }, 10000);
