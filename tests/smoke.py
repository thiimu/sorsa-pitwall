"""Sorsa: savutestit jokaiselle näkymälle (GitHub Actions ja paikallisesti).

Käynnistää paikallisen palvelimen repon juuressa ja avaa jokaisen näkymän demotilassa Chromiumilla.
Tarkistaa, ettei sivulla ole JavaScript-virheitä ja että keskeiset osat piirtyvät.
Ajo: python tests/smoke.py   (vaatii: pip install playwright && python -m playwright install chromium)
"""
import asyncio, functools, http.server, json, os, py_compile, sys, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8911
FAILS = []


def check(ok, name, info=""):
    print(("OK   " if ok else "FAIL ") + name + (f"  ({info})" if info else ""))
    if not ok:
        FAILS.append(name)


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    h = functools.partial(Quiet, directory=ROOT)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


async def page(b, path, w=1440, h=900):
    pg = await b.new_page(viewport={"width": w, "height": h})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
    # ulkoiset fontit ja CDN eivät kuulu testiin
    await pg.route("**/*", lambda r: r.abort() if not r.request.url.startswith(f"http://127.0.0.1:{PORT}") else r.continue_())
    await pg.goto(f"http://127.0.0.1:{PORT}/{path}")
    await pg.wait_for_timeout(2500)
    return pg, errs


async def main():
    from playwright.async_api import async_playwright
    py_compile.compile(os.path.join(ROOT, "bridge", "sorsa_bridge.py"), doraise=True)
    import re as _re
    src = open(os.path.join(ROOT, "bridge", "sorsa_bridge.py"), encoding="utf-8").read()
    check(not _re.search(r"__import__\(|importlib\.import_module", src), "Bridge: ei dynaamisia importteja (PyInstaller ei näe niitä, exe kaatuisi)")
    ver = _re.search(r'^VERSION = "([\d.]+)"', src, _re.M).group(1)
    core = open(os.path.join(ROOT, "core", "sorsa-core.js"), encoding="utf-8").read()
    check(f"BRIDGE_VERSION = '{ver}'" in core, "Bridgen versio = Pitwallin odottama versio", ver)
    check(True, "Bridge kääntyy (py_compile)")
    sv = json.load(open(os.path.join(ROOT, "core", "version.json"), encoding="utf-8"))["v"]
    import glob as _gl
    vs = {v for f in _gl.glob(os.path.join(ROOT, "**", "*.html"), recursive=True) for v in _re.findall(r"core/[\w.-]+\?v=([\d.]+)", open(f, encoding="utf-8").read())}
    check(vs == {sv}, "Sivujen ?v= sama kuin core/version.json (vanha sivu pyytää päivittämään)", f"{vs} {sv}")
    import subprocess as _sp
    st = _sp.run([sys.executable, os.path.join(ROOT, "bridge", "sorsa_bridge.py"), "--selftest"], capture_output=True, text=True, timeout=120)
    check(st.returncode == 0 and "KÄYNNISTYSTESTI OK" in st.stdout, "Bridge: käynnistystesti (--selftest)", (st.stdout + st.stderr)[-400:])
    # 3.19: kierrostelemetria tasavälein (Coachin kierrosvertailu): 50 m/s, 4000 m rata, 10 Hz, alussa edellisen kierroksen loppu
    import importlib.util as _iu
    _sp2 = _iu.spec_from_file_location("sb", os.path.join(ROOT, "bridge", "sorsa_bridge.py")); _sb = _iu.module_from_spec(_sp2); _sp2.loader.exec_module(_sb)
    smp = [((3990 + 5 * k) / 4000 % 1, 100 + k * 0.1, 50.0, 1.0, 0.0, 0.1, 5) for k in range(0, 1610)]
    tr = _sb.lap_trace(smp, 4000)
    check(tr is not None and len(tr["v"]) == 401 and abs(tr["t"][-1] - 80.0) < 0.05 and tr["t"][0] < 0.05 and tr["v"][200] == 180.0 and tr["th"][5] == 100,
          "Bridge: kierrostelemetria (10 m välein, aika maaliviivasta)", str(tr and (tr["t"][0], tr["t"][-1], len(tr["v"]))))
    # 3.20: telemetria päästä päähän: näytteet → Sectors → put_trace. Kuskit ajavat samalla iRacing-tunnuksella (LAN), vaihto kirjattu kierrokselle 3:
    # kierrokset menevät oikealle kuskille; hakemisto p/telx vastaa käyriä; huonompi kierros ei korvaa parasta
    class _Fake:
        def __init__(self): self.db, self.sec, self.tel_best = {}, _sb.Sectors(), {}
        def put(self, p, d): self.db[p] = d
        def get(self, p): return self.db.get(p)
        read = get
        def bg(self, fn): fn()
        def fetch(self, p, every): return {"a": {"lap": 0, "name": "Aino A"}, "b": {"lap": 3, "name": "Bea B"}} if "swaps" in p else None
        real_driver = _sb.Pusher.real_driver
        put_trace = _sb.Pusher.put_trace
    fk, tl = _Fake(), 4000.0
    fk.sec.reset(None, tl); clock = [1000.0]; real_time = _sb.tick; _sb.tick = lambda: clock[0]
    try:
        x, t, laps_v = 3800.0, 0.0, {0: 50, 1: 50, 2: 40, 3: 52, 4: 45, 5: 45}
        while x < 5.2 * tl:
            v = laps_v[int(x // tl)]; x += v * 0.1; t += 0.1; clock[0] += 0.1
            n = int(x // tl)
            src = {"SessionTime": t, "CarIdxLapDistPct": [x / tl % 1], "CarIdxOnPitRoad": [False], "CarIdxLapCompleted": [n], "Speed": float(v),
                   "SteeringWheelAngle": 0.1, "YawRate": 0.1, "Throttle": 1.0, "Brake": 0.0, "Gear": 5}
            fk.sec.step(src, [{"CarIdx": 0, "CarNumber": "7", "UserName": "Rigi 1"}], 0, True)
            for num_, rec, own in fk.sec.out:
                fk.put_trace(3, num_, rec)
            fk.sec.out = []
    finally:
        _sb.tick = real_time
    ix = {k[len("p:telx/3/7/"):]: v for k, v in fk.db.items() if k.startswith("p:telx/")}
    ok = set(ix) == {"Aino_A/last", "Aino_A/best", "Bea_B/last", "Bea_B/best"} and all(abs(fk.db["p:tel/3/7/" + k]["t"][-1] - v["lt"]) < 0.3 and fk.db["p:tel/3/7/" + k]["lt"] == v["lt"] for k, v in ix.items())
    check(ok and ix["Bea_B/best"]["lt"] < ix["Bea_B/last"]["lt"], "Bridge: telemetria oikealle kuskille (sama iRacing-tunnus), paras ja viimeisin, hakemisto", str({k: (v["n"], v["lt"]) for k, v in ix.items()}))
    # 3.23: renkaanvaihto renkaittain: vasemmat kuluvat enemmän (IEC-kuluma) → oikeita vaihdetaan harvemmin, eikä raja ylity
    import subprocess as _sp
    js = """const vm=require('vm'),fs=require('fs'),w={};w.window=w;vm.createContext(w);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),w);
const L=[26,27,27,27,27,27,27,27,20],rate=[1.14,.78,.95,.62],r=w.SorsaModels.tyreMasks({L,rem:[100,100,100,100],rate,tl:35,K:0,cost:(i,m)=>5*[1,2,4,8].filter(b=>m&b).length});
const n=c=>r.ms.filter(m=>m&(1<<c)).length;let ok=!r.bad;for(let c=0;c<4;c++){let x=100;L.forEach((l,i)=>{if(i&&r.ms[i-1]&(1<<c))x=100;x-=rate[c]*l;if(x<35-1e-6)ok=false})}
console.log(JSON.stringify({ok,l:n(0),r:n(1),ms:r.ms}))"""
    try:
        tj = json.loads(_sp.run(["node", "-e", js, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core", "sorsa-models.js")], capture_output=True, text=True, timeout=30).stdout)
        check(tj["ok"] and tj["l"] > tj["r"], "Renkaanvaihto renkaittain: vasemmat useammin kuin oikeat, raja pitää", str(tj))
    except FileNotFoundError:
        pass   # ei Nodea
    # 3.21: black boxin tilaus ja korjausaika vain ajavalta koneelta (katsojalla iRacing antaa nollia)
    po = _sb.Pusher.pit_order
    check(po({"IsOnTrack": True, "PitSvFuel": 75.0, "PitSvFlags": 63, "FastRepairAvailable": 1, "OnPitRoad": True, "PitOptRepairLeft": 96.6}) == {"svF": 75.0, "svB": 63, "opt": 97, "frA": 1}
          and po({"IsOnTrack": False, "PitSvFuel": 0.0, "PitSvFlags": 0}) == {}, "Bridge: tilattu pitti ja korjausaika")
    # 3.20: Firebasen kieltämä merkki kuskin nimessä (avaimena) ja hylätty arvo eivät saa pysäyttää lähetysjonoa
    sent = []
    def _http(m, url, body=None, timeout=8):
        path = url.split("/e/")[1].split(".json")[0]
        if path.endswith("rikki"): raise _sb.HttpError(400, b"Invalid data")
        sent.append((m, path, json.loads(body)))
    class _Q(_sb.Pusher):
        def __init__(self):
            self.base = self.sbase = self.pbase = "http://x/e/k/d"; self.q, self.pq, self.lock = {}, {}, _th.Lock(); self.ok = self.fail = 0; self.resync = False
    import threading as _th
    q = _Q(); q.put("cars/7", {"times": {"Lucas U. Müller": 1.0, "A/B": float("nan")}}); q.put("rikki", 1); q.put("session", {"a": 1}); q.patch("field", {"cars/n7/pos": 1})
    class _Stop(BaseException): pass
    def _sl(s): raise _Stop()
    rh, rs = _sb.http, _sb.time.sleep; _sb.http, _sb.time.sleep = _http, _sl
    try: q.loop()
    except _Stop: pass
    finally: _sb.http, _sb.time.sleep = rh, rs
    check([x[1] for x in sent] == ["k/d/cars/7", "k/d/session", "k/d/field"] and sent[0][2] == {"times": {"Lucas U_ Müller": 1.0, "A_B": None}} and sent[2][2] == {"cars/n7/pos": 1} and not q.q,
          "Bridge: kielletty merkki nimessä ei pysäytä lähetystä, hylätty arvo ohitetaan", str(sent)[:160])
    # 3.22: yhteysvahti: elonmerkki lähtee ensin, vaikka muu jono jumittaa; tila kertoo keston ja virheen
    sent.clear(); tk = [1000.0]
    def _http2(m, url, body=None, timeout=8):
        path = url.split("/e/")[1].split(".json")[0]
        if "bridges" not in path: raise _sb.HttpError(503, b"")
        sent.append(path)
    q = _Q(); q.clean_t = 1000.0; q.put("session", 1); q.put("bridges/A", 1)
    rh, rs, rt = _sb.http, _sb.time.sleep, _sb.tick; _sb.http, _sb.time.sleep, _sb.tick = _http2, _sl, lambda: tk[0]
    try:
        for v in (0.90, 0.94): _sb.Pusher.net_sample(q, {"ChanQuality": v, "ChanAvgLatency": 0.2})
        tk[0] = 1040.0
        try: q.loop()
        except _Stop: pass
        ns = q.net_state()
        _sb.http = lambda *a, **k: b""
        try: q.loop()
        except _Stop: pass
        ns2 = q.net_state()
    finally: _sb.http, _sb.time.sleep, _sb.tick = rh, rs, rt
    check(sent == ["k/d/bridges/A"] and ns.get("q") == 92.0 and ns.get("png") == 200 and ns.get("qage") == 40 and ns.get("err") == "HTTP 503" and "qage" not in ns2 and ns2["cut"]["s"] == 40,
          "Bridge: yhteysvahti (jumi, virhe, katko, iRacing-yhteyden laatu)", f"{sent} {ns} {ns2}")
    # 3.27: kuskinvaihdot RacePalmista: pitin kierros, myöhässä ja etuajassa merkitty, korjaus, poisto, Driverin kirjaus, muut tiimit
    F = _sb.SwapFeed("https://x/drivers.json"); T0 = 1_800_000_000.0; R = ["Henry Salmén", "Niklas", "Teemu Korhonen"]; K = {}
    def _go(now, name=None, since=None):
        if name: F.cars = {"24": (name, since), "999": ("Vieras", since)}
        for k, v in F.plan("24", K, R, now, T0, (), "A"): K.pop(k, None); K.update({k: v} if v else {})
        return sorted((x["lap"], x["name"]) for x in K.values())
    lap = lambda t: max(0, int((t - T0) // 500))
    def _drive(a, b, pits=()):
        for t in range(int(a), int(b), 5): F.track("24", lap(t), any(p <= t < p + 90 for p in pits), t)
    st = []
    _drive(T0, T0 + 3400); st.append(_go(T0 + 100, "HENRY SALMEN", T0 - 1800))                      # aloittaja merkitty ennen lähtöä
    _drive(T0 + 3400, T0 + 4300, [T0 + 3450]); st.append(_go(T0 + 4300, "Niklas Segerstråle", T0 + 4200))   # pitti krs 7, merkitty 11 min myöhässä (krs 8)
    _drive(T0 + 4300, T0 + 6900); st.append(_go(T0 + 6900, "Teemu Korhonen", T0 + 6890))              # merkitty ennen pittiä (krs 13)
    _drive(T0 + 6900, T0 + 7200, [T0 + 7050]); st.append(_go(T0 + 7200))                             # pitti tuli: krs 14
    st.append(_go(T0 + 7300, "Henry Salmén", T0 + 7290))                                             # väärä kuski korjattu samassa pitissä
    st.append(_go(T0 + 7400, "Niklas Segerstråle", T0 + 4200))                                       # viimeinen merkintä poistettu RacePalmista
    K["k20_Teemu"] = {"lap": 20, "name": "Teemu Korhonen", "ts": (T0 + 10100) * 1000, "src": "driver"}
    st.append(_go(T0 + 10200)); st.append(_go(T0 + 10300, "Teemu Korhonen", T0 + 10290))               # Driver kirjasi jo: ei tuplaa
    want = [[(0, "Henry Salmén")], [(0, "Henry Salmén"), (7, "Niklas")], [(0, "Henry Salmén"), (7, "Niklas"), (13, "Teemu Korhonen")], [(0, "Henry Salmén"), (7, "Niklas"), (14, "Teemu Korhonen")],
            [(0, "Henry Salmén"), (7, "Niklas"), (14, "Henry Salmén")], [(0, "Henry Salmén"), (7, "Niklas")]] + [[(0, "Henry Salmén"), (7, "Niklas"), (20, "Teemu Korhonen")]] * 2
    G = _sb.SwapFeed("https://x/drivers.json"); G.cars = {"24": ("Niklas", T0 - 5 * 86400)}; G.track("24", 1, False, T0 + 600)
    G2 = _sb.SwapFeed("u"); G2.cars = {"24": ("Niklas", T0 + 1100)}; G2.track("24", 20, True, T0 + 10000)   # Bridge käynnistyi kesken kisan
    bad = [(i, a, b) for i, (a, b) in enumerate(zip(st, want)) if a != b]
    check(not bad and G.plan("24", {}, R, T0 + 600, T0) == [] and [v["lap"] for _, v in G2.plan("24", {}, R, T0 + 10000, T0)] == [2] and len(F.plan("24", [{"lap": 0, "name": "Henry Salmén", "ts": 1}], R, T0 + 10300, T0)) == 1, "Bridge: kuskinvaihdot RacePalmista oikealle kierrokselle", str(bad[:2]))
    # 3.28: kilpailijoiden kuskit vain, kun asetus on päällä; kannasta yksi haku, oma kirjaus ei toistu
    class _R(_sb.Pusher):
        def __init__(self): self.put_, self.got, self.cache, self.last, self.rules, self.team, self.machine, self.etype = [], [], {}, {}, {}, {"24"}, "A", "lan"; self.rv_known, self.rv_seen = {}, {}; self.feed = _sb.SwapFeed("u"); self.db = {"config/cars": {"24": {"drivers": ["Oma"]}}, "drivers": {"47": {"swaps": {"rp5": {"lap": 0, "name": "Eka", "ts": 5, "at": 5, "src": "racepalm"}}}}}
        def put(self, p, v): self.put_.append((p, v)); self.db.setdefault(p.rsplit("/", 1)[0], {})[p.rsplit("/", 1)[1]] = v
        def fetch(self, p, every):
            if self.due("f:" + p, every): self.got.append(p); self.cache[p] = self.db.get(p)
            return self.cache.get(p)
    q = _R(); tk = [T0 + 9000.0]; rt = _sb.tick; _sb.tick = lambda: tk[0]; co = _sb.CLOCK["off"]; _sb.CLOCK["off"] = 0; res = []
    try:
        q.feed.cars = {"24": ("Oma", T0 - 60), "47": ("Kilpa Toka", T0 + 8000), "99": (None, None)}
        drv = [{"CarIdx": i, "CarNumber": n} for i, n in enumerate(("24", "47", "99"))]
        for on in (False, True):
            q.rules = {"rivalDrv": on}
            for _ in range(40): tk[0] += 6; q.feed_swaps({"CarIdxLapCompleted": [18, 18, 18], "CarIdxOnPitRoad": [False] * 3, "SessionTime": tk[0] - T0}, drv, 3, True)
            res.append((sorted(p.split("/")[1] for p, v in q.put_), sorted(_sb.FEED["cars"]))); q.put_.clear()
        dg = q.got.count("drivers")
    finally: _sb.tick = rt; _sb.CLOCK["off"] = co; _sb.FEED.clear()
    check(res == [(["24"], ["24"]), (["47"], ["24", "47", "99"])] and dg == 1, "Bridge: kilpailijoiden kuskit vain asetuksella", f"{res} {dg}")
    A = _sb.swap_address
    check(A(" https://racepalm.net/api/stream/a/b/drivers.json ") == A("https://racepalm.net/api/stream/a/b/ATVO_teamsdata.csv") == "https://racepalm.net/api/stream/a/b/drivers.json" and not A("http://racepalm.net/a/drivers.json") and not A("https://racepalm.net/l/x/admin/driver-changes"), "Bridge: kuskinvaihtojen osoitteen tarkistus")
    # 3.20: myöhemmin mukaan tuleva auto ei tyhjennä koko kentän pysähdyksiä, session ensimmäinen tyhjentää
    class _N:
        def __init__(self, db): self.db = db
        def get(self, p): return self.db.get(p)
        def put(self, p, d): self.db[p] = d
    n1 = _N({"carsess/14": {"sub": 1, "sn": 0}, "stopssess": {"sub": 1, "sn": 2}, "stops": {"12": 1}, "pitsx/14": 1}); _sb.Pusher.new_session(n1, "14", (1, 2), True)
    n2 = _N({"carsess/12": {"sub": 1, "sn": 0}, "stopssess": {"sub": 1, "sn": 0}, "stops": {"12": 1}, "pitlane": 1}); _sb.Pusher.new_session(n2, "12", (1, 2), True)
    check(n1.db["stops"] and n1.db["pitsx/14"] is None and n2.db["stops"] is None and n2.db["pitlane"] is None and n2.db["stopssess"] == {"sub": 1, "sn": 2}, "Bridge: usean tiimin kisassa pysähdykset tyhjennetään vain kerran sessiossa")
    serve()
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for w, h in [(1440, 900), (390, 844)]:
            sz = f"{w}x{h}"
            pg, e = await page(b, "", w, h)
            await pg.evaluate("()=>document.getElementById('startDemo')?.click()")
            await pg.wait_for_timeout(2000)
            check(not e, f"Pitwall demo {sz}", "; ".join(e))
            check(await pg.evaluate("()=>document.body.innerText.includes('IEC Round1')"), f"Pitwall näyttää demokisan {sz}")
            ov = await pg.evaluate("()=>document.documentElement.scrollWidth-innerWidth")
            check(ov <= 2, f"Pitwall ei vaakavieritystä {sz}", f"{ov}px")
            await pg.close()
            for path, name in [("coach/", "Coach"), ("standings/", "Standings"), ("standings/?org=1", "Järjestäjän näyttö"),
                               ("driver/", "Kuskinäkymä"), ("driver/?auto=125&tv=1", "Kuskinäkymä TV"), ("driver/?auto=125&tv=1&nakyma=kentta", "Kuskinäkymä kenttä")]:
                pg, e = await page(b, path, w, h)
                check(not e, f"{name} {sz}", "; ".join(e))
                ov = await pg.evaluate("()=>document.documentElement.scrollWidth-innerWidth")
                check(ov <= 2, f"{name} ei vaakavieritystä {sz}", f"{ov}px")
                await pg.close()
        # Yksi totuus: sama pittimäärä, kierrokset ja pitin tiedot kortissa, Standingsissa, Pitit-taulukossa ja raportissa
        pg, e = await page(b, "", 1440, 900)
        await pg.evaluate("()=>document.getElementById('startDemo')?.click()")
        await pg.wait_for_timeout(2500)
        r = await pg.evaluate("""()=>{const card=[...document.querySelectorAll('article.car')].find(a=>a.querySelector('.num')?.textContent==='#125');
          const kpi=+(card.innerText.match(/pittejä (\\d+)/)||[])[1],sum=+(card.querySelector('details.phist summary').textContent.match(/\\((\\d+)\\)/)||[])[1];
          const lapsCard=+[...card.querySelectorAll('.grid4 div')].find(d=>/Kierrokset/.test(d.textContent)).querySelector('b').textContent;
          const fr=document.querySelector('#field tr[data-hist="125"]').children,lapsF=+fr[5].textContent,pitsF=parseInt(fr[12].textContent);
          const pr=[...document.querySelectorAll('#pitSum tr[data-hist]')].find(t=>t.children[0].textContent==='125'),pitsT=+pr.children[3].textContent;
          document.getElementById('repBtn').click();const rep=document.getElementById('repBody').innerText,pitsR=+(rep.match(/(\\d+) pittiä/)||[])[1];
          const row169=[...document.querySelectorAll('#repBody table tr')].find(t=>t.children[0]?.textContent==='169'&&t.children.length===7);
          const gt=[...document.querySelectorAll('#pitSum tr[data-hist]')].filter(t=>t.children[2].textContent==='GT3').map(t=>parseFloat((t.children[7].textContent||'').replace(',','.'))).filter(x=>!isNaN(x));
          return {kpi,sum,pitsF,pitsT,pitsR,lapsCard,lapsF,r169:row169?row169.innerText:'',gtMax:gt.length?Math.max(...gt):0}}""")
        check(len({r["kpi"], r["sum"], r["pitsF"], r["pitsT"], r["pitsR"]}) == 1, "Pitwall: sama pittimäärä kortissa, historiassa, Standingsissa, Pitit-taulukossa ja raportissa", str(r))
        check(r["lapsCard"] == r["lapsF"], "Pitwall: sama kierrosmäärä kortissa ja Standingsissa", str(r))
        check("4 rengasta" in r["r169"] and "71,4" in r["r169"], "Raportti: pitti krs 169 omilla tiedoillaan (ei edellisen splashin)", r["r169"])
        check(r["gtMax"] < 40, "Pit loss: turva-auton aikaiset mahdottomat arvot hylätty", str(r["gtMax"]))
        gt = await pg.evaluate("()=>[document.querySelectorAll('#gantt g[data-hist]').length,document.getElementById('gantt').textContent.includes('R4')]")
        check(gt[0] >= 5 and gt[1], "Pitwall: pittiaikajana (oman luokan autot, renkaat tekstinä)", str(gt))
        fw = await pg.evaluate("()=>document.getElementById('follow').innerText")
        check("#118" in fw and "#124" in fw and "Pittaa" in fw, "Pitwall: seurattavat kilpailijat (oletus: edellä ja takana)", fw[:120].replace("\n", " "))
        await pg.close()
        # Seuraava pitti: Pitwallin kortti ja Driver samasta stint planista; Driver vaihtaa Kojelautaan 2 krs ennen pittiä ja takaisin pitin jälkeen
        pg, e = await page(b, "", 1440, 900)
        await pg.evaluate("()=>document.getElementById('startDemo')?.click()")
        await pg.wait_for_timeout(2500)
        npw = await pg.evaluate("()=>[...document.querySelectorAll('article.car')].find(a=>a.querySelector('.num')?.textContent==='#125')?.querySelector('.np')?.innerText||''")
        check("Pitti krs" in npw and "Tankkaa" in npw and "Renkaat" in npw and "vuoroa jäljellä" in npw, "Pitwall: Seuraava pitti -paneeli kortissa", npw.replace("\n", " ")[:160])
        await pg.close()
        pg, e = await page(b, "driver/?auto=125", 1440, 900)
        lapw = (npw.split("Pitti krs")[1].split()[0]) if "Pitti krs" in npw else "?"
        txt = await pg.evaluate("()=>document.getElementById('main').innerText")
        check(f"pitti krs {lapw}" in txt and "PITTIIN" in txt.upper(), "Driver: Pittiin-laskuri samalla pittikierroksella kuin Pitwallissa", lapw)
        r = await pg.evaluate("""()=>{localStorage.setItem('sorsa-kuski-nakyma','kentta');FIELD=true;modeUI();const real=DPL.nextPit;
          DPL.nextPit=()=>({lap:300,inLaps:2,min:3,fuel:40,finish:false,tyres:[],d:'A',next:'B',change:true,turn:{laps:2,min:3}});render();const a=document.body.classList.contains('field');
          DPL.nextPit=()=>({lap:330,inLaps:29,min:45,fuel:40,finish:false,tyres:[],d:'B',next:'A',change:true,turn:{laps:29,min:45}});S.cars[car].laps=301;(S.field.rows.find(x=>String(x.num)===car)||{}).onPit=false;render();
          const b=document.body.classList.contains('field');DPL.nextPit=real;return [a,b]}""")
        check(r == [False, True], "Driver: Kenttä → Kojelauta 2 krs ennen pittiä ja takaisin pitin jälkeen", str(r))
        r = await pg.evaluate("""()=>{FIELD=false;modeUI();const rows=S.field.rows,me=rows.find(r=>r.num=='125'),h=rows.find(r=>r.cls==='HY'&&!r.onPit);h.prog=me.prog-0.02;render();
          const a=[document.getElementById('trBan').hidden,document.body.classList.contains('traffic')];ALLC=true;FIELD=true;modeUI();render();a.push(document.getElementById('trBan').hidden);return a}""")
        check(r == [False, True, False], "Driver: nopeampi luokka takana -varoitus ja reunakehys Kojelaudassa ja Kentässä (myös kaikki luokat)", str(r))
        check(not e, "Driver: ei JS-virheitä (seuraava pitti)", "; ".join(e))
        await pg.close()
        # Planner: taktiikat ja dynaaminen ohjelmointi laskevat
        pg, e = await page(b, "planner/")
        check(not [x for x in e if "WebSocket" not in x], "Planner latautuu", "; ".join(e))
        r = await pg.evaluate("""()=>{const s=document.getElementById('trk');s.value='okc';s.dispatchEvent(new Event('change'));calc();
            return {n:TACS.length,dp:TACS.some(x=>x.kind==='dp'),best:TACS[0].name,live:document.getElementById('o_dp').textContent}}""")
        check(r["n"] >= 2, "Planner laskee taktiikat", str(r["n"]))
        check(r["dp"], "Planner: DP-optimi mukana", r["best"])
        check(bool(r["live"]) and r["live"] != "–", "Planner: optimi loppukisaan", r["live"])
        # 3.24: hidastukset prosentteina kierrosajasta: skaalautuvat kierrosaikaan, vanha tallennus sekunteina muuntuu samaksi tulokseksi
        r = await pg.evaluate("""()=>{const S=(id,v)=>{document.getElementById(id).value=v},sel=t=>{const s=document.getElementById('trk');s.value=t;s.dispatchEvent(new Event('change'))};
            sel('nc');S('tank','110');calc();const nc=[I.tsl,document.getElementById('u_tslp').textContent,document.getElementById('o_ws').textContent,JSON.parse(localStorage.getItem(KEY)).v.tsl];
            const L=I.lap;S('lap','4:05.000');calc();const half=I.tsl/nc[0];
            localStorage.setItem(KEY,JSON.stringify({v:{trk:'oma',lap:'1:44.200',tsl:'1.3',tw:'67',fs:'0,9',cl:'0.06',cl2:'0.30'},F,pv:7}));load();calc();const old=[I.tsl,I.fs,I.cl,I.cl2];
            localStorage.setItem(KEY,JSON.stringify({v:{trk:'oma',lap:'8:12.000',tsl:'0.75',tw:'68',fs:'0.45',cl:'0.04',cl2:'0.20'},F,pv:7}));load();calc();return {nc,half,old,def:I.tsl}}""")
        check(abs(r["nc"][0] - 2.352) < 0.001 and r["nc"][1] == "= 2,35 s/krs" and r["nc"][2] == "68" and abs(float(r["nc"][3]) - 2.352) < 0.001 and abs(r["half"] - 0.5) < 0.001, "Planner: hidastus prosentteina kierrosajasta (RT24h-pohja 2,35 s/krs)", str(r))
        check(all(abs(a - b) < 0.0005 for a, b in zip(r["old"], [1.3, 0.9, 0.06, 0.3])), "Planner: vanha tallennus sekunteina antaa saman tuloksen", str(r["old"]))
        check(r["def"] > 2, "Planner: vanhat lyhyen radan oletukset korjautuvat pitkällä radalla", str(r["def"]))
        await pg.close()
        # Coach: analyysinäkymä
        for w, h in [(1440, 900), (390, 844)]:
            pg, e = await page(b, "autovertailu/", w, h)
            check(not e, f"Autovertailu {w}x{h}", "; ".join(e))
            check(await pg.evaluate("()=>document.querySelectorAll('#sum tbody tr').length>1"), f"Autovertailu: yhteenveto piirtyy {w}x{h}")
            ov = await pg.evaluate("()=>document.documentElement.scrollWidth-innerWidth")
            check(ov <= 2, f"Autovertailu ei vaakavieritystä {w}x{h}", f"{ov}px")
            await pg.close()
        pg, e = await page(b, "autovertailu/")
        rk = await pg.evaluate("()=>document.getElementById('rank').innerText")
        check("Kisa_A" in rk and "Kisa_B" in rk, "Autovertailu: setupit omina kilpailijoina", rk[:120])
        check(await pg.evaluate("()=>document.querySelectorAll('#sTb tr').length===25&&/voittaa|häviää|Sektorit/.test(document.getElementById('sH').textContent)"), "Autovertailu: sektorit")
        await pg.evaluate("()=>{document.querySelector('#rank button[data-car*=Porsche]').click();document.getElementById('mMi').click();document.querySelector('#sTb tr').click()}")
        check(not e and await pg.evaluate("()=>/T1/.test(document.getElementById('sDet').innerText)&&/Porsche/.test(document.getElementById('sH').textContent)"), "Autovertailu: osuuden valinta", "; ".join(e))
        await pg.evaluate("()=>{document.getElementById('mOs').click();document.getElementById('vCar').click()}")
        check(await pg.evaluate("()=>document.querySelectorAll('#rank li').length===3"), "Autovertailu: Autot-näkymä yhdistää setupit")
        await pg.evaluate("()=>document.getElementById('vSet').click()")
        await pg.set_input_files("#file", [os.path.join(ROOT, "autovertailu", "tests", n) for n in ("a.ibt", "b.ibt", "c.ibt", "d.ibt")])
        await pg.wait_for_timeout(1500)
        check(not e, "Autovertailu: .ibt-lataus", "; ".join(e))
        check(await pg.evaluate("()=>/2 stinttiä/.test(document.getElementById('sub').textContent)"), "Autovertailu: .ibt jäsentyy")
        check(await pg.evaluate("()=>/1 hotlap-ajoa/.test(document.getElementById('sub').textContent)"), "Autovertailu: hotlap tunnistuu pienestä tankista")
        check(await pg.evaluate("()=>{const t=document.getElementById('files').innerText;return (t.match(/Jörn Åkerlund/g)||[]).length===2&&/Huracán/.test(t)&&!/Ã/.test(t)}"), "Autovertailu: ääkköset oikein (Windows-1252 ja UTF-8)")
        check(await pg.evaluate("()=>/1 ajoa pois/.test(document.getElementById('sub').textContent)"), "Autovertailu: väärällä kelillä ajettu jää pois")
        await pg.evaluate("()=>[...document.querySelectorAll('[data-on]')].find(x=>!x.checked).click()")
        check(await pg.evaluate("()=>/3 stinttiä/.test(document.getElementById('sub').textContent)"), "Autovertailu: ruksi ottaa pois jätetyn ajon mukaan")
        await pg.set_input_files("#file", [os.path.join(ROOT, "autovertailu", "tests", n) for n in ("e.ibt", "f.ibt")])
        await pg.wait_for_timeout(1500)
        check(await pg.evaluate("()=>{const t=document.getElementById('files').innerText;return /Ilta: kosteus 50 %, pitäisi olla 80 %/.test(t)&&/4 stinttiä/.test(document.getElementById('sub').textContent)}"), "Autovertailu: iltakeli tunnistuu ja poikkeama selitetään")
        check(await pg.evaluate("()=>{const t=document.getElementById('spd').innerText;return /Ilta/.test(t)&&/6°/.test(t)&&/27[12],\\d/.test(t)}"), "Autovertailu: huippunopeus ja siipikulma")
        check(await pg.evaluate("()=>/Perus/.test(document.getElementById('files').innerText)&&/setup ei tiedossa/.test(document.getElementById('files').innerText)"), "Autovertailu: setupin nimi")
        check(await pg.evaluate("()=>/Ilta/.test(document.getElementById('tyr').innerText)&&/LF ulkoreuna/.test(document.getElementById('tyr').innerText)"), "Autovertailu: rengaskuluma")
        await pg.select_option("#view", "ilta")
        check(await pg.evaluate("()=>/^Ilta · 1 stinttiä/.test(document.getElementById('sub').textContent)"), "Autovertailu: kelivalinta rajaa tulokset")
        await pg.select_option("#view", "")
        await pg.evaluate("()=>document.querySelectorAll('[data-on]:checked').forEach((x,i)=>document.querySelector('[data-on]:checked').click())")
        check(not e and await pg.evaluate("()=>/jätetty pois/.test(document.getElementById('headline').textContent)"), "Autovertailu: kaikki ajot pois", "; ".join(e))
        await pg.close()
        pg, e = await page(b, "coach/")
        await pg.evaluate("()=>document.getElementById('ta').click()")
        await pg.wait_for_timeout(500)
        check(not e, "Coach analyysi", "; ".join(e))
        check(await pg.evaluate("()=>document.querySelectorAll('#drv tr').length>1"), "Coach: kuskitaulukko piirtyy")
        r = await pg.evaluate("()=>[document.getElementById('telsum').textContent,document.querySelectorAll('#telfig path').length,document.getElementById('telA').options.length]")
        check("hitaampi" in r[0] and "T" in r[0] and r[1] >= 11 and r[2] >= 4, "Coach: kierrosvertailu (telemetria, demo IBT:istä)", str(r)[:160])
        fb = await pg.evaluate("()=>[document.querySelectorAll('#fbcards .card').length,document.getElementById('fbcards').textContent]")
        check(fb[0] >= 2 and "T4" in fb[1] and "Tasaisuus" in fb[1], "Coach: palaute kuskeille (häviökohdat, telemetria, tasaisuus)", fb[1][:160])
        bg = await pg.evaluate("()=>{document.getElementById('ts').click();return document.getElementById('balgrp').textContent}")
        check("Live" in bg and "nopea" in bg, "Coach Setup: tasapaino samalla asteikolla kuin Liven puskeminen, mutkaryhmittäin", bg[:160])
        await pg.evaluate("()=>document.getElementById('ta').click()")
        r = await pg.evaluate("()=>[document.getElementById('drv').innerText,document.getElementById('gap').innerText,document.querySelectorAll('#vana section:not([hidden])').length,location.hash]")
        check("Ka korj." in r[0] and "Hajonta" not in r[0] and "0,000 s/krs" not in r[1] and r[2] <= 6 and "v=ana" in r[3], "Coach Kuskianalyysi: yksi kuskitaulukko (Ka korj.), kuskivertailu alkaa hitaammasta kuskista, näkymä osoitteessa", str([r[1][:80], r[2], r[3]]))
        check(await pg.evaluate("()=>document.querySelectorAll('#fast tbody tr[data-fr]').length>=2&&/Oma paras vs/.test(document.getElementById('fastcmp').textContent)"), "Coach: nopeimmat kierrokset ja vertailu omaan parhaaseen")
        check(await pg.evaluate("()=>!document.getElementById('dvsec').hidden&&/Suurimmat erot/.test(document.getElementById('dvtop').textContent)&&document.querySelectorAll('#dvfig rect').length>20"), "Coach: kuskien nopeusero samassa autossa")
        await pg.click('#ts'); await pg.wait_for_timeout(800)
        check(await pg.evaluate("()=>!document.getElementById('vset').hidden&&document.querySelectorAll('#spdtab tbody tr[data-fr]').length>=5&&document.querySelectorAll('#aerofig circle').length>=5&&/Nopeusero radan matkalla/.test(document.getElementById('spdcmp').textContent)"), "Coach Setup: nopeudet ja aero (taulukko, aero-kaavio, nopeusero)")
        check(await pg.evaluate("()=>document.querySelectorAll('#baltab tbody tr').length>=5&&/puskee/.test(document.getElementById('baltab').textContent)"), "Coach Setup: tasapaino mutkittain")
        # Coach: Ero sama Livessä ja Vertailussa, ja osat summautuvat siihen; yksi vertailuauto koko sivulle
        await pg.select_option('#rival', '101'); await pg.wait_for_timeout(400)
        await pg.click('#ta'); await pg.wait_for_timeout(600)
        r = await pg.evaluate("""()=>{const t=document.getElementById('cmpsum').innerText,n=s=>parseFloat(s.replace('−','-').replace('+','').replace(',','.'));
          const m=t.match(/Ero kierroksella \\d+: ([+−-]?[\\d,]+) s.*?puhtailla kierroksilla ([+−-]?[\\d,]+) s, piteissä ([+−-]?[\\d,]+) s.*?kierroksella 1 ([+−-]?[\\d,]+) s ja muualla ([+−-]?[\\d,]+) s/);
          return m?{tot:n(m[1]),parts:n(m[2])+n(m[3])+n(m[4])+n(m[5]),txt:t}:{txt:t}}""")
        check("tot" in r and abs(r["tot"] - r["parts"]) <= 0.3, "Coach Vertailu: Ero = puhtaat kierrokset + pitit + kierros 1 + muut", r.get("txt", "")[:200])
        await pg.click('#ts'); await pg.wait_for_timeout(600)
        check(await pg.evaluate("()=>/#125 vs\\. #101/.test(document.getElementById('spdcmp').textContent)"), "Coach Setup: vertailuauto sama kuin yläpalkissa, autot numeroilla")
        await pg.click('#tl'); await pg.wait_for_timeout(600)
        live = await pg.evaluate("()=>[...document.querySelectorAll('#rvkp div')].find(d=>/^Ero/.test(d.textContent))?.querySelector('b').textContent")
        check(live is not None and "tot" in r and abs(float(live.replace('−', '-').replace('+', '').replace(' s', '').replace(',', '.')) - r["tot"]) <= 0.1, "Coach: Ero sama Livessä ja Vertailussa", f"{live} vs {r.get('tot')}")
        await pg.close()
        # Spekkaus (spek/, ei linkkiä muilta sivuilta): esimerkkidata, tunnetut mallierot löytyvät, tiimin nimi ei pääse HTML:ksi, mitään ei lähde ulos
        pg, errs = await page(b, "spek/")
        out = []; pg.on("request", lambda q: out.append(q.url) if not q.url.startswith((f"http://127.0.0.1:{PORT}", "blob:")) else None)
        await pg.click('[data-do=demo]'); await pg.wait_for_timeout(1000)
        await pg.select_option('#own', 'm:Aston Martin'); await pg.select_option('#cmp', 'm:BMW')
        r = await pg.evaluate("""()=>{const L=Spek.merge(Spek.demo(tracks_(),B_()).map(x=>Spek.parse(x.text).laps)),C=Spek.clean(L),T=Spek.track(C,tracks_()),F=Spek.fit(C),D=n=>Spek.drivers(C.filter(l=>l.car===n),T,F,true),R=Spek.compare(D('Aston Martin'),D('BMW'),T);
          return {v:R.vmax.d,vs:R.vmax.sure,n:R.nopea.d,ns:R.nopea.sure,t:F.relT,i:F.relI,dup:Spek.merge([L,L]).length===L.length}}""".replace("tracks_()", "window.__t").replace("B_()", "[1771,3849,5413,7678,10117,12003,14940,16856,18506,20545,24193]").replace("()=>{", "async()=>{window.__t=await(await fetch('../core/tracks/252.json')).json();", 1))
        check(not errs and "nopeissa mutkissa" in await pg.inner_text('#h') and await pg.locator('#map .s').count() == 11, "Spekkaus: esimerkkidata, otsikko ja ratakartta", str(errs))
        check(abs(r["v"] + 4.3) < .8 and r["vs"] and r["ns"] and 1 < r["n"] < 4 and abs(r["t"] - .0006) < .0003 and abs(r["i"] + .055) < .02 and r["dup"], "Spekkaus: tunnetut erot, lämpö ja iRating löytyvät datasta", str(r))
        js = "\n".join(json.dumps(x) for x in [{"ev": "session", "_t": 1798740000, "sub": 1, "sn": 0, "tid": 9, "tl": 4000, "bounds": None, "mini": 100, "track": "X"}, {"ev": "car", "num": "7", "car": "<i id=xss>", "team": "<i id=xss>", "d": "K", "ir": 1}]
                       + [{"ev": "lap", "_t": 1798740100 + 90 * k, "sn": 0, "num": "7", "lt": 90 + k / 9, "s": None, "pit": False, "d": "K", "n": k, "sl": k, "m": [2.25] * 40} for k in range(1, 7)]) + '\n{"ev":"lap","_t'
        await pg.set_input_files('#fi', {"name": "a_laps.jsonl", "mimeType": "text/plain", "buffer": js.encode()}); await pg.wait_for_timeout(800)
        check(not errs and not out and await pg.locator('#xss').count() == 0 and await pg.locator('#tt tbody tr').count() == 1 and "1:30,111" in await pg.inner_text('#sd'), "Spekkaus: oma loki (tuntematon rata, kesken oleva rivi), nimet tekstinä, ei liikennettä ulos", f"{errs} {out}")
        # toinen malli mukaan samaan lokiin: vertailukohde vaihtuu itse; alle 3 kuskia ei ole koskaan varma
        two = js.rsplit("\n", 1)[0] + "\n" + "\n".join(json.dumps(x) for x in [{"ev": "car", "num": "8", "car": "Toinen", "team": "T", "d": "M", "ir": 1}] + [{"ev": "lap", "_t": 1798740900 + 90 * k, "sn": 0, "num": "8", "lt": 80 + k / 9, "s": None, "pit": False, "d": "M", "n": k, "sl": k, "m": [2.0] * 40} for k in range(1, 7)])
        h0 = await pg.inner_text('#h'); await pg.set_input_files('#fi', {"name": "a_laps.jsonl", "mimeType": "text/plain", "buffer": two.encode()}); await pg.wait_for_timeout(600)
        h1 = await pg.inner_text('#h')
        check(not errs and "1 auto ajanut" in h0 and "Toinen" in h1 and "liian vähän kuskeja" in h1 and await pg.locator('#rt tbody tr').count() == 2, "Spekkaus: uusi malli tulee vertailuun itse, kilpailijataulukko", f"{h0} | {h1} {errs}")
        dv = await pg.evaluate("()=>{const L=[{ev:'session',_t:1000,sub:1,sn:0,tid:9,tl:4000,bounds:null},{ev:'car',num:'7',car:'A',d:'Tili',ir:3000},{ev:'drv',num:'7',d:'Eka',at:900},...[1,2,3,4].map(n=>({ev:'lap',_t:1000+n*100,num:'7',lt:100,n,d:'Tili'})),{ev:'drv',num:'7',d:'Toka',at:1230}];return Spek.parse(L.map(x=>JSON.stringify(x)).join('\\n')).laps.map(l=>[l.d,l.ir])}")
        check(dv == [['Eka', None], ['Eka', None], ['Toka', None], ['Toka', None]], "Spekkaus: kisan loki kuskeittain", str(dv))
        # RT24h-luokkalista: RacePalmin teksti sellaisenaan, nimien ääkköset ja numerot, suodatin
        await pg.evaluate("document.getElementById('ros').open=true")
        await pg.fill('#rosT', "PRO\n1 TIIMIÄ · AUTONUMEROT 1–99\n5\nTalli\nMUOKKAA →\nK · Jokü Muu\nALOITTELIJAT\n313\nToinen talli\nMUOKKAA →\nMatti Meikäläinen"); await pg.click('#rosS')
        lk = await pg.evaluate("()=>{const f=Spek.lookup(Spek.roster('Matti Meikäläinen; Aloittelija; #313 T\\nAntti-Jussi Kaskinen; pro-am'));return [f('Matti Meikalainen2')?.k,f('Antti-Jussi Kaskinen')?.k,f('Matti Muu')]}")
        await pg.select_option('#grp', 'Pro|Pro-Am'); await pg.wait_for_timeout(200)
        check(not errs and lk == ['Aloittelijat', 'Pro-Am', None] and await pg.locator('#rt tbody tr').count() == 1 and await pg.locator('#sd tbody tr').count() == 2 and "puuttuu: M" in await pg.inner_text('#grpn') and "#5 Talli" in await pg.inner_text('#rt'), "Spekkaus: RT24h-luokkalista ja suodatin", f"{lk} {await pg.inner_text('#grpn')} {errs}")
        links = [f for f in _gl.glob(os.path.join(ROOT, "**", "*.html"), recursive=True) if os.sep + "spek" + os.sep not in f and _re.search(r"spek/|[Ss]pekka", open(f, encoding="utf-8").read())]
        check(not links, "Spekkaus: ei linkkiä Sorsan sivuilla", str(links))
        await pg.close()
        await b.close()
    print(f"\n{len(FAILS)} virhettä" if FAILS else "\nKaikki testit OK")
    sys.exit(1 if FAILS else 0)


asyncio.run(main())
