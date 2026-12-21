"""Regressiotesti IEC Round1 -kisan (19.12.2026) Bridge-lokeista: kaksi tiimin Bridgeä (Henry koko kisa, Ville kävi kesken
kisan Offline Testingissä) ajetaan yhtä aikaa yhteistä valekantaa vasten, kuten kisassa. Tarkistaa 3.16:n korjaukset:
osuusajat eivät tyhjene, kuskinvaihdot oikein (ei "kierros 0" -merkintöjä), oman auton pitit ja kentän pittimäärät.

Lokit eivät ole repossa (koko ja yksityisyys). Ajo:  python3 tests/iec_replay.py HENRY_LOKI.jsonl VILLE_LOKI.jsonl
Ilman lokeja testi ohitetaan.
Demon teko (tools/make_demo.py): ympäristömuuttujat SORSA_STOP_LAP (pysäytä, kun #125 on ajanut N kierrosta) ja SORSA_DUMP
(tallenna valekanta JSON-tiedostoon tarkistusten sijaan)."""
import sys, os, json, glob, time as _time, statistics, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bridge"))
import sorsa_bridge as sb

if len(sys.argv) < 3 or not all(os.path.exists(p) for p in sys.argv[1:3]):
    print("IEC-lokit puuttuvat: ohitetaan.")
    sys.exit(0)

T = [0.0]


class FakeTime:
    def __getattr__(self, n):
        return getattr(_time, n)

    def time(self):
        return T[0]

    monotonic = time


sb.time = FakeTime()
sb.MONO0 = 0.0
sb.DB_URL = "http://127.0.0.1:9"
sb.log = lambda m: LOG.append((round(T[0]), m))
LOG = []
DB = {}


def dget(path):
    cur = DB
    for k in [x for x in path.split("/") if x]:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def dput(path, data):
    ks = [x for x in path.split("/") if x]
    cur = DB
    for k in ks[:-1]:
        if not isinstance(cur.get(k), dict):
            cur[k] = {}
        cur = cur[k]
    if data is None:
        cur.pop(ks[-1], None)
    else:
        cur[ks[-1]] = json.loads(json.dumps(data, default=str))


def dset(path, v):
    """Kuten Firebase: taulukon indeksi (rows/3/prog) käy polusta."""
    ks = [x for x in path.split("/") if x]
    cur = DB
    for k in ks[:-1]:
        if isinstance(cur, list) and k.isdigit() and int(k) < len(cur):
            cur = cur[int(k)]
            continue
        if not isinstance(cur.get(k), (dict, list)):
            cur[k] = {}
        cur = cur[k]
    k = ks[-1]
    if isinstance(cur, list) and k.isdigit() and int(k) < len(cur):
        cur[int(k)] = v
    elif v is None:
        cur.pop(k, None)
    else:
        cur[k] = json.loads(json.dumps(v, default=str))


T0s = []
BW = {"d": 0, "p": 0, "s": 0, "full": 0, "fieldmismatch": 0, "fieldchecks": 0}   # kaista: mitä kuuntelija lataa (3.17)
SPLIT = ("sec", "secu", "secsess", "secmeta", "track")


def bw(path, data):
    n = len(json.dumps(data, default=str, separators=(",", ":"))) + 45      # + SSE-kehys
    if path.startswith("pub:") or path.startswith("live/"):
        return
    BW["p" if path.startswith("p:") else "s" if path.split("/")[0] in SPLIT else "d"] += n


class P(sb.Pusher):
    def put(self, path, data):
        bw(path, data)
        if not path.startswith("pub:") and not path.startswith("live/"):
            dput(path, data)

    def patch(self, path, upd):     # 3.17: kenttä muutoksina
        bw(path, upd)
        if not path.startswith("pub:"):
            for k, v in upd.items():
                dset(path + "/" + k, v)

    def put_field(self, rows, now):  # tarkistus: muutoksista koottu kenttä = Bridgen koko kenttä (kun sama Bridge kirjoitti edellisen)
        super().put_field(rows, now)
        if BW.get("lastw") not in (None, self.machine):
            BW["lastw"] = self.machine
            return
        BW["lastw"] = self.machine
        BW["fieldchecks"] += 1
        nn = lambda rs: sorted(({k: v for k, v in (r or {}).items() if v is not None} for r in (rs or {}).values()), key=lambda r: r.get("pos") or 999)
        got, want = nn((dget("field") or {}).get("cars")), nn(self.fbase)
        if got != want:
            BW["fieldmismatch"] += 1
            if BW["fieldmismatch"] <= 3:
                G = {r.get("num"): r for r in got}; Wn = {r.get("num"): r for r in want}
                bad = [(n, {k: (G[n].get(k), Wn[n].get(k)) for k in set(G[n]) | set(Wn[n]) if G[n].get(k) != Wn[n].get(k)}) for n in Wn if n in G and G[n] != Wn[n]][:3]
                print("  kenttäero:", self.machine, len(got), len(want), bad)

    def fetch(self, path, every):
        if self.due("f:" + path, every):     # sama väli kuin oikeassa Bridgessä ja kopio, ei sama olio (3.20: vanhan session tila voi tulla haussa)
            v = dget(path)
            self.cache[path] = None if v is None else json.loads(json.dumps(v))
        return self.cache.get(path)

    def get(self, path):
        return dget(path)

    read = get

    def bg(self, fn):
        fn()


class Src:
    name = "iec"

    def __init__(self):
        self.row, self.inf = {}, {}

    def ok(self):
        return True

    def freeze(self):
        pass

    def get(self, k, d=None):
        v = self.row.get(k)
        return d if v is None else v

    def info(self):
        return self.inf


def load(path):
    rows = [json.loads(l) for l in open(path, encoding="utf-8")]
    base = path[:-len(".jsonl")]
    files = sorted(glob.glob(glob.escape(base) + "_session_*.json"), key=lambda f: int(re.findall(r"_session_(\d+)", f)[0]))
    race = json.load(open(files[-1], encoding="utf-8"))
    first = {d["CarIdx"]: d["UserName"] for d in json.load(open(files[0], encoding="utf-8"))["DriverInfo"]["Drivers"]}
    sub = race["WeekendInfo"]["SubSessionID"]
    other = None
    lo, hi = 0, len(files) - 1                     # etsi muu sessio (Offline Testing) puolitushaulla viimeisistä tiedostoista
    for f in files[::max(1, len(files) // 400)]:
        w = json.load(open(f, encoding="utf-8"))
        if w["WeekendInfo"].get("SubSessionID") != sub:
            other = w
            break
    ev = [json.loads(l) for l in open(base + "_events.jsonl", encoding="utf-8")]
    names = [(e["_t"], e["car"], e["driver"]) for e in ev if e.get("ev") == "driver"]
    sess = [(e["_t"], e.get("type")) for e in ev if e.get("ev") == "session"]
    off = statistics.median(r["_t"] - r["SessionTime"] for r in rows if r.get("SessionNum") == 3)
    return dict(rows=rows, race=race, other=other, names=names, sess=sess, off=off, first=first)


H, V = load(sys.argv[1]), load(sys.argv[2])
shift = V["off"] - H["off"]                          # koneiden kellojen ero (DARKGLASS ~40 s jäljessä)
print(f"kellojen ero {shift:.1f} s")
H["shift"], V["shift"] = shift, 0.0
for X, m in ((H, "DARKGLASS"), (V, "VILLE")):
    X["p"] = P("iec-test", 10, 2)
    X["p"].machine = m
    X["src"], X["tr"], X["field"], X["k"], X["ni"], X["si"], X["cur_names"], X["stype"] = Src(), sb.Tracker(), sb.Field(), 0, 0, 0, dict(X["first"]), None

dput("config/cars", {"125": {"crew": "HAVU"}})
dput("track/349", json.load(open(os.path.join(ROOT, "coach", "barcelona_demo.json"), encoding="utf-8"))["s"]["track"]["349"])   # osuusrajat (kisassa ajava Bridge tunnisti ne)
dput("config/type", "online")
ev = sorted([(r["_t"] + X["shift"], i, X) for X in (H, V) for i, r in enumerate(X["rows"])], key=lambda e: e[0])
t0 = _time.time()
STOP = int(os.environ.get("SORSA_STOP_LAP") or 0)
for k, (t, i, X) in enumerate(ev):
    T[0] = t
    if not T0s:
        T0s.append(t)
    r = X["rows"][i]
    while X["si"] < len(X["sess"]) and X["sess"][X["si"]][0] + X["shift"] <= t:
        X["stype"] = X["sess"][X["si"]][1]
        X["si"] += 1
    while X["ni"] < len(X["names"]) and X["names"][X["ni"]][0] + X["shift"] <= t:
        _, car, nm = X["names"][X["ni"]]
        X["cur_names"][car] = nm
        X["ni"] += 1
    base = X["other"] if (X["stype"] == "Offline Testing" and X["other"]) else X["race"]
    inf = dict(base)
    if base is X["race"]:
        di = dict(inf["DriverInfo"])
        di["Drivers"] = [dict(d, UserName=X["cur_names"].get(d["CarIdx"], d["UserName"])) for d in di["Drivers"]]
        inf["DriverInfo"] = di
    X["src"].row, X["src"].inf = r, inf
    X["k"] += 1
    try:
        sb.build_payload(X["src"], X["tr"], X["k"], X["field"], None, X["p"])
    except Exception as e:
        print("virhe", round(t), e)
        raise
    if STOP and (dget("cars/125") or {}).get("laps", 0) >= STOP:
        break
    if k % 10000 == 0:
        print(f"  {k}/{len(ev)} {(_time.time() - t0):.0f} s")

if os.environ.get("SORSA_DUMP"):
    json.dump({"db": DB, "t": T[0]}, open(os.environ["SORSA_DUMP"], "w", encoding="utf-8"))
    print("tallennettu", os.environ["SORSA_DUMP"], "aika", T[0])
    sys.exit(0)
ok = True


def check(c, name, info=""):
    global ok
    ok &= bool(c)
    print(("OK   " if c else "FAIL ") + name + (f"  ({info})" if info else ""))


sec = (dget("sec") or {}).get("3", {}).get("125", {})
laps = sorted(int(k[1:]) for k in sec)
check(laps and laps[0] <= 2 and len(laps) > 190, "osuusajat koko kisalta (ei tyhjennystä Offline Testingissä)", f"{laps[:1]}..{laps[-1:]} n={len(laps)}")
sw = dget("drivers/125/swaps") or {}
swl = sorted((v["lap"], v["name"]) for v in (sw.values() if isinstance(sw, dict) else sw) if isinstance(v, dict))
check(not any(l == 0 and n.startswith("Ville") for l, n in swl), "ei väärää 'Ville kierros 0' -merkintää", str(swl))
seq = [n.split()[0] for l, n in swl]
check(seq[:1] == ["Henry"] and [n for i, n in enumerate(seq) if i == 0 or n != seq[i - 1]] == ["Henry", "Ville", "Henry", "Ville"], "kuskikierto Henry, Ville, Henry, Ville", str(swl))
pits = dget("pits/125") or {}
pl = sorted(v["lap"] for v in pits.values())
check(len(pl) >= 8 and any(57 <= l <= 60 for l in pl) and any(111 <= l <= 114 for l in pl), "oman auton pitit myös kuskinvaihdoissa", str(pl))
pf = dget("pitsfuel/125") or {}
fuel = {v["lap"]: (v.get("fuelAdded") if v.get("fuelAdded") is not None else (pf.get("l%d" % v["lap"]) or {}).get("fuelAdded")) for v in pits.values()}
print("  113/169:", {k: {kk: pits[k].get(kk) for kk in ("stintStart", "stintLaps", "by", "fuelAdded")} for k in ("l113", "l169", "l59") if k in pits})
print("  pittiloki:", [(t, m) for t, m in LOG if "Pitti kirjattu" in m][:20])
print("  pitit:", {k: (pits["l%d" % k].get("stintLaps"), fuel[k]) for k in sorted(fuel)})
check(sum(1 for v in fuel.values() if v is not None) >= 7, "tankkaus tiedossa myös kuskinvaihdoissa", str(fuel))
# 3.17: nopeudet kaikille autoille (vx/vn) ja luokkien huiput järkeviä (1 Hz lokista karkeita)
sec3 = (DB.get("sec") or {}).get("3") or {}
cls_of = {str(d["CarNumber"]): d.get("CarClassShortName") for d in H["race"]["DriverInfo"]["Drivers"]}
vmx = {}
for num, L in sec3.items():
    vs = [max(v for v in x["vx"] if v is not None) for x in L.values() if isinstance(x, dict) and x.get("vx") and not x.get("pit")]
    if len(vs) >= 20:
        vmx.setdefault(cls_of.get(num), []).append(statistics.median(vs))
cv = {c: round(statistics.median(v), 1) for c, v in vmx.items() if c}
vcn = [len(x["vc"]) for L in sec3.values() for x in L.values() if isinstance(x, dict) and x.get("vc")]
check(len(vcn) > 5000 and statistics.median(vcn) >= 12, "mutkanopeudet ratataulukon mutkista kaikille autoille (vc)", f"{len(vcn)} kierrosta, mutkia mediaani {statistics.median(vcn) if vcn else 0}")
check(len(sum(vmx.values(), [])) >= 40 and 290 < cv.get("HY", 0) < 320 and 262 < cv.get("P2", 0) < 285 and 245 < cv.get("GT3", 0) < 270,
      "nopeudet kaikille autoille (Vmax luokittain)", f"{len(sum(vmx.values(), []))} autoa, {cv}")
hrs = max(1e-6, (T[0] - T0s[0]) / 3600)
check(BW["d"] / 1e6 / hrs < 4.0, "kaista: Pitwallin päästriimi alle 4 Mt/h (3.16: 8,9 Mt/h)", f'{BW["d"] / 1e6 / hrs:.2f} Mt/h, kartta p/ {BW["p"] / 1e6 / hrs:.2f} Mt/h, Coach s/ {BW["s"] / 1e6 / hrs:.2f} Mt/h')
check(BW["fieldchecks"] > 100 and BW["fieldmismatch"] == 0, "kenttä muutoksina = sama kenttä kuin kokonaisena", f'{BW["fieldchecks"]} tarkistusta, {BW["fieldmismatch"]} eroa')
fst = (DB.get("p:fstate") or dget("fstate") or {}).get("125", {})   # 3.17: p/fstate (sivut eivät lataa)
FR = {str(r.get("num")): r for r in ((dget("field") or {}).get("cars") or {}).values()}
want = {"125": 9, "130": 11, "178": 11, "274": 11, "288": 7}   # laskettu suoraan kisan session lokista yhdellä kenttäseurannalla
gotp = {n: (FR.get(n) or {}).get("pits") for n in want}
check(gotp == want and fst.get("pits") == 9, "kentän pittimäärä (harjoituksen pitit eivät siirry kisaan)", f"{gotp}")
# 3.18: pit loss ei saa olla mahdoton (turva-auto: IEC:n pitit kierroksilla ~30 ja ~161 tehtiin turva-auton aikana)
ST = [x for so in (dget("stops") or {}).values() for x in (so or {}).values() if isinstance(x, dict)]
bad = [x for x in ST if x.get("loss") is not None and x.get("pitroad") and x.get("stall") is not None and x["loss"] > x["pitroad"] - x["stall"] + 15]
nsc = sum(1 for x in ST if x.get("sc"))
check(len(ST) > 100 and not bad and nsc >= 20, "pit loss: turva-auton aikaiset pitit merkitty eikä mahdottomia arvoja", f"{len(ST)} pysähdystä, {nsc} turva-auton aikana, mahdottomia {len(bad)}")
pas = [m for t, m in LOG if "Ei lähetetä" in m and "odotetaan" not in m]
check(pas, "Offline Testing: Bridge lakkasi lähettämästä", pas[:1])
print("Kaikki IEC-testit OK" if ok else "IEC-testeissä virheitä")
sys.exit(0 if ok else 1)
