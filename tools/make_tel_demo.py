"""Coachin kierrosvertailun demo IBT-tiedostoista (Bridge 3.18 -muoto, p/tel).

python3 tools/make_tel_demo.py ULOS.json NUM MAXLAP "Kuski A=/polku/kansio tai tiedosto1,tiedosto2" "Kuski B=/polku" [--hz 10]
Jokaiselle kuskille paras kierros ja viimeisin kierros (enintään MAXLAP). --hz 10 jäljittelee Bridgeä (10 Hz näytteet),
lisäksi tulostetaan ero 60 Hz:n jälkeen (tarkkuus)."""
import glob, json, os, re, sys, importlib.util
sys.path.insert(0, os.environ.get("IRSDK_PATH", "/home/claude/seb/tools"))
import irsdk  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sb", os.path.join(HERE, "..", "bridge", "sorsa_bridge.py"))
sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(sb)


def laps_of(path):
    """Kierrokset maaliviivasta maaliviivaan (pct kääntyy), kuten Bridge. Kierrosaika iRacingin LapLastLapTime-arvosta."""
    ib = irsdk.IBT(); ib.open(path)
    g = {k: ib.get_all(k) for k in ("Lap", "LapDistPct", "SessionTime", "Speed", "Throttle", "Brake", "SteeringWheelAngle", "Gear", "OnPitRoad", "LapLastLapTime")}
    raw = open(path, "rb").read(400000).decode("latin-1")
    m = re.search(r"TrackLength:\s*([\d.]+)\s*km", raw)
    tl = float(m.group(1)) * 1000 if m else None
    N, P = len(g["Lap"]), g["LapDistPct"]
    wraps = [i for i in range(1, N) if P[i - 1] > 0.9 and P[i] < 0.1]
    out = []
    for a, b in zip(wraps, wraps[1:]):
        lt = g["LapLastLapTime"][min(N - 1, b + 120)]          # päivittyy hetken viiveellä
        if any(g["OnPitRoad"][a:b]) or not lt or lt < 30:
            continue
        smp = [(P[i], g["SessionTime"][i], g["Speed"][i], g["Throttle"][i], g["Brake"][i], g["SteeringWheelAngle"][i], g["Gear"][i]) for i in range(a, b + 1)]
        out.append((g["Lap"][(a + b) // 2], lt, smp))
    return out, tl


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    hz = 10
    if "--hz" in sys.argv:
        hz = int(sys.argv[sys.argv.index("--hz") + 1]); a = [x for x in a if x != str(hz)]
    outp, num, maxlap, specs = a[0], a[1], int(a[2]), a[3:]
    res, step = {}, max(1, round(60 / hz))
    for sp in specs:
        name, d = sp.split("=", 1)
        laps, tl = [], None
        for f in [x for part in d.split(",") for x in (sorted(glob.glob(os.path.join(part, "*.ibt"))) if os.path.isdir(part) else [part])]:
            L, t = laps_of(f)
            laps += [x for x in L if 1 < x[0] <= maxlap]; tl = tl or t
        good = [x for x in laps if len(x[2]) > 0.9 * x[1] * 60]
        best = min(good, key=lambda x: x[1])
        last = max([x for x in good if x[1] <= 1.07 * best[1]], key=lambda x: x[0])   # viimeisin normaali kierros (ei turva-auto)
        key = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
        res[key] = {}
        for kind, (n, lt, smp) in (("best", best), ("last", last)):
            tr = sb.lap_trace(smp[::step], tl)
            full = sb.lap_trace(smp, tl)
            dv = max(abs(p - q) for p, q in zip(tr["v"], full["v"]))
            dt = abs(tr["t"][-1] - full["t"][-1])
            tr.update({"n": n, "lt": round(lt, 3), "d": name, "ts": 0})
            res[key][kind] = tr
            print(f"{name} {kind}: krs {n} {lt:.3f} s, {len(tr['v'])} pistettä, loppuaika {tr['t'][-1]:.2f} s; {hz} Hz vs 60 Hz: nopeus max ero {dv:.1f} km/h, aika {dt:.2f} s")
    json.dump({num: res}, open(outp, "w"), separators=(",", ":"))
    print(outp, os.path.getsize(outp) // 1024, "kt")


main()
