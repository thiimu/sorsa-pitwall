"""Tekee demot IEC Round1 -kisan (Barcelona 6 h, 19.12.2026) Bridge-lokeista: kaksi tiimin Bridgeä ajetaan yhteistä
valekantaa vasten (tests/iec_replay.py), ja kanta tallennetaan siltä hetkeltä, kun #125 on ajanut STOP kierrosta.

  python3 tools/make_demo.py HENRY.jsonl VILLE.jsonl [STOP=178] [--ibt KANSIO ...]

--ibt: tiimin auton IBT-tiedostot (kisan sessio). Niistä lasketaan oman auton tasapaino osuuksittain (secb, kuten
Bridge 3.17 ajavalla koneella) Coachin Setup-näkymään. IBT:n lukuun tarvitaan pyirsdk (irsdk.IBT).

Tuottaa:
  demo/iec-barcelona.json     Pitwall, Driver ja Standings (Sorsa.demoState); aikaleimat suhteessa tilannehetkeen
  coach/iec_race_demo.json    Coach: kaikkien autojen kierrokset ja minisektorit kisan alusta tilannehetkeen

Lokit eivät ole repossa. Loki on 1 Hz, joten osuusajat ja nopeudet (Bridge 3.17: vx, vn, Vmax) ovat demossa likimääräisiä:
Vmax noin 2 km/h todellista pienempi, autojen järjestys pitää. Livenä Bridge laskee ne 10 Hz:n datasta (ero IBT:hen ~0,4 km/h)."""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
args = sys.argv[1:]
IBT_DIRS = args[args.index("--ibt") + 1:] if "--ibt" in args else []
args = args[:args.index("--ibt")] if "--ibt" in args else args
if len(args) < 2:
    sys.exit(__doc__)
sys.argv = [sys.argv[0]] + args
STOP = int(sys.argv[3]) if len(sys.argv) > 3 else 178
OWN = "125"

dump = os.path.join(tempfile.gettempdir(), f"sorsa_demo_{STOP}.json")
if not os.path.exists(dump):
    env = dict(os.environ, SORSA_STOP_LAP=str(STOP), SORSA_DUMP=dump)
    subprocess.run([sys.executable, os.path.join(ROOT, "tests", "iec_replay.py"), sys.argv[1], sys.argv[2]], env=env, check=True)
J = json.load(open(dump, encoding="utf-8"))
DB, T = J["db"], J["t"]


def rel(o, key=None):
    """Aikaleimat suhteessa tilannehetkeen: sekunnit (Bridge) ja millisekunnit (selaimen kirjaukset) erikseen."""
    if isinstance(o, dict):
        return {k: rel(v, k) for k, v in o.items()}
    if isinstance(o, list):
        return [rel(v) for v in o]
    if key == "ts" and isinstance(o, (int, float)):
        return round(o - T * 1000) if o > 1e12 else round(o - T, 1)
    return o


tpl = json.load(open(os.path.join(ROOT, "templates", "iec-barcelona.json"), encoding="utf-8"))
own = dict(tpl["cars"][OWN], drivers=["Henry Salmén", "Ville Iivanainen"])
keep = ["bridges", "temps", "session", "laps", "field", "pos", "cars", "stops", "pits", "pitsx", "pitsfuel", "pitin", "fstate", "drivers", "events"]
d = {k: rel(DB[k]) for k in keep if k in DB}
if isinstance(d.get("field"), dict) and isinstance(d["field"].get("cars"), dict):   # 3.17: autoittain → rows (demon muoto pysyy samana)
    d["field"] = {"ts": d["field"].get("ts"), "rows": sorted(d["field"]["cars"].values(), key=lambda r: r.get("pos") or 999)}
pf = DB.get("pitsfuel", {}).get(OWN, {})
fuel = lambda v: v.get("fuelAdded") if v.get("fuelAdded") is not None else (pf.get(f"l{v['lap']}") or {}).get("fuelAdded")
splash = min((v for v in DB.get("pits", {}).get(OWN, {}).values() if v.get("lap", 0) > 150 and (fuel(v) or 99) < 15), key=fuel, default=None)
if splash:   # kisassa tehty merkintä: varikko oli kiinni turva-auton aikana
    d["pitnote"] = {OWN: {f"l{splash['lap']}": {"t": "Emergency splash turva-auton takana, varikko kiinni", "ts": round(splash["ts"] - T, 1)}}}
laps = d["cars"][OWN]["laps"]
race_s = DB["session"]["len"] - DB["session"]["remain"]
d["_demo"] = {"name": "IEC Round1, Barcelona 6 h, 19.12.2026", "situation": f"tilanne {int(race_s // 3600)} h {int(race_s % 3600 // 60)} min kohdalla (#125 krs {laps})",
              "template": "iec-barcelona", "own": OWN, "cars": {OWN: own}}
out = os.path.join(ROOT, "demo", "iec-barcelona.json")
json.dump(d, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(out, os.path.getsize(out) // 1024, "kt")

# Coach: osuusajat minisektoreista Barcelonan sektorirajoilla (sama rata-asetus kuin harjoitusdemossa)
track = json.load(open(os.path.join(ROOT, "coach", "barcelona_demo.json"), encoding="utf-8"))["s"]["track"]
tid = str(DB["session"]["tid"])
b, tl = track[tid]["b"], track[tid]["tl"]


def splits(m):
    edges = [0.0]
    for i in range(len(m)):
        edges.append(min(tl, (i + 1) * 100.0))
    cum = [0.0]
    for v in m:
        cum.append(cum[-1] + v)

    def at(x):
        for i in range(1, len(edges)):
            if x <= edges[i]:
                f = (x - edges[i - 1]) / max(1e-6, edges[i] - edges[i - 1])
                return cum[i - 1] + f * (cum[i] - cum[i - 1])
        return cum[-1]
    s = [at(b[k + 1]) - at(b[k]) for k in range(len(b) - 1)]
    s.append(at(tl) - at(b[-1]) + at(b[0]))
    return [round(v, 3) for v in s]


sec = {}
sn = str(DB["session"]["sn"])
for num, L in DB["sec"][sn].items():
    o = {}
    for k, x in L.items():
        if not isinstance(x, dict):
            continue
        x = dict(x)
        if x.get("vc"):
            x.pop("vn", None)                        # mutkanopeudet korvaavat osuuksien pohjat (demon koko)
        m = x.get("m")
        if m and abs(sum(m) - (x.get("lt") or 0)) < 1.0:
            if not x.get("s"):
                x["s"] = splits(m)
            x["m"] = [round(v, 2) for v in m]
        else:
            x.pop("m", None)
        o[k] = x
    sec[num] = o
# Tasapaino osuuksittain IBT:stä (Bridge 3.17:n Sectors.own_lap samoilla rajoilla), vain kierrokset tilannehetkeen asti
secb, secu = {}, {}
if IBT_DIRS:
    import glob
    sys.path.insert(0, os.path.join(ROOT, "bridge"))
    import sorsa_bridge as sb
    if os.environ.get("IRSDK_PATH"):
        sys.path.insert(0, os.environ["IRSDK_PATH"])   # pyirsdk:n irsdk.py, jos ei asennettu
    import irsdk
    sb.log = lambda *a, **k: None
    SEC = sb.Sectors()
    SEC.reset(int(tid), tl)
    SEC.set_bounds(b, "demo")
    for p in sorted(sum((glob.glob(os.path.join(d, "*.ibt")) for d in IBT_DIRS), [])):
        ibt = irsdk.IBT(); ibt.open(p)
        sn_ = ibt.get_all("SessionNum")
        if not sn_ or int(DB["session"]["sn"]) not in set(sn_):
            continue
        A = {k: ibt.get_all(k) for k in ("SessionNum", "LapCompleted", "LapDistPct", "Speed", "SteeringWheelAngle", "YawRate", "IsOnTrack", "OnPitRoad")}
        laps_ = {}
        for k in range(0, len(sn_), 6):                     # 10 Hz kuten Bridge
            if A["SessionNum"][k] != int(DB["session"]["sn"]) or not A["IsOnTrack"][k]:
                continue
            laps_.setdefault(A["LapCompleted"][k] + 1, []).append(k)
        for n, ks in laps_.items():
            if n > STOP or len(ks) < 600 or any(A["OnPitRoad"][k] for k in ks):
                continue
            ps = [A["LapDistPct"][k] for k in ks]
            if min(ps) > 0.02 or max(ps) < 0.98:
                continue
            SEC.own = [(A["LapDistPct"][k], A["Speed"][k], A["SteeringWheelAngle"][k], A["YawRate"][k]) for k in ks]
            SEC.ownb = None
            u = SEC.own_lap(clean=True)
            if SEC.ownb:
                secb[f"l{n}"] = SEC.ownb
            if u:
                secu[f"l{n}"] = u
    print("tasapaino IBT:stä:", len(secb), "kierrosta")
cfg = {"name": "Demo: IEC Round1, Barcelona 6 h", "type": "online", "raceLen": tpl["raceLen"], "rules": tpl["rules"], "cars": {OWN: own}}
coach = {"d": {"session": d["session"], "field": d["field"], "config": cfg, "cars": d["cars"], "laps": d["laps"], "pits": d["pits"], "stops": d["stops"], "drivers": d["drivers"]},
         "s": {"track": track, "sec": {sn: sec}, "secsess": {sn: DB["secsess"][sn]},
               **({"secb": {sn: {OWN: secb}}, "secu": {sn: {OWN: secu}}} if secb else {})}}
out = os.path.join(ROOT, "coach", "iec_race_demo.json")
json.dump(coach, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(out, os.path.getsize(out) // 1024, "kt")
