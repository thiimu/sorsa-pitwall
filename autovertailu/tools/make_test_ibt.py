import struct, sys, math, random
def make(path, driver, car, base, laps=9, tick=60, pw=0.0, wt=0.0, fp=0.98, tod='3:00 pm', noise=1.2, fuel0=110.0, burn=15.5, event='Test'):
    vars_=[('SessionTime',5),('LapDistPct',4),('FuelLevel',4),('OnPitRoad',1),('IsOnTrack',1),('LapLastLapTime',4),('PlayerCarMyIncidentCount',2),('TrackTempCrew',4)]
    sizes={1:1,2:4,4:4,5:8}; off=0; vh=b''
    for nm,tp in vars_:
        vh+=struct.pack('<iii?3x',tp,off,1,False)+nm.encode().ljust(32,b'\0')+b''.ljust(64,b'\0')+b''.ljust(32,b'\0'); off+=sizes[tp]
    buflen=off
    si=f"""WeekendInfo:
 EventType: {event}
 TrackDisplayName: Nürburgring Combined
 TrackConfigName: Gesamtstrecke 24h
 TrackWeatherType: Static
 TrackSkies: Mostly Cloudy
 TrackCleanup: 1
 WeekendOptions:
  WeatherType: Static
  Skies: Mostly Cloudy
  WindDirection: SE
  WindSpeed: 4.83 km/h
  WeatherTemp: 21.11 C
  RelativeHumidity: 50 %
  TimeOfDay: {tod}
  Date: 2026-06-21
SessionInfo:
 Sessions:
 - SessionNum: 0
   SessionType: Offline Testing
   SessionTrackRubberState: maximum usage
DriverInfo:
 DriverCarIdx: 3
 DriverCarFuelMaxLtr: 120.000
 DriverCarMaxFuelPct: {fp:.3f}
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
""".encode('latin1')
    vhoff=144; sioff=vhoff+len(vh); bufoff=sioff+len(si)
    recs=[]; t=100.0; fuel=fuel0; llt=-1; inc=0; random.seed(hash(driver+car)%1000)
    # out lap from pit (pit flag first 5s), then laps
    for L in range(laps):
        lt=base+random.gauss(0,noise)+0.15*L
        n=int(lt*tick)
        for s in range(n):
            p=s/n; pit=1 if (L==0 and p<0.05) or (L==laps-1 and p>0.95) else 0
            if L==laps-1 and p>0.97: fuel=min(118,fuel+0.5)
            recs.append(struct.pack('<dff??fif',t,p,fuel,bool(pit),True,llt,inc,25.0+L*0.1))
            t+=1/tick; fuel-=burn/n
            if s==int(0.5*n) and L==3: inc+=2
        llt=lt
    # one sample after crossing
    for s in range(int(tick*2)):
        recs.append(struct.pack('<dff??fif',t,s/(base*tick),fuel,False,True,llt,inc,25.0)); t+=1/tick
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
    stints = [('Otso Mäkitalo', A, 497.0), ('Otso Mäkitalo', M, 495.9), ('Otso Mäkitalo', P, 496.6),
              ('Lassi Vuorela', A, 500.2), ('Lassi Vuorela', M, 499.3),
              ('Eetu Harjunpää', A, 498.7), ('Eetu Harjunpää', P, 498.1)]
    hot = [('Otso Mäkitalo', A, 493.4), ('Otso Mäkitalo', M, 492.6), ('Otso Mäkitalo', P, 492.9),
           ('Lassi Vuorela', A, 496.5), ('Lassi Vuorela', M, 496.0), ('Eetu Harjunpää', A, 495.1), ('Eetu Harjunpää', P, 494.9)]
    for i, (d, c, b) in enumerate(stints):
        make(f'{out}/stintti{i + 1}.ibt', d, c, b, fp=1.0, noise=1.0)
    for i, (d, c, b) in enumerate(hot):
        make(f'{out}/hotlap{i + 1}.ibt', d, c, b, laps=5, fp=1.0, noise=0.4, fuel0=52, burn=10)
