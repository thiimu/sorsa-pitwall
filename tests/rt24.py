"""Testikisa: 24 h Nürburgring, kolme omaa autoa (12 ja 14 Pro, 105 Pro-Am) ja 54 auton kenttä, elapsed_h tuntia ajettuna."""
import json, os, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- 24 h Nordschleife: kolme omaa autoa (12 Pro, 14 Pro, 105 Pro-Am) ja kenttä ---
def rt24(elapsed_h, key='', *, lap=493.5, seed=1, n=54, typ='Race', state=4, remain=None):
    import random; rnd=random.Random(seed); now=time.time(); el=elapsed_h*3600
    t=json.load(open(os.path.join(ROOT, 'templates', 'rt24h.json'), encoding='utf-8'))
    D={'12':['Teemu A','Ville B','Kalle C','Olli D'],'14':['Esa E','Pekka F',"Matti O'Neil"],'105':['Anna G','Bea H','Carl I','Dan J']}
    cars={k:{'crew':'HAVU '+k,'drivers':v,'model':'McLaren 720S GT3 EVO'} for k,v in D.items()}
    cfg={'type':'lan','raceLen':86400,'rules':t['rules'],'cars':cars,'models':t['models'],'pitcal':{},'plan':{},'planner':{},'forecast':[],'name':'Testi 24h','created':1,'start':t['start'],'startReal':t['startReal']}
    nums=['12','14','105']+[str(x) for x in list(range(2,12))+list(range(101,104))+list(range(106,116))+list(range(201,216))+list(range(301,314))][:n-3]
    cls=lambda k:'Pro' if int(k)<100 else 'Pro-Am' if int(k)<200 else 'Rataketut' if int(k)<300 else 'Aloittelijat'
    rows=[];stops={};pits={};laps={};C={};drivers={}
    for i,k in enumerate(nums):
        lt=lap+{'Pro':0,'Pro-Am':6,'Rataketut':14,'Aloittelijat':25}[cls(k)]+rnd.uniform(0,6)
        T=0;L=0;st=0;S={};last=0;prev=None;sl=6
        while True:
            if st>=sl and T+lt*0.02<el:
                stall=60+rnd.uniform(0,10);lane=stall+40
                S[f'l{L}']={'lap':L,'pitroad':round(lane,1),'stall':round(stall,1),'loss':round(45+rnd.uniform(-3,3),1),'tod':(46800+T)%86400,'ts':now-el+T}
                T+=lane; prev=st; st=0; last=L
            if T+lt>el: break
            T+=lt; L+=1; st+=1
        pct=max(0,min(.999,(el-T)/lt)); stops[k]=S
        rows.append({'num':k,'team':('HAVU ' if k in D else 'Tiimi ')+k,'driver':'Tili '+k,'cls':cls(k),'laps':L,'car':'McLaren 720S GT3 EVO','prog':round(L+pct,4),'f2':None,'last':round(lt,3),'avg3':round(lt+.2,3),'best':round(lt-2,3),'pits':len(S),'onPit':False,'pitT':None,'stint':st,'prevStint':prev,'pitsMin':False,'vmax':270+rnd.uniform(-4,4),'wet':False})
        if k in D:
            fuel=108.9-15.7*(st+pct)
            C[k]={'ts':now,'src':'rigi','num':k,'team':'HAVU '+k,'cls':cls(k),'laps':L,'last':lt,'avg3':lt+.2,'avg5':lt+.2,'best':lt-2,'fuel':round(fuel,2),'fpl':15.7,'nFpl':5,'estLap':lt,'pct':round(pct,3),'tank':108.9,'tyres':{c:st for c in('LF','RF','LR','RR')},'stint':st,'prevStint':prev,'pits':len(S),'onPit':False,'inc':12,'fr':0,'gapA':1.2,'gapB':-3.4}
            laps[k]={f'l{j}':{'t':round(lt+rnd.uniform(-1,1),3),'ok':True,'fuel':15.7,'tod':(46800+j*lt)%86400,'tt':22} for j in range(1,L+1)}
            pits[k]={f"l{s['lap']}":{'lap':s['lap'],'stintStart':s['lap']-6,'stintLaps':6,'wear':{'LF':70,'RF':72,'LR':74,'RR':75},'age':{c:6 for c in('LF','RF','LR','RR')},'changed':['LF','RF','LR','RR'],'fuelAdded':94.2,'avgLap':lt,'track':22,'tod':s['tod'],'ts':s['ts']} for s in S.values()}
            sw=[];x=0;j=0
            while x<L or x==0: sw.append({'lap':x,'name':D[k][j%len(D[k])],'ts':int((now-el+x*lt)*1000)}); x+=12; j+=1
            drivers[k]={'swaps':sw}
    rows.sort(key=lambda r:-r['prog']); [r.__setitem__('pos',i+1) for i,r in enumerate(rows)]
    for k,c in C.items():
        r=next(x for x in rows if x['num']==k); cl=[x for x in rows if x['cls']==r['cls']]; c['pos']=r['pos']; c['cpos']=cl.index(r)+1
    ses={'ts':now,'remain':86400-el if remain is None else remain,'tod':(46800+el)%86400,'air':15,'track':22,'sky':'Clear','wet':1,'track_name':'Nürburgring Combined','sn':2,'type':typ,'tid':252,'sub':1,'len':86400,'flags':0,'state':state,'incLim':0}
    br={'RIG'+k:{'v':'3.19','ts':now,'car':k,'user':'Tili '+k,'driving':True,'lead':k=='12'} for k in D}
    return {'config':cfg,'field':{'ts':now,'rows':rows},'stops':stops,'pits':pits,'laps':laps,'cars':C,'drivers':drivers,'session':ses,'bridges':br}
