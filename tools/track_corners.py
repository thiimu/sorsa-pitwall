"""Radan mutkataulukko IBT:stä: core/tracks/{TrackID}.json saa kentän "corners", jota sekä Bridge (mutkanopeudet ja
tasapaino mutkittain) että Coach (nimet T1…, Setup-näkymä) käyttävät. Numerot pysyvät samoina kisasta toiseen.

  IRSDK_PATH=… python3 tools/track_corners.py TRACKID tiedosto.ibt [tiedosto2.ibt …]

Jos radalla on jo mutkat (esim. viralliset numerot), niiden paikat ja numerot säilyvät ja vain viitenopeus ja luokka
lasketaan uudelleen. Muuten mutkat tunnistetaan nopeuskäyrästä: jarrutusmutkat (nopeus putoaa ≥ 8 km/h) ja nopeat
mutkat ilman jarrutusta (sivukiihtyvyys ≥ 20 m/s² vähintään 60 m), numerot ajojärjestyksessä maaliviivasta.
Luokka: viitenopeuden kolmannekset (nopea / keski / hidas) viiden nopeimman puhtaan kierroksen mediaanista."""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.environ.get("IRSDK_PATH"):
    sys.path.insert(0, os.environ["IRSDK_PATH"])
import irsdk  # noqa: E402  (pyirsdk)
import numpy as np  # noqa: E402

if len(sys.argv) < 3:
    sys.exit(__doc__)
tid, files = int(sys.argv[1]), sys.argv[2:]
path = os.path.join(ROOT, "core", "tracks", f"{tid}.json")
T = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"tid": tid}
TL = float(T.get("len") or 0)

laps = []          # (aika, pct[], km/h[], lat[])
for f in files:
    i = irsdk.IBT(); i.open(f)
    A = {k: np.array(i.get_all(k)) for k in ("LapDistPct", "Speed", "LapCompleted", "OnPitRoad", "LatAccel", "SessionTime", "IsOnTrack")}
    for L in sorted(set(A["LapCompleted"].tolist())):
        idx = np.where((A["LapCompleted"] == L) & (A["IsOnTrack"] > 0))[0]
        if len(idx) < 600 or A["OnPitRoad"][idx].any():
            continue
        p = A["LapDistPct"][idx]
        if p[0] > 0.02 or p[-1] < 0.98:
            continue
        laps.append((A["SessionTime"][idx[-1]] - A["SessionTime"][idx[0]], p, A["Speed"][idx] * 3.6, np.abs(A["LatAccel"][idx])))
if not laps:
    sys.exit("Ei puhtaita kierroksia.")
if not TL:                                                   # radan pituus IBT:n sessiotiedoista (TrackLength "25.18 km")
    import mmap, re
    with open(files[0], "rb") as fh:
        h = irsdk.IBT(); h.open(files[0]); hd = h._header
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        y = mm[hd.session_info_offset:hd.session_info_offset + hd.session_info_len].decode("cp1252", "replace")
    m = re.search(r"TrackLength:\s*([\d.]+)\s*km", y)
    if m:
        TL = float(m.group(1)) * 1000
        T["len"] = round(TL, 1)
laps.sort(key=lambda x: x[0])
best = laps[:5]
if not TL:
    sys.exit("Radan pituus puuttuu (core/tracks/{tid}.json: len).")
grid = np.arange(0, 1, 5 / TL)                              # 5 m välein


def prof(lap):
    t, p, v, la = lap
    o = np.argsort(p)
    return np.interp(grid, p[o], v[o]), np.interp(grid, p[o], la[o])


P = [prof(x) for x in best]
V = np.median([x[0] for x in P], axis=0)
LA = np.median([x[1] for x in P], axis=0)
Vs = np.convolve(V, np.ones(9) / 9, mode="same")

corners = T.get("corners")
if corners:
    C = [(c["p"], c["n"]) for c in corners]
else:
    mins = []
    for k in range(5, len(Vs) - 5):
        if Vs[k] <= Vs[k - 1] and Vs[k] < Vs[k + 1]:
            w = int(800 / 5)
            if Vs[max(0, k - w):k].max() - Vs[k] >= 8 and Vs[k:k + w].max() - Vs[k] >= 4:
                mins.append(k)
    M = []
    for k in mins:
        if M and (k - M[-1]) * 5 < 120:
            if Vs[k] < Vs[M[-1]]:
                M[-1] = k
        else:
            M.append(k)
    LAs = np.convolve(LA, np.ones(7) / 7, mode="same")
    F, k = [], 0
    while k < len(LAs):
        if LAs[k] >= 20:
            j = k
            while j < len(LAs) and LAs[j] >= 20:
                j += 1
            if (j - k) * 5 >= 60:
                c = k + int(np.argmax(LAs[k:j]))
                if all(abs(c - m) * 5 >= 200 for m in M + F):
                    F.append(c)
            k = j
        else:
            k += 1
    C = [(round(float(grid[k]), 4), n) for n, k in enumerate(sorted(M + F), 1)]

# viitenopeus: alin nopeus mutkan ikkunassa (±100 m tai puolet matkasta naapurimutkaan)
ps = [p for p, _ in C]
out = []
for j, (p, n) in enumerate(C):
    gap = min(((p - ps[j - 1]) % 1.0) if len(ps) > 1 else 1, ((ps[(j + 1) % len(ps)] - p) % 1.0) if len(ps) > 1 else 1)
    h = min(100 / TL, gap / 2)
    d = np.abs(((grid - p + 0.5) % 1.0) - 0.5)
    out.append({"n": n, "p": round(p, 4), "v": round(float(Vs[d <= h].min()), 1)})
vs = sorted(c["v"] for c in out)
lo, hi = vs[len(vs) // 3], vs[(2 * len(vs)) // 3]
for c in out:
    c["t"] = "hidas" if c["v"] < lo else "nopea" if c["v"] >= hi else "keski"
T["corners"] = out
T["cornersSrc"] = f"{os.path.basename(files[0])} ({len(best)} nopeinta puhdasta kierrosta)"
json.dump(T, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(f"{path}: {len(out)} mutkaa")
for c in out:
    print(f"  T{c['n']:<3} {c['p']:.4f}  {c['v']:6.1f} km/h  {c['t']}")
