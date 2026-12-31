import struct, sys, math, random
def make(path, driver, car, base, laps=9, tick=60, pw=0.0, wt=0.0, fp=0.98, tod='3:00 pm', noise=1.2, fuel0=110.0, burn=15.5, event='Test', enc='latin1', hum=50, wdir='SE', temp=25.0, vtop=272.0, vstr=263.0, wing='6.0 degrees', setup='Perus', mod=0, arb=3, spring=175, rh=76.0, wear=None):
    vars_=[('SessionTime',5),('LapDistPct',4),('FuelLevel',4),('OnPitRoad',1),('IsOnTrack',1),('LapLastLapTime',4),('PlayerCarMyIncidentCount',2),('TrackTempCrew',4),('Speed',4)]
    # wear = kuluma %/kierros renkaittain (LF, RF, LR, RR); lukema päivittyy vasta lopussa varikkoruudussa kuten iRacingissa
    zones=[c+'wear'+z for c in ('LF','RF','LR','RR') for z in 'LMR'] if wear else []
    vars_+=[(z,4) for z in zones]+([('LFodometer',4)] if wear else [])
    ext=lambda odo,done: struct.pack('<13f',*[1-(wear[i//3]*(1+(.12 if (i%3==0)==(i//3%2==0) and i%3!=1 else -.06))*laps/100 if done else 0) for i in range(12)],odo) if wear else b''
    sizes={1:1,2:4,4:4,5:8}; off=0; vh=b''
    for nm,tp in vars_:
        vh+=struct.pack('<iii?3x',tp,off,1,False)+nm.encode().ljust(32,b'\0')+b''.ljust(64,b'\0')+b''.ljust(32,b'\0'); off+=sizes[tp]
    buflen=off
    si=f"""WeekendInfo:
 EventType: {event}
 TrackDisplayName: Nürburgring Combined
 TrackConfigName: Gesamtstrecke 24h
 TrackLength: 25.1764 km
 TrackWeatherType: Static
 TrackSkies: Mostly Cloudy
 TrackCleanup: 1
 WeekendOptions:
  WeatherType: Static
  Skies: Mostly Cloudy
  WindDirection: {wdir}
  WindSpeed: 4.83 km/h
  WeatherTemp: 21.11 C
  RelativeHumidity: {hum} %
  TimeOfDay: {tod}
  Date: 2027-06-21
SessionInfo:
 Sessions:
 - SessionNum: 0
   SessionType: Offline Testing
   SessionTrackRubberState: maximum usage
DriverInfo:
 DriverCarIdx: 3
 DriverCarFuelMaxLtr: 120.000
 DriverCarMaxFuelPct: {fp:.3f}
 DriverSetupName: Rt24h\\{setup}.sto
 DriverSetupIsModified: {mod}
 Drivers:
 - CarIdx: 0
   UserName: Pace Car
   CarScreenName: safety pcfr500s
 - CarIdx: 3
   UserName: {driver}
   TeamName: HAVU
   CarScreenName: {car}
   CarClassPowerAdjust: {pw:.3f} %
   CarClassWeightPenalty: {wt:.3f} kg
   CarClassMaxFuelPct: {fp:.3f} %
 - CarIdx: 4
   UserName: Other
   CarScreenName: X
SplitTimeInfo:
 Sectors:
CarSetup:
 TiresAero:
  AeroBalanceCalc:
   RearWingAngle: 0.0 degrees
 Chassis:
  Rear:
   FuelLevel: {fuel0:.1f} L
   ArbBlades: {arb}
   RearWingAngle: {wing}
  LeftFront:
   RideHeight: {rh-fuel0*0.02:.1f} mm
   SpringRate: {spring} N/mm
  RightFront:
   RideHeight: {rh-fuel0*0.02:.1f} mm
   SpringRate: {spring} N/mm
""".encode(enc)
    vhoff=144; sioff=vhoff+len(vh); bufoff=sioff+len(si)
    recs=[]; t=100.0; fuel=fuel0; llt=-1; inc=0; random.seed(driver+car+setup+tod+str(laps))
    # out lap from pit (pit flag first 5s), then laps
    for L in range(laps):
        lt=base+random.gauss(0,noise)+0.15*L
        n=int(lt*tick)
        # nopeus: Döttinger Höhe (0,87–0,97) suoranopeudella, lopussa huippu, muu kierros tasaista
        vs=vstr/3.6+random.gauss(0,.2); vt=vtop/3.6+random.gauss(0,.2); LEN=25176.4
        tr=lt-0.085*LEN/vs-0.015*LEN/vt; vr=0.9*LEN/tr; dist=0.0
        for s in range(n):
            p=min(dist/LEN,0.99999); v=vs if 0.87<=p<0.955 else vt if 0.955<=p<0.97 else vr; dist+=v/tick
            pit=1 if (L==0 and p<0.05) or (L==laps-1 and p>0.95) else 0
            if L==laps-1 and p>0.97: fuel=min(118,fuel+0.5)
            recs.append(struct.pack('<dff??fiff',t,p,fuel,bool(pit),True,llt,inc,temp+L*0.1,v)+ext((L+p)*LEN,False))
            t+=1/tick; fuel-=burn/n
            if s==int(0.5*n) and L==3: inc+=2
        llt=lt
    # one sample after crossing
    for s in range(int(tick*2)):
        recs.append(struct.pack('<dff??fiff',t,s/(base*tick),fuel,False,True,llt,inc,temp,50.0)+ext(laps*25176.4,s>tick)); t+=1/tick
    hdr=struct.pack('<10i',2,1,tick,1,len(si),sioff,len(vars_),vhoff,1,buflen)+struct.pack('<2i',0,0)
    hdr+=struct.pack('<4i',0,bufoff,0,0)+b'\0'*48
    sub=struct.pack('<qddii',1768600000,0.0,0.0,laps,len(recs))
    data=hdr+sub; assert len(data)==144,len(data)
    open(path,'wb').write(data+vh+si+b''.join(recs))


if __name__ == '__main__':
    # Esimerkkidata: keksityt kuljettajat, test drive, stintit ja hotlap-ajot.
    import os, sys
    out = sys.argv[1] if len(sys.argv) > 1 else 'esimerkki'
    os.makedirs(out, exist_ok=True)
    A = 'Aston Martin Vantage GT3 EVO'; M = 'Mercedes-AMG GT3 2020'; P = 'Porsche 911 GT3 R (992)'
    B = 'Kisa_B'
    stints = [('Otso Mäkitalo', A, 497.0), ('Otso Mäkitalo', M, 495.6), ('Otso Mäkitalo', M, 496.4, B), ('Otso Mäkitalo', P, 497.4),
              ('Lassi Vuorela', A, 500.2), ('Lassi Vuorela', M, 498.6), ('Lassi Vuorela', M, 499.7, B),
              ('Eetu Harjunpää', A, 498.7), ('Eetu Harjunpää', M, 497.4), ('Eetu Harjunpää', P, 498.9)]
    hot = [('Otso Mäkitalo', A, 493.4), ('Otso Mäkitalo', M, 492.6), ('Otso Mäkitalo', P, 492.9),
           ('Lassi Vuorela', A, 496.5), ('Lassi Vuorela', M, 496.0), ('Eetu Harjunpää', A, 495.1), ('Eetu Harjunpää', P, 494.9)]
    ilta = dict(tod='8:00 pm', hum=80, wdir='NW', temp=21.0)
    evening = [('Otso Mäkitalo', A, 495.6), ('Otso Mäkitalo', M, 494.4), ('Otso Mäkitalo', P, 494.9),
               ('Lassi Vuorela', A, 498.9), ('Lassi Vuorela', M, 497.6), ('Eetu Harjunpää', A, 497.2), ('Eetu Harjunpää', P, 496.4)]
    tyre = {A: (1.9, 1.5, 1.6, 1.3), M: (1.8, 1.4, 1.9, 1.5), P: (1.6, 1.3, 2.1, 1.7), B: (1.9, 1.5, 2.2, 1.8)}
    top = {A: (270.4, 262.1, '6.0 degrees'), M: (268.2, 260.3, '6.0 degrees'), P: (272.9, 264.0, '7.5 degrees'), B: (271.0, 262.6, '4.0 degrees')}
    names = {A: 'Endu_v4', M: 'Kisa_A', P: 'Perus_24h'}
    def spd(c, up=0.0, st=None):
        t = top[st or c]; x = dict(vtop=t[0] + up, vstr=t[1] + up, wing=t[2], setup=st or names[c], laps=7, wear=tuple(w * random.uniform(.94, 1.06) * (.85 if up < 0 else 1) for w in tyre[st or c]))
        return {**x, 'arb': 4, 'spring': 190} if st == B else x
    for i, (d, c, b, *st) in enumerate(stints):
        make(f'{out}/stintti{i + 1}.ibt', d, c, b, fp=1.0, noise=1.0, temp=38.0, **spd(c, st=st[0] if st else None))
    for i, (d, c, b) in enumerate(evening):
        make(f'{out}/ilta{i + 1}.ibt', d, c, b, fp=1.0, noise=1.0, **ilta, **spd(c, -1.6))
    for i, (d, c, b) in enumerate(hot):
        make(f'{out}/hotlap{i + 1}.ibt', d, c, b, fp=1.0, noise=0.4, fuel0=47, temp=38.0, **{**spd(c, 1.1), 'laps': 4})

