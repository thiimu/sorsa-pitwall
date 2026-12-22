"""Harjoitusajojen kirjaus (Bridgen Runs) ja mittaus (core/sorsa-runs.js) iRacingin todellisella käytöksellä: kulumalukema päivittyy vain
varikkoruutuun tultaessa ja radalta poistuttaessa, EI renkaanvaihdossa, ja kierroslaskuri voi nollautua samassa näytteessä kuin ESC.
Ajo: 2 krs -> täysi pitti ja 4 rengasta -> 1 krs -> ESC. Oikeat arvot: kuluma 3 %/krs, tankkaus 2,5 l/s, rengas 5 s."""
import json, os, subprocess, sys, tempfile
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bridge"))
import sorsa_bridge as B

INFO = {"WeekendInfo": {"SubSessionID": 0, "TrackID": 252}, "DriverInfo": {"DriverCarIdx": 0, "DriverCarFuelMaxLtr": 110, "Drivers": [{"CarIdx": 0, "CarScreenName": "M", "CarNumber": "354", "UserName": "LAN"}]},
        "SessionInfo": {"Sessions": [{"SessionType": "Offline Testing"}]}}

def aja(lcreset, heti=False, bitit=True, istu=0, pyynto=False, a=3.0, b=2.0, alku=None, saasto=()):
    R, rows, st, c = B.Runs("RIG"), {}, dict(tyre=0.0, read=100.0, fuel=60.0, lc=-1, pct=.05), dict(t=0.0, now=1.8e9)
    def tick(on=True, stall=False, road=False, act=False, bits=0):
        c["t"] += 1; c["now"] += 1
        if pyynto and act: bits = 0x1F
        s = {"SessionTime": c["t"], "IsOnTrack": on, "PlayerCarInPitStall": stall, "OnPitRoad": road, "FuelLevel": st["fuel"], "LapCompleted": st["lc"], "LapDistPct": st["pct"], "SessionFlags": 0,
             "TrackWetness": 1, "PitstopActive": act, "PitSvFlags": bits}
        for k in B.CORNERS:
            for p in "LMR":
                s[f"{k}wear{p}"] = st["read"] / 100
        for x in R.step(s, INFO, 0, c["now"]):
            rows[x[0]] = json.loads(json.dumps(x[1]))
    def drive(laps, ulos, sis, s=()):
        n = int(laps * 492)
        for i in range(n):
            st["pct"] += 1 / 492
            if st["pct"] >= 1:
                st["pct"] -= 1; st["lc"] += 1
            st["fuel"] -= 15.7 / 492 * (0.9 if i // 492 in s else 1); st["tyre"] += 3 / 492
            tick(road=(i < 25 and ulos) or (laps - i / 492 < .05 and sis))
    tick(on=False, stall=True); tick(stall=True, road=True)
    if alku is not None:                                          # laskuri 0 -> -1 heti lähdössä
        st["lc"] = alku; tick(road=True); tick(road=True); st["lc"] = -1; st["pct"] = .06
    drive(a, True, True)
    st["read"] = 100 - st["tyre"]
    for i in range(38):
        if i < 18: st["fuel"] += 2.5
        if i == 20:
            st["tyre"] = 0.0
            if heti: st["read"] = 100.0
        tick(stall=True, road=True, act=True, bits=(0x1F if i < 23 else 0x1E if i < 28 else 0x1C if i < 33 else 0x18 if i < 37 else 0x10) if bitit else 0x10)
    for _ in range(istu): tick(stall=True, road=True)          # kuski istuu ruudussa huollon jälkeen
    drive(b, True, False, saasto); st["read"] = 100 - st["tyre"]
    if lcreset: st["lc"] = 0
    st["fuel"] = 0.0
    for _ in range(6): tick(on=False)
    return rows

JS = """const fs=require('fs');global.window=global;const med=a=>{a=a.slice().sort((x,y)=>x-y);const n=a.length;return n?(n%2?a[(n-1)/2]:(a[n/2-1]+a[n/2])/2):null};
global.Sorsa={med,mean:a=>a.reduce((x,y)=>x+y,0)/a.length};eval(fs.readFileSync(process.argv[1],'utf8'));const V=SorsaRuns.values({runs:JSON.parse(fs.readFileSync(process.argv[2]))},{rate:1.85});
console.log(JSON.stringify({rate:V.rate,tt:V.tt,loss:V.loss,wear:V.wear,fpl:V.fpl}))"""

def mittaa(rows):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(rows, f)
    o = subprocess.run(["node", "-e", JS, os.path.join(ROOT, "core", "sorsa-runs.js"), f.name], capture_output=True, text=True)
    assert not o.stderr, o.stderr[:800]
    return json.loads(o.stdout)

fail = []
def ok(nimi, ehto, x=""):
    print((" OK   " if ehto else " VIRHE ") + nimi, "" if ehto else x)
    if not ehto: fail.append(nimi)

for nimi, kw in (("lukema vanha vaihdon jälkeen", dict(lcreset=False)), ("laskuri nollautuu ESC:ssä", dict(lcreset=True)), ("lukema heti 100", dict(lcreset=True, heti=True)), ("10 min ruudussa", dict(lcreset=True, istu=600))):
    r = aja(**kw); q = sorted(r.values(), key=lambda x: x["st"]) if False else list(r.values()); V = mittaa(r)
    ok(nimi + ": kaksi ajoa, pitti ja ESC", [x["end"] for x in q] == ["pit", "esc"], [x["end"] for x in q])
    ok(nimi + ": 4 rengasta vaihdettu", q[0]["pit"]["ch"] == list(B.CORNERS), q[0]["pit"])
    ok(nimi + ": uudet renkaat 100 %, ikä 0", q[1]["w0"]["LF"] == 100.0 and q[1]["age0"]["LF"] == 0, q[1])
    ok(nimi + ": ESC:n kuluma tallessa", abs(q[1]["used"]["LF"] - 6) < 0.1, q[1].get("used"))
    ok(nimi + ": tankkaus 2,5 l/s", V.get("rate") and abs(V["rate"] - 2.5) < 0.1, V)
    ok(nimi + ": rengas 5 s", V.get("tt") and abs(V["tt"] - 5) < 0.5, V)
    ok(nimi + ": kuluma 3 %/krs", V.get("wear") and abs(V["wear"]["rate"][0] - 3) < 0.1, V)
r = list(aja(True, pyynto=True).values())
ok("pyydetty mutta tekemättä jäänyt vaihto ei kirjaudu", r[0]["pit"]["ch"] == [], r[0]["pit"])
r = list(aja(True, bitit=False).values())     # vaihdosta ei tietoa pitissä: selviää seuraavasta lukemasta
ok("vaihto ilman bittejä havaitaan ESC:n lukemasta", r[1].get("chg") == list(B.CORNERS) and abs(r[1]["used"]["LF"] - 6) < 0.1, r[1])
# sovittu GT3-ajo: 2 krs, pitti, 1 krs, ESC; laskuri käy lähdössä 0 -> -1
r = aja(True, a=2.0, b=1.99, alku=0); q = [x for x in r.values() if x]; V = mittaa(r)
ok("sovittu ajo: tankkaus, rengasaika ja kuluma", V.get("rate") and abs(V["rate"] - 2.5) < 0.1 and V.get("tt") and abs(V["tt"] - 5) < 0.5 and V.get("wear") and abs(V["wear"]["rate"][0] - 3) < 0.15, (V, q))
ok("sovittu ajo: ensimmäisen ajon kuluma tallessa", any(abs(x.get("used", {}).get("LF", 0) - 6) < 0.3 and x["end"] == "pit" for x in q), q)
r = aja(True, a=3.0, b=5.0, saasto=(2, 4)); V = mittaa(r)
ok("säästökierrokset eivät pienennä tavallista kulutusta", V.get("fpl") and abs(V["fpl"] - 15.7) < 0.1, V)
print("AJOT", "OK" if not fail else f"{len(fail)} VIRHETTÄ")
sys.exit(1 if fail else 0)
