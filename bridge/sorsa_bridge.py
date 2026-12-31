"""Sorsa Bridge (v3.6): iRacing-silta Bensalaskurille ja Sorsa Pitwallille.

Lukee iRacingin live-datan ja avaa Bensalaskurin osoitteeseen http://localhost:8765,
jossa laskuri saa live-arvot automaattisesti.

Asennus kerran:  pip install pyirsdk
Käyttö:          python sorsa_bridge.py
Testi ilman iRacingia:  python sorsa_bridge.py --replay tiedosto.ibt --speed 20
Lopetus:         Ctrl+C
"""
import argparse
import base64
import hashlib
import json
import math
import mmap
import os
import queue
import re
import socket
import statistics
import struct
import sys
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765
if getattr(sys, "frozen", False):          # exe: lokit ja asetukset exen viereen
    HERE = os.path.dirname(os.path.abspath(sys.executable))
    BUNDLE = getattr(sys, "_MEIPASS", HERE)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
    BUNDLE = HERE
# Koneen kellon korjaus palvelimen kelloon: kaikki Pitwalliin menevät aikaleimat ovat samassa ajassa,
# vaikka rigin Windows-kello olisi pielessä (muuten kaksi Bridgeä luulee toisiaan hiljenneiksi ja data hyppii).
CLOCK = {"off": 0.0, "ok": False}
MONO0 = time.time() - time.monotonic()


def tick():
    """Koneen aika (s), joka ei hyppää, vaikka Windowsin kelloa siirretään kesken ajon (3.20). Kaikki välit lasketaan tästä."""
    return MONO0 + time.monotonic()


def wall():
    """Palvelimen aika (s), kun kello on synkronoitu; muuten koneen oma kello."""
    return tick() + CLOCK["off"]


BADKEY = re.compile(r"[.$#\[\]/\x00-\x1f\x7f]")


def fbsafe(o, top=False):
    """Firebase ei hyväksy avaimessa merkkejä . $ # [ ] / eikä arvoa NaN: ne korvataan ennen lähetystä (kuskin nimi, esim.
    "Lucas U. Müller", avaimena esti ennen koko jonon lähtemisen). top: PATCHin ylimmän tason avaimissa / on polku."""
    if isinstance(o, dict):
        return {("/".join(BADKEY.sub("_", x) or "_" for x in str(k).split("/")) if top else BADKEY.sub("_", str(k)) or "_"): fbsafe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [fbsafe(v) for v in o]
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


class HttpError(Exception):
    def __init__(self, code, body=b""):
        super().__init__(f"HTTP {code} {body[:120].decode('utf-8', 'replace')}")
        self.code = code


_HTTP = threading.local()
NET = {"rx": 0, "t0": time.monotonic()}      # 3.22: tämän Bridgen ladattu data (tavua, arvio: vastaukset, otsikot ja yhteyden avaukset)


def http(method, url, body=None, timeout=8):
    """Pyyntö Firebaseen samalla avoimella yhteydellä (säiettä kohden). Ennen jokainen pyyntö avasi uuden TLS-yhteyden
    (noin 3,5 kt latausta), mikä oli kolmella Bridgellä yli 1 Gt vuorokaudessa ilmaisen tason 10 Gt:n kuukausirajasta."""
    import http.client, urllib.request
    from urllib.parse import urlsplit, quote
    u = urlsplit(url)
    path = quote(u.path, safe="/:%") + ("?" + u.query if u.query else "")
    hdr = {"Content-Type": "application/json"} if body is not None else {}
    if urllib.request.getproxies().get(u.scheme):              # välityspalvelin: urllib osaa sen
        req = urllib.request.Request(f"{u.scheme}://{u.netloc}{path}", data=body, method=method, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise HttpError(e.code, e.read() or b"")
    for attempt in (0, 1):
        c = getattr(_HTTP, "c", None)
        fresh = c is None or _HTTP.host != (u.scheme, u.netloc)
        if fresh:
            if c is not None:
                c.close()
            c = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=timeout)
            _HTTP.c, _HTTP.host = c, (u.scheme, u.netloc)
        try:
            c.request(method, path, body=body, headers=hdr)
            r = c.getresponse()
            data = r.read()
            NET["rx"] += len(data) + 350 + (3500 if fresh else 0)
        except (http.client.HTTPException, OSError):
            c.close()
            _HTTP.c = None
            if fresh or attempt:
                raise
            continue                                           # palvelin oli sulkenut joutilaan yhteyden: uusi yhteys
        if r.status >= 300:
            raise HttpError(r.status, data)
        return data


DB_URL = os.environ.get("SORSA_DB", "https://sorsa-pitwall-default-rtdb.europe-west1.firebasedatabase.app")   # SORSA_DB vain testaukseen
CONFIG_FILE = os.path.join(HERE, "sorsa_bridge_asetukset.json")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
CAUTION = 0x4000 | 0x8000
LOSS_SLACK = 15     # pit loss voi olla enintään varikkotien ajoaika + 15 s (muuten pitti tehtiin turva-auton aikana)
CORNERS = ("LF", "RF", "LR", "RR")   # PitSvFlags-bitit 0x01, 0x02, 0x04, 0x08

try:
    import irsdk
except ImportError:
    irsdk = None


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# ---------------------------------------------------------------- lähteet
class LiveSource:
    name = "live"

    def __init__(self):
        self.ir = irsdk.IRSDK()
        self._info_upd = None
        self._info = {}

    def ok(self):
        ir = self.ir
        if not (ir.is_initialized and ir.is_connected):
            if ir.is_initialized:
                ir.shutdown()
            ir.startup()
        return bool(ir.is_initialized and ir.is_connected)

    def freeze(self):
        self.ir.freeze_var_buffer_latest()

    def get(self, k, d=None):
        try:
            v = self.ir[k]
            return d if v is None else v
        except Exception:
            return d

    def info(self):
        upd = self.ir._header.session_info_update
        if upd != self._info_upd:
            self._info_upd = upd
            self._info = {}
            for key in ("WeekendInfo", "SessionInfo", "DriverInfo", "CarSetup"):
                try:
                    self._info[key] = self.ir[key] or {}
                except Exception:
                    self._info[key] = {}
        return self._info


class ReplaySource:
    """Toistaa .ibt-tiedostoa kuin live-dataa (testausta varten)."""
    name = "replay"

    def __init__(self, path, speed, loop=True, start_s=0):
        import yaml
        self.ibt = irsdk.IBT()
        self.ibt.open(path)
        self.n = self.ibt._disk_header.session_record_count
        self.rate = self.ibt._header.tick_rate or 60
        self.speed = speed
        self.loop = loop                        # lähettäessä ei aloiteta alusta, ettei kisan data mene sekaisin
        self.start = int(max(0, start_s) * self.rate)
        self.t0 = time.time()
        self.i = 0
        self.done = False
        self.names = set(self.ibt.var_headers_names)
        with open(path, "rb") as f:
            mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            h = self.ibt._header
            raw = mm[h.session_info_offset:h.session_info_offset + h.session_info_len].rstrip(b"\x00").decode("cp1252", "replace")
        self._info = yaml.load(raw.replace("\t", "  "), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) or {}

    def ok(self):
        return True

    def freeze(self):
        self.i = min(self.n - 1, self.start + int((time.time() - self.t0) * self.rate * self.speed))
        if self.i >= self.n - 1:
            if self.loop:
                self.t0, self.start = time.time(), 0  # aloita alusta
            elif not self.done:
                self.done = True
                print(" Toisto päättyi. Data jää kisaan; sulje ikkuna.", flush=True)

    def get(self, k, d=None):
        if k not in self.names:
            return d
        try:
            v = self.ibt.get(self.i, k)
            return d if v is None else v
        except Exception:
            return d

    def info(self):
        return self._info


class LogSource:
    """Toistaa Bridgen omaa lokia (lokit/*.jsonl). Lokissa on koko kenttä 1 kerta sekunnissa, joten
    Pitwall, Standings, Coach ja kuskinäkymä saavat saman datan kuin kisassa. IBT:ssä on vain oma auto."""
    name = "replay"

    def __init__(self, path, speed, loop=True, start_s=0):
        import glob
        self.f = open(path, encoding="utf-8")
        base = path[:-len(".jsonl")]
        ss = sorted(glob.glob(glob.escape(base) + "_session_*.json"))
        self._info = json.load(open(ss[-1], encoding="utf-8")) if ss else {}
        self.speed, self.loop, self.path = speed, loop, path
        self.row, self.nxt, self.done = {}, None, False
        self.skip = max(0, start_s)
        self._start()

    def _start(self):
        self.f.seek(0)
        self.nxt = self._read()
        first = self.nxt.get("_t", 0) if self.nxt else 0
        while self.nxt and self.nxt.get("_t", 0) - first < self.skip:
            self.nxt = self._read()
        self.t_row0 = self.nxt.get("_t", 0) if self.nxt else 0
        self.t0 = time.time()

    def _read(self):
        for line in self.f:
            try:
                return json.loads(line)
            except ValueError:
                continue
        return None

    def ok(self):
        return True

    def freeze(self):
        target = self.t_row0 + (time.time() - self.t0) * self.speed
        while self.nxt and self.nxt.get("_t", 0) <= target:
            self.row, self.nxt = self.nxt, self._read()
        if self.nxt is None:
            if self.loop:
                self.skip = 0
                self._start()
            elif not self.done:
                self.done = True
                print(" Toisto päättyi. Data jää kisaan; sulje ikkuna.", flush=True)

    def get(self, k, d=None):
        v = self.row.get(k)
        return d if v is None else v

    def info(self):
        return self._info


# ---------------------------------------------------------------- tila
def num(s):
    try:
        return float(str(s).split()[0])
    except Exception:
        return None


def inc_limit(v):
    """iRacingin WeekendOptions.IncidentLimit: luku tai 'unlimited'. Palauttaa luvun, 0 = rajaton, None = ei tietoa."""
    if v is None:
        return None
    m = re.match(r"\s*(\d+)", str(v))
    return int(m.group(1)) if m else (0 if "unlim" in str(v).lower() else None)


def yesno(v):
    """YAML lukee 'off'/'on' totuusarvoiksi: palautetaan teksteiksi."""
    return "off" if v is False else ("on" if v is True else v)


class Tracker:
    def __init__(self):
        self.reset()

    def reset(self):
        self.laps = []           # {n,t,fuel,valid,pit,caution}
        self.prev_done = None
        self.lap_start_t = None
        self.lap_start_fuel = None
        self.lap_pit = False
        self.lap_caution = False
        self.wear_readings = []  # {age,w}
        self.tire_age_start = 0  # LapCompleted, kun renkaat vaihdettiin
        self.in_stall = False
        self.stall_min = None
        self.tyres_changed = False
        self.chg_bits = 0
        self.used0 = {}          # renkaiden käyttölaskurit ruutuun tullessa (LFTiresUsed…)
        self.corrections = []    # jälkikäteen havaitut renkaanvaihdot: {lap, corners}
        self.stall_min_c = {}
        self.corner_start = {c: 0 for c in CORNERS}   # LapCompleted, kun rengas vaihdettiin
        self.corner_readings = []                     # {age:{LF..}, w:{LF..}}
        self.track_id = None

    def wear_now(self, src):
        out = {}
        for c in ("LF", "RF", "LR", "RR"):
            vals = [src.get(f"{c}wear{p}") for p in "LMR"]
            vals = [v for v in vals if isinstance(v, (int, float))]
            out[c] = round(sum(vals) / len(vals) * 100, 1) if vals else None
        return out

    def step(self, src):
        info = src.info()
        wk = info.get("WeekendInfo") or {}
        tid = (wk.get("TrackID"), wk.get("SessionID"), wk.get("SubSessionID"))
        if tid != self.track_id:
            self.reset()
            self.track_id = tid
        t = src.get("SessionTime", 0.0)
        done = src.get("LapCompleted", 0)
        fuel = src.get("FuelLevel", 0.0)
        onpit = bool(src.get("OnPitRoad", False))
        stall = bool(src.get("PlayerCarInPitStall", False))
        flags = int(src.get("SessionFlags", 0) or 0)
        caution = bool(flags & CAUTION)
        if onpit:
            self.lap_pit = True
        if caution:
            self.lap_caution = True
        # kierroksen vaihtuminen
        if self.prev_done is None or done < self.prev_done:
            if self.prev_done is not None:
                self.laps, self.wear_readings, self.tire_age_start = [], [], 0
                self.corner_start, self.corner_readings = {c: 0 for c in CORNERS}, []
            self.prev_done = done
            self.lap_start_t, self.lap_start_fuel = t, fuel
            self.lap_pit, self.lap_caution = onpit, caution
        elif done > self.prev_done:
            if self.lap_start_t is not None and done == self.prev_done + 1:
                lt = t - self.lap_start_t
                used = self.lap_start_fuel - fuel
                valid = (not self.lap_pit) and (not self.lap_caution) and used > 0 and 20 < lt < 1200
                self.laps.append({"n": int(done), "t": round(lt, 3), "fuel": round(used, 3), "valid": valid,
                                  "pit": self.lap_pit, "caution": self.lap_caution})
                self.laps = self.laps[-200:]
            self.prev_done = done
            self.lap_start_t, self.lap_start_fuel = t, fuel
            self.lap_pit, self.lap_caution = onpit, caution
        # tankkaus kesken kierroksen: nollaa bensan lähtöpiste
        if self.lap_start_fuel is not None and fuel > self.lap_start_fuel + 0.3:
            self.lap_start_fuel = fuel
            self.lap_pit = True
        # rengaskuluma luetaan pittipaikalla
        w = self.wear_now(src)
        vals = [v for v in w.values() if v is not None]
        avg = sum(vals) / len(vals) if vals else None
        if stall and avg is not None:
            if not self.in_stall:
                self.in_stall, self.stall_min, self.tyres_changed, self.chg_bits = True, avg, False, 0
                self.stall_min_c = {c: v for c, v in w.items() if v is not None}
                self.used0 = {c: src.get(f"{c}TiresUsed") for c in CORNERS}
            else:
                self.stall_min = min(self.stall_min, avg)
                for c, v in w.items():
                    if v is not None:
                        self.stall_min_c[c] = min(self.stall_min_c.get(c, v), v)
            bits = int(src.get("PitSvFlags", 0) or 0) & 0x0F
            if src.get("PitstopActive", False) and bits:
                self.tyres_changed = True
                self.chg_bits |= bits
        elif self.in_stall and not stall:
            self.in_stall = False
            # Jälkikorjaus: jos renkaassa on nyt enemmän pintaa kuin edellisessä pitissä, se vaihdettiin siellä, vaikka vaihtoa ei nähty
            # (osittainen vaihto ei näy PitSvFlagsissa luotettavasti; 29.11. eturenkaat jäivät kirjaamatta).
            prev = self.corner_readings[-1] if self.corner_readings else None
            if prev and prev.get("lap") is not None and self.stall_min_c:
                fix = [c for c in CORNERS if self.stall_min_c.get(c) is not None and prev["w"].get(c) is not None
                       and self.stall_min_c[c] > prev["w"][c] + 1.0 and self.corner_start[c] < prev["lap"]]
                if fix:
                    for c in fix:
                        self.corner_start[c] = prev["lap"]
                    self.corrections.append({"lap": prev["lap"], "corners": fix})
            ages = {c: int(done) - self.corner_start[c] for c in CORNERS}
            # rengaskohtainen lukema (kuluman jakautuminen renkaille)
            if self.stall_min_c and min(self.stall_min_c.values()) < 99.5 and max(ages.values()) > 0:
                self.corner_readings.append({"age": ages, "w": {c: round(v, 1) for c, v in self.stall_min_c.items()}, "lap": int(done)})
                self.corner_readings = self.corner_readings[-8:]
            # keskiarvolukema vain, kun kaikki renkaat ovat yhtä vanhoja
            age = int(done) - self.tire_age_start
            if self.stall_min is not None and self.stall_min < 99.5 and age > 0 and len(set(ages.values())) == 1:
                self.wear_readings.append({"age": age, "w": round(self.stall_min, 1)})
                self.wear_readings = self.wear_readings[-8:]
            bits = self.chg_bits
            for i, c in enumerate(CORNERS):   # renkaiden käyttölaskuri kasvoi = rengas vaihdettiin (luotettavin tieto, kun iRacing antaa sen)
                u0, u1 = self.used0.get(c), src.get(f"{c}TiresUsed")
                if isinstance(u0, (int, float)) and isinstance(u1, (int, float)) and u1 > u0:
                    bits |= 1 << i
            if not bits and avg is not None and avg > 99.5:   # kaikki uudet, vaikka bittejä ei nähty
                bits = 0x0F
            for i, c in enumerate(CORNERS):
                if bits & (1 << i):
                    self.corner_start[c] = int(done)
            self.tire_age_start = min(self.corner_start.values())
        return info, w

    def averages(self):
        v = [l for l in self.laps if l["valid"] and l["n"] > 1][-10:]   # kisan 1. kierros (lähtö) antaa liian pienen kulutuksen
        if not v:
            return None, None, 0
        clean = v   # kaikki kierrokset mukana, myös offtrack/incident (vain pitti- ja keltaisen lipun kierrokset pois)
        return (round(sum(l["t"] for l in clean) / len(clean), 3),
                round(sum(l["fuel"] for l in v) / len(v), 3), len(v))


CARIDX = ["CarIdxLap", "CarIdxLapCompleted", "CarIdxLapDistPct", "CarIdxPosition", "CarIdxClassPosition", "CarIdxClass",
          "CarIdxOnPitRoad", "CarIdxTrackSurface", "CarIdxLastLapTime", "CarIdxBestLapTime", "CarIdxF2Time", "CarIdxEstTime",
          "CarIdxFastRepairsUsed", "CarIdxTireCompound", "CarIdxSessionFlags",
          "CarIdxGear", "CarIdxRPM", "CarIdxSteer"]   # 3.17: lokiin muiden autojen vaihde, kierrokset ja ohjaus (selvitetään, päivittyvätkö kaikille)
PLAYER = ["DriverMarker", "SessionTime", "SessionNum", "SessionState", "SessionFlags", "SessionTimeRemain", "SessionLapsRemainEx", "PlayerCarIdx",
          "CamCarIdx", "FuelLevel", "FuelUsePerHour", "Lap", "LapCompleted", "LapDistPct", "OnPitRoad", "PlayerCarInPitStall",
          "ChanQuality", "ChanAvgLatency", "PlayerCarTeamIncidentCount", "PitSvFuel", "PitSvFlags", "IsOnTrack", "IsSpectator", "AirTemp", "TrackTempCrew", "TrackWetness",
          "Precipitation", "WeatherDeclaredWet", "PitstopActive", "PitRepairLeft", "PitOptRepairLeft", "PlayerCarPitSvStatus",
          "FastRepairUsed", "FastRepairAvailable", "PlayerCarDriverIncidentCount", "PlayerTrackSurface", "PitsOpen",
          "LFwearM", "RFwearM", "LRwearM", "RRwearM", "LFTiresUsed", "RFTiresUsed", "LRTiresUsed", "RRTiresUsed"]


class Field:
    """Seuraa kaikkia autoja: pitit, stintin pituus, kierrosajat."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.pits, self.inpit, self.exit_lap, self.lastlaps, self.prev_last = {}, {}, {}, {}, {}
        self.prev_stint, self.lap_pit, self.pit_laps, self.prev_lc, self.clean = {}, {}, {}, {}, {}
        self.laptimes, self.pit_t0, self.stall_t0, self.stall_s, self.pending, self.stops = {}, {}, {}, {}, {}, []
        self.first_lap, self.full = {}, {}     # ensimmäinen nähty kierros; full = pittihistoria tiedossa kisan alusta
        self.cau_t = None                      # viimeisin SessionTime, jolloin turva-auto oli radalla

    def export(self, nums):
        """Pittimäärät ja stinttien alut Firebaseen (fstate/{numero}): uusi kentän lähettäjä jatkaa niistä (3.16)."""
        return {nums[i]: {"pits": self.pits.get(i, 0), "exit": self.exit_lap.get(i, 0), "prev": self.prev_stint.get(i),
                          "full": bool(self.full.get(i))} for i in self.inpit if i in nums}

    def merge(self, state, idx_of):
        """Toisen Bridgen tallentama tila: otetaan käyttöön, jos se on nähnyt enemmän pittejä kuin tämä Bridge."""
        for n, v in (state or {}).items():
            i = idx_of.get(str(n))
            if i is None or not isinstance(v, dict):
                continue
            if (v.get("pits") or 0) > self.pits.get(i, 0) or (v.get("full") and not self.full.get(i) and (v.get("pits") or 0) >= self.pits.get(i, 0)):
                self.pits[i] = v.get("pits") or 0
                if (v.get("exit") or 0) >= self.exit_lap.get(i, 0):
                    self.exit_lap[i] = v.get("exit") or 0
                    self.prev_stint[i] = v.get("prev")
                self.full[i] = self.full.get(i) or bool(v.get("full"))

    def step(self, src):
        onpit = src.get("CarIdxOnPitRoad") or []
        laps = src.get("CarIdxLapCompleted") or []
        last = src.get("CarIdxLastLapTime") or []
        surf = src.get("CarIdxTrackSurface") or []
        st = src.get("SessionTime") or 0.0
        # 3.18: turva-auto. Pitin aikahäviötä ei lasketa, jos turva-auto oli radalla pitin aikana tai sitä edeltävillä
        # vertailukierroksilla, eikä turva-auton kierroksia käytetä vertailuun (muuten pit loss ~150 s).
        cau = bool(int(src.get("SessionFlags", 0) or 0) & CAUTION)
        if self.cau_t is not None and st < self.cau_t:
            self.cau_t = None                              # sessio käynnistyi alusta: vanha turva-auto ei koske uutta
        if cau:
            self.cau_t = st
        for i in range(min(len(onpit), len(laps))):
            if laps[i] is None or laps[i] < 0:
                continue
            p = bool(onpit[i])
            if i not in self.inpit:                         # ensimmäinen havainto: lähtö varikolta tai garagesta ei ole pitti
                self.inpit[i], self.prev_lc[i], self.first_lap[i] = p, laps[i], laps[i]
                self.full[i] = laps[i] <= 1
                continue
            if i in self.pit_t0 and st < self.pit_t0[i]:      # SessionTime hyppäsi (uudelleenkäynnistys)
                self.pit_t0.pop(i, None); self.stall_t0.pop(i, None)
            if p and not self.inpit.get(i):
                self.pits[i] = self.pits.get(i, 0) + 1
                self.prev_stint[i] = laps[i] - self.exit_lap.get(i, 0)
                self.pit_t0[i], self.stall_s[i] = st, 0.0
            # pysähdysaika ruudussa (TrackSurface 1 = InPitStall)
            ins = i < len(surf) and surf[i] == 1
            if ins and i not in self.stall_t0:
                self.stall_t0[i] = st
            elif not ins and i in self.stall_t0:
                self.stall_s[i] = self.stall_s.get(i, 0.0) + st - self.stall_t0.pop(i)
            if not p and self.inpit.get(i):
                self.exit_lap[i] = laps[i]
                if i in self.pit_t0 and st - self.pit_t0[i] > 0 and self.stall_s.get(i, 0.0) >= 0:
                    # pit lane loss lasketaan, kun sisään- ja ulosajokierros ovat valmiit
                    cl = self.clean.get(i, [])
                    ref = sum(cl[-3:]) / len(cl[-3:]) if cl else None
                    t0 = self.pit_t0.pop(i)
                    self.pending[i] = {"lap": self.prev_lc.get(i, laps[i]), "pitroad": round(st - t0, 1),
                                       "stall": round(self.stall_s.get(i, 0.0), 1), "ref": ref,
                                       "entry_lap": laps[i], "w0": t0 - 4 * (ref or 120)}
            self.inpit[i] = p
            # merkitään kierrokset, joilla auto kävi varikolla (ei mukaan keskiarvoon)
            if laps[i] != self.prev_lc.get(i):
                if i in self.prev_lc:
                    self.pit_laps.setdefault(i, {})[laps[i]] = self.lap_pit.get(i, False)
                    if len(self.pit_laps[i]) > 20:
                        self.pit_laps[i].pop(min(self.pit_laps[i]))
                self.prev_lc[i] = laps[i]
                self.lap_pit[i] = p
            elif p:
                self.lap_pit[i] = True
            if i < len(last) and last[i] and last[i] > 0 and last[i] != self.prev_last.get(i):
                self.prev_last[i] = last[i]
                lt_ = self.laptimes.setdefault(i, {})
                lt_[laps[i]] = last[i]
                if len(lt_) > 30:
                    lt_.pop(min(lt_))
                pd = self.pending.get(i)
                if pd:
                    a, b = lt_.get(pd["entry_lap"]), lt_.get(pd["entry_lap"] + 1)
                    if a is None and pd["entry_lap"] - 1 in lt_ and laps[i] >= pd["entry_lap"] + 1:
                        a, b = lt_.get(pd["entry_lap"] - 1), lt_.get(pd["entry_lap"])
                    if a and b and pd["ref"]:
                        loss = a + b - 2 * pd["ref"] - pd["stall"]
                        sc = self.cau_t is not None and self.cau_t >= pd["w0"]
                        ok = 5 < loss < 200 and not sc and loss <= pd["pitroad"] - pd["stall"] + LOSS_SLACK
                        self.stops.append({"idx": i, "lap": pd["entry_lap"], "pitroad": pd["pitroad"], "stall": pd["stall"],
                                           "loss": round(loss, 1) if ok else None, **({"sc": True} if sc else {})})
                        del self.pending[i]
                    elif laps[i] > pd["entry_lap"] + 2:
                        self.stops.append({"idx": i, "lap": pd["entry_lap"], "pitroad": pd["pitroad"], "stall": pd["stall"], "loss": None})
                        del self.pending[i]
                self.lastlaps.setdefault(i, []).append(round(last[i], 3))
                self.lastlaps[i] = self.lastlaps[i][-10:]
                if not self.pit_laps.get(i, {}).get(laps[i], False) and not p and not (self.cau_t is not None and st - self.cau_t < last[i] + 2):
                    self.clean.setdefault(i, []).append(round(last[i], 3))
                    self.clean[i] = self.clean[i][-5:]

    def others(self, src, info, team_idx):
        """Muiden luokkien autot: luokka, sijainti radalla, varikolla."""
        drv = (info.get("DriverInfo") or {}).get("Drivers") or []
        cls = src.get("CarIdxClass") or []
        pct = src.get("CarIdxLapDistPct") or []
        onpit = src.get("CarIdxOnPitRoad") or []
        surf = src.get("CarIdxTrackSurface") or []
        tcls = cls[team_idx] if team_idx is not None and team_idx < len(cls) else None
        out = []
        for d in drv:
            i = d.get("CarIdx")
            if i is None or d.get("CarIsPaceCar") or d.get("IsSpectator") or i >= len(pct) or i >= len(cls):
                continue
            if cls[i] == tcls or pct[i] is None or pct[i] < 0:
                continue
            if i < len(surf) and surf[i] is not None and surf[i] < 0:
                continue
            out.append({"cls": d.get("CarClassShortName"), "pct": round(pct[i], 4), "onPit": bool(onpit[i]) if i < len(onpit) else False})
        return out

    def table(self, src, info, team_idx):
        drv = (info.get("DriverInfo") or {}).get("Drivers") or []
        cls = src.get("CarIdxClass") or []
        pos = src.get("CarIdxClassPosition") or []
        opos = src.get("CarIdxPosition") or []
        laps = src.get("CarIdxLapCompleted") or []
        pct = src.get("CarIdxLapDistPct") or []
        best = src.get("CarIdxBestLapTime") or []
        comp = src.get("CarIdxTireCompound") or []
        tires = {}
        for t in (info.get("DriverInfo") or {}).get("DriverTires") or []:
            tires[t.get("TireIndex")] = t.get("TireCompoundType")
        tcls = cls[team_idx] if team_idx is not None and team_idx < len(cls) else None
        rows = []
        for d in drv:
            i = d.get("CarIdx")
            if i is None or d.get("CarIsPaceCar") or d.get("IsSpectator") or i >= len(laps):
                continue
            if tcls is not None and i < len(cls) and cls[i] != tcls:
                continue
            ll = self.lastlaps.get(i, [])
            prog = (laps[i] if laps[i] is not None and laps[i] >= 0 else 0) + (pct[i] if i < len(pct) and pct[i] and pct[i] > 0 else 0)
            rows.append({"idx": i, "num": d.get("CarNumber"), "team": d.get("TeamName") or d.get("UserName"), "driver": d.get("UserName"),
                         "cls": d.get("CarClassShortName"), "pos": pos[i] if i < len(pos) else 0, "opos": opos[i] if i < len(opos) else 0,
                         "laps": laps[i], "prog": round(prog, 4), "last": ll[-1] if ll else None,
                         "avg5": round(sum(ll[-5:]) / len(ll[-5:]), 3) if ll else None,
                         "best": round(best[i], 3) if i < len(best) and best[i] and best[i] > 0 else None,
                         "onPit": bool(self.inpit.get(i)), "pits": self.pits.get(i, 0),
                         "tire": tires.get(comp[i], comp[i]) if i < len(comp) and comp[i] is not None and comp[i] >= 0 else None,
                         "stint": (laps[i] - self.exit_lap[i]) if i in self.exit_lap and laps[i] is not None else None,
                         "team_car": i == team_idx})
        rows.sort(key=lambda r: (r["pos"] if r["pos"] and r["pos"] > 0 else 999, -r["prog"]))
        return rows


class TrackMap:
    """Ratakartta ajavan auton telemetriasta: nopeus × suunta (YawNorth) integroidaan yhden puhtaan kierroksen yli,
    suunta- ja paikkavirhe korjataan sulkemalla kierros. Validoitu IBT:n Lat/Lon-dataa vasten: n. 4 m keskivirhe 10 Hz:llä."""
    N = 1000

    def __init__(self):
        self.buf, self.last_pct, self.yaw_int, self.done = [], None, 0.0, set()

    def step(self, src):
        """Palauttaa valmiin kartan {pts, len} kun puhdas kierros on ajettu, muuten None."""
        p, v, yaw, t = src.get("LapDistPct"), src.get("Speed"), src.get("YawNorth"), src.get("SessionTime")
        if not all(isinstance(x, (int, float)) for x in (p, v, yaw, t)):
            return None
        out = None
        if self.last_pct is not None and self.last_pct > 0.9 and p < 0.1:          # lähtöviiva ylitetty
            out = self.build(self.buf)
            self.buf, self.yaw_int = [], 0.0
        elif self.last_pct is not None and (p < self.last_pct - 0.02 or p - self.last_pct > 0.1):
            self.buf = [None]                                                        # hyppy (reset, tow): kierros hylätään
        if src.get("OnPitRoad", False) or not src.get("IsOnTrack", False):
            self.buf = [None]
        yr = src.get("YawRate")
        if self.buf and self.buf[-1] is not None and isinstance(yr, (int, float)):
            self.yaw_int += yr * (t - self.buf[-1][0])
        self.buf.append((t, p, v, yaw))
        self.last_pct = p
        return out

    def build(self, buf):
        import math
        if not buf or any(b is None for b in buf) or len(buf) < 150:
            return None
        if any(b[0] - a[0] > 0.6 for a, b in zip(buf, buf[1:])) or buf[0][1] > 0.05 or buf[-1][1] < 0.95:
            return None
        # YawNorthin kiertosuunta tarkistetaan YawRatesta, jotta kartta ei peilaudu
        h, prev = [], None
        for _, _, _, y in buf:
            if prev is not None:
                d = (y - prev[1] + math.pi) % (2 * math.pi) - math.pi
                h.append(h[-1] + d)
            else:
                h.append(y)
            prev = (None, y)
        tot = h[-1] - h[0]
        if abs(abs(tot) - 2 * math.pi) > 0.8:
            return None
        sign = -1.0 if self.yaw_int and (self.yaw_int > 0) != (tot > 0) else 1.0
        n = len(buf)
        corr = tot - math.copysign(2 * math.pi, tot)
        x = y = 0.0
        X, Y = [], []
        for k in range(n):
            dt = buf[k][0] - buf[k - 1][0] if k else 0.0
            a = sign * (h[k] - corr * k / (n - 1))
            x += buf[k][2] * math.cos(a) * dt
            y += buf[k][2] * math.sin(a) * dt
            X.append(x); Y.append(y)
        ex, ey = X[-1] - X[0], Y[-1] - Y[0]
        X = [X[k] - ex * k / (n - 1) for k in range(n)]
        Y = [Y[k] - ey * k / (n - 1) for k in range(n)]
        length = sum(buf[k][2] * (buf[k][0] - buf[k - 1][0]) for k in range(1, n))
        P = [b[1] for b in buf]
        def interp(g, arr):
            lo, hi = 0, n - 1
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if P[mid] <= g: lo = mid
                else: hi = mid
            span = P[hi] - P[lo]
            f = (g - P[lo]) / span if span > 0 else 0
            return arr[lo] + (arr[hi] - arr[lo]) * max(0, min(1, f))
        g = [i / self.N for i in range(self.N)]
        gx, gy = [interp(v, X) for v in g], [interp(v, Y) for v in g]
        mnx, mxx, mny, mxy = min(gx), max(gx), min(gy), max(gy)
        sc = 900 / max(mxx - mnx, mxy - mny, 1)
        ox, oy = (1000 - (mxx - mnx) * sc) / 2, (1000 - (mxy - mny) * sc) / 2
        # SVG:n y kasvaa alaspäin
        pts = [[round(ox + (a - mnx) * sc, 1), round(1000 - (oy + (b - mny) * sc), 1)] for a, b in zip(gx, gy)]
        return {"pts": pts, "len": round(length)}


class Drivers:
    """Seuraa tiimiauton kuljettajia: ajoaika ja kierrokset kuskeittain."""
    def __init__(self):
        self.cur, self.since, self.since_lap, self.time, self.laps, self.sn = None, None, None, {}, {}, None

    def step(self, src, info, team_idx, sn):
        if sn != self.sn:
            self.__init__()
            self.sn = sn
        name = None
        for d in (info.get("DriverInfo") or {}).get("Drivers") or []:
            if d.get("CarIdx") == team_idx:
                name = d.get("UserName")
        t = src.get("SessionTime") or 0.0
        laps = src.get("CarIdxLapCompleted") or []
        lap = laps[team_idx] if team_idx is not None and team_idx < len(laps) and laps[team_idx] is not None else 0
        lap = max(0, lap)
        if name != self.cur:
            if self.cur is not None and self.since is not None:
                self.time[self.cur] = self.time.get(self.cur, 0) + (t - self.since)
                self.laps[self.cur] = self.laps.get(self.cur, 0) + (lap - self.since_lap)
            self.cur, self.since, self.since_lap = name, t, lap
        tot = dict(self.time)
        lp = dict(self.laps)
        if self.cur is not None and self.since is not None:
            tot[self.cur] = tot.get(self.cur, 0) + (t - self.since)
            lp[self.cur] = lp.get(self.cur, 0) + (lap - self.since_lap)
        return {"current": self.cur, "stintTime": round(t - self.since, 1) if self.since is not None else None,
                "times": {k: round(v, 1) for k, v in tot.items()}, "laps": lp}


VERSION = "3.28"
TRK = {-1: "NotInWorld", 0: "OffTrack", 1: "InPitStall", 2: "AproachingPits", 3: "OnTrack"}
CAR_FLAG_MASK = 0x003F0000   # black, disqualify, servicible, furled, repair (meatball)


def r3(v):
    return round(v, 3) if isinstance(v, float) else v


def at(arr, i):
    return arr[i] if arr is not None and i < len(arr) else None


FEED = {}      # 3.28: {"cars": {numero: (kuski, aika)}} RacePalmista niille autoille, joiden kuskit saa lukea (SwapFeed, Pusher)


class LapLog:
    """3.26: jokaisen auton jokainen kierros omaan tiedostoon (_laps.jsonl): osuusajat, huippu- ja mutkanopeudet ja 100 m ajat, 10 Hz datasta.
    Toimii ilman kisa-avainta, katsojana ja passiivisena, eikä lähetä mitään pilveen (pilven osuusajat tyhjenevät uudessa sessiossa).
    Rivit: ev=session (rata, osuusrajat), ev=car (auto, malli, tiimi, kuski; uudelleen kun muuttuu), ev=drv (RacePalmiin
    merkitty kuski ja aika) ja ev=lap."""

    def __init__(self, base):
        self.path, self.f = base + "_laps.jsonl", None
        self.sec, self.key, self.cars, self.stint, self.bm, self.drv = Sectors(), None, {}, {}, None, {}

    def w(self, ev, **kw):
        if self.f is None:                                   # tiedosto vasta, kun on kirjattavaa
            self.f = open(self.path, "a", encoding="utf-8")
        self.f.write(json.dumps({"ev": ev, "_t": round(time.time(), 1), **kw}, separators=(",", ":"), ensure_ascii=False, default=str) + "\n")
        self.f.flush()

    def step(self, src, info):
        wk, drv = info.get("WeekendInfo") or {}, info.get("DriverInfo") or {}
        sn, tl = src.get("SessionNum", 0) or 0, num(wk.get("TrackLength"))
        if not tl:
            return
        s, key = self.sec, (wk.get("SubSessionID"), wk.get("SessionID"), sn)
        drivers = [d for d in drv.get("Drivers") or [] if not d.get("CarIsPaceCar") and not d.get("IsSpectator") and d.get("CarIdx") is not None]
        if key != self.key or s.bm != self.bm:
            if key != self.key:
                self.key, self.cars, self.stint, self.drv = key, {}, {}, {}
                s.reset(wk.get("TrackID"), tl * 1000)
            self.bm = s.bm
            ses = (info.get("SessionInfo") or {}).get("Sessions") or []
            cur = ses[sn] if 0 <= sn < len(ses) else {}
            self.w("session", v=VERSION, sub=key[0], sid=key[1], sn=sn, type=cur.get("SessionType"), name=cur.get("SessionName"),
                   tid=wk.get("TrackID"), track=wk.get("TrackDisplayName"), cfg=wk.get("TrackConfigName"), tl=round(tl * 1000, 1), bounds=s.bm, mini=MINI_M)
        names = {}
        for d in drivers:
            n = names[d["CarIdx"]] = str(d.get("CarNumber"))
            row = {"num": n, "car": d.get("CarScreenName"), "cs": d.get("CarScreenNameShort"), "cls": d.get("CarClassShortName"),
                   "team": d.get("TeamName") or d.get("UserName"), "d": d.get("UserName"), "ir": d.get("IRating")}
            if self.cars.get(n) != row:
                self.cars[n] = row
                self.w("car", **row)
        for n, (d, at) in (FEED["cars"] if FEED else {}).items():      # 3.28: RacePalmiin merkitty kuski ja aika (jälkianalyysin kuskijako)
            if d and at and self.drv.get(n) != (d, at) and n in names.values():
                self.drv[n] = (d, at)
                self.w("drv", num=n, d=d, at=round(at))
        s.mini = set(names.values())
        s.step(src, drivers, drv.get("DriverCarIdx"), False)
        out, s.out = s.out, []
        for n, rec, _ in out:
            if not n:
                continue
            k = self.stint[n] = 1 if n not in self.stint or rec.get("pit") else self.stint[n] + 1
            self.w("lap", sn=sn, num=n, **rec, sl=k, tt=src.get("TrackTempCrew"), air=src.get("AirTemp"), wet=src.get("TrackWetness"),
                   tod=src.get("SessionTimeOfDay"), fl=int(src.get("SessionFlags", 0) or 0) & 0xFFFF)


class Events:
    """Tapahtumaloki: kirjaa muutokset heti kun ne tapahtuvat (10 kertaa sekunnissa).

    Aika on iRacingin SessionTime (kenttä "st"), joten se pysyy oikeana myös yhteyskatkojen yli.
    """

    def __init__(self, base):
        self.f = open(base + "_events.jsonl", "a", encoding="utf-8")
        self.sn = object()
        self.sub = None
        self.reset()

    def reset(self):
        self.prev = {}        # CarIdx -> edellinen tila
        self.niw = {}         # CarIdx -> (pinta ja varikkotila ennen NotInWorldia, aika)
        self.stall_t = {}     # CarIdx -> ruutuun pysähtymisen aika
        self.pit_t = {}       # CarIdx -> pitlanelle tulon aika
        self.roster = {}
        self.state = self.flags = None
        self.own = None
        self.last_st = None

    def w(self, st, ev, **kw):
        row = {"st": round(st, 3), "sn": self.sn, "ev": ev}
        row.update({k: r3(v) for k, v in kw.items()})
        row["_t"] = round(time.time(), 2)
        self.f.write(json.dumps(row, separators=(",", ":"), ensure_ascii=False, default=str) + "\n")
        self.f.flush()

    def step(self, src, info):
        st = src.get("SessionTime")
        if not isinstance(st, (int, float)):
            return
        wk = info.get("WeekendInfo") or {}
        sn = src.get("SessionNum", 0) or 0
        sub = wk.get("SubSessionID")
        if sn != self.sn or sub != self.sub:
            self.sn, self.sub = sn, sub
            self.reset()
            sess = (info.get("SessionInfo") or {}).get("Sessions") or []
            cur = sess[sn] if 0 <= sn < len(sess) else {}
            drv = info.get("DriverInfo") or {}
            me = drv.get("DriverCarIdx")
            user = next((d.get("UserName") for d in drv.get("Drivers") or [] if d.get("CarIdx") == me), None)
            self.w(st, "session", version=VERSION, type=cur.get("SessionType"), subsession=sub,
                   session_id=wk.get("SessionID"), track=wk.get("TrackDisplayName"), own_idx=me, logger_user=user,
                   spectator=bool(src.get("IsSpectator", False)))
        if self.last_st is not None and st < self.last_st - 5:
            # SessionTime hyppäsi taaksepäin: kisa käynnistettiin uudelleen
            self.w(st, "restart", prev_st=self.last_st)
            roster = self.roster
            self.reset()
            self.roster = roster
        self.last_st = st
        self._roster(st, info)
        ss = src.get("SessionState")
        if ss != self.state:
            self.state = ss
            self.w(st, "state", value=ss)
        fl = int(src.get("SessionFlags", 0) or 0) & 0xFFFF
        if fl != self.flags:
            self.flags = fl
            self.w(st, "flags", value=fl, caution=bool(fl & CAUTION))
        self._cars(src, st)
        self._own(src, st)

    def _roster(self, st, info):
        cur = {}
        for d in (info.get("DriverInfo") or {}).get("Drivers") or []:
            i = d.get("CarIdx")
            if i is None or d.get("CarIsPaceCar") or d.get("IsSpectator"):
                continue
            cur[i] = (d.get("UserName"), d.get("TeamName"), d.get("CarNumber"), d.get("UserID"))
        if not self.roster:
            self.w(st, "roster", cars=[{"car": i, "num": v[2], "team": v[1], "driver": v[0], "uid": v[3]} for i, v in sorted(cur.items())])
        else:
            for i, v in cur.items():
                old = self.roster.get(i)
                if old is None or old[0] != v[0]:
                    self.w(st, "driver", car=i, num=v[2], team=v[1], driver=v[0], uid=v[3], prev=old[0] if old else None)
        self.roster = cur

    def _cars(self, src, st):
        lc_a = src.get("CarIdxLapCompleted") or []
        pct_a = src.get("CarIdxLapDistPct")
        pit_a = src.get("CarIdxOnPitRoad")
        surf_a = src.get("CarIdxTrackSurface")
        fr_a = src.get("CarIdxFastRepairsUsed")
        last_a = src.get("CarIdxLastLapTime")
        pos_a = src.get("CarIdxPosition")
        cpos_a = src.get("CarIdxClassPosition")
        cfl_a = src.get("CarIdxSessionFlags")
        for i in range(len(lc_a)):
            lc, pct, surf = lc_a[i], at(pct_a, i), at(surf_a, i)
            if i not in self.roster:
                continue
            pit = bool(at(pit_a, i))
            fr, last, cfl = at(fr_a, i), at(last_a, i), at(cfl_a, i)
            cur = {"lc": lc, "pct": pct, "st": st, "pit": pit, "surf": surf, "fr": fr, "last": last, "cfl": cfl}
            p = self.prev.get(i)
            self.prev[i] = cur
            if p is None:
                continue
            # maaliviivan ylitys, aika interpoloituna LapDistPct:n avulla
            if isinstance(lc, int) and isinstance(p["lc"], int) and lc > p["lc"] and lc >= 0:
                tx, exact = st, False
                p0 = p["pct"]
                if isinstance(p0, float) and isinstance(pct, float) and 0 <= pct < p0 and lc == p["lc"] + 1:
                    d = (1 - p0) + pct
                    if d > 0:
                        tx, exact = p["st"] + (st - p["st"]) * (1 - p0) / d, True
                self.w(tx, "cross", car=i, lap=lc, pos=at(pos_a, i), cpos=at(cpos_a, i), pit=pit, exact=exact,
                       window=st - p["st"])
            if pit != p["pit"]:
                if pit:
                    self.pit_t[i] = st
                    self.w(st, "pit_in", car=i, lap=lc, pct=pct, surf=TRK.get(surf, surf))
                else:
                    t0 = self.pit_t.pop(i, None)
                    self.w(st, "pit_out", car=i, lap=lc, pct=pct, pitroad_s=(st - t0) if t0 is not None else None)
            if surf != p["surf"]:
                self.w(st, "surf", car=i, lap=lc, pct=pct, frm=TRK.get(p["surf"], p["surf"]), to=TRK.get(surf, surf), pit=pit)
                if surf == -1:
                    self.niw[i] = (p["surf"], p["pit"], st)
                elif p["surf"] == -1:
                    before = self.niw.pop(i, None)
                    if surf == 1 and before is not None and not before[1] and before[0] in (0, 2, 3):
                        # hävisi radalta ja ilmestyi suoraan ruutuun ilman pitlanelle ajoa = hinaus
                        self.w(st, "tow", car=i, lap=lc, from_surf=TRK.get(before[0], before[0]), niw_s=st - before[2])
                if surf == 1:
                    self.stall_t[i] = st
                    self.w(st, "stall_in", car=i, lap=lc)
                elif p["surf"] == 1:
                    t0 = self.stall_t.pop(i, None)
                    self.w(st, "stall_out", car=i, lap=lc, stall_s=(st - t0) if t0 is not None else None)
            if isinstance(fr, int) and isinstance(p["fr"], int) and fr > p["fr"]:
                self.w(st, "fast_repair", car=i, lap=lc, used=fr)
            if isinstance(last, float) and last > 0 and last != p["last"]:
                self.w(st, "lap_time", car=i, lap=lc, t=last)
            if isinstance(cfl, int) and isinstance(p["cfl"], int) and (cfl ^ p["cfl"]) & CAR_FLAG_MASK:
                self.w(st, "car_flags", car=i, lap=lc, value=cfl & CAR_FLAG_MASK)

    def _own(self, src, st):
        """Oman auton pitin erittely: tankkaus, renkaat, pakollinen ja vapaaehtoinen korjaus."""
        stall = bool(src.get("PlayerCarInPitStall", False))
        fuel = src.get("FuelLevel")
        rep = src.get("PitRepairLeft") or 0.0
        opt = src.get("PitOptRepairLeft") or 0.0
        active = bool(src.get("PitstopActive", False))
        bits = int(src.get("PitSvFlags", 0) or 0)
        lap = src.get("LapCompleted")
        o = self.own
        if stall and o is None:
            self.own = o = {"t0": st, "last": st, "fuel0": fuel, "fuel1": fuel, "lastfuel": fuel, "rep_max": rep, "opt_max": opt,
                            "active_s": 0.0, "fuel_s": 0.0, "tyre_end": None, "fuel_end": None, "rep_s": 0.0, "opt_s": 0.0, "tyres": 0,
                            "fr0": src.get("FastRepairUsed"), "lap": lap, "first_active": None, "last_active": None}
            self.w(st, "own_stall_in", lap=lap, fuel=fuel, repair_left=rep, opt_repair_left=opt, sv_flags=bits)
            return
        if o is None:
            return
        if stall:
            dt = max(0.0, min(1.0, st - o["last"]))
            o["last"] = st
            o["rep_max"], o["opt_max"] = max(o["rep_max"], rep), max(o["opt_max"], opt)
            if active:
                o["active_s"] += dt
                o["first_active"] = o["first_active"] if o["first_active"] is not None else st
                o["last_active"] = st
                if bits & 0x0F:
                    o["tyre_end"] = st
                    o["tyres"] |= bits & 0x0F
            if isinstance(fuel, float) and isinstance(o["lastfuel"], float) and fuel > o["lastfuel"] + 0.0005:
                o["fuel_s"] += dt
                o["fuel_end"] = st
            if isinstance(fuel, float):
                o["fuel1"] = max(o["fuel1"] or 0.0, fuel)
                o["lastfuel"] = fuel
            if rep > 0:
                o["rep_s"] += dt
            elif opt > 0:
                o["opt_s"] += dt
            return
        fr1 = src.get("FastRepairUsed")
        fa = o["first_active"]
        added = (o["fuel1"] - o["fuel0"]) if isinstance(o["fuel1"], float) and isinstance(o["fuel0"], float) else None
        self.w(st, "own_pit", lap=o["lap"], stall_s=st - o["t0"], service_active_s=o["active_s"],
               wait_before_service_s=(o["first_active"] - o["t0"]) if o["first_active"] is not None else None,
               fuel_added=added, fuel_s=o["fuel_s"],
               fuel_done_s=(o["fuel_end"] - fa) if fa is not None and o["fuel_end"] is not None else None,
               tyres_done_s=(o["tyre_end"] - fa) if fa is not None and o["tyre_end"] is not None else None,
               tyres=[c for k, c in enumerate(CORNERS) if o["tyres"] & (1 << k)],
               repair_s=o["rep_max"], repair_counted_s=o["rep_s"], opt_repair_s=o["opt_max"], opt_repair_counted_s=o["opt_s"],
               fast_repair=bool(isinstance(fr1, int) and isinstance(o["fr0"], int) and fr1 > o["fr0"]),
               sv_status=src.get("PlayerCarPitSvStatus"))
        self.own = None


def caridx_coverage(rows):
    """3.17: kuinka monelle radalla olevalle autolle iRacing antaa vaihteen, kierrokset ja ohjauksen (arvo vaihtelee).
    rows = [(surface, gear, rpm, steer)] samasta autosta eri hetkinä → palauttaa (radalla, rpm vaihtelee, vaihde vaihtelee, ohjaus vaihtelee)."""
    on = [r for r in rows if r[0] == 3]
    if len(on) < 5:
        return None
    var = lambda k: len({round(r[k], 2) if isinstance(r[k], float) else r[k] for r in on if r[k] is not None}) > 2
    return var(2), var(1), var(3)


class Logger:
    def __init__(self):
        os.makedirs(os.path.join(HERE, "lokit"), exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        self.base = os.path.join(HERE, "lokit", f"iracing_{stamp}")
        self.f = open(self.base + ".jsonl", "a", encoding="utf-8")
        self.last = 0
        self.info_upd = None
        self.info_n = 0
        self.events = Events(self.base)
        self.laps = LapLog(self.base)
        log(f"Loki: {self.base}.jsonl (+ _events.jsonl, _laps.jsonl)")

    def check_caridx(self, src, now):
        """3.17: kerran sessiossa minuutin datasta: saako muista autoista vaihteen, kierrokset ja ohjauksen (lokiin ja konsoliin)."""
        sn = src.get("SessionNum")
        if getattr(self, "cx_sn", None) != sn:
            self.cx_sn, self.cx_t0, self.cx, self.cx_done = sn, now, {}, False
        if self.cx_done:
            return
        surf, g, r, st = (src.get(k) or [] for k in ("CarIdxTrackSurface", "CarIdxGear", "CarIdxRPM", "CarIdxSteer"))
        me = src.get("PlayerCarIdx")
        for i, sf in enumerate(surf):
            if i != me and sf == 3:
                self.cx.setdefault(i, []).append((sf, g[i] if i < len(g) else None, r[i] if i < len(r) else None, st[i] if i < len(st) else None))
        if now - self.cx_t0 >= 60 and self.cx:
            res = [x for x in (caridx_coverage(v) for v in self.cx.values()) if x]
            if res:
                n = len(res)
                msg = f"Muiden autojen data (3.17-tarkistus, {n} autoa radalla): kierrokset {sum(x[0] for x in res)}/{n}, vaihde {sum(x[1] for x in res)}/{n}, ohjaus {sum(x[2] for x in res)}/{n}."
                log(msg)
                try:
                    self.events.f.write(json.dumps({"_t": round(now, 2), "ev": "caridx", "n": n, "rpm": sum(x[0] for x in res), "gear": sum(x[1] for x in res), "steer": sum(x[2] for x in res)}) + "\n")
                except Exception:
                    pass
            self.cx_done = True

    def step(self, src, info):
        try:
            self.events.step(src, info)
        except Exception as e:
            log(f"Tapahtumalokin virhe: {e}")
        try:
            self.laps.step(src, info)
        except Exception as e:
            if tick() - getattr(self, "laperr_t", -1e9) > 60:      # enintään kerran minuutissa
                self.laperr_t = tick()
                log(f"Kierroslokin virhe: {e}")
        mono = tick()
        if mono - self.last < 1.0:
            return
        self.last, now = mono, time.time()
        upd = getattr(getattr(src, "ir", None), "_header", None)
        upd = upd.session_info_update if upd is not None else id(info)
        # Sessiotiedot: yksi tiedosto per sessio (SessionNum), päivitetään enintään minuutin välein.
        # Ennen 3.16 joka päivitys kirjoitti uuden tiedoston (kisassa tuhansia, noin 1 Gt).
        sn_ = src.get("SessionNum")
        if upd != self.info_upd and (sn_ != getattr(self, "info_sn", None) or now - getattr(self, "info_t", 0) > 60):
            self.info_upd, self.info_sn, self.info_t = upd, sn_, now
            with open(f"{self.base}_session_{(sn_ if isinstance(sn_, int) and sn_ >= 0 else 999):03d}.json", "w", encoding="utf-8") as g:
                json.dump(info, g, ensure_ascii=False, default=str)
        self.check_caridx(src, now)
        row = {"_t": round(now, 2)}
        for k in PLAYER + CARIDX:
            v = src.get(k)
            if isinstance(v, float):
                v = round(v, 4)
            elif isinstance(v, (list, tuple)):
                v = [round(x, 4) if isinstance(x, float) else x for x in v]
            row[k] = v
        self.f.write(json.dumps(row, separators=(",", ":"), default=str) + "\n")
        self.f.flush()


def build_payload(src, tr, seq, field=None, logger=None, pusher=None):
    if not src.ok():
        return {"seq": seq, "connected": False, "src": src.name}
    src.freeze()
    info, wear = tr.step(src)
    wk = info.get("WeekendInfo") or {}
    opts = wk.get("WeekendOptions") or {}
    drv = info.get("DriverInfo") or {}
    sess = (info.get("SessionInfo") or {}).get("Sessions") or []
    sn = src.get("SessionNum", 0) or 0
    cur = sess[sn] if 0 <= sn < len(sess) else (sess[-1] if sess else {})
    idx = drv.get("DriverCarIdx")
    car = ""
    for d in drv.get("Drivers") or []:
        if d.get("CarIdx") == idx:
            car = d.get("CarScreenName") or ""
    fmax = num(drv.get("DriverCarFuelMaxLtr"))
    fpct = num(drv.get("DriverCarMaxFuelPct")) or 1.0
    tank = round(fmax * fpct, 2) if fmax else None
    race_s = num(cur.get("SessionTime"))
    avg_lap, avg_fuel, n_avg = tr.averages()
    remain = src.get("SessionTimeRemain")
    if isinstance(remain, (int, float)) and (remain < 0 or remain >= 604000):
        remain = None
    laps_ex = src.get("SessionLapsRemainEx")
    if not isinstance(laps_ex, int) or laps_ex >= 32767:
        laps_ex = None
    fl = src.get("FuelLevel")
    fld, oth, drvs = [], [], None
    if field is not None:
        if getattr(field, "sn", None) != sn:
            field.reset()
            field.sn = sn
        field.step(src)
        fld = field.table(src, info, idx)
        oth = field.others(src, info, idx)
        if not hasattr(field, "drivers"):
            field.drivers = Drivers()
        drvs = field.drivers.step(src, info, idx, sn)
    if logger is not None:
        logger.step(src, info)
    if pusher is not None and field is not None:
        try:
            pusher.step(src, info, tr, field, sn)
        except Exception as e:
            log(f"Pitwall-datan koonti epäonnistui: {e}"); traceback.print_exc() if os.environ.get("SORSA_DEBUG") else None
    out = {
        "weather": {"wet": src.get("TrackWetness"), "declaredWet": bool(src.get("WeatherDeclaredWet", False)),
                    "rain": round(src.get("Precipitation", 0) or 0, 3), "air": round(src.get("AirTemp", 0) or 0, 1),
                    "track": round(src.get("TrackTempCrew", 0) or 0, 1)},
        "field": fld, "others": oth, "teamDrivers": drvs, "teamIdx": idx, "camIdx": src.get("CamCarIdx"), "spectator": bool(src.get("IsSpectator", False)),
        "onTrack": bool(src.get("IsOnTrack", False)),
        "seq": seq, "connected": True, "src": src.name,
        "track": wk.get("TrackDisplayName"), "car": car, "sessionType": cur.get("SessionType"),
        "tank": tank, "raceMin": round(race_s / 60, 1) if race_s and race_s < 1e6 else None,
        "cautions": yesno(opts.get("CourseCautions")), "incLimit": yesno(opts.get("IncidentLimit")),
        "timeRemain": round(remain, 1) if isinstance(remain, (int, float)) else None, "lapsRemainEx": laps_ex,
        "fuel": round(fl, 2) if isinstance(fl, (int, float)) else None,
        "lap": src.get("Lap"), "lapDone": src.get("LapCompleted"), "lapPct": round(src.get("LapDistPct", 0) or 0, 4),
        "onPit": bool(src.get("OnPitRoad", False)), "inStall": bool(src.get("PlayerCarInPitStall", False)),
        "caution": bool(int(src.get("SessionFlags", 0) or 0) & CAUTION),
        "inc": src.get("PlayerCarTeamIncidentCount"),
        "avgLap": avg_lap, "avgFuel": avg_fuel, "nAvg": n_avg,
        "laps": tr.laps[-40:], "wear": wear, "wearReadings": tr.wear_readings,
        "tireAge": (src.get("LapCompleted", 0) or 0) - tr.tire_age_start,
        "tireAges": {c: (src.get("LapCompleted", 0) or 0) - tr.corner_start[c] for c in CORNERS},
        "cornerReadings": tr.corner_readings,
    }
    # Sorsa Planner verkossa: ajavan koneen koko live-data kisan p-osaan 5 s välein
    # 10 s välein ja vain viimeiset kierrokset: jokainen avoin Planner lataa tämän, joten pidetään pienenä (Firebasen siirtokiintiö)
    if pusher is not None and src.get("IsOnTrack", False) and not src.get("IsSpectator", False) and pusher.due("live", 10):
        cn = next((str(d.get("CarNumber")) for d in drv.get("Drivers") or [] if d.get("CarIdx") == idx), None)
        if cn:
            pusher.put(f"live/{cn}", {**out, "laps": (out.get("laps") or [])[-10:], "ts": wall()})
    return out



def class_of(rules, num, iracing_cls):
    """Luokka kisan säännöistä (Pitwallin Asetukset): numerovälit tai iRacingin oma luokka. Ei kovakoodattuja luokkia."""
    c = (rules or {}).get("classes") or {}
    if c.get("source") == "numbers":
        try:
            n = int(num)
        except (TypeError, ValueError):
            n = None
        for x in c.get("list") or []:
            try:
                if n is not None and int(x.get("from")) <= n <= int(x.get("to")):
                    return x.get("name")
            except (TypeError, ValueError):
                continue
    return iracing_cls


KEY_RE = re.compile(r"^[a-z0-9-]{3,40}-[a-z0-9]{10}$")


def key_from(text):
    """Kisan avain linkistä tai pelkkänä avaimena."""
    t = str(text or "").strip()
    m = re.search(r"k=([a-z0-9-]+)", t)
    k = m.group(1) if m else t
    return k if KEY_RE.match(k) else ""


def event_name(key):
    """Kisan nimi Firebasesta; None jos kisaa ei ole tai avain on väärä."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"{DB_URL}/e/{key}/d/config.json", timeout=8) as r:
            cfg = json.loads(r.read() or b"null")
        return (cfg or {}).get("name") or "nimetön kisa" if cfg else None
    except Exception:
        return None


def save_config(cfg):
    try:
        out = {k: v for k, v in cfg.items() if k != "key"}
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    except OSError as e:
        log(f"Asetusten tallennus ei onnistunut: {e}")


def ask_key():
    while True:
        try:
            t = input(" Liitä kisan linkki tai avain (tyhjä = ilman Pitwallia): ").strip()
        except EOFError:
            return ""
        if not t:
            return ""
        k = key_from(t)
        if not k:
            print(" Linkistä ei löytynyt kisan avainta. Kopioi linkki Pitwallin Jaa kisa -ikkunasta.")
            continue
        name = event_name(k)
        if name is None:
            print(" Kisaa ei löytynyt tällä avaimella, tai verkkoyhteys puuttuu. Yritä uudelleen.")
            continue
        print(f" Kisa löytyi: {name}")
        return k


def ask_swaps(cfg):
    """3.27: RacePalmin kuskinvaihtojen osoite tälle koneelle. Tyhjä = ei muutosta, "pois" = ei käytössä."""
    print(" RacePalm: Hallintapaneeli > Kuljettajanvaihdot > Samat tiedot JSON-muodossa > Kopioi linkki.")
    while True:
        try:
            t = input(" Liitä kuskinvaihtojen osoite (tyhjä = ei muutosta, pois = ei käytössä): ").strip()
        except EOFError:
            return cfg
        if not t:
            return cfg
        if t.lower() == "pois":
            cfg.pop("vaihto_osoite", None)
            break
        u = swap_address(t)
        if not u:
            print(" Tämä ei ole kuskinvaihtojen osoite. Sen lopussa on drivers.json.")
            continue
        F = SwapFeed(u)
        if not F.poll():
            continue
        print(f" Löytyi: {F.name or 'nimetön kisa'}, autot {', '.join('#' + n for n in F.cars) or 'ei yhtään'}")
        cfg["vaihto_osoite"] = u
        break
    save_config(cfg)
    return cfg


def choose_event(cfg):
    """Ensimmäisellä käynnistyksellä kysytään kisa. Myöhemmin Enter 5 s sisällä vaihtaa kisan, R asettaa RacePalmin kuskinvaihdot."""
    if not sys.stdin or not sys.stdin.isatty():
        return cfg
    key = cfg.get("key")
    if key:
        name = event_name(key)
        print(f" Kisa: {name or 'ei löytynyt (' + key + ')'}")
        print(" RacePalmin kuskinvaihdot: " + ("käytössä" if swap_address(cfg.get("vaihto_osoite")) else "ei käytössä"))
        print(" 5 sekunnin sisällä: Enter = vaihda kisa, R = RacePalmin kuskinvaihdot.", flush=True)
        change = name is None
        if not change:
            try:
                import msvcrt
                end = time.time() + 5
                while time.time() < end:
                    ch = msvcrt.getwch() if msvcrt.kbhit() else ""
                    if ch in ("r", "R"):
                        return ask_swaps(cfg)
                    if ch in ("\r", "\n"):
                        change = True
                        break
                    time.sleep(0.05)
            except ImportError:
                pass
        if not change:
            return cfg
    new = ask_key()
    cfg["avain"] = new
    cfg["key"] = new
    cfg.pop("pitwall_avain", None)
    save_config(cfg)
    return cfg


def load_config():
    cfg = {"avain": "", "lahetys": True, "kentta_vali_s": 10, "kartta_vali_s": 2}
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    except Exception as e:
        log(f"Asetustiedosto virheellinen ({e}), Pitwall-lähetys pois päältä.")
    cfg["key"] = key_from(cfg.get("avain"))          # koko linkin voi liittää; vanha pitwall_avain ei enää kelpaa
    return cfg


# ---------------------------------------------------------------- osuusajat (v2.0)
# Osuusrajat metreinä radan alusta. Jokainen osuus alkaa suoran huippunopeudesta ja päättyy seuraavan
# jarrutuksen alkuun. Muille radoille rajat tunnistetaan ajavan auton ensimmäisestä puhtaasta kierroksesta.
SECTOR_PRESETS = {
    166: [106, 418, 990, 1892, 2140, 2278, 2576, 2758, 3124],                                 # Okayama Full Course
    # Nürburgring Combined, Gesamtstrecke 24h (RT24h): 12 osuutta noin 2 km välein, rajat nopeushuippujen kohdalla (IBT 25.12.2025)
    252: [1771, 3849, 5413, 7678, 10117, 12003, 14940, 16856, 18506, 20545, 24193],
}


def load_corners(tid):
    """3.17: radan mutkataulukko core/tracks/{tid}.json (sama kuin Coachilla): [(paikka 0–1, numero), …] tai None.
    Taulukko tehdään IBT:stä: tools/track_corners.py. Exessä core on mukana (BUNDLE/core), lähdekoodista ../core."""
    for base in (os.path.join(BUNDLE, "core"), os.path.join(HERE, "..", "core")):
        try:
            with open(os.path.join(base, "tracks", f"{tid}.json"), encoding="utf-8") as f:
                cs = json.load(f).get("corners")
            if cs:
                return sorted((float(c["p"]), int(c["n"])) for c in cs)
        except Exception:
            continue
    return None


def corner_windows(cs, tl):
    """Mutkan ikkuna: ±100 m tai puolet matkasta naapurimutkaan → [(alku, loppu, numero)] osuutena kierroksesta."""
    out = []
    if not cs or not tl:
        return out
    ps = [p for p, _ in cs]
    for j, (p, n) in enumerate(cs):
        gap = min((p - ps[j - 1]) % 1.0, (ps[(j + 1) % len(ps)] - p) % 1.0) if len(ps) > 1 else 1.0
        h = min(100.0 / tl, gap / 2)
        out.append((p - h, p + h, n))
    return out


def _median(a):
    a = sorted(a)
    n = len(a)
    return None if not n else (a[n // 2] if n % 2 else (a[n // 2 - 1] + a[n // 2]) / 2)


def detect_sectors(samples, tl):
    """Osuusrajat yhden kierroksen nopeuskäyrästä: rajat ovat huippunopeudet jarrutusten välissä.
    samples = [(pct, km/h)], tl = radan pituus metreinä. Palauttaa rajat metreinä tai None."""
    pts = sorted(samples)
    if len(pts) < 200 or not tl:
        return None
    n = len(pts)
    v = [p[1] for p in pts]
    sm = [sum(v[(i + k) % n] for k in range(-3, 4)) / 7 for i in range(n)]
    win = max(3, int(n * 120 / tl))                       # ±120 m
    mins = []
    for i in range(n):
        seg = [sm[(i + k) % n] for k in range(-win, win + 1)]
        if sm[i] == min(seg) and max(seg) - sm[i] > 8:
            if not mins or i - mins[-1] > win:
                mins.append(i)
    if len(mins) < 3:
        return None
    b = []
    for a, c in zip(mins, mins[1:] + [mins[0] + n]):
        j = max(range(a, c), key=lambda k: sm[k % n]) % n
        b.append(round(pts[j][0] * tl))
    b = sorted(b)
    out = []                                              # alle 150 m osuudet yhdistetään seuraavaan
    for k, x in enumerate(b):
        if out and x - out[-1] < 150:
            continue
        out.append(x)
    if len(out) > 1 and out[0] + tl - out[-1] < 150:
        out.pop()
    return out


MINI_M = 100   # minisektorin pituus metreinä (Coachin heatmap)
TRACE_M = 10   # 3.19: oman auton kierrostelemetrian väli metreinä (Coachin kierrosvertailu)


def lap_trace(smp, tl, dm=TRACE_M):
    """Kierroksen telemetria tasavälein (dm metriä): nopeus km/h, kaasu ja jarru %, ratin kulma astetta, vaihde ja aika
    maaliviivasta (s). smp = [(pct, t, v m/s, kaasu 0–1, jarru 0–1, ratti rad, vaihde)] aikajärjestyksessä.
    Arvot interpoloidaan näytteiden välistä kunkin pisteen kohdalle (aika tasainen, ei näytteiden porrastusta).
    None, jos kierroksesta puuttuu yli 25 % tai yli 150 m yhtenäinen pätkä."""
    if not smp or not tl or tl < 500:
        return None
    smp = [x for x in smp if isinstance(x[0], (int, float)) and isinstance(x[1], (int, float)) and 0 <= x[0] <= 1]
    i0 = next((k for k, x in enumerate(smp) if x[0] < 0.1), None)   # yksi kierros maaliviivasta maaliviivaan
    if i0 is None:
        return None
    seg = [smp[i0]]
    for x in smp[i0 + 1:]:
        if seg[-1][0] > 0.9 and x[0] < 0.1:
            break
        if x[0] >= seg[-1][0]:                         # paikallaan tai taaksepäin (spin): ei uutta pistettä
            seg.append(x)
    if len(seg) < 10:
        return None
    dist = [x[0] * tl for x in seg]
    vf = seg[0][2] or 0
    tline = seg[0][1] - (dist[0] / vf if vf > 5 else 0)          # maaliviivan ylitys (ekstrapoloitu)
    n = int(tl // dm) + 1
    if dist[-1] < tl - 150 or dist[0] > 150 or max(b - a for a, b in zip(dist, dist[1:])) > 150:
        return None
    out = {"dm": dm, "t": [], "v": [], "th": [], "br": [], "st": [], "g": []}
    j = 0
    for k in range(n):
        x = k * dm
        while j < len(dist) - 2 and dist[j + 1] < x:
            j += 1
        a, b = seg[j], seg[j + 1]
        da, db = dist[j], dist[j + 1]
        f = 0.0 if db <= da else min(1.0, max(0.0, (x - da) / (db - da)))
        if x > dist[-1]:                                # viimeisen näytteen jälkeen: aika nopeudella eteenpäin
            v = seg[-1][2] or 1
            out["t"].append(round(seg[-1][1] + (x - dist[-1]) / max(v, 1) - tline, 3))
        elif x < dist[0]:
            out["t"].append(round(max(0.0, seg[0][1] - (dist[0] - x) / max(vf, 1) - tline), 3))
        else:
            out["t"].append(round(a[1] + f * (b[1] - a[1]) - tline, 3))
        L = lambda q: (a[q] or 0) + f * ((b[q] or 0) - (a[q] or 0))
        out["v"].append(round(L(2) * 3.6, 1))
        out["th"].append(round(L(3) * 100))
        out["br"].append(round(L(4) * 100))
        out["st"].append(round(L(5) * 57.2958))
        out["g"].append(a[6] if f < 0.5 else b[6])
    return out


class Sectors:
    """Osuus- ja kierrosajat jokaiselle autolle kenttädatasta (CarIdxLapDistPct, 10 Hz) sekä ajavan auton
    understeer-suhde. Tarkkuus noin 0,005 s (testattu IBT:tä vastaan)."""

    def __init__(self):
        self.reset(None, None)

    def reset(self, tid, tl):
        self.tid, self.tl = tid, tl
        self.cw = corner_windows(load_corners(tid), tl)  # 3.17: mutkien ikkunat (nopeus ja tasapaino mutkittain)
        self.cmin = {}
        self.bm = SECTOR_PRESETS.get(tid)                 # rajat metreinä
        self.src = "preset" if self.bm else None
        self.prev, self.cross, self.pit, self.traf, self.ticks = {}, {}, {}, {}, {}
        self.lastn, self.pending, self.out, self.carry = {}, [], [], {}
        self.own, self.ownu, self.ownb = [], [], None
        self.trc, self.trd, self.trp = [], None, None    # 3.19: kierrostelemetria (meneillään oleva kierros, valmis kierros, edellinen pct)
        self.fetched = 0
        self.mcross, self.mini = {}, set()               # minisektorit (100 m) valituille autoille: tiimi ja oma luokka
        self.vwin, self.vacc, self.vlap = {}, {}, {}      # 3.17: nopeudet kaikille autoille (ikkuna, osuuksien huiput/pohjat, kierroksen huippu)
        self.mw = MINI_M / tl if tl else None
        self.mk = int((tl - 1) // MINI_M) if tl else 0     # minisektorirajoja maaliviivan jälkeen (viimeinen osuus voi olla lyhyempi)

    def bounds(self):
        return [m / self.tl for m in self.bm] if self.bm and self.tl else None

    def set_bounds(self, bm, src):
        if not self.bm and bm and len(bm) >= 3:
            self.bm, self.src = sorted(bm), src
            self.cross = {}                               # kesken oleva kierros ilman osuuksia
            log(f"Osuusrajat käytössä ({src}): {len(bm)} osuutta.")

    def step(self, src, drivers, me, driving):
        t1 = src.get("SessionTime")
        pct = src.get("CarIdxLapDistPct") or []
        onpit = src.get("CarIdxOnPitRoad") or []
        done = src.get("CarIdxLapCompleted") or []
        if not isinstance(t1, (int, float)):
            return
        b = self.bounds()
        marks = [0.0] + (b or [])
        names = {d.get("CarIdx"): d for d in drivers}
        live = [(i, p) for i, p in enumerate(pct) if i in names and isinstance(p, (int, float)) and p >= 0]
        tlm = self.tl or 0
        ahead = {}                                         # 3.17: lähin auto edellä (m) imun tunnistukseen
        if tlm and len(live) > 1:
            onr = [(p, i) for i, p in live if not (i < len(onpit) and onpit[i])]
            onr.sort()
            for k, (p, i) in enumerate(onr):
                q = onr[(k + 1) % len(onr)][0]
                ahead[i] = ((q - p) % 1.0) * tlm
        for i, p1 in live:
            if i < len(onpit) and onpit[i]:
                self.pit[i] = True
            if tlm:                                        # liikenne: toinen auto alle 30 m edellä
                self.ticks[i] = self.ticks.get(i, 0) + 1
                if any(0 < ((q - p1) % 1.0) * tlm < 30 for j, q in live if j != i):
                    self.traf[i] = self.traf.get(i, 0) + 1
            pv = self.prev.get(i)
            self.prev[i] = (p1, t1)
            if pv is None:
                continue
            p0, t0 = pv
            if t1 - t0 > 3 or t1 <= t0:
                self.cross.pop(i, None)
                continue
            p1u = p1 + 1 if p1 - p0 < -0.5 else p1
            if p1u < p0 or p1u - p0 > 0.5:                 # hinaus tai hyppy
                self.cross.pop(i, None)
                self.vwin.pop(i, None)
                continue
            v_now = self._speed(i, p0, p1u, t0, t1, tlm, bool(i < len(onpit) and onpit[i]))
            for j, x in enumerate(marks):
                for xx in (x, x + 1):
                    if p0 < xx <= p1u:
                        tc = t0 + (xx - p0) / (p1u - p0) * (t1 - t0)
                        if j == 0:
                            self._lap(i, tc, names[i], len(marks) - 1, bool(i < len(onpit) and onpit[i]))
                        self.cross.setdefault(i, {})[j] = tc
            if v_now is not None and b:                    # osuuden huippu ja pohja (km/h), kierroksen huippu ja imu
                pp = p1 % 1.0
                sk = len(b) - 1
                for j in range(len(b) - 1):
                    if b[j] <= pp < b[j + 1]:
                        sk = j
                        break
                acc = self.vacc.setdefault(i, {})
                hi, lo = acc.get(("x", sk)), acc.get(("n", sk))
                acc[("x", sk)] = v_now if hi is None else max(hi, v_now)
                acc[("n", sk)] = v_now if lo is None else min(lo, v_now)
                vs_ = getattr(self, "vs", None)
                for a, z, n in (self.cw if vs_ else ()):     # mutkan alin nopeus (km/h), lyhyestä ikkunasta
                    pq = vs_[1]
                    if a <= pq < z or a <= pq + 1 < z or a <= pq - 1 < z:
                        cm = self.cmin.setdefault(i, {})
                        k_ = "t%d" % n
                        if k_ not in cm or vs_[0] < cm[k_]:
                            cm[k_] = vs_[0]
                top = self.vlap.get(i)
                if top is None or v_now > top[0]:
                    self.vlap[i] = (v_now, 1 if 0 < ahead.get(i, 1e9) < v_now / 3.6 * 1.0 else 0)
            if self.mw and i in names and str(names[i].get("CarNumber")) in self.mini:
                w, K = self.mw, self.mk
                for base in (0.0, 1.0):
                    lo, hi = max(1, int((p0 - base) / w) + 1), min(K, int((p1u - base) / w))
                    for k in range(lo, hi + 1):
                        xx = base + k * w
                        if p0 < xx <= p1u:
                            self.mcross.setdefault(i, {})[k] = t0 + (xx - p0) / (p1u - p0) * (t1 - t0)
        if driving and me is not None and me < len(pct):
            v = src.get("Speed")
            if isinstance(v, (int, float)) and isinstance(pct[me], (int, float)) and pct[me] >= 0:
                self.own.append((pct[me], v, src.get("SteeringWheelAngle") or 0, src.get("YawRate") or 0))
                p = pct[me]
                if self.trp is not None and self.trp > 0.9 and p < 0.1:     # maaliviiva: valmis kierros talteen
                    self.trd, self.trc = self.trc, []
                self.trp = p
                self.trc.append((p, t1, v, src.get("Throttle"), src.get("Brake"), src.get("SteeringWheelAngle"), src.get("Gear")))
                if len(self.trc) > 20000:
                    self.trc = []
        elif not driving:
            self.trc, self.trp = [], None
        now = tick()
        keep = []
        for rec in self.pending:                           # LapCompleted päivittyy hetken viiveellä
            if now - rec["_ts"] < 0.6:
                keep.append(rec)
                continue
            i = rec.pop("_i")
            rec.pop("_ts")
            n = done[i] if i < len(done) and isinstance(done[i], int) and done[i] > 0 else (self.lastn.get(i, 0) + 1)
            if n <= self.lastn.get(i, 0):
                n = self.lastn.get(i, 0) + 1
            self.lastn[i] = rec["n"] = n
            self.out.append((str(names[i].get("CarNumber")) if i in names else None, rec, i == me))
        self.pending = keep

    def _speed(self, i, p0, p1u, t0, t1, tlm, onpit):
        """3.17: nopeus noin 0,4 s ikkunasta (km/h) radan sijainnista; ei varikolla eikä epäuskottavia arvoja."""
        if not tlm or onpit:
            self.vwin.pop(i, None)
            return None
        w = self.vwin.setdefault(i, [])
        off = w[-1][2] if w else 0.0
        if w and p1u >= 1.0 and p0 < 1.0:
            off += 1.0                                     # maaliviiva: matka jatkuu
        w.append((p1u - (1.0 if p1u >= 1.0 else 0.0), t1, off))
        while len(w) > 2 and t1 - w[1][1] >= 0.4:
            w.pop(0)
        a, z = w[0], w[-1]
        self.vs = None                                     # lyhyt ikkuna (≥0,15 s) mutkan alimpaan nopeuteen, paikka ikkunan keskeltä
        for q in reversed(w[:-1]):
            if z[1] - q[1] >= 0.15:
                vs = ((z[0] + z[2]) - (q[0] + q[2])) * tlm / (z[1] - q[1]) * 3.6
                if 20 < vs < 420:
                    self.vs = (vs, ((z[0] + z[2] + q[0] + q[2]) / 2) % 1.0)
                break
        dt = z[1] - a[1]
        if dt < 0.3:
            return None
        v = ((z[0] + z[2]) - (a[0] + a[2])) * tlm / dt * 3.6
        return v if 20 < v < 420 else None

    def _lap(self, i, tc, drv, nb, pit_now):
        acc, top = self.vacc.pop(i, {}), self.vlap.pop(i, None)   # 3.17: kierroksen nopeudet (tyhjennetään aina)
        cmin = self.cmin.pop(i, {})
        cr = self.cross.get(i, {})
        t0 = cr.get(0)
        self.cross[i] = {}
        mc = self.mcross.pop(i, {})
        pit, tr, tk = self.pit.pop(i, False) or self.carry.pop(i, False), self.traf.pop(i, 0), self.ticks.pop(i, 0)
        self.carry[i] = pit_now          # varikkosuoralla ylitetty maaliviiva: myös ulostulokierros on pittikierros
        if t0 is None:
            return
        lt = tc - t0
        if not 20 < lt < 3600:
            return
        seg = None
        if nb and all(j in cr for j in range(1, nb + 1)):
            seg = [round(cr[k + 2] - cr[k + 1], 3) for k in range(nb - 1)] + [round(tc - cr[nb] + cr[1] - t0, 3)]
            if any(x <= 0 for x in seg):
                seg = None
        rec = {"_i": i, "_ts": tick(), "te": round(tc, 2), "lt": round(lt, 3), "s": seg, "pit": bool(pit),
               "tr": round(tr / tk, 2) if tk else 0, "d": drv.get("UserName")}
        if nb and acc and not pit:                          # 3.17: nopeudet osuuksittain (huippu, pohja) ja imu kierroksen huipussa
            vx = [round(acc[("x", k)], 1) if ("x", k) in acc else None for k in range(nb)]
            vn = [round(acc[("n", k)], 1) if ("n", k) in acc else None for k in range(nb)]
            if sum(v is not None for v in vx) >= nb - 1:
                rec["vx"], rec["vn"] = vx, vn
                if top and top[1]:
                    rec["tow"] = 1
        if cmin and not pit and len(cmin) >= len(self.cw) * 0.7:
            rec["vc"] = {k: round(v, 1) for k, v in cmin.items()}   # mutkien alin nopeus (avaimet t1, t2 … radan taulukosta)
        K = self.mk
        if K and all(k in mc for k in range(1, K + 1)):     # minisektorit: maaliviivasta 100 m välein
            ms = [mc[1] - t0] + [mc[k + 1] - mc[k] for k in range(1, K)] + [tc - mc[K]]
            if all(x > 0 for x in ms):
                rec["m"] = [round(x, 3) for x in ms]
        self.pending.append(rec)

    def own_lap(self, clean):
        """Ajavan auton kierroksen understeer-suhde ja tarvittaessa osuusrajojen tunnistus."""
        smp, self.own = self.own, []
        if not smp or not self.tl:
            return None
        if not self.bm and clean:
            bm = detect_sectors([(p, v * 3.6) for p, v, _, _ in smp], self.tl)
            if bm:
                self.set_bounds(bm, "auto")
        b = self.bounds()
        if not b and not self.cw:
            return None
        w = 40 / self.tl
        meds, per = [], []
        edges = b + [b[0] + 1] if b else []
        for a, c in zip(edges, edges[1:]):
            inside = [x for x in smp if a <= x[0] < c or a <= x[0] + 1 < c]
            if len(inside) < 5:
                per.append(None)
                continue
            pm = min(inside, key=lambda x: x[1])[0]
            near = [x for x in smp if min(abs(x[0] - pm), 1 - abs(x[0] - pm)) < w and x[1] > 5]
            r = [abs(st) / max(abs(yw) / x, 1e-3) for _, x, st, yw in near if abs(yw) > 0.02]
            if len(r) >= 3:
                meds.append(_median(r))
                per.append(round(_median(r), 3))
            else:
                per.append(None)
        self.ownb = per if len(meds) >= 3 else None       # 3.17: tasapaino osuuksittain (vara, jos radalla ei mutkataulukkoa)
        if self.cw:                                       # mutkittain: ohjaus / kaarevuus mutkan hitaimman kohdan ympärillä
            pc = {}
            for a, z, n in self.cw:
                inside = [x for x in smp if a <= x[0] < z or a <= x[0] + 1 < z or a <= x[0] - 1 < z]
                if len(inside) < 3:
                    continue
                pm = min(inside, key=lambda x: x[1])[0]
                near = [x for x in smp if min(abs(x[0] - pm), 1 - abs(x[0] - pm)) < w and x[1] > 5]
                r = [abs(st) / max(abs(yw) / x, 1e-3) for _, x, st, yw in near if abs(yw) > 0.02]
                if len(r) >= 3:
                    pc["t%d" % n] = round(_median(r), 3)
            if len(pc) >= 3:
                self.ownb = pc
        return round(_median(meds), 2) if len(meds) >= 3 else None


def setup_print(cs):
    """Setupista vain siipi ja tunniste (sama setup = sama tunniste), ei nimeä eikä arvoja. Ajossa muuttuvat luvut jätetään pois."""
    leaf, wing = [], None

    def walk(o, path):
        nonlocal wing
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, path + (str(k),))
        elif not re.search(r"last|tread|hot|update|fuel", path[-1] if path else "", re.I):
            leaf.append("/".join(path) + "=" + str(o))
            if wing is None and re.search(r"wing", path[-1], re.I) and re.search(r"\d", str(o)):
                wing = str(o)[:20]
    walk(cs if isinstance(cs, dict) else {}, ())
    return (hashlib.md5("|".join(sorted(leaf)).encode()).hexdigest()[:8] if leaf else None), wing


class Runs:
    """3.23: yksi rivi jokaisesta ajosta (lähtö varikolta → pitti tai ESC) harjoituksissa, Test Drivessa ja kisassa. Avain = kone + lähtöaika, joten
    ajot eivät nollaudu eivätkä sekoitu, vaikka kuskit ajaisivat eri numeroilla ja missä järjestyksessä tahansa. Kisan muuhun dataan ei kosketa."""
    MIN_DIST = 0.9                                       # alle kierroksen siirtymiä ei kirjata

    def __init__(self, machine):
        self.mid = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in machine)
        self.cur = self.tail = self.key = self.pp = None
        self.new_car()

    def new_car(self):
        """iRacingin kulumalukema päivittyy vain varikkoruutuun tullessa ja radalta poistuttaessa, EI renkaanvaihdossa: vanha lukema näkyy seuraavaan
        ruutuun asti. raw = viimeisin lukema, base = renkaan pinta matkan wd alussa (vaihdon jälkeen 100), age = renkaan ikä kierroksina (None = ei tiedossa)."""
        self.raw, self.base, self.wd, self.age, self.skip = None, None, {c: 0.0 for c in CORNERS}, {c: None for c in CORNERS}, False

    @staticmethod
    def wear(src):
        out = {}
        for c in CORNERS:
            v = [x for x in (src.get(f"{c}wear{p}") for p in "LMR") if isinstance(x, (int, float))]
            if not v:
                return None
            out[c] = round(sum(v) / len(v) * 100, 2)
        return out

    def fresh(self, corners):
        """Renkaat vaihdettiin: pinta 100 %, vaikka iRacingin lukema on vielä vanhan renkaan."""
        for c in corners:
            self.age[c], self.wd[c] = 0.0, 0.0
            if self.base:
                self.base[c] = 100.0

    def reading(self, w):
        """Uusi kulumalukema. Palauttaa {w1, used, wd, late} tai None. late = renkaat, joiden vaihtoa ei nähty (pintaa enemmän kuin edellisellä kerralla)."""
        if not w:
            return None
        if self.raw is None or min(w.values()) >= 99.9:          # ensimmäinen lukema tai uusi auto
            first, self.raw, self.base = self.raw is None, dict(w), dict(w)
            if min(w.values()) >= 99.9 and (first or max(self.wd.values()) < 0.3 or self.cur is None):
                self.fresh(CORNERS)
            return None
        if max(abs(w[c] - self.raw[c]) for c in CORNERS) <= 0.05:
            return None
        late = [c for c in CORNERS if w[c] > self.base[c] + 0.5]
        used = {c: round(max(0.0, (100.0 if c in late else self.base[c]) - w[c]), 2) for c in CORNERS}
        out = {"w1": {c: round(w[c], 1) for c in CORNERS}, "used": used, "wd": {c: round(self.wd[c], 2) for c in CORNERS}, "late": late}
        self.raw, self.base, self.wd = dict(w), dict(w), {c: 0.0 for c in CORNERS}
        skip, self.skip = self.skip, False                       # reset kesken ajon: renkaiden historiaa ei tiedetä, seuraava lukema on vain uusi lähtöpiste
        return out if max(out["wd"].values()) >= 0.3 and not skip else None

    def finish(self, why, t):
        r, self.cur = self.cur, None
        r["end"], r["_t1"] = why, t
        self.tail = r
        return self.row(r)

    def row(self, r):
        if r.get("end") and r["_dist"] < self.MIN_DIST and not r["laps"]:
            return r["_id"], None                        # siirtymä jäi alle kierroksen: lähdössä kirjattu rivi pois
        return r["_id"], {**{k: v for k, v in r.items() if not k.startswith("_") and v is not None}, "dist": round(r["_dist"], 2)}

    def service(self, q):
        """Varikkokäynnin yhteenveto ajon riville. Rengas on vaihdettu, kun sen PitSvFlags-bitti sammui huollon aikana (pelkkä pyyntö ei riitä) tai käyttölaskuri kasvoi."""
        chg, add = [c for i, c in enumerate(CORNERS) if q.get("_off", 0) & (1 << i) or c in q.get("_cnt", ())], q.get("_add", 0.0)
        q["pit"] = {"stall": round(q["_out"] - q["_t1"], 1), "add": round(add, 2) if add > 0.3 else 0, "ft": round(q.get("_ft", 0.0), 1), "act": round(q.get("_act", 0.0), 1), "ch": chg, "rep": q.get("_rep")}
        self.fresh(chg)
        return chg

    def step(self, src, info, sn, now):
        """Palauttaa kirjoitettavat rivit [(id, rivi)]."""
        wk, drv = info.get("WeekendInfo") or {}, info.get("DriverInfo") or {}
        out, t = [], src.get("SessionTime")
        if not isinstance(t, (int, float)):
            return out
        on = bool(src.get("IsOnTrack", False)) and not src.get("IsSpectator", False)
        stall, onpit = bool(src.get("PlayerCarInPitStall", False)), bool(src.get("OnPitRoad", False))
        fuel, done, pct = src.get("FuelLevel"), src.get("LapCompleted", 0) or 0, src.get("LapDistPct")
        flags = int(src.get("SessionFlags", 0) or 0)
        w, key = self.wear(src), (wk.get("SubSessionID"), sn)
        if key != self.key:
            if self.cur:
                out.append(self.finish("sessio", t))
            if self.key is None or key[0] != self.key[0]:    # uusi palvelin: auto ja renkaat ovat uudet
                self.new_car()
            else:                                        # seuraava sessio (aika-ajo, kisa) alkaa uusilla renkailla
                self.fresh(CORNERS)
            self.key, self.tail = key, None
        r, q = self.cur, self.tail
        ses = (info.get("SessionInfo") or {}).get("Sessions") or []
        stype = (ses[sn] if isinstance(sn, int) and 0 <= sn < len(ses) else {}).get("SessionType")
        race = "race" in str(stype or "").lower()
        if r is None and q:                              # ajon jälkeen: varikkoruudun aika, tankkaus, renkaat ja kuluma
            if t - q["_t1"] < 20 or stall:
                rd = self.reading(w)
                if rd and "w1" not in q:
                    q["w1"], q["used"], q["wd"], q["wsrc"] = rd["w1"], rd["used"], rd["wd"], q["end"]
                    if rd["late"]:                       # vaihto jäi näkemättä edellisessä pitissä: korjataan tämän ajon lähtörenkaat
                        q["chg"] = sorted(set(q.get("chg") or []) | set(rd["late"]), key=CORNERS.index)
                    out.append(self.row(q))
            if q["end"] == "pit" and on and stall:
                dt = max(0.0, min(5.0, t - q.get("_out", q["_t1"])))
                q["_out"] = t
                if isinstance(fuel, (int, float)):
                    if q.get("_fp") is not None and fuel > q["_fp"] + 0.002:
                        q["_ft"], q["_add"] = q.get("_ft", 0.0) + dt, q.get("_add", 0.0) + fuel - q["_fp"]
                    q["_fp"] = fuel
                if src.get("PitstopActive", False):
                    q["_act"] = q.get("_act", 0.0) + dt
                    act = True
                else:
                    act = False
                bits = int(src.get("PitSvFlags", 0) or 0) & 0x0F
                if act or q.get("_wact"):
                    q["_off"] = q.get("_off", 0) | (q.get("_bits", bits) & ~bits)
                q["_wact"], q["_bits"] = act, bits
                if (src.get("PitRepairLeft") or 0) > 0 or (src.get("PitOptRepairLeft") or 0) > 0:
                    q["_rep"] = True
                q.setdefault("_used0", {c: src.get(f"{c}TiresUsed") for c in CORNERS})
            if not on and not race and not q.get("_gone"):       # talliin: seuraavalla lähdöllä auto ja renkaat ovat uudet (kisassa kuskinvaihto ruudussa ei ole tallikäynti)
                if q["end"] != "pit" or t - q["_t1"] > 1:
                    q["_gone"] = True
                    if q["end"] == "pit" and q.get("_out"):
                        self.service(q)
                        out.append(self.row(q))
        if r is None:
            if not (on and not stall):
                self.pp = None
                return [x for x in out if x]
            chg = []
            if q and q.get("_gone"):
                self.fresh(CORNERS)
                self.skip = False
            elif q and q["end"] == "pit" and q.get("_out"):
                cnt = [(c, (q.get("_used0") or {}).get(c), src.get(f"{c}TiresUsed")) for c in CORNERS]
                q["_cnt"] = [c for c, u0, u1 in cnt if isinstance(u0, (int, float)) and isinstance(u1, (int, float)) and u1 > u0]
                chg = self.service(q)
                out.append(self.row(q))
            elif self.raw is None or w and min(w.values()) >= 99.9:
                self.reading(w)                          # auto haettiin uudestaan (Test Drive): uudet renkaat
            cont = q if q and q["end"] == "pit" and not q.get("_gone") else None      # sama auto jatkaa pitistä
            w0 = self.base
            me = next((d for d in drv.get("Drivers") or [] if d.get("CarIdx") == drv.get("DriverCarIdx")), {})
            sh, wing = setup_print(info.get("CarSetup"))
            self.cur = r = {"_id": f"{self.mid}-{int(now)}", "_dist": 0.0, "_done": done, "_lt": None, "_lf": fuel, "_pit": True, "_cau": False, "_prev": cont, "_tin": None,
                 "v": VERSION, "m": self.mid, "ts": int(now), "te": int(now), "car": me.get("CarScreenName"), "num": str(me.get("CarNumber") or ""), "user": me.get("UserName"),
                 "tid": wk.get("TrackID"), "track": wk.get("TrackDisplayName"), "st": stype, "sub": wk.get("SubSessionID"), "sn": sn,
                 "f0": round(fuel, 2) if isinstance(fuel, (int, float)) else None, "w0": {c: round(w0[c], 1) for c in CORNERS} if w0 else None,
                 "age0": {c: (round(a, 2) if a is not None else None) for c, a in self.age.items()} if any(a is not None for a in self.age.values()) else None,
                 "chg": chg or None, "prev": cont["_id"] if cont else None,
                 "tank": num(drv.get("DriverCarFuelMaxLtr")), "tp": num(drv.get("DriverCarMaxFuelPct")), "wp": num(me.get("CarClassWeightPenalty")), "wing": wing, "sh": sh,
                 "tt": src.get("TrackTempCrew"), "air": src.get("AirTemp"), "laps": []}
            if cont and q.get("_lt") is not None and done - q["_done"] in (0, 1):   # pittikierros jatkuu: aika mukaan pit lane lossia varten
                r["_done"], r["_lt"] = q["_done"], q["_lt"]
            out.append(self.row(r))                      # rivi heti lähdössä: Driver näkee ajon ja kysyy kuskin jo tallissa
            self.tail, self.pp = None, None
        # ajettu matka (renkaiden ikä)
        if isinstance(pct, (int, float)) and pct >= 0:
            if self.pp is not None:
                d = pct - self.pp
                d += 1 if d < -0.5 else 0
                if 0 < d < 0.2:
                    r["_dist"] += d
                    for c in CORNERS:
                        self.wd[c] += d
                        if self.age[c] is not None:
                            self.age[c] += d
            self.pp = pct
        # varikkotien aika edellisestä pitistä (sisään → ulos)
        if onpit and r["_tin"] is None and r["_dist"] > 0.5:
            r["_tin"] = t
        elif not onpit:
            q = r["_prev"]
            if q and q.get("_tin") is not None and q.get("pit") and "lane" not in q["pit"]:
                q["pit"]["lane"] = round(t - q["_tin"], 1)
                out.append(self.row(q))
            r["_prev"] = None
            if not stall:
                r["_tin"] = None
        r["_pit"] = r["_pit"] or onpit
        r["_cau"] = r["_cau"] or bool(flags & CAUTION)
        new = False
        if not on:                                       # ESC: laskurit ja bensa voivat nollautua samassa näytteessä
            r["te"] = int(now)
            out.append(self.finish("esc", t))
            return [x for x in out if x]
        if done > r["_done"]:
            if r["_lt"] is not None and done == r["_done"] + 1:
                used = r["_lf"] - fuel if isinstance(fuel, (int, float)) and isinstance(r["_lf"], (int, float)) else None
                wet = src.get("TrackWetness")
                r["laps"].append([round(t - r["_lt"], 3), round(used, 3) if used and used > 0 else None, (3 if r["_cau"] else 1) if r["_pit"] else 2 if r["_cau"] else 0, wet if isinstance(wet, int) else None])
                r["laps"], new = r["laps"][-60:], True
            r["_done"], r["_lt"], r["_lf"], r["_pit"], r["_cau"] = done, t, fuel, onpit, bool(flags & CAUTION)
        elif done < r["_done"]:                          # reset: auto palautettiin, uusi ajo alkaa
            out.append(self.finish("reset", t))
            self.tail, self.skip = None, r["_dist"] >= 0.3      # lähdössä laskuri voi käydä 0 -> -1: se ei ole reset kesken ajon
            return [x for x in out if x]
        r["te"] = int(now)
        if isinstance(fuel, (int, float)):
            r["f1"] = round(fuel, 2)
        if stall:
            tin = r["_tin"]
            out.append(self.finish("pit", t))
            self.tail["_tin"], self.tail["_fp"] = tin, fuel if isinstance(fuel, (int, float)) else None
        elif new:
            out.append(self.row(r))
        return [x for x in out if x]


def swap_address(text):
    """RacePalmin kuskinvaihtojen osoite (Hallintapaneeli > Kuljettajanvaihdot > Samat tiedot JSON-muodossa) tai "".
    CSV-osoite muutetaan JSON-osoitteeksi (sama polku)."""
    t = str(text or "").strip()
    m = re.match(r"^(https://[A-Za-z0-9.-]+/[A-Za-z0-9_./-]*/)(drivers\.json|[A-Za-z0-9_-]+\.csv)$", t)
    return m.group(1) + "drivers.json" if m else ""


def _iso(t):
    """ISO-aika (UTC) sekunteina tai None."""
    try:
        return datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _toks(name):
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", str(name or "").lower()) if not unicodedata.combining(c))
    return re.sub(r"[^a-z\s-]", "", t).replace("-", " ").split()


def match_driver(name, roster):
    """RacePalmin nimi → Pitwallin kuskilistan nimi: sama nimi (ääkköset ja kirjainkoko ohitetaan), sama etu- ja sukunimi, tai listan
    pelkkä etu- tai sukunimi, jos osumia on yksi. Muuten RacePalmin nimi sellaisenaan."""
    q, R = _toks(name), [(d, _toks(d)) for d in roster or [] if d]
    for ok in (lambda t: t == q, lambda t: len(t) > 1 and len(q) > 1 and (t[0], t[-1]) == (q[0], q[-1]), lambda t: len(t) == 1 and t[0] in (q[0], q[-1])):
        hit = [d for d, t in R if q and t and ok(t)]
        if len(hit) == 1:
            return hit[0]
    return str(name or "").strip()


class SwapFeed:
    """3.27: kuskinvaihdot RacePalmista (LAN-kisa: kuski vaihtuu rigillä samalla iRacing-tilillä, joten iRacing ei näe vaihtoa).
    Tiimi merkitsee vaihdon RacePalmin linkistä, ja Bridge lukee 15 s välein, kuka omissa autoissa on nyt ja mistä alkaen.
    Osoite on salainen: se on vain tämän koneen asetustiedostossa, ei kisan datassa eikä lokissa. Muiden tiimien rivejä käytetään
    vain, kun Pitwallin asetuksissa on "Kilpailijoiden kuskit" käytössä (3.28, oletus pois)."""
    EVERY, NEAR, AHEAD, FIX, OLD = 15, 900, 600, 1500, 6 * 3600   # hakuväli; merkintä enintään 15 min pitin jälkeen tai 10 min ennen; kierrosta saa tarkentaa; vanhin merkintä ennen kisaa

    def __init__(self, url):
        self.url, self.cars, self.ok_ts, self.err, self.said = url, {}, None, None, None
        self.hist, self.done, self.warned = {}, {}, set()

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()
        return self

    def loop(self):
        while True:
            self.poll()
            time.sleep(self.EVERY)

    def poll(self):
        try:
            d = json.loads(http("GET", self.url))
            cars = {str(c.get("number")): (c.get("driver"), _iso(c.get("since"))) for c in d["cars"] if isinstance(c, dict)}
            self.cars, self.ok_ts, self.err = cars, wall(), None
            self.name = (d.get("round") or {}).get("name") or ""
        except HttpError as e:
            self.err = "osoite ei kelpaa (onko RacePalmissa luotu uusi osoite?)" if e.code in (401, 403, 404, 410) else f"palvelin vastasi {e.code}"
        except Exception as e:
            self.err = f"ei yhteyttä ({type(e).__name__})"
        if self.err != self.said:                    # vain muutokset ikkunaan, ei osoitetta
            log(f"RacePalmin kuskinvaihdot: {self.err}. Viimeisin tieto jää voimaan." if self.err else "RacePalmin kuskinvaihdot: yhteys toimii.")
            self.said = self.err
        return not self.err

    def state(self):
        return {"ok": not self.err and self.ok_ts is not None, "ts": round(self.ok_ts) if self.ok_ts else None}

    def track(self, num, lap, pit, now):
        """Auton kierrokset ja varikolla käynnit muistiin: merkinnän kellonajasta saadaan pitin kierros."""
        h = self.hist.setdefault(num, {"laps": [], "pits": []})
        if isinstance(lap, int) and lap >= 0 and (not h["laps"] or h["laps"][-1][1] != lap):
            h["laps"].append((now, lap))
        P = h["pits"]
        if pit:
            if not P or P[-1][1] is not None:
                P.append([now, None, lap])
            elif isinstance(lap, int) and lap >= 0:
                P[-1][2] = lap                       # maaliviiva voi olla varikolla: kierros lähtöhetkellä
        elif P and P[-1][1] is None:
            P[-1][1] = now

    def lap_of(self, num, since, start, pits=()):
        """Merkinnän kierros: lähin varikkokäynti (enintään 15 min aiemmin tai 10 min myöhemmin), muuten autolla silloin täynnä olleet kierrokset. Ennen lähtöä 0."""
        if since <= start:
            return 0
        h = self.hist.get(num) or {"laps": [], "pits": []}
        P = [(t0, t1, l) for t0, t1, l in h["pits"] if isinstance(l, int) and l > 0]
        P += [(t - 60, t, l) for t, l in pits if l > 0 and not any(abs(l - p[2]) <= 1 for p in P)]
        dist = lambda p: p[0] - since if since < p[0] else 0 if p[1] is None else max(0, since - p[1])   # 3.28: kesken oleva pitti ei vedä vanhaa merkintää
        near = min(P, key=dist, default=None)
        if near and dist(near) <= (self.AHEAD if since < near[0] else self.NEAR):
            return near[2]
        L = [l for t, l in h["laps"] if t <= since]
        if L or not h["laps"]:
            return L[-1] if L else None
        t0, l0 = h["laps"][0]                        # merkintä ajalta ennen tämän Bridgen käynnistystä: arvio tasaisella vauhdilla
        return int(l0 * (since - start) / max(1, t0 - start))

    def plan(self, num, known, roster, now, start, pits=(), me=""):
        """Mitä kirjauksiin muutetaan: [(avain, arvo tai None = poista)]. known = drivers/{num}/swaps kannasta (objekti tai taulukko)."""
        name, since = self.cars.get(num) or (None, None)
        if not name or since is None or since < start - self.OLD:
            return []                                # ei merkintää, tai testimerkintä ennen kisapäivää
        lap = self.lap_of(num, min(since, now), start, pits)
        if lap is None:
            return []
        name, at = match_driver(name, roster), int(round(since))
        items = list(known.items()) if isinstance(known, dict) else list(enumerate(known or []))
        K = sorted(((k, x) for k, x in items if isinstance(x, dict) and x.get("name")), key=lambda q: (q[1].get("lap") or 0, q[1].get("ts") or 0))
        mine = [(k, x) for k, x in K if x.get("at") == at]
        out, val = [], {"lap": lap, "name": name, "ts": at * 1000, "at": at, "src": "racepalm", "by": me}
        # RacePalmista poistettu merkintä: sitä uudemmat RacePalm-kirjaukset pois (käsin Pitwallissa muokattuihin ei kosketa)
        late = [(k, x) for k, x in K if x.get("src") == "racepalm" and str(k).startswith("rp") and (x.get("at") or 0) > at]
        out += [(k, None) for k, _ in late]
        if mine:
            self.done[(num, at)] = True
            k, x = mine[-1]
            if str(k).startswith("rp") and x.get("by") == me and now - at < self.FIX and (x.get("lap") != lap or x.get("name") != name):
                out.append((k, val))                 # pitti tuli vasta merkinnän jälkeen, tai kuski korjattiin
            return out
        if self.done.get((num, at)) and K:
            return out                               # kirjattu jo kerran ja poistettu Pitwallissa: ei takaisin
        K = [(k, x) for k, x in K if (k, None) not in out]
        last = K[-1][1] if K else None
        if last and last["name"] == name:
            return out                               # sama kuski on jo kirjattu (Driverin kysymys tai Pitwall)
        if last and (last.get("ts") or 0) / 1000 > at + 60 and (last.get("lap") or 0) >= lap:
            if (num, at, last["name"]) not in self.warned:
                self.warned.add((num, at, last["name"]))
                log(f"Kuskinvaihto #{num}: RacePalmissa on yhä {name}, Sorsassa uudempi kirjaus {last['name']}. Sorsan kirjaus jää voimaan.")
            return out
        if last and last.get("src") == "racepalm" and str(K[-1][0]).startswith("rp") and last.get("lap") == lap and lap > 0:
            out.append((K[-1][0], None))             # väärä kuski korjattu saman pitin aikana
        self.done[(num, at)] = True
        return out + [(f"rp{at}", val)]


class Pusher:
    """Lähettää datan Sorsa Pitwalliin (Firebase). Oma auto 2 s, kenttä 5 s, sessio 10 s välein."""

    def __init__(self, key, field_s=10, pos_s=2):
        self.base = f"{DB_URL}/e/{key}/d"       # Pitwallin data
        self.tel_best = {}                      # (sessio, auto, kuski) -> paras lähetetty kierros telemetriana
        self.sbase = f"{DB_URL}/e/{key}/s"      # osuusajat (Coach), erillään jotta Pitwall ei lataa niitä
        self.pbase = f"{DB_URL}/e/{key}/p"      # ajavan auton koko live-data Sorsa Plannerille
        self.rules, self.machine = {}, (os.environ.get("COMPUTERNAME") or socket.gethostname() or "kone")[:40]
        self.field_s, self.pos_s = max(3, float(field_s)), max(1, float(pos_s))
        self.q, self.lock, self.last = {}, threading.Lock(), {}
        self.pq = {}                              # 3.17: PATCH-jono (vain muuttuneet arvot), yhdistetään polkukohtaisesti
        self.fbase, self.ffull, self.resync = None, 0.0, True   # kentän viimeksi jonoon pantu tila: muutokset tätä vastaan
        self.ok, self.fail = 0, 0
        self.clean_t = tick()                     # milloin jono viimeksi lähti kokonaan (yhteysvahti)
        self.stall, self.stint, self.pit_entries = False, None, {}     # oman auton pittihistoria
        self.sent_lap = None                     # oman auton kierrokset kuskitilastoihin
        self.sess = None                         # uusi sessio tyhjentää oman auton historian
        self.fuph = None                         # tasoitettu FuelUsePerHour ennen ensimmäisiä kierroksia
        self.sec, self.secsess = Sectors(), None  # osuusajat kaikille autoille (Sorsa Coach)
        self.vmh, self.vmx = {}, {}               # 3.17: autojen Vmax-historia ja mediaani kenttään
        self.cache, self.bgq = {}, queue.Queue()   # Firebase-haut taustalla: lukusilmukka ei koskaan odota verkkoa
        self.rv_known, self.rv_seen = {}, {}      # 3.28: kilpailijoiden kuskinvaihdot (välimuisti)
        self.feed = None                          # 3.27: kuskinvaihdot RacePalmista (SwapFeed), jos osoite on asetettu
        self.leader = True                        # kirjoittaako tämä Bridge kentän (vain yksi kerrallaan)
        threading.Thread(target=self.loop, daemon=True).start()
        threading.Thread(target=self.bg_loop, daemon=True).start()
        threading.Thread(target=self.clock_loop, daemon=True).start()

    def bg(self, fn):
        """Aja verkkoa odottava työ taustasäikeessä."""
        self.bgq.put(fn)

    def bg_loop(self):
        while True:
            fn = self.bgq.get()
            try:
                fn()
            except Exception as e:
                log(f"Taustatyö epäonnistui: {e}")

    def clock_loop(self):
        """Mittaa koneen kellon eron Firebasen palvelinaikaan (paras kolmesta, kierrosviive puolitettuna) 5 min välein."""
        me = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in self.machine)
        while True:
            best = None
            for _ in range(3):
                try:
                    t0 = tick()
                    srv = float(json.loads(http("PUT", self.url(f"clk/{me}"), b'{".sv":"timestamp"}'))) / 1000
                    t1 = tick()
                    if best is None or t1 - t0 < best[0]:
                        best = (t1 - t0, srv - (t0 + t1) / 2)
                except Exception:
                    pass
            if best:
                first = not CLOCK["ok"]
                CLOCK["off"], CLOCK["ok"] = best[1], True
                if first and abs(best[1]) > 2:
                    log(f"Koneen kello on {abs(best[1]):.0f} s {'jäljessä' if best[1] > 0 else 'edellä'}. Sorsa käyttää palvelimen aikaa, mutta korjaa Windowsin kello (Asetukset > Aika > Synkronoi nyt).")
            time.sleep(300 if best else 30)

    def fetch(self, path, every):
        """Viimeisin taustalla haettu arvo; uusi haku käynnistyy every sekunnin välein. Ei odota."""
        def load(p=path):
            try:
                self.cache[p] = self.read(p)
            except Exception:
                self.cache.setdefault(p, None)       # hakuvirhe ei korvaa aiemmin haettua arvoa (3.20)
        if self.due("f:" + path, every):
            self.bg(load)
        return self.cache.get(path)

    def net_sample(self, src):
        """3.22: iRacing-yhteyden laatu minuutin ajalta. ChanQuality on 0–1 (normaali yli 0,99), ChanAvgLatency sekunteja."""
        q, lat = src.get("ChanQuality"), src.get("ChanAvgLatency")
        if isinstance(q, (int, float)) and isinstance(lat, (int, float)) and q > 0:
            now, S = tick(), getattr(self, "chan", None)
            if S is None:
                S = self.chan = []
            S.append((now, min(1.0, q), lat))
            while S and now - S[0][0] > 60:
                S.pop(0)

    def net_state(self):
        """3.22: Pitwallin yhteysvahti: iRacing-yhteys, lähetysjono, hylätyt tiedot, viimeisin katko ja datankulutus."""
        now, o = tick(), {}
        S = [x for x in getattr(self, "chan", None) or [] if now - x[0] <= 60]
        if S:
            o["png"] = round(1000 * sum(x[2] for x in S) / len(S))
            o["q"] = round(100 * sum(x[1] for x in S) / len(S), 1)
        age = now - getattr(self, "clean_t", now)
        if age > 15:
            o["qage"], o["err"] = round(age), (getattr(self, "err", None) or None)
        b = getattr(self, "badlast", None)
        if b:
            o["rej"] = {"n": self.bad, "p": b[0], "ts": round(b[1])}
        if getattr(self, "cut", None):
            o["cut"] = self.cut
        h = (time.monotonic() - NET["t0"]) / 3600
        if h > 0.05:
            o["rxh"], o["txh"] = round(NET["rx"] / 1e6 / h, 1), round(getattr(self, "txd", 0) / 1e6 / h, 1)
        return o

    def heartbeat(self, src=None, drv=None, drivers=(), passive=None, sub=None, ir=True):
        """Bridge-tilanäkymä (bridges/{kone}). ir=False: Bridge käynnissä, iRacing kiinni. passive: syy, miksi ei lähetetä."""
        drv = drv or {}
        me_d = next((d for d in drivers if d.get("CarIdx") == drv.get("DriverCarIdx")), {})
        if me_d:
            self.mycar = str(me_d.get("CarNumber") or "") or None
        g = (lambda k, d=None: src.get(k, d)) if src is not None else (lambda k, d=None: d)
        self.put(f"bridges/{''.join(ch if ch.isalnum() or ch in '-_' else '-' for ch in self.machine)}", {
            "v": VERSION, "machine": self.machine, "ts": wall(), "clk": round(CLOCK["off"], 1),
            "car": str(me_d.get("CarNumber") or "") if me_d else (getattr(self, "mycar", None) or ""), "user": me_d.get("UserName"),
            "driving": bool(g("IsOnTrack", False)) and not g("IsSpectator", False),
            "spectator": bool(g("IsSpectator", False)), "elect": not passive and ir, "lead": self.leader and not passive and ir,
            "queue": len(self.q), "ir": bool(ir), "replay": bool(getattr(self, "replay", False)),
            "passive": passive or None, "sub": sub, "rp": self.feed.state() if getattr(self, "feed", None) else None, **self.net_state()})

    def session_lock(self, wk, stype):
        """Kisan sessiolukko (3.16): kisaan kirjoittaa vain Bridge, joka on samassa iRacing-sessiossa (SubSessionID) kuin kisa.
        Jos kone siirtyy Offline Testingiin tai toiselle palvelimelle, Bridge lakkaa kirjoittamasta eikä tyhjennä mitään.
        Palauttaa syyn, jos ei saa kirjoittaa, muuten None. Uusi tapahtuma voi ottaa avaimen käyttöön, kun edellinen
        sessio on hiljentynyt (kisa: 12 h, muut: 3 min)."""
        sub = wk.get("SubSessionID")
        if "session" not in self.cache or "secmeta" not in self.cache:
            self.fetch("session", 15), self.fetch("secmeta", 60)
            return "odotetaan kisan tietoja"
        cur, meta = self.fetch("session", 15), self.fetch("secmeta", 60)
        ssub = cur.get("sub") if isinstance(cur, dict) else None
        if ssub is None and isinstance(meta, dict):
            ssub = meta.get("sub")
        if ssub is None or ssub == sub:
            return None
        age = wall() - ((cur.get("ts") if isinstance(cur, dict) else 0) or 0)
        if age < 180:
            return f"kisassa on toinen iRacing-sessio käynnissä ({ssub}, tämä kone {sub})"
        if isinstance(cur, dict) and str(cur.get("type") or "").lower().startswith("race") and age < 12 * 3600:
            return "tähän avaimeen on ajettu kisa alle 12 h sitten toisessa sessiossa"
        if "offline" in str(stype or "").lower():
            return "Offline Testing ei kirjoita kisaan, jossa on jo dataa"
        return None

    def elect(self, now):
        """Vain yksi Bridge kirjoittaa kentän, paikat, pysähdykset, osuusajat ja session: ajava kone ensin,
        sitten koneen nimen mukaan. Jos johtaja hiljenee 30 s, seuraava jatkaa. Vanhat Bridget kirjoittavat aina."""
        br = self.fetch("bridges", 10)
        if not isinstance(br, dict):
            self.leader = True
            return
        me = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in self.machine)
        live = [(not b.get("driving"), k) for k, b in br.items() if isinstance(b, dict) and b.get("elect") and not b.get("passive") and now - (b.get("ts") or 0) < 30]
        self.leader = not live or min(live)[1] == me or me not in [k for _, k in live]

    def due(self, name, every):
        now = tick()
        if now - self.last.get(name, 0) >= every:
            self.last[name] = now
            return True
        return False

    PUBLIC = ("field", "session", "temps", "pos", "trackmap")   # järjestäjän julkiseen näyttöön kopioitava ajanotto

    def put(self, path, data):
        with self.lock:
            self.q[path] = data       # uusin korvaa vanhan, jos verkko on hidas
            self.pq.pop(path, None)   # koko arvo korvaa odottavat muutokset
            pub = getattr(self, "pub", None)
            if pub and path.split("/")[0] in self.PUBLIC:
                self.q["pub:" + path] = data   # vain ajanotto, ei tiimin bensaa, renkaita, suunnitelmia eikä viestejä
                self.pq.pop("pub:" + path, None)

    def patch(self, path, upd):
        """3.17: muuttuneet arvot (Firebasen monipolkupäivitys, avaimet kuten rows/3/prog). Lähtee PUT-jonon jälkeen."""
        with self.lock:
            self.pq.setdefault(path, {}).update(upd)
            if getattr(self, "pub", None) and path.split("/")[0] in self.PUBLIC:
                self.pq.setdefault("pub:" + path, {}).update(upd)

    FIELD_FULL_S = 300   # koko kenttä varmuuden vuoksi 5 min välein (ja aina kun autot/lähettäjä vaihtuu tai lähetys epäonnistui)

    def put_field(self, rows, now):
        """3.17: kenttä on avaimilla autoittain (field/cars/n{numero}) ja lähetetään muutoksina edelliseen nähden: noin 14 %
        koko taulukosta. Avaimet autoittain (ei rivinumeroittain), jotta kaksi hetkellisesti yhtä aikaa lähettävää Bridgeä ei
        sotke rivejä keskenään, eikä ohitus lähetä rivejä uudelleen (vain pos muuttuu). Sivut tekevät tästä sijaintijärjestetyn
        rows-listan (core: view), joten näkyvä data on sama kuin ennen."""
        cur = {"n" + str(r.get("num")): r for r in json.loads(json.dumps(rows, default=str))}
        base = self.fbase
        w = self.fetch("field/w", 10)                  # kirjoittiko toinen Bridge välissä? Silloin koko kenttä (ei muutoksia vieraan päälle)
        if isinstance(w, str) and w != self.machine and base is not None and now - self.ffull > 15:
            self.resync = True
        if base is None or self.resync or set(base) != set(cur) or now - self.ffull >= self.FIELD_FULL_S:
            self.resync = False
            self.put("field", {"ts": now, "w": self.machine, "cars": cur})
            self.ffull = now
        else:
            upd = {"ts": now, "w": self.machine}
            for key, r in cur.items():
                o = base[key]
                for k, v in r.items():
                    if o.get(k) != v:
                        upd[f"cars/{key}/{k}"] = v
                for k in o:
                    if k not in r:
                        upd[f"cars/{key}/{k}"] = None
            self.patch("field", upd)
        self.fbase = cur

    SPLIT = ("sec", "secu", "secb", "secsess", "secmeta", "track")

    def track_map(self, src, wk):
        """Ratakartta Pitwalliin, jos kisan tietokannassa ei vielä ole karttaa tälle radalle."""
        tid = wk.get("TrackID")
        if tid is None:
            return
        if getattr(self, "tm_tid", None) != tid:
            self.tm_tid, self.tm, self.tm_need, self.tm_ready = tid, TrackMap(), None, None
            self.bg(lambda: setattr(self, "tm_need", self.get(f"trackmap/{tid}/len") is None))
        if self.tm_need is False:
            return
        m = self.tm.step(src) if self.tm_ready is None else None
        if m:
            self.tm_ready = m
        if self.tm_ready and self.tm_need:
            m = self.tm_ready
            self.put(f"trackmap/{tid}", {**m, "tid": tid, "name": wk.get("TrackDisplayName"), "v": VERSION, "ts": wall()})
            self.tm_need = False
            log(f"Ratakartta tallennettu Pitwalliin ({wk.get('TrackDisplayName')}, {m['len']} m).")

    @staticmethod
    def pit_order(src):
        """3.21: black boxiin tilattu pitti ajavalta koneelta: lisättävä bensa (l) ja valinnat (PitSvFlags). Katsojalla arvot ovat nollia."""
        f, b = src.get("PitSvFuel"), src.get("PitSvFlags")
        if not src.get("IsOnTrack", False) or not isinstance(f, (int, float)) or not isinstance(b, (int, float)):
            return {}
        o = {"svF": round(f, 1), "svB": int(b) & 0x7F}
        for k, v in (("rep", "PitRepairLeft"), ("opt", "PitOptRepairLeft")):       # korjausaika sekunteina: iRacing kertoo sen, kun auto on varikolla
            x = src.get(v)
            if isinstance(x, (int, float)) and x > 0.5 and src.get("OnPitRoad", False):
                o[k] = round(x)
        fr = src.get("FastRepairAvailable")
        if isinstance(fr, int):
            o["frA"] = fr                                                          # jäljellä olevat fast repairit (255 = rajaton)
        return o

    def new_session(self, num0, sess, known):
        mark = {"sub": sess[0], "sn": sess[1]}
        old = self.get(f"carsess/{num0}")
        if isinstance(old, dict) and old.get("sub") == mark["sub"] and old.get("sn") == mark["sn"]:
            return                                    # sama sessio: Bridge vain käynnistettiin uudelleen
        if known or isinstance(old, dict):
            # kuskinvaihdot talteen session mukaan, jotta Sorsa Coach tietää Practicen kuskit myöhemmin
            prev = self.get(f"drivers/{num0}")
            if prev and isinstance(old, dict):
                self.put(f"drivershist/{old.get('sn')}/{num0}", prev)
            # harjoituksen/aika-ajon pitit, kierrokset ja kuskinvaihdot eivät sekoitu kisaan
            for path in (f"pits/{num0}", f"laps/{num0}", f"drivers/{num0}", f"events/{num0}", f"fb/{num0}",
                         f"pitsx/{num0}", f"pitsfuel/{num0}", f"pitin/{num0}", f"pitnote/{num0}"):
                self.put(path, None)
            # 3.20: koko kentän yhteiset tiedot tyhjentää vain session ensimmäinen Bridge: myöhemmin mukaan tuleva
            # auto (useita tiimejä samassa kisassa) ei saa pyyhkiä muiden jo kertynyttä pittihistoriaa
            if self.get("stopssess") != mark:
                for path in ("stops", "pitlane", "sc"):
                    self.put(path, None)
                alld, team = self.get("drivers"), self.get("config/cars")
                for n in (alld if isinstance(alld, dict) else {}):   # 3.28: edellisen session kilpailijoiden kuskit
                    if n != num0 and n not in (team if isinstance(team, dict) else {}):
                        self.put(f"drivers/{n}", None)
                self.put("stopssess", mark)
            log("Uusi sessio: oman auton pittihistoria, kierrokset ja kuskinvaihdot nollattiin Pitwallissa.")
        self.put(f"carsess/{num0}", mark)

    def swap_mode(self):
        m = (self.rules or {}).get("swapMode")
        return m if m in ("auto", "manual") else ("auto" if getattr(self, "etype", "lan") == "online" else "manual")

    def auto_swaps(self, src, drivers, sn):
        """Online-kisa: tiimiauton kuljettajanimi vaihtuu iRacingissa, kun kuski vaihtuu (driver swap). 3.16:
        jokainen vaihto omana merkintänään drivers/{auto}/swaps/k{kierros}_{nimi} (sama vaihto kahdelta Bridgeltä = sama avain,
        eikä yksi kirjaus voi pyyhkiä historiaa). Vaihdon hetkellä iRacing antaa kierrosmääräksi -1: odotetaan kelvollista.
        Aloittava kuski kirjataan kisan alussa. Kun kuskit vaihtuvat rigillä samalla tunnuksella (RT24h), tila on "manual"."""
        if self.swap_mode() != "auto" or not getattr(self, "team", None):
            return
        if getattr(self, "sw_sn", None) != sn:
            self.sw_sn, self.sw_seen = sn, {}
        laps = src.get("CarIdxLapCompleted") or []
        for d in drivers:
            num, name, i = str(d.get("CarNumber")), d.get("UserName"), d.get("CarIdx")
            if num not in self.team or not name or self.sw_seen.get(num) == name:
                continue
            lap = laps[i] if i is not None and i < len(laps) and isinstance(laps[i], int) else None
            if lap is None or lap < 0:
                continue                                  # vaihto käynnissä: kierros ei vielä kelvollinen
            path = f"drivers/{num}/swaps"
            if path not in self.cache:
                self.fetch(path, 30)
                continue                                  # tunnetaan ensin aiempi historia
            known = self.fetch(path, 30)
            known = [x for x in (known.values() if isinstance(known, dict) else known or []) if isinstance(x, dict)]
            last = max(known, key=lambda x: (x.get("lap") or 0, x.get("ts") or 0)) if known else None
            first = num not in self.sw_seen
            self.sw_seen[num] = name
            if first and last and last.get("name") == name:
                continue                                  # sama kuski kuin historiassa: ei uutta vaihtoa
            if first and not last and lap > 1:
                log(f"Kuskinvaihdot #{num}: historia puuttuu, kirjataan {name} kierroksesta {lap} (aloittaja ei tiedossa).")
            key = "k%d_%s" % (lap, re.sub(r"[^A-Za-z0-9]", "", name)[:24] or "x")
            self.put(f"{path}/{key}", {"lap": lap, "name": name, "ts": int(wall() * 1000), "auto": True, "by": self.machine})
            self.cache.pop(path, None)
            log(f"Kuskinvaihto #{num}: {name} (kierros {lap})")

    def feed_swaps(self, src, drivers, sn, race):
        """3.27: RacePalmiin merkityt vaihdot omille autoille → drivers/{auto}/swaps/rp{merkinnän aika}. Sama avain kaikilta Bridgeiltä."""
        F = getattr(self, "feed", None)
        if not F:
            return
        now, laps, pit = wall(), src.get("CarIdxLapCompleted") or [], src.get("CarIdxOnPitRoad") or []
        if getattr(self, "feed_sn", None) != sn:
            self.feed_sn, F.hist, F.done, self.rv_known, self.rv_seen = sn, {}, {}, {}, {}
            self.cache.pop("drivers", None), self.last.pop("f:drivers", None)
        team, riv = getattr(self, "team", None) or set(), bool((self.rules or {}).get("rivalDrv"))
        cars = {str(d.get("CarNumber")): d.get("CarIdx") for d in drivers if riv or str(d.get("CarNumber")) in team}
        FEED["cars"] = {n: v for n, v in F.cars.items() if n in cars} if race else {}
        for num, i in cars.items():
            if isinstance(i, int) and i < len(laps):
                F.track(num, laps[i], bool(pit[i]) if i < len(pit) else False, now)
        if not race or not self.due("feed", 5):
            return
        if self.swap_mode() == "auto":
            if self.due("feedauto", 3600):
                log("RacePalmin kuskinvaihtoja ei käytetä: Pitwallin asetuksissa vaihdot kirjataan automaattisesti iRacingista.")
            return
        st, cfg = src.get("SessionTime"), self.fetch("config/cars", 60)
        start = now - st if isinstance(st, (int, float)) and st >= 0 else now
        every = self.fetch("drivers", 900) if riv else None   # kilpailijat yhdellä haulla 15 min välein: omat kirjaukset ovat välimuistissa
        for num in cars:
            path, own = f"drivers/{num}/swaps", num in team
            if num not in F.cars:
                continue
            if own:
                known = self.fetch(path, 10)
                if path not in self.cache:
                    continue
            else:
                if "drivers" not in self.cache:
                    continue
                if self.rv_seen.get(num) is not every:         # uusi haku kannasta; oma, vielä matkalla oleva kirjaus säilyy
                    got = ((every or {}).get(num) or {}).get("swaps") if isinstance(every, dict) else None
                    got = got if isinstance(got, dict) else {str(i): x for i, x in enumerate(got or [])}
                    old = self.rv_known.get(num) or {}
                    self.rv_known[num] = {**got, **{k: v for k, v in old.items() if v.get("by") == self.machine and now - (v.get("w") or 0) < 60}}
                    self.rv_seen[num] = every
                known = self.rv_known.get(num) or {}
            P = [] if not own else [(v["ts"], v["lap"]) for q in (self.fetch(f"pits/{num}", 30), self.fetch(f"pitsx/{num}", 30)) if isinstance(q, dict)
                 for v in q.values() if isinstance(v, dict) and isinstance(v.get("lap"), int) and isinstance(v.get("ts"), (int, float))]
            c = cfg.get(num) if isinstance(cfg, dict) else None
            for k, v in F.plan(num, known, (c or {}).get("drivers"), now, start, P, self.machine):
                self.put(f"{path}/{k}", v)
                cur = dict(known) if isinstance(known, dict) else {str(i): x for i, x in enumerate(known or [])}
                cur.pop(k, None)
                if v:
                    cur[k] = v
                if own:
                    self.cache[path] = cur                     # oma kirjaus näkyy heti, vaikka haku on 10 s vanha
                else:
                    if v:
                        cur[k] = {**v, "w": now}
                    self.rv_known[num] = cur
                known = cur
                log(f"Kuskinvaihto #{num} RacePalmista: " + (f"{v['name']} (kierros {v['lap']})" if v else "poistettu tai korjattu merkintä pois"))

    def url(self, path):
        if path.startswith("p:"):                    # 3.17: polut, joita Pitwallin päästriimi ei lataa (kartta, Bridgejen tila)
            return f"{self.pbase}/{path[2:]}.json"
        if path.startswith("pub:"):                  # järjestäjän julkinen kisa (eri avain)
            return f"{DB_URL}/e/{self.pub}/d/{path[4:]}.json"
        if path.startswith("live/"):                 # Sorsa Plannerin live-data: p/{auto}
            return f"{self.pbase}/{path[5:]}.json"
        return f"{self.sbase if path.split('/')[0] in self.SPLIT else self.base}/{path}.json"

    def read(self, path):
        """Arvo kannasta; verkkovirhe nostaa poikkeuksen (tyhjä arvo = None)."""
        return json.loads(http("GET", self.url(path)) or b"null")

    def get(self, path):
        try:
            return self.read(path)
        except Exception:
            return None

    def sectors(self, src, info, sn, drivers):
        """Osuusajat session mukaan: sec/{sessio}/{numero}/l{kierros} kaikille autoille ja
        secu/{sessio}/{numero}/l{kierros} ajavan auton understeer. Practice ja Qualify säilyvät kuskivertailua varten;
        tyhjennys vain, kun alkaa kokonaan uusi tapahtuma (SubSessionID)."""
        wk = info.get("WeekendInfo") or {}
        sess = (wk.get("SubSessionID"), wk.get("SessionID"), sn)
        tid, tl = wk.get("TrackID"), num(wk.get("TrackLength"))
        if sess != self.secsess:
            self.secsess = sess
            self.sec.reset(tid, tl * 1000 if tl else None)
            self.vmh, self.vmx = {}, {}
            meta = {"sub": wk.get("SubSessionID"), "sid": wk.get("SessionID")}

            def clear_if_new(meta=meta):
                try:                              # haun virhe ei saa tyhjentää dataa (ennen None = "uusi tapahtuma")
                    old = self.read("secmeta")
                except Exception:
                    return
                if old != meta:   # uusi tapahtuma: tyhjennä vain kerran, myöhemmin käynnistyvä Bridge ei poista dataa
                    self.put("sec", None)
                    self.put("secu", None)
                    self.put("secb", None)
                    self.put("secsess", None)
                    self.put("p:tel", None)       # kierrostelemetria: edellisen tapahtuman kierrokset pois (sama sessionumero)
                    self.put("p:telx", None)
                    self.put("secmeta", meta)
                    self.put(f"secsess/{sn}", stype)      # tyhjennyksen jälkeen uudelleen (tyhjennys ajetaan taustalla)
            ses = (info.get("SessionInfo") or {}).get("Sessions") or []
            cur = ses[sn] if 0 <= sn < len(ses) else {}
            stype = {"type": cur.get("SessionType"), "name": cur.get("SessionName")}
            self.put(f"secsess/{sn}", stype)
            self.bg(clear_if_new)
            if self.sec.bm:
                self.put(f"track/{tid}", {"b": self.sec.bm, "src": "preset", "tl": self.sec.tl})
        s = self.sec
        if not s.bm:                                         # toinen Bridge on ehkä jo tunnistanut rajat
            got = self.fetch(f"track/{tid}", 30)
            if isinstance(got, dict) and got.get("b"):
                s.set_bounds(got["b"], "jaettu")
        me = (info.get("DriverInfo") or {}).get("DriverCarIdx")
        driving = bool(src.get("IsOnTrack", False)) and not src.get("IsSpectator", False)
        if self.due("mini", 30):                             # minisektorit tiimin autoille ja oman luokan autoille
            team = self.fetch("config/cars", 60)
            mine = next((d for d in drivers if d.get("CarIdx") == me), {})
            s.mini = set(team.keys() if isinstance(team, dict) else []) | {str(d.get("CarNumber")) for d in drivers if mine and d.get("CarClassID") == mine.get("CarClassID") and not d.get("CarIsPaceCar")}
        had = s.bm
        s.step(src, drivers, me, driving)
        for carnum, rec, own in s.out:
            if not carnum:
                continue
            if rec.get("vx") and not rec.get("pit"):           # 3.17: kentän Vmax (viimeisten kierrosten mediaani, imukierrokset pois)
                h = self.vmh.setdefault(carnum, [])
                h.append((max(v for v in rec["vx"] if v is not None), rec.get("tow", 0), rec.get("lt") or 0))
                del h[:-8]
                lim = _median([lt for _, _, lt in h]) * 1.1       # turva-auto- ja keltaisen lipun kierrokset pois
                ok = [(v, tw) for v, tw, lt in h if lt <= lim]
                clean = [v for v, tw in ok if not tw]
                use = clean if len(clean) >= 3 else [v for v, _ in ok]
                if len(use) >= 3:
                    self.vmx[carnum] = round(_median(use), 1)
            if self.leader or own:
                self.put(f"sec/{sn}/{carnum}/l{rec['n']}", rec)
            if own and driving:
                s.ownb = None
                u = s.own_lap(clean=not rec["pit"] and rec["tr"] < 0.1)
                if u:
                    self.put(f"secu/{sn}/{carnum}/l{rec['n']}", u)
                if s.ownb and not rec["pit"]:
                    self.put(f"secb/{sn}/{carnum}/l{rec['n']}", s.ownb)
                self.put_trace(sn, carnum, rec)
        s.out = []
        if s.bm and not had and s.src == "auto":
            self.put(f"track/{tid}", {"b": s.bm, "src": "auto", "tl": s.tl})

    def real_driver(self, num, lap, fallback):
        """Kuka ajoi kierroksen: tiimin kirjatut kuskinvaihdot (Driver, Pitwall tai automaattinen), muuten iRacingin nimi.
        LAN-kisassa (RT24h) kuskit ajavat samalla iRacing-tunnuksella, joten pelkkä iRacingin nimi sekoittaisi kuskit."""
        sw = self.fetch(f"drivers/{num}/swaps", 30)
        L = [x for x in (sw.values() if isinstance(sw, dict) else sw or []) if isinstance(x, dict) and x.get("name")]
        L = [x for x in L if (x.get("lap") or 0) <= lap]
        return max(L, key=lambda x: (x.get("lap") or 0, x.get("ts") or 0))["name"] if L else fallback

    def put_trace(self, sn, carnum, rec):
        """3.19: kuskin viimeisin ja paras kierros telemetriana (p/tel, noin 10 kt kierrosta kohden). Ei jatkuvissa striimeissä:
        Coach lukee hakemiston p/telx (kierrosaika, kierros, kuski, aikaleima) ja hakee vain valitut kierrokset."""
        s = self.sec
        smp, s.trd = s.trd, None
        if rec.get("pit") or not smp or not rec.get("lt"):
            return
        tr = lap_trace(smp, s.tl)
        if not tr or abs(tr["t"][-1] - rec["lt"]) > 1.5:         # näytteet eri kierrokselta kuin kierrosaika: hylätään
            return
        d = self.real_driver(carnum, rec["n"], rec.get("d")) or "?"
        meta = {"n": rec["n"], "lt": rec["lt"], "d": d, "ts": round(wall(), 1)}
        tr.update(meta)
        key = re.sub(r"[^A-Za-z0-9]+", "_", d).strip("_")[:40] or "x"
        k, clean = (sn, carnum, key), rec.get("tr", 0) < 0.2

        def send(best):
            for kind in (["last", "best"] if best else ["last"]):
                self.put(f"p:tel/{sn}/{carnum}/{key}/{kind}", tr)
                self.put(f"p:telx/{sn}/{carnum}/{key}/{kind}", meta)

        if k in self.tel_best:
            best = clean and rec["lt"] < self.tel_best[k]
            if best:
                self.tel_best[k] = rec["lt"]
            send(best)
            return

        def first():                                      # kuskin ensimmäinen kierros tässä ajossa: aiempi paras kannasta (taustalla, ei pysäytä telemetriaa)
            try:
                got = self.read(f"p:telx/{sn}/{carnum}/{key}/best")
            except Exception:                             # haku ei onnistunut: ei korvata kannan parasta, yritetään seuraavalla kierroksella
                send(False)
                return
            old = got.get("lt") if isinstance(got, dict) else None
            old = min(old if isinstance(old, (int, float)) else 1e9, self.tel_best.get(k, 1e9))
            best = clean and rec["lt"] < old
            self.tel_best[k] = rec["lt"] if best else old
            send(best)
        self.bg(first)

    def loop(self):
        while True:
            with self.lock:
                items, self.q = list(self.q.items()), {}
                pitems, self.pq = list(self.pq.items()), {}
            failed = None
            items.sort(key=lambda x: not x[0].startswith("bridges/"))   # elonmerkki ensin: jumi näkyy Pitwallissa, vaikka muu jono ei kulje
            n_put = len(items)
            items = items + pitems                       # PATCHit vasta koko arvojen jälkeen (perustuvat niihin)
            for k, (path, data) in enumerate(items):
                try:
                    put = k < n_put
                    # print=silent: Firebase ei palauta lähetettyä dataa takaisin (säästää latausta)
                    body = json.dumps(fbsafe(data, not put), default=str).encode()
                    http("PUT" if put else "PATCH", self.url(path) + "?print=silent", body)
                    if ":" not in path and not path.startswith("live/") and path.split("/")[0] not in getattr(self, "SPLIT", ()):
                        self.txd = getattr(self, "txd", 0) + len(body) + len(path) + 40     # tämän jokainen avoin näkymä lataa
                    if self.fail:
                        log(f"Pitwall-yhteys palasi. Jonossa olleet tiedot lähetetty.")
                    self.ok, self.fail = self.ok + 1, 0
                except HttpError as e:
                    if e.code in (400, 413):         # Firebase ei hyväksy tätä arvoa koskaan: pudotetaan, muu jono jatkaa
                        self.bad = getattr(self, "bad", 0) + 1
                        self.badlast = (path, wall())
                        if self.bad <= 5 or self.bad % 100 == 0:
                            log(f"Pitwall hylkäsi tiedon {path} ({e}): jätettiin väliin.")
                        continue
                    failed = e
                except Exception as e:
                    failed = e
                if failed:
                    e = failed
                    self.fail += 1
                    self.err = f"HTTP {e.code}" if isinstance(e, HttpError) else "aikakatkaisu" if isinstance(e, TimeoutError) else "ei yhteyttä palvelimeen"
                    if self.fail in (1, 10) or self.fail % 100 == 0:
                        log(f"Pitwall-lähetys epäonnistui ({e}). Tiedot odottavat jonossa ja lähtevät, kun yhteys palaa.")
                    # epäonnistunut ja lähettämättömät takaisin jonoon, ellei samaan polkuun ole jo tullut uudempaa arvoa
                    with self.lock:
                        self.q = {**dict(items[k:n_put]), **self.q}   # vanhat ensin: vanha tyhjennys ei pyyhi uudempaa tietoa
                        self.resync = True               # muutokset jäivät lähtemättä: seuraava kenttä kokonaisena
                    break
            if not failed:
                gap = tick() - getattr(self, "clean_t", tick())
                if gap > 15:                             # jono oli jumissa: kerrotaan Pitwallille, milloin ja kuinka kauan
                    self.cut = {"ts": round(wall() - gap), "s": round(gap)}
                self.clean_t, self.err = tick(), None
            time.sleep(3 if failed else 0.5)

    def pit_history(self, src, tr, drivers, me, now):
        """Kirjaa jokaisesta omasta pitistä kuluman, renkaat, bensan ja stintin olosuhteet. 3.16: pitti tunnistetaan auton
        tiedoista (CarIdx), ei kuljettajan: kuskinvaihdossa lähtevän kuskin Bridge näkee yhä auton ja kirjaa pitin, ja tulevan
        kuskin Bridge kirjaa tankkauksen (pitsfuel/{auto}/l{kierros}) bensan perusteella, joka on luettavissa vain ajavalta.
        Stintin alku otetaan aiemmista pitistä, jos tämä Bridge ei nähnyt koko stinttiä."""
        if me is None:
            return
        cl_ = src.get("CarIdxLapCompleted") or []
        surf = src.get("CarIdxTrackSurface") or []
        lc = cl_[me] if me < len(cl_) and isinstance(cl_[me], int) else -1
        if lc < 0:
            return                                          # auto ilman kuskia / vaihto käynnissä: odotetaan
        stall = me < len(surf) and surf[me] == 1             # 1 = InPitStall
        driving = bool(src.get("IsOnTrack", False)) and not src.get("IsSpectator", False)
        fuel = src.get("FuelLevel") if driving else None
        num = next((str(d.get("CarNumber")) for d in drivers if d.get("CarIdx") == me), None)
        if self.stint is None:
            self.stint = {"start": lc, "seen": not stall and lc <= 1, "tt": [], "air": [], "fuel_in": None, "cs": None, "nread": len(tr.corner_readings)}
        s = self.stint
        if not stall and self.due("stintsample", 10):
            s["tt"].append(src.get("TrackTempCrew") or 0)
            s["air"].append(src.get("AirTemp") or 0)
        if stall and not self.stall:
            s["fuel_in"], s["cs"], s["drove"] = fuel, dict(tr.corner_start), driving
            if num and driving and isinstance(fuel, (int, float)):
                self.put(f"pitin/{num}", {"lap": lc, "fuel": round(fuel, 2), "ts": now})   # kuskinvaihdossa tuleva kuski tarvitsee
        if self.stall and not stall and num:
            start = s["start"]
            if not s["seen"] or start >= lc:                 # tämä Bridge ei nähnyt stintin alkua: aiemmista pitistä
                known = [v.get("lap") for src_ in (self.fetch(f"pits/{num}", 30), self.fetch(f"pitsx/{num}", 30), self.fetch(f"stops/{num}", 30)) if isinstance(src_, dict)
                         for v in src_.values() if isinstance(v, dict) and isinstance(v.get("lap"), int)]
                prev = max([l for l in known if l < lc - 1], default=None)
                start = prev if prev is not None else (0 if lc < 200 and not known else start)
            rd = tr.corner_readings[-1] if len(tr.corner_readings) > s["nread"] else None
            laps = [l["t"] for l in tr.laps if l["valid"] and start < l["n"] <= lc]
            changed = [c for c in CORNERS if s["cs"] and tr.corner_start[c] != s["cs"].get(c) and tr.corner_start[c] >= lc - 1]
            fin = s["fuel_in"]
            if fin is None:                                  # kuskinvaihto: lähtevän kuskin Bridge kirjasi bensan ruutuun tullessa
                pin = self.fetch(f"pitin/{num}", 5)
                fin = pin.get("fuel") if isinstance(pin, dict) and abs((pin.get("lap") or -9) - lc) <= 1 else None
            fadd = round(fuel - fin, 2) if isinstance(fuel, (int, float)) and isinstance(fin, (int, float)) else None
            entry = {"ts": now, "lap": lc, "stintStart": start, "stintLaps": lc - start,
                     "wear": rd["w"] if rd else None, "age": rd["age"] if rd else None, "changed": changed,
                     "fuelAdded": fadd,
                     "avgLap": round(sorted(laps)[len(laps) // 2], 3) if laps else None,
                     "track": round(sum(s["tt"]) / len(s["tt"]), 1) if s["tt"] else src.get("TrackTempCrew"),
                     "air": round(sum(s["air"]) / len(s["air"]), 1) if s["air"] else src.get("AirTemp"),
                     "tod": src.get("SessionTimeOfDay"), "by": self.machine}
            if fadd is not None:
                self.put(f"pitsfuel/{num}/l{lc}", {"fuelAdded": fadd, "fuelOut": round(fuel, 2), "ts": now})
            if entry["stintLaps"] > 0 and (s["seen"] or driving or start != s["start"]):
                # ajava kone (pittiin tullessa tai lähtiessä) kirjaa pitin renkaineen; muu tiimin kone vain varalle (pitsx)
                path = "pits" if driving or s.get("drove") else "pitsx"
                self.put(f"{path}/{num}/l{lc}", entry)
                if path == "pits":
                    self.pit_entries[lc] = entry
                log(f"Pitti kirjattu Pitwalliin: kierros {lc}, renkaat {', '.join(changed) or 'ei vaihdettu'}" + ("" if path == "pits" else " (auton tiedoista)") + ".")
            while tr.corrections:
                cor = tr.corrections.pop(0)
                old = self.pit_entries.get(cor["lap"])
                if old is not None:
                    old["changed"] = sorted(set(old.get("changed") or []) | set(cor["corners"]), key=CORNERS.index)
                    self.put(f"pits/{num}/l{cor['lap']}", old)
                    log(f"Pitti kierroksella {cor['lap']}: renkaat {', '.join(cor['corners'])} vaihdettiin (kuluma parani), korjattu.")
            self.stint = {"start": lc, "seen": True, "tt": [], "air": [], "fuel_in": None, "cs": None, "nread": len(tr.corner_readings)}
        self.stall = stall

    def run_rows(self, src, info, sn):
        """Ajot talteen myös silloin, kun kone ei ole kisan sessiossa (Test Drive, oma harjoitus). Vain kisan radalta."""
        trk = self.fetch("config/track", 60)
        tid, rt = (info.get("WeekendInfo") or {}).get("TrackID"), trk.get("tid") if isinstance(trk, dict) else None
        if rt and tid and rt != tid:
            return
        if not hasattr(self, "runs"):
            self.runs = Runs(self.machine)
        for rid, row in self.runs.step(src, info, sn, wall()):
            self.put(f"runs/{rid}", row)

    def step(self, src, info, tr, field, sn):
        if not field.__dict__.get("sn") == sn:
            return
        try:
            self.run_rows(src, info, sn)
        except Exception as e:
            if self.due("runerr", 60):
                log(f"Ajon kirjaus epäonnistui: {e}")
        wk = info.get("WeekendInfo") or {}
        drv = info.get("DriverInfo") or {}
        drivers = [d for d in drv.get("Drivers") or [] if not d.get("CarIsPaceCar") and not d.get("IsSpectator")]
        got = self.fetch("config/rules", 60)              # kisan säännöt Pitwallin Asetuksista (haku taustalla)
        if isinstance(got, dict):
            self.rules = got
        self.etype = self.fetch("config/type", 60) or "lan"
        pub = self.fetch("config/pub", 60)                 # järjestäjän julkinen kisa (Pitwallin Jaa kisa -ikkunasta)
        pub = pub if isinstance(pub, str) and re.match(r"^[a-z0-9-]{3,40}-[a-z0-9]{10}$", pub) else None
        if pub != getattr(self, "pub", None):
            self.pub, self.resync = pub, True              # julkinen näyttö kytkettiin: sinne heti koko kenttä, ei vain muutoksia
        cars = self.fetch("config/cars", 60)
        self.team = set(cars.keys()) if isinstance(cars, dict) else getattr(self, "team", set())
        ses0 = (info.get("SessionInfo") or {}).get("Sessions") or []
        stype = (ses0[sn] if isinstance(sn, int) and 0 <= sn < len(ses0) else {}).get("SessionType")
        if self.due("chan", 1):
            self.net_sample(src)
        lock = self.session_lock(wk, stype)
        if lock != getattr(self, "lock_why", None):
            self.lock_why = lock
            log(f"Ei lähetetä tähän kisaan: {lock}." if lock else "Kisan sessio: lähetys käytössä.")
        if lock:                                          # vain elonmerkki, ei kisadataa eikä tyhjennyksiä
            self.leader = False
            if self.due("hb", 10):
                self.heartbeat(src, drv, drivers, passive=lock, sub=wk.get("SubSessionID"))
            return
        self.elect(wall())
        try:
            self.auto_swaps(src, drivers, sn)
        except Exception as e:
            if self.due("swaperr", 60):
                log(f"Kuskinvaihtojen kirjaus epäonnistui: {e}")
        try:
            self.feed_swaps(src, drivers, sn, str(stype or "").lower().startswith("race"))
        except Exception as e:
            if self.due("feederr", 60):
                log(f"RacePalmin kuskinvaihtojen kirjaus epäonnistui: {type(e).__name__}: {e}")
        if self.due("hb", 10):                            # Bridge-tilanäkymä
            self.heartbeat(src, drv, drivers, sub=wk.get("SubSessionID"))
        try:
            self.sectors(src, info, sn, drivers)
        except Exception as e:
            if self.due("secerr", 60):
                log(f"Osuusaikavirhe: {e}")
        laps = src.get("CarIdxLapCompleted") or []
        pct = src.get("CarIdxLapDistPct") or []
        f2 = src.get("CarIdxF2Time") or []
        best = src.get("CarIdxBestLapTime") or []
        comp = src.get("CarIdxTireCompound") or []
        wetidx = {t.get("TireIndex") for t in (drv.get("DriverTires") or []) if "wet" in str(t.get("TireCompoundType", "")).lower()}
        now = round(wall(), 1)
        # incidentit kaikille autoille (iRacingin tulostaulukko), pit lanen kesto ajantasaisena
        ses_l = (info.get("SessionInfo") or {}).get("Sessions") or []
        resp = {r.get("CarIdx"): r for r in (((ses_l[sn] if isinstance(sn, int) and 0 <= sn < len(ses_l) else {}) or {}).get("ResultsPositions") or []) if isinstance(r, dict)}
        stime = src.get("SessionTime")
        nums = {d.get("CarIdx"): str(d.get("CarNumber")) for d in drivers}
        fst = self.fetch("p:fstate", 30)                   # toisten Bridgejen pittimäärät (3.16; 3.17 p/: sivut eivät lataa)
        fsid = f"{wk.get('SubSessionID')}_{sn}"            # 3.20: vain saman session pitit (harjoituksen ja aika-ajon pitit eivät siirry kisaan)
        if isinstance(fst, dict) and fst is not getattr(self, "fst_seen", None):
            self.fst_seen = fst
            if fst.get("_s") == fsid:
                field.merge(fst, {v: k for k, v in nums.items()})
        if self.leader and self.due("fstate", 30):
            self.put("p:fstate", {**field.export(nums), "_s": fsid})
        rows = []
        lastrow = self.__dict__.setdefault("lastrow", {})
        for d in drivers:
            i = d.get("CarIdx")
            if i is None or i >= len(laps) or laps[i] is None or laps[i] < 0:
                old = lastrow.get(str(d.get("CarNumber")))     # ei kuskia autossa: viimeisin rivi listalle (3.16)
                if old:
                    rows.append({**old, "away": True, "onPit": False, "pitT": None, "f2": None})
                continue
            ll, cl = field.lastlaps.get(i, []), field.clean.get(i, [])
            rows.append({"idx": i, "num": str(d.get("CarNumber")), "team": d.get("TeamName") or d.get("UserName"), "driver": d.get("UserName"),
                         "cls": class_of(self.rules, d.get("CarNumber"), d.get("CarClassShortName")), "laps": laps[i],
                         "car": d.get("CarScreenNameShort") or d.get("CarScreenName"),   # automalli: pittiennuste saman auton stinteistä
                         "ir": d.get("IRating"), "lic": d.get("LicString"), "inc": (resp.get(i) or {}).get("Incidents"),
                         "pitT": round(stime - field.pit_t0[i], 1) if field.inpit.get(i) and i in field.pit_t0 and isinstance(stime, (int, float)) else None,
                         "prog": round(laps[i] + (pct[i] if i < len(pct) and pct[i] and pct[i] > 0 else 0), 4),
                         "f2": round(f2[i], 2) if i < len(f2) and f2[i] and f2[i] > 0 else None,
                         "last": ll[-1] if ll else None, "avg3": round(sum(cl[-3:]) / len(cl[-3:]), 3) if len(cl) >= 1 else None,
                         "best": round(best[i], 3) if i < len(best) and best[i] and best[i] > 0 else None,
                         "pits": field.pits.get(i, 0), "onPit": bool(field.inpit.get(i)),
                         "stint": laps[i] - field.exit_lap.get(i, 0), "prevStint": field.prev_stint.get(i),
                         "wet": (comp[i] in wetidx) if wetidx and i < len(comp) and isinstance(comp[i], int) and comp[i] >= 0 else None,
                         "pitsMin": not field.full.get(i, True),        # True: alkua ei nähty, pittejä vähintään tämä määrä
                         "vmax": self.vmx.get(str(d.get("CarNumber")))})  # 3.17: huippunopeus km/h (viim. kierrosten mediaani)
            lastrow[rows[-1]["num"]] = rows[-1]
        rows.sort(key=lambda r: -r["prog"])
        for k, r in enumerate(rows):
            r["pos"] = k + 1
        if not self.leader:
            self.fbase = None                            # lähettäjäksi palatessa ensin koko kenttä
        if rows and self.leader and self.due("field", self.field_s):
            self.put_field(rows, now)
        if field.stops:                                  # 3.16: kaikki tiimin Bridget kirjaavat (sama avain), ei aukkoja
            for sp in field.stops:
                if sp["idx"] in nums:
                    self.put(f"stops/{nums[sp['idx']]}/l{sp['lap']}", {**{k: v for k, v in sp.items() if k != "idx"}, "tod": src.get("SessionTimeOfDay"), "ts": now})
            field.stops = []
        if rows and self.leader and self.due("pos", self.pos_s):      # ratakartta
            pos = {"ts": now, "cars": [[r["num"], round(r["prog"] % 1, 4), 1 if r["onPit"] else 0] for r in rows]}
            self.put("p:pos", pos)                       # 3.17: vain karttaa näyttävät sivut lataavat (p/pos)
            if getattr(self, "pub", None):
                self.put("pub:pos", pos)
        st_ = src.get("SessionTime") or 0
        if self.leader and self.due("temps", 60):           # lämpötilahistoria minuutin välein
            self.put(f"temps/m{int(st_ // 60)}", {"tod": src.get("SessionTimeOfDay"), "track": src.get("TrackTempCrew"), "air": src.get("AirTemp"),
                                                 "wet": src.get("TrackWetness"), "rain": src.get("Precipitation"), "ts": now})
        ses_ = (info.get("SessionInfo") or {}).get("Sessions") or []
        scur = ses_[sn] if 0 <= sn < len(ses_) else {}
        # 3.18: turva-auto tai iRacingin varikon tila muuttui: session heti (muuten 10 s välein)
        sck = (bool(int(src.get("SessionFlags", 0) or 0) & CAUTION), src.get("PitsOpen"))
        if sck != getattr(self, "sc_key", None):
            if sck[0] and not (getattr(self, "sc_key", None) or (False,))[0]:
                self.sc_t0 = wall()                      # turva-auton alku (Pitwall: tätä vanhempi pit open -merkintä ei koske tätä turva-autoa)
            elif not sck[0]:
                self.sc_t0 = None
            self.sc_key = sck
            self.last.pop("session", None)
        if self.leader and self.due("session", 10):
            remain = src.get("SessionTimeRemain")
            self.put("session", {"ts": now, "remain": remain if isinstance(remain, (int, float)) and 0 <= remain < 604000 else None,
                                 "tod": src.get("SessionTimeOfDay"), "air": src.get("AirTemp"), "track": src.get("TrackTempCrew"),
                                 "sky": {0: "Clear", 1: "Partly Cloudy", 2: "Mostly Cloudy", 3: "Overcast"}.get(src.get("Skies"), wk.get("TrackSkies")),
                                 "wet": src.get("TrackWetness"), "track_name": wk.get("TrackDisplayName"),
                                 "sn": sn, "type": scur.get("SessionType"), "sname": scur.get("SessionName"),
                                 "incLim": inc_limit((wk.get("WeekendOptions") or {}).get("IncidentLimit")),   # palvelimen incident-raja (0 = rajaton)
                                 "tid": wk.get("TrackID"), "sub": wk.get("SubSessionID"),   # sessiolukko (3.16)
                                 "len": num(scur.get("SessionTime")),          # session pituus sekunteina iRacingista (None = rajaton)
                                 "flags": src.get("SessionFlags"),             # turva-auto (caution) ja liput Pitwallin päätöstukeen
                                 "pitsOpen": src.get("PitsOpen") if isinstance(src.get("PitsOpen"), bool) else None,   # iRacingin oma varikon tila (3.18)
                                 "scT": getattr(self, "sc_t0", None),
                                 "state": src.get("SessionState"),             # 4 = kisa käynnissä (ennen sitä Pitwall suunnittelee kisan alusta)
                                 "lapsTotal": num(scur.get("SessionLaps"))})
        # oma auto vain ajavalta koneelta: katsoja tai crew ei näe bensaa, joten se ei saa ylikirjoittaa rigin dataa
        me = drv.get("DriverCarIdx")
        if src.get("IsSpectator", False) or me is None:
            return
        sess = (wk.get("SubSessionID"), sn)
        if sess != self.sess:
            num0 = next((str(d.get("CarNumber")) for d in drivers if d.get("CarIdx") == me), None)
            if num0:
                getattr(self, "sw_seen", {}).pop(num0, None)   # automaattinen kuskikirjaus alkaa alusta
                # session tunniste on Firebasessa, joten myös uudelleen käynnistetty Bridge tunnistaa uuden session
                self.bg(lambda num0=num0, sess=sess, known=self.sess is not None: self.new_session(num0, sess, known))
            self.sess, self.stint, self.stall, self.sent_lap, self.pit_entries = sess, None, False, None, {}
        self.pit_history(src, tr, drivers, me, now)        # auton tiedoista: myös kun tämä kone ei aja (kuskinvaihto)
        if not src.get("IsOnTrack", False):
            return                                         # bensa, kierrokset ja kartta vain ajavalta koneelta
        self.track_map(src, wk)
        if tr.laps and tr.laps[-1]["n"] != self.sent_lap:
            l = tr.laps[-1]
            lnum = next((str(d.get("CarNumber")) for d in drivers if d.get("CarIdx") == me), None)
            if lnum:
                self.put(f"laps/{lnum}/l{l['n']}", {"t": l["t"], "ok": bool(l["valid"]), "fuel": l["fuel"],
                                                   "tod": src.get("SessionTimeOfDay"), "tt": src.get("TrackTempCrew"),
                                                   "wet": wt >= 3 if isinstance(wt := src.get("TrackWetness"), int) and wt > 0 else None})   # märkä rata: suunnitelman kulutus ja vauhti alkavat alusta
            self.sent_lap = l["n"]
        mk = bool(src.get("DriverMarker"))        # iRacingin "Mark Event In Telemetry" -nappi (ratissa) kuittaa Pitwallin viestin
        if mk and not getattr(self, "mk_prev", False):
            mnum = next((str(d.get("CarNumber")) for d in drivers if d.get("CarIdx") == me), None)
            if mnum:
                self.put(f"msg/{mnum}/ack", now)
                log("Pitwallin viesti kuitattu ratin napilla (Mark Event In Telemetry).")
        self.mk_prev = mk
        if not self.due("car", 2):
            return
        r = next((x for x in rows if x["idx"] == me), None)
        if r is None:
            return
        cls_rows = [x for x in rows if x["cls"] == r["cls"]]
        k = cls_rows.index(r)
        def gap(a, b):
            if a and b and a.get("f2") is not None and b.get("f2") is not None and a["laps"] == b["laps"]:
                return round(b["f2"] - a["f2"], 1)
            return round((a["prog"] - b["prog"]) * (r["last"] or 0), 1) if a and b and r["last"] else None
        avg_lap, avg_fuel, n_avg = tr.averages()
        lc = src.get("LapCompleted", 0) or 0
        fl = src.get("FuelLevel")
        # auton ja radan omat arvot iRacingista, jotta Pitwall ei tarvitse oletuksia
        fmax, fpct, kgl = num(drv.get("DriverCarFuelMaxLtr")), num(drv.get("DriverCarMaxFuelPct")) or 1.0, num(drv.get("DriverCarFuelKgPerLtr")) or 0.75
        est = num(drv.get("DriverCarEstLapTime"))
        fu = src.get("FuelUsePerHour")
        if isinstance(fu, (int, float)) and fu > 0 and not src.get("OnPitRoad", False):
            self.fuph = fu if self.fuph is None else self.fuph * 0.98 + fu * 0.02
        fpl_est = round(self.fuph / kgl * est / 3600, 3) if self.fuph and est else None
        # tapahtumaloki: incidentit ja fast repairit oman auton kohdalle (Pitwallin tapahtumaloki ja raportti)
        inc, frp = src.get("PlayerCarTeamIncidentCount"), src.get("FastRepairUsed")
        prev = getattr(self, "ev_prev", None)
        if prev and prev[0] == r["num"]:
            if isinstance(inc, int) and isinstance(prev[1], int) and inc > prev[1]:
                self.put(f"events/{r['num']}/e{int(now * 1000)}", {"t": "inc", "d": inc - prev[1], "tot": inc, "lap": r["laps"], "ts": now, "tod": src.get("SessionTimeOfDay")})
            if isinstance(frp, int) and isinstance(prev[2], int) and frp > prev[2]:
                self.put(f"events/{r['num']}/f{int(now * 1000)}", {"t": "fr", "tot": frp, "lap": r["laps"], "ts": now, "tod": src.get("SessionTimeOfDay")})
        self.ev_prev = (r["num"], inc, frp)
        self.put(f"cars/{r['num']}", {"ts": now, "src": "rigi", "num": r["num"], "team": r["team"], "cls": r["cls"],
                                      "pos": r["pos"], "cpos": k + 1, "laps": r["laps"], "last": r["last"],
                                      "avg5": avg_lap, "avg3": r["avg3"], "best": r["best"], "fuel": round(fl, 2) if isinstance(fl, (int, float)) else None,
                                      "fpl": avg_fuel, "nFpl": n_avg, "fplEst": fpl_est, "estLap": est,
                                      "pct": round(src.get("LapDistPct"), 3) if isinstance(src.get("LapDistPct"), (int, float)) and src.get("LapDistPct") >= 0 else None,   # sijainti kierroksella (fuel target)
                                      "tank": round(fmax * fpct, 1) if fmax else None, "tyres": {c: lc - tr.corner_start[c] for c in CORNERS},
                                      "wearPit": tr.corner_readings[-1] if tr.corner_readings else None,
                                      "stint": r["stint"], "prevStint": r["prevStint"], "pits": r["pits"], "onPit": r["onPit"],
                                      "inc": src.get("PlayerCarTeamIncidentCount"), "fr": src.get("FastRepairUsed"),
                                      **self.pit_order(src),
                                      "gapA": gap(cls_rows[k - 1], r) if k > 0 else None,
                                      "gapB": -gap(r, cls_rows[k + 1]) if k + 1 < len(cls_rows) and gap(r, cls_rows[k + 1]) is not None else None})


# ---------------------------------------------------------------- palvelin
STATE = {"payload": {"connected": False}, "lock": threading.Lock()}


def reader(src, force_log=False, pusher=None):
    tr = Tracker()
    field = Field()
    logger = Logger() if (force_log or getattr(src, "name", "") != "replay") else None
    seq, was = 0, None
    while True:
        try:
            seq += 1
            p = build_payload(src, tr, seq, field, logger, pusher)
            with STATE["lock"]:
                STATE["payload"] = p
            if p.get("connected") != was:
                was = p.get("connected")
                log("iRacing yhdistetty." if was else "Odotetaan iRacingia…")
            if pusher and not p.get("connected") and pusher.due("hb", 10):   # Pitwall näkee "iRacing kiinni"
                pusher.heartbeat(ir=False)
        except Exception as e:
            log(f"Lukuvirhe: {e}")
        time.sleep(0.1)


ALLOWED = {f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SorsaBridge/" + VERSION

    def log_message(self, *a):
        pass

    def send_body(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        origin = self.headers.get("Origin")
        if path == "/ws" and self.headers.get("Upgrade", "").lower() == "websocket":
            if origin and origin not in ALLOWED:
                return self.send_body(403, b"forbidden", "text/plain")
            return self.websocket()
        if path == "/data":
            with STATE["lock"]:
                body = json.dumps(STATE["payload"]).encode()
            return self.send_body(200, body, "application/json")
        if path.startswith("/core/"):                  # Sorsa-ydin Plannerille (vain tunnetut tiedostot)
            rel = path[len("/core/"):]
            if re.fullmatch(r"(sorsa-core\.js|sorsa-models\.js|sorsa-plan\.js|ibt\.js|sorsa\.css|tracks/\d+\.json)", rel):
                for base in (os.path.join(BUNDLE, "core"), os.path.join(HERE, "..", "core"), os.path.join(HERE, "core")):
                    f = os.path.join(base, *rel.split("/"))
                    if os.path.exists(f):
                        with open(f, "rb") as fh:
                            ct = {"js": "application/javascript", "css": "text/css", "json": "application/json"}[rel.rsplit(".", 1)[1]]
                            return self.send_body(200, fh.read(), ct + "; charset=utf-8")
            return self.send_body(404, b"not found", "text/plain")
        if path in ("/", "/index.html", "/planner/", "/planner/index.html"):
            try:
                # Sorsa Planner: exen vieressä oleva planner.html korvaa sisäänrakennetun
                cands = [os.path.join(HERE, "planner.html"), os.path.join(BUNDLE, "planner", "index.html"),
                         os.path.join(HERE, "..", "planner", "index.html")]
                path = next((c for c in cands if os.path.exists(c)), cands[-1])
                with open(path, "rb") as f:
                    return self.send_body(200, f.read(), "text/html; charset=utf-8")
            except OSError:
                return self.send_body(500, "Sorsa Planner (planner/index.html) puuttuu".encode(), "text/plain; charset=utf-8")
        self.send_body(404, b"not found", "text/plain")

    def websocket(self):
        key = self.headers.get("Sec-WebSocket-Key", "")
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.close_connection = True
        log("Laskuri yhdistetty.")
        try:
            while True:
                with STATE["lock"]:
                    data = json.dumps(STATE["payload"]).encode()
                n = len(data)
                head = struct.pack("!BB", 0x81, n) if n < 126 else (struct.pack("!BBH", 0x81, 126, n) if n < 65536 else struct.pack("!BBQ", 0x81, 127, n))
                self.wfile.write(head + data)
                self.wfile.flush()
                time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, socket.error):
            log("Laskuri sulki yhteyden.")


class SdlPads:
    """Ohjaimet SDL:n kautta (pygame-ce): kaikki napit, myös yli 32 (Fanatec, Simucube, Moza, nappiboksit).
    Windowsin vanha winmm-rajapinta näkee vain napit 1–32, joten sitä käytetään vain, jos SDL ei käynnisty."""

    def __init__(self):
        for k, v in (("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1"),   # iRacing on etualalla: luetaan silti
                     ("SDL_JOYSTICK_HIDAPI", "0"),                    # ei SDL:n omia laiteajureita (ei lähetä mitään laitteille)
                     ("PYGAME_HIDE_SUPPORT_PROMPT", "1")):
            os.environ.setdefault(k, v)
        import pygame
        try:
            pygame.display.init()                    # tapahtumajono vaatii videon; ikkunaa ei avata
        except Exception:
            os.environ["SDL_VIDEODRIVER"] = "dummy"
            pygame.display.init()
        pygame.joystick.init()
        self.pg, self.js = pygame, {}
        self.poll()                                  # avaa jo kytketyt ohjaimet

    def names(self):
        return [j.get_name() for j in self.js.values()]

    def poll(self):
        """Uudet painallukset: [(laitteen tunniste, nappi 0.., laitteen nimi)]."""
        pg, out = self.pg, []
        for e in pg.event.get((pg.JOYDEVICEADDED, pg.JOYDEVICEREMOVED, pg.JOYBUTTONDOWN)):
            if e.type == pg.JOYDEVICEADDED:
                j = pg.joystick.Joystick(e.device_index)
                self.js[j.get_instance_id()] = j
            elif e.type == pg.JOYDEVICEREMOVED:
                self.js.pop(e.instance_id, None)
            elif e.type == pg.JOYBUTTONDOWN and e.instance_id in self.js:
                j = self.js[e.instance_id]
                out.append((j.get_guid() + "|" + j.get_name(), e.button, j.get_name()))
        pg.event.clear()                             # muut tapahtumat pois, ettei jono täyty
        return out


class WheelButton:
    """Ratin nappi vaihtaa Sorsa Driverin sivua. iRacing ei välitä vapaita nappeja telemetriassa, joten ohjain luetaan
    itse: SDL (kaikki napit) tai varalla Windowsin winmm (napit 1–32). Nappi opetetaan Driverista (Ratin nappi -> paina
    nappia); valinta tallentuu asetustiedostoon ("ratin_nappi"). Painallus kirjoitetaan kisaan ui/{auto}/page."""

    def __init__(self, pusher, cfg):
        self.p, self.cfg, self.btn = pusher, cfg, cfg.get("ratin_nappi")
        self.btnp = cfg.get("ratin_nappi_varikko")       # 3.18: toinen nappi merkitsee järjestäjän varikon auki/kiinni (Driver tekee merkinnän)

    @staticmethod
    def joy():
        """Windowsin peliohjainrajapinta: (ctypes, JOYINFOEX-rakenne, joyGetPosEx). Erillään, jotta käynnistystesti voi kokeilla sen."""
        import ctypes
        from ctypes import wintypes

        class JI(ctypes.Structure):
            _fields_ = [(n, wintypes.DWORD) for n in ("dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos",
                                                       "dwVpos", "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1", "dwReserved2")]
        return ctypes, JI, ctypes.windll.winmm.joyGetPosEx

    def winmm(self):
        """Varalla: winmm, napit 1–32. Palauttaa poll-funktion, joka antaa [(laite, nappi, nimi)]."""
        ctypes, JI, jg = self.joy()
        prev = {}

        def poll():
            out = []
            for j in range(16):
                info = JI()
                info.dwSize, info.dwFlags = ctypes.sizeof(JI), 0x80       # JOY_RETURNBUTTONS
                if jg(j, ctypes.byref(info)) != 0:
                    continue
                b = info.dwButtons
                new = b & ~prev.get(j, b)
                prev[j] = b
                while new:
                    k = (new & -new).bit_length() - 1
                    out.append((f"mm{j}", k, f"ohjain {j}"))
                    new &= new - 1
            return out
        return poll

    def match(self, dev, k, b=None):
        b = (self.btn if b is None else b) or {}
        if "dev" in b:
            return b["dev"] == dev and b.get("btn") == k
        return dev == f"mm{b.get('joy')}" and b.get("btn") == k        # 3.13:n tallennus (winmm)

    def run(self):
        try:
            sdl = SdlPads()
            poll, api = sdl.poll, "sdl"
            log(f"Ratin nappi: ohjaimet luetaan SDL:llä, kaikki napit ({', '.join(sdl.names()) or 'ei ohjaimia vielä'}).")
            if self.btn and "dev" not in self.btn:
                log("Ratin nappi: opeta nappi uudelleen Driverista (Ratin nappi), lukutapa vaihtui.")
        except Exception as e:
            try:
                poll, api = self.winmm(), "mm"
                log(f"Ratin nappi: SDL ei käynnistynyt ({e}); luetaan winmm:llä, vain napit 1–32.")
            except Exception:
                return
        seen, waiting = None, False
        mk = "m-" + "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in self.p.machine)   # koneen oma kanava (3.16)
        while True:
            car = getattr(self.p, "mycar", None)
            # Driver voi seurata autoa (ui/{auto}) tai tätä konetta (ui/m-{kone}): toimii myös harjoitusautolla, jota ei ole Asetuksissa
            # opetuspyyntö: aikaleima (sivunappi) tai {"ts", "k": "pit"} (3.18: varikkonappi)
            lt = lambda x: x.get("ts") if isinstance(x, dict) else x
            ls = [x for x in (self.p.fetch(f"ui/{car}/learn", 2) if car else None, self.p.fetch(f"ui/{mk}/learn", 2)) if isinstance(lt(x), (int, float))]
            L = max(ls, key=lt) if ls else None
            learn, kind = lt(L), (L.get("k") if isinstance(L, dict) else None) or "page"
            chans = [c for c in (car, mk) if c]
            learning = isinstance(learn, (int, float)) and wall() - learn < 60 and learn != seen
            if learning and not waiting:
                log(f"Ratin nappi: odotetaan painallusta (auto #{car or '–'}, kone {self.p.machine})" + (f" ({', '.join(sdl.names()) or 'ei ohjaimia!'})" if api == "sdl" else "") + ".")
            waiting = learning
            try:
                presses = poll()
            except Exception as e:
                log(f"Ratin nappi: ohjaimen luku epäonnistui ({e}).")
                time.sleep(5)
                continue
            for dev, k, name in presses:
                if learning:
                    b = {"dev": dev, "btn": k, "name": name}
                    if kind == "pit":
                        self.btnp = b
                        self.cfg["ratin_nappi_varikko"] = b
                    else:
                        self.btn = b
                        self.cfg["ratin_nappi"] = b
                    save_config(self.cfg)
                    seen, learning, waiting = learn, False, False
                    for c in chans:
                        self.p.put(f"ui/{c}/{'btnPit' if kind == 'pit' else 'btn'}", {"btn": k + 1, "name": name, "machine": self.p.machine, "ts": wall()})
                    log(f"Ratin nappi {k + 1} ({name}) " + ("merkitsee nyt järjestäjän varikon auki/kiinni (Sorsa Driver)." if kind == "pit" else "vaihtaa nyt Sorsa Driverin sivua."))
                elif self.match(dev, k):
                    for c in chans:
                        self.p.put(f"ui/{c}/page", {"ts": wall(), "m": self.p.machine})
                elif self.btnp and self.match(dev, k, self.btnp):
                    for c in chans:
                        self.p.put(f"ui/{c}/pit", {"ts": wall(), "m": self.p.machine})
            time.sleep(0.03)


def start_overlay(cfg):
    """Sorsa Overlay (valinnainen): käynnistetään, jos SorsaOverlay.exe on Bridgen vieressä.
    Asetus "overlay": false sorsa_bridge_config.json:ssa estää. Overlayn näkymät valitaan sen omasta ilmaisinalueen valikosta."""
    if cfg.get("overlay", True) is False or os.name != "nt":
        return
    exe = next((p for p in (os.path.join(HERE, "SorsaOverlay.exe"), os.path.join(HERE, "overlay", "SorsaOverlay.exe")) if os.path.exists(p)), None)
    if not exe:
        return
    try:
        import subprocess
        subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        print(" Sorsa Overlay käynnistetty (asetukset ilmaisinalueen kuvakkeesta).")
    except Exception as e:
        print(f" Sorsa Overlayn käynnistys epäonnistui: {e}")


def selftest():
    """Käynnistystesti: GitHub ajaa valmiin exen näin ennen julkaisua. Ajaa tärkeimmät koodipolut ilman iRacingia ja
    oikeaa kisaa (synteettinen kolmen auton kisa), joten paketoinnista puuttuva moduuli tai tiedosto näkyy ennen kuin exe on rigillä."""
    fails = []

    def chk(name, fn):
        try:
            r = fn()
            print(f" OK     {name}" + (f": {r}" if r else ""), flush=True)
        except Exception:
            fails.append(name)
            print(f" VIRHE  {name}", flush=True)
            traceback.print_exc()

    n = 3

    class Fake:
        name = "selftest"

        def __init__(self):
            self.t, self.row = 0.0, {}
            drivers = [{"CarIdx": i, "CarNumber": str(50 + i), "UserName": f"Kuski {i}", "TeamName": f"Tiimi {i}",
                        "CarScreenName": "Dallara P217", "CarClassID": 1, "CarClassShortName": "LMP2", "IsSpectator": 0,
                        "CarIsPaceCar": 0} for i in range(n)]
            self._info = {"WeekendInfo": {"TrackID": 349, "TrackLength": "4.66 km", "TrackDisplayName": "Selftest",
                                          "SubSessionID": 1, "SessionID": 1, "WeekendOptions": {"IncidentLimit": "unlimited"}},
                          "SessionInfo": {"Sessions": [{"SessionNum": 0, "SessionType": "Race", "SessionName": "RACE",
                                                        "SessionTime": "21600.0000 sec", "SessionLaps": "unlimited"}]},
                          "DriverInfo": {"DriverCarIdx": 0, "DriverCarFuelMaxLtr": 75, "DriverCarMaxFuelPct": 1, "Drivers": drivers}}

        def ok(self):
            return True

        def freeze(self):
            self.t += 0.5
            t, lt = self.t, [100.0 + i for i in range(n)]
            done = [int(t // x) for x in lt]
            pct = [(t / x) % 1.0 for x in lt]
            self.row = {"SessionTime": t, "SessionNum": 0, "SessionState": 4, "SessionTimeRemain": 21600 - t,
                        "CarIdxLapDistPct": pct, "CarIdxLapCompleted": done, "CarIdxLap": [d + 1 for d in done],
                        "CarIdxOnPitRoad": [False] * n, "CarIdxTrackSurface": [3] * n, "CarIdxPosition": [1 + i for i in range(n)],
                        "CarIdxClassPosition": [1 + i for i in range(n)], "CarIdxLastLapTime": lt, "CarIdxBestLapTime": lt,
                        "PlayerCarIdx": 0, "IsOnTrack": True, "IsSpectator": False, "FuelLevel": 70 - t * 0.028,
                        "Lap": done[0] + 1, "LapCompleted": done[0], "LapDistPct": pct[0], "Speed": 46.6,
                        "PlayerCarTeamIncidentCount": 0, "SessionFlags": 0}

        def get(self, k, d=None):
            v = self.row.get(k)
            return d if v is None else v

        def info(self):
            return self._info

    def files():
        for rel in ("planner/index.html", "core/sorsa-core.js", "core/sorsa-plan.js"):
            for base in (BUNDLE, HERE, os.path.join(HERE, "..")):
                if os.path.exists(os.path.join(base, *rel.split("/"))):
                    break
            else:
                raise FileNotFoundError(rel)

    def iracing():
        if os.name != "nt":
            return "ohitettu (ei Windows)"
        if irsdk is None:
            raise ImportError("pyirsdk puuttuu paketista")
        return "iRacing käynnissä" if LiveSource().ok() else "iRacing ei käynnissä (odotettu)"

    def payload():
        src, tr, field = Fake(), Tracker(), Field()
        for k in range(400):
            p = build_payload(src, tr, k, field, None, None)
        if not p.get("connected") or len(p.get("field") or []) != n:
            raise AssertionError(f"kenttä puuttuu: {len(p.get('field') or [])} autoa")
        json.dumps(p)
        return f"{len(p['field'])} autoa, {len(p.get('laps') or [])} omaa kierrosta"

    def sectors():
        src, s = Fake(), Sectors()
        s.reset(349, 4660.0)
        s.bm, s.src = None, None
        s.set_bounds([1000.0, 2500.0, 3800.0], "selftest")
        s.mini = {str(50 + i) for i in range(n)}
        drv = src.info()["DriverInfo"]["Drivers"]
        for _ in range(2600):
            src.freeze()
            s.step(src, drv, 0, True)
        time.sleep(0.7)
        src.freeze()
        s.step(src, drv, 0, True)
        recs = [r for _, r, _ in s.out]
        seg, mini = sum(1 for r in recs if r.get("s")), sum(1 for r in recs if r.get("m"))
        if not seg or not mini:
            raise AssertionError(f"{len(recs)} kierrosta, osuusajat {seg}, minisektorit {mini}")
        return f"{len(recs)} kierrosta, osuudet {seg}, minisektorit {mini}"

    def laplog():
        import tempfile
        src, d = Fake(), tempfile.mkdtemp()
        L = LapLog(os.path.join(d, "t"))
        L.step(src, src.info())
        for _ in range(2600):
            src.freeze()
            L.step(src, src.info())
        time.sleep(0.7)
        src.freeze()
        L.step(src, src.info())
        L.f.close()
        with open(L.path, encoding="utf-8") as f:
            R = [json.loads(x) for x in f]
        laps = [x for x in R if x["ev"] == "lap"]
        if R[0]["ev"] != "session" or sum(x["ev"] == "car" for x in R) != n or len({x["num"] for x in laps}) != n or not all(x.get("m") for x in laps[n:]):
            raise AssertionError(f"{len(R)} riviä, {len(laps)} kierrosta")
        return f"{len(laps)} kierrosta, {n} autoa, {os.path.getsize(L.path) // max(1, len(R))} t/rivi"

    def pusher():
        global DB_URL
        DB_URL = "http://127.0.0.1:9"                  # ei oikeaa kisaa: lähetykset epäonnistuvat hiljaa
        src, tr, field = Fake(), Tracker(), Field()
        p = Pusher("selftest", 10, 2)
        p.cache.update({"session": None, "secmeta": None})   # ei kisan dataa: sessiolukko sallii kirjoituksen
        for k in range(300):
            build_payload(src, tr, k, field, None, None)
            p.step(src, src.info(), tr, field, 0)
        return f"jonossa {len(p.q)} polkua"

    def http():
        import urllib.request
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            body = r.read()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/core/sorsa-core.js", timeout=5) as r:
            core = r.read()
        srv.shutdown()
        if b"Sorsa" not in body or b"Sorsa" not in core:
            raise AssertionError("Planner tai ydin puuttuu")
        return f"Planner {len(body)} t, ydin {len(core)} t"

    def pads():
        if os.name != "nt":
            try:
                import pygame  # noqa: F401
            except ImportError:
                return "ohitettu (ei Windows, ei pygame-ce)"
        sdl = SdlPads()
        sdl.poll()
        return f"SDL {sdl.pg.get_sdl_version()}, ohjaimia {len(sdl.js)}"

    def wheel():
        if os.name != "nt":
            return "ohitettu (ei Windows)"
        ctypes, JI, jg = WheelButton.joy()
        info = JI()
        info.dwSize, info.dwFlags = ctypes.sizeof(JI), 0x80
        return f"ohjain 0: koodi {jg(0, ctypes.byref(info))}"

    print(f" Sorsa Bridge v{VERSION}: käynnistystesti", flush=True)
    for name, fn in (("tiedostot", files), ("iRacing-yhteys", iracing), ("kenttädata", payload), ("osuudet ja minisektorit", sectors), ("kierrosloki", laplog),
                     ("Pitwall-lähetys", pusher), ("paikallinen sivu", http), ("ohjaimet (SDL, kaikki napit)", pads), ("ratin nappi (winmm)", wheel)):
        chk(name, fn)
    print(" KÄYNNISTYSTESTI " + ("OK" if not fails else "EPÄONNISTUI: " + ", ".join(fails)), flush=True)
    sys.exit(1 if fails else 0)


def main():
    ap = argparse.ArgumentParser(description="Sorsa Bridge")
    ap.add_argument("ibt", nargs="?", help="Bridgen loki (.jsonl) tai IBT: raahaa exen päälle, niin se toistetaan ja lähetetään testikisaan")
    ap.add_argument("--replay", help="toista Bridgen lokia (.jsonl, koko kenttä) tai .ibt-tiedostoa (vain oma auto) iRacingin sijaan")
    ap.add_argument("--speed", type=float, default=10, help="toistonopeus (oletus 10x)")
    ap.add_argument("--push", action="store_true", help="toistossa: lähetä data kisaan (Pitwall, Standings, Coach…)")
    ap.add_argument("--kisa", help="toistossa: kisan linkki tai avain (muuten kysytään)")
    ap.add_argument("--alku", type=float, default=0, help="toistossa: aloita näin monen minuutin kohdalta")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--log", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--selftest", action="store_true", help="käynnistystesti ilman iRacingia (GitHub ajaa ennen julkaisua)")
    args = ap.parse_args()
    if args.selftest:
        selftest()
    if args.ibt and not args.replay:
        if not args.ibt.lower().endswith((".ibt", ".jsonl")):
            print(f"Tuntematon tiedosto: {args.ibt}. Raahaa exen päälle Bridgen loki (.jsonl lokit-kansiosta) tai .ibt-tiedosto.")
            sys.exit(1)
        args.replay, args.push = args.ibt, True
    log_replay = bool(args.replay and args.replay.lower().endswith(".jsonl"))
    if irsdk is None and not log_replay:
        print("pyirsdk puuttuu. Asenna:  pip install pyirsdk")
        sys.exit(1)
    if log_replay:
        src = LogSource(args.replay, args.speed, loop=not args.push, start_s=args.alku * 60)
    elif args.replay:
        src = ReplaySource(args.replay, args.speed, loop=not args.push, start_s=args.alku * 60)
    else:
        src = LiveSource()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as e:
        print(f"Porttia {args.port} ei saatu ({e}). Onko Sorsa Bridge jo käynnissä?")
        sys.exit(1)
    server.daemon_threads = True
    print(f" Sorsa Bridge v{VERSION}")
    cfg = load_config()
    if not args.replay and cfg.get("lahetys", True):
        cfg = choose_event(cfg)
    pusher = None
    if args.replay and args.push:
        # toisto lähettää vain erikseen annettuun kisaan, ei tallennettuun oikeaan kisaan
        print(" TOISTO: data lähetetään kisaan kuin oikealta rigiltä. Käytä testikisaa (Pitwall > Luo uusi kisa).")
        key = key_from(args.kisa or "") or ask_key()
        cfg = {**cfg, "key": key}
        pusher = Pusher(key, cfg.get("kentta_vali_s", 10), cfg.get("kartta_vali_s", 2)) if key else None
        if pusher:
            pusher.replay = True                          # Pitwall näyttää "Toisto" (ei oikea kisa)
    elif cfg.get("key") and cfg.get("lahetys", True) and not args.replay:
        pusher = Pusher(cfg["key"], cfg.get("kentta_vali_s", 10), cfg.get("kartta_vali_s", 2))
        if swap_address(cfg.get("vaihto_osoite")):
            pusher.feed = SwapFeed(swap_address(cfg["vaihto_osoite"])).start()
    threading.Thread(target=reader, args=(src, args.log, pusher), daemon=True).start()
    if pusher and os.name == "nt" and not args.replay:
        threading.Thread(target=WheelButton(pusher, cfg).run, daemon=True).start()
    if not args.replay:
        start_overlay(cfg)
    print("=" * 60)
    print(f" Sorsa Bridge v{VERSION} käynnissä" + (" (toisto)" if args.replay else ""))
    print(" Sorsa Pitwall: " + (f"lähetys päällä, kisa {event_name(cfg['key']) or cfg['key']}" if pusher else "ei käytössä (käynnistä uudelleen ja liitä kisan linkki)"))
    print(f" Avaa Chromessa: http://localhost:{args.port}/")
    print(" Lopetus: Ctrl+C")
    print("=" * 60, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nLopetettu.")


if __name__ == "__main__":
    main()
