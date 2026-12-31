"""Sorsa: työnkulun ja näkyvyyden testit (24 h kisan testidata, tests/rt24.py).

Näkyvyys: jokaisen kaavion tekstit piirtyvät viivojen päällä, eivät mene päällekkäin eivätkä leikkaudu (iso näyttö ja puhelin).
J1: samat tavoiteluvut, säännöt, ajoraja, puuttuvat arvot, Driverin syy ja matala ikkuna.
Ajo: python tests/tyonkulku.py [nakyvyys|j1|...]
"""
import asyncio, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2e, rt24  # noqa: E402
e2e.DBP = int(os.environ.get('TK_PORT', 8931)); e2e.WEBP = e2e.DBP + 1
e2e.DB, e2e.SITE = f'http://127.0.0.1:{e2e.DBP}', f'http://sorsa.test:{e2e.WEBP}'
from e2e import check, req, tac_frame  # noqa: E402

ROOT = e2e.ROOT
KISA, HARJ, IEC, UUSI = 'tk-kisa-a1b2c3d4e5', 'tk-harj-a1b2c3d4e5', 'tk-iec-a1b2c3d4e5', 'tk-uusi-a1b2c3d4e5'
AUD = r"""()=>{const out=[],vis=e=>e.checkVisibility()&&+getComputedStyle(e).opacity>.05&&getComputedStyle(e).visibility!='hidden';
 for(const svg of document.querySelectorAll('svg')){if(!vis(svg)||svg.getBoundingClientRect().width<120)continue;
  const el=[...svg.querySelectorAll('text,path,line,polyline,circle,rect,polygon')].filter(e=>!e.closest('clipPath,[clip-path]')),T=el.filter(e=>e.tagName=='text'&&vis(e)&&e.textContent.trim()),name=(svg.getAttribute('aria-label')||svg.id||'').slice(0,50);
  for(const x of T){const i=el.indexOf(x),b=x.getBBox(),m=x.getScreenCTM();if(!m||!b.width)continue;const cs=getComputedStyle(x),halo=cs.paintOrder.includes('stroke')&&parseFloat(cs.strokeWidth)>1&&cs.stroke!='none';
   const pts=[];for(let a=0;a<14;a++)for(let c=0;c<5;c++)pts.push(new DOMPoint(b.x+b.width*(a+.5)/14,b.y+b.height*(.22+.6*c/4)).matrixTransform(m));const O=new Set,U=new Set;
   el.forEach((e,j)=>{if(e===x||e.tagName=='text'||!vis(e))return;const s=getComputedStyle(e),em=e.getScreenCTM();if(!em)return;const inv=em.inverse(),S=s.stroke!='none'&&parseFloat(s.strokeWidth)>0&&+s.strokeOpacity>.1,F=s.fill!='none'&&+s.fillOpacity>.1&&!s.fill.includes(', 0)');if(!S&&!F)return;
    pts.forEach((p,q)=>{const l=p.matrixTransform(inv);let h=false;try{h=(S&&e.isPointInStroke(l))||(F&&e.tagName!='line'&&j>i&&e.isPointInFill(l))}catch(_){}if(h){if(j>i)O.add(q);else if(S&&!halo)U.add(q)}})});
   const t=x.textContent.slice(0,30);if(O.size>=2)out.push('viiva tekstin päällä: '+name+': '+t);else if(U.size>=6)out.push('teksti viivan päällä ilman taustaa: '+name+': '+t);
   const r=x.getBoundingClientRect(),s=svg.getBoundingClientRect();if(getComputedStyle(svg).overflow!='visible'&&!svg.closest('.scroll')&&(r.left<s.left-3||r.right>s.right+3||r.top<s.top-3||r.bottom>s.bottom+3))out.push('leikkautuu: '+name+': '+t);
   if(r.height<9)out.push('liian pieni: '+name+': '+t+' '+r.height.toFixed(1)+' px')}
  for(let i=0;i<T.length;i++)for(let j=i+1;j<T.length;j++){const a=T[i].getBoundingClientRect(),b=T[j].getBoundingClientRect(),w=Math.min(a.right,b.right)-Math.max(a.left,b.left),h=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);if(w>4&&h>5)out.push('tekstit päällekkäin: '+name+': '+T[i].textContent.slice(0,18)+' × '+T[j].textContent.slice(0,18))}}
 return out}"""
OPEN = "()=>document.querySelectorAll('details:not(.kmenu)').forEach(d=>d.open=true)"


def put(key, d):
    req('PUT', f'/e/{key}/c', {'ts': 1}); req('PUT', f'/e/{key}/d', d)


def seed():
    r = rt24.rt24(6.3); r['config']['name'] = 'RT24h kisa'; put(KISA, r)
    h = rt24.rt24(2.2, typ='Practice', remain=10800); h['config']['name'] = 'RT24h harjoitus'; put(HARJ, h)
    put(UUSI, {'config': {**rt24.rt24(0.1)['config'], 'name': 'RT24h suunnittelu'}})
    J = json.load(open(os.path.join(ROOT, 'coach', 'iec_race_demo.json'), encoding='utf-8')); put(IEC, J['d'])
    if J.get('s'):
        req('PUT', f'/e/{IEC}/s', J['s'])
    t = J['tel']
    telx = {sn: {c: {k: {kd: {q: v.get(q) for q in ('n', 'lt', 'd', 'ts')} for kd, v in o.items()} for k, o in D.items()} for c, D in cs.items()} for sn, cs in t.items()}
    req('PATCH', f'/e/{IEC}/p', {'tel': t, 'telx': telx})


HITAUS = float(os.environ.get('TK_HITAUS') or (1.5 if os.environ.get('CI') else 1))   # GitHubin kone on hidas: kiinteät odotukset pidempinä


async def until(fr, js, s=20):
    """Odota, kunnes js-lauseke on tosi (enintään s sekuntia). Hidas kone ei kaada testiä, oikea vika kaataa."""
    try:
        await fr.wait_for_function(js, timeout=s * 1000)
        return True
    except Exception:
        return False


async def show(b, path, w=1440, h=900, mobile=False, ctx=None):
    ctx = ctx or await b.new_context(viewport={'width': w, 'height': h}, is_mobile=mobile, has_touch=mobile)
    pg = await ctx.new_page(); pg.errs = []; w0 = pg.wait_for_timeout; pg.wait_for_timeout = lambda ms: w0(ms * HITAUS)
    pg.on('pageerror', lambda e: pg.errs.append(str(e)[:200])); pg.on('dialog', lambda d: d.accept())
    await pg.route('**/*', lambda r: r.continue_() if r.request.url.startswith((e2e.SITE, e2e.DB, 'data:', 'blob:')) else r.abort())
    await pg.goto(e2e.SITE + '/' + path); await pg.wait_for_timeout(3000)
    return pg


async def nakyvyys(b):
    for w, h, m in ((1440, 900, False), (390, 844, True)):
        pg = await show(b, f'coach/#k={IEC}', w, h, m)
        for t, n in (('tl', 'Live'), ('ta', 'Kuskianalyysi'), ('ts', 'Setup')):
            await pg.click('#' + t); await pg.wait_for_timeout(2200); await pg.evaluate(OPEN); await pg.wait_for_timeout(400)
            if t == 'ta':
                check(await pg.evaluate("()=>document.querySelectorAll('#telfig path').length>=11"), f'Näkyvyys: telemetriavertailu piirtyy testiin {w}')
            r = await pg.evaluate(AUD); check(not r, f'Näkyvyys: Coach {n} {w}', ' | '.join(r[:4]))
        check(not pg.errs, f'Näkyvyys: Coach ei JS-virheitä {w}', '; '.join(pg.errs[:2])); await pg.context.close()
        for n, p in (('Pitwall IEC', f'?view=kisa#k={IEC}'), ('Pitwall RT24h', f'?view=kisa#k={KISA}'), ('Standings', f'standings/#k={IEC}')):
            pg = await show(b, p, w, h, m); await pg.evaluate(OPEN); await pg.wait_for_timeout(400)
            r = await pg.evaluate(AUD); check(not r and not pg.errs, f'Näkyvyys: {n} {w}', ' | '.join(r[:4] + pg.errs[:1])); await pg.context.close()

    # Kisa-valikon jokainen kohta on painettavissa, kun hälytysrivi näkyy; rengaskuluman kaikki sarakkeet mahtuvat
    for w, h in ((1440, 900), (844, 390), (390, 844)):
        pg = await show(b, f'?view=kisa#k={KISA}', w, h)
        r = await pg.evaluate("""async()=>{const a=document.getElementById('valMsg');a.hidden=false;a.innerHTML='<div class="msg warn">Testihälytys</div>'.repeat(3);document.getElementById('kmenu').open=true;const out=[];
          for(const b of document.querySelectorAll('.kmenu-l button')){if(!b.offsetParent)continue;b.scrollIntoView({block:'nearest'});await new Promise(r=>setTimeout(r,30));const q=b.getBoundingClientRect(),e=document.elementFromPoint(q.x+q.width/2,q.y+q.height/2);if(!e||!b.contains(e)&&e!==b)out.push(b.textContent)}
          document.getElementById('kmenu').open=false;const s=innerWidth>1000?[...document.querySelectorAll('#dw .scroll')].filter(x=>x.scrollWidth>x.clientWidth+2).length:0;return[out,s]}""")
        check(not r[0] and not r[1], f'Näkyvyys: Kisa-valikko painettavissa ja kulumataulukko mahtuu {w}×{h}', str(r)); await pg.context.close()

    # kisassa nykyinen stintti ensimmäisessä ruudussa ja optimi napin vieressä; Driverin yläpalkki yhdellä rivillä; matala esikatselupalkki yhdellä rivillä
    pg = await show(b, f'?view=plan#k={KISA}')
    r = await pg.evaluate("()=>{const e=[...document.querySelectorAll('#plans table.uni b[title=\"Ajossa nyt\"]')].find(x=>x.offsetParent);return[e?e.getBoundingClientRect().top+scrollY:9999,document.querySelector('[data-reopt]').parentElement.innerText,!!document.querySelector('.ufoot table')]}")
    check(r[0] < 800 and 'optimi: pitti krs' in r[1] and r[2] and not pg.errs, 'Näkyvyys: nykyinen stintti ensimmäisessä ruudussa', str(r)); await pg.context.close()
    for w in (1100, 1440):
        pg = await show(b, f'driver/?auto=12#k={KISA}', w, 800); h = await pg.evaluate("()=>{document.getElementById('drv').textContent='Aleksanteri Pitkänimi-Sukunimi';return document.querySelector('header.top').offsetHeight}")
        check(h < 95, f'Näkyvyys: Driverin yläpalkki yhdellä rivillä {w}', str(h)); await pg.context.close()
    pg = await show(b, f'?view=plan&auto=12#k={UUSI}', 844, 390); await pg.click('#planStat [data-nxt^="car:12:"]'); await pg.wait_for_timeout(2500)
    r = await pg.evaluate("()=>{const b=document.getElementById('pvBan'),s=b.querySelector('span');return[b.offsetHeight,s.scrollWidth<=s.clientWidth+1,s.innerText]}")
    check(r[0] < 60 and r[1] and 'maali' in r[2], 'Näkyvyys: matala esikatselupalkki kertoo pitit ja maaliajan', str(r)); await pg.context.close()


async def j1(b):
    # Suunnitelma, jonka stintit vaativat säästöä ja varabensa on 5 l: sama tavoite kortissa, stint planissa ja Driverissa
    d = rt24.rt24(6.3); d['config']['cars']['12'].update(lap=495, fpl=15.7, tank=108.9, res=5, rate=1.85, tt=5, loss=50)
    d['config']['cars']['14'].update(lap=495, fpl=15.7, tank=108.9)
    d['config']['plan'] = {'cars': {'12': {'stints': [6] * 7 + [8] * 15, 'tyres': [True] * 22, 'src': 'Testi'}}}
    K = 'tk-j1-a1b2c3d4e5'; put(K, d); pg = await show(b, f'?view=kisa#k={K}')
    v = await pg.evaluate("()=>{const p=PL.nextPit('12'),f=PL.fuelTarget('12');return[p&&p.save,f&&f.t0,p&&p.lap,f&&f.lap]}")
    check(v[0] and v[2] == v[3] and abs(v[0] - v[1]) < 0.03, 'J1: sama säästötavoite stint planissa ja Fuel targetissa (varabensa mukana)', str(v))
    # ajoraja: 14:n kuski Esa E valittu käsin peräkkäin yli rajan → varoitus
    w = await pg.evaluate("()=>{const S=SorsaPW.state(),q=(S.config.plan=S.config.plan||{cars:{}}).cars['14']={over:{}};PL.buildPlan('14').rows.slice(8,15).forEach(r=>q.over['a'+Math.round(r.el/60)]={d:'Esa E',el:r.el});return PL.buildPlan('14').rows.slice(7,15).map(x=>[x.d,x.laps,x.warn])}")
    check(any(x[2] == 'peräkkäinen raja' for x in w), 'J1: käsin peräkkäin valitun kuskin ajoraja varoittaa', str(w))
    txt = await pg.inner_text('body')
    check('Kuski ulos' not in txt and 'Seuraava kuski' in txt.replace('SEURAAVA KUSKI', 'Seuraava kuski'), 'J1: "Seuraava kuski"')
    check(await pg.evaluate("()=>document.getElementById('scBtn').hidden&&!document.getElementById('plBtn').hidden&&!document.getElementById('scbar').hidden"), 'J1: turva-autonappi piilossa, kun säännöissä ei ole turva-autoa; varikko näkyy')
    check(len(set(await pg.evaluate("()=>[...document.querySelectorAll('#mapLeg .cicon *')].map(e=>e.tagName+(e.getAttribute('points')||''))"))) == 4, 'J1: luokat eri muotoisina kartalla (4 luokkaa)')
    # suljettu varikko ilman turva-autoa: bensa ei riitä → hälytys
    req('PUT', f'/e/{K}/d/pitlane', {'open': False, 'ts': time.time(), 'by': 'testi'}); req('PATCH', f'/e/{K}/d/cars/12', {'fuel': 18, 'ts': time.time()}); await pg.wait_for_timeout(1500)
    a = await pg.inner_text('#alerts'); check('Varikko kiinni: #12' in a and 'nykyisellä kulutuksella' in a, 'J1: suljettu varikko varoittaa bensasta myös ilman turva-autoa', a[:200]); await pg.context.close()
    # säännöt: täyden pitin luokka, pohja ei ohita niitä, käytössä oleva väärä suunnitelma näytetään
    d = rt24.rt24(0.1)['config']; d['cars'] = {'205': {'crew': 'HAVU', 'drivers': ['A', 'B', 'C'], 'lap': 500, 'fpl': 15.7, 'tank': 108.9}, '12': {'crew': 'Uusi', 'drivers': ['D']}}
    d['plan'] = {'cars': {'205': {'stints': [6] * 25, 'tyres': [True, False] * 12 + [True], 'src': 'Testi'}}}; d['models'] = {}
    K2 = 'tk-saanto-a1b2c3d4e5'; put(K2, {'config': d}); pg = await show(b, f'?view=plan&auto=205#k={K2}'); fr = await tac_frame(pg)
    p = await pg.inner_text('#plans'); check('sääntöjen vastainen' in p and 'täysi pitti' in p, 'J1: käytössä oleva sääntöjen vastainen suunnitelma näytetään')
    check('stintit näkyvät, kun arvot on syötetty' in p and await pg.evaluate("()=>PL.carP('12').miss.length>0"), 'J1: autolle ilman arvoja ei keksitä stinttejä', p[:300])
    s = await fr.evaluate("()=>{const e=document.getElementById('trk');e.value='nc';e.dispatchEvent(new Event('change'));return[I.fsr,F.mand,V('tank'),document.getElementById('rec').innerText]}")
    check(s[0] and s[1] and s[2] == '108.9', 'J1: pohja ei ohita luokan pittisääntöjä eikä tyhjennä tankkia', str(s[:3]))
    check('säästö' in s[3] and 'arvioilla' in s[3] and 'pit lane loss' in s[3], 'J1: suosituksessa vaadittu säästö ja arviot', s[3][:200])
    t = await fr.evaluate("()=>document.body.innerText+document.body.innerHTML"); import re
    check(not re.search(r'\b(VE|OE|VT|OT)\b(?=[ <:])', t), 'J1: renkaat vain LF RF LR RR')
    m = await fr.evaluate("()=>[4,10,40].map(s=>100-measAge(s)*s/4)"); check(all(x >= 0 for x in m), 'J1: mitattu kuluma ei mene alle nollan', str(m))
    check(await fr.evaluate("()=>String(PLP.TYRE_LIMIT)===HTML0.wl"), 'J1: sama rengasrajan oletus laskurissa ja Pitwallissa'); await pg.context.close()
    # Driver: oikea syy, kun autosta ei tule dataa, ja kolme tärkeintä matalassa ikkunassa
    d = rt24.rt24(0.1); K3 = 'tk-drv-a1b2c3d4e5'; put(K3, {'config': d['config'], 'bridges': {'RIG': {'v': '3.22', 'ts': time.time(), 'car': '354', 'user': 'Teemu', 'driving': True, 'ir': True}}})
    pg = await show(b, f'driver/?auto=12#k={K3}'); t = await pg.inner_text('#main'); check('#354 (Teemu)' in t and 'Näytä #354' in t, 'J1: Driver kertoo, mitä autoa Bridge lähettää', t[:200])
    await pg.click('[data-usecar]'); await pg.wait_for_timeout(300); check(await pg.evaluate("()=>document.getElementById('car').value") == '354', 'J1: Driver näyttää rigin auton, vaikka numero ei ole kisassa'); await pg.context.close()
    for w, h in ((844, 390), (820, 460)):
        pg = await show(b, f'driver/?auto=12#k={KISA}', w, h)
        r = await pg.evaluate("()=>[...document.querySelectorAll('#main>.t')].slice(0,3).map(e=>[e.querySelector('h2').innerText,Math.round(e.querySelector('.big').getBoundingClientRect().bottom),Math.round(e.clientHeight),e.scrollHeight-e.clientHeight])")
        check(len(r) == 3 and all(x[1] <= h and x[2] > 60 and x[3] <= 2 for x in r), f'J1: Driver {w}×{h}: Bensa, Fuel target ja Pittiin näkyvät heti', str(r)); await pg.context.close()
    pg = await show(b, f'standings/#k={KISA}'); check(await pg.evaluate("()=>document.querySelectorAll('#rows tr.own').length>0||PAGES>1"), 'J1: Standings korostaa omat autot'); await pg.context.close()


def cfg_of(k):
    return req('GET', f'/e/{k}/d/config') or {}


CLEAN = "()=>document.getElementById('xferBtn').click()"
SET = """(o)=>{for(const[k,v]of Object.entries(o)){const e=document.getElementById(k);e.value=v;e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}))}}"""


async def apply(pg, fr):
    """Ota käyttöön kisassa: vahvistus tarvittaessa."""
    DONE = "()=>!!document.querySelector('#xferMsg .ok')"
    await fr.evaluate("()=>{document.getElementById('xferMsg').innerHTML=''}"); await fr.evaluate(CLEAN)
    await until(fr, "()=>document.getElementById('xferBtn').textContent==='Vahvista'||!!document.querySelector('#xferMsg .ok')")
    if not await fr.evaluate(DONE):
        await fr.evaluate(CLEAN); await until(fr, DONE)
    await pg.wait_for_timeout(900)


async def j2(b):
    d = rt24.rt24(0.1)['config']; K = 'tk-j2-a1b2c3d4e5'; d['name'] = 'J2'
    for n in ('12', '14'):
        d['cars'][n].update(lap=495, fpl=15.7, tank=108.9, rate=1.85, tt=5, loss=50, to=0, sim=0, res=0.3)
    put(K, {'config': d}); U = f'?view=plan&auto=12#k={K}'
    A = await show(b, U); fa = await tac_frame(A); B = await show(b, U); fb = await tac_frame(B)
    base = cfg_of(K); await fa.evaluate(SET, {'trk': 'nc', 'wl': '33', 'tslp': '0.9'}); await fa.evaluate("()=>pick(TACS[1].key)"); await A.wait_for_timeout(2200)
    c = cfg_of(K); check(c == base, 'J2: kokeilu (pohja, rengasraja, taktiikan valinta) ei tallennu kisaan', str([k for k in c if c[k] != base.get(k)]))
    check('Luonnos' in await fa.inner_text('#draftNote'), 'J2: luonnos näkyy käyttäjälle')
    await A.reload(); await A.wait_for_timeout(3000); fa = await tac_frame(A); v = await fa.evaluate("()=>[V('wl'),V('tslp'),VDIRTY]")
    check(v == ['33', '0.9', True], 'J2: luonnos säilyy sivun uudelleenlatauksessa', str(v))
    # Peru palauttaa myös kuluman, hidastuksen ja rajan
    await fa.evaluate(SET, {'wa0': '10', 'wp0': '50'}); await A.wait_for_timeout(500)
    await fa.evaluate("()=>window.dispatchEvent(new MessageEvent('message',{data:{sorsa:1,type:'reset'},origin:location.origin}))"); await A.wait_for_timeout(1500)
    v = await fa.evaluate("()=>[V('wl'),V('tslp'),V('wa0'),V('wp0'),VDIRTY]"); check(v == ['20', '0.5', '30', '90', False], 'J2: Peru palauttaa kuluman, hidastuksen ja rengasrajan', str(v))
    # käyttöönotto yhtenä kirjoituksena; #14 ei muutu; toinen selain päivittää kenttänsä
    m0 = json.dumps(cfg_of(K).get('models'), sort_keys=True); W = []
    A.on('request', lambda r: W.append((r.method, json.loads(r.post_data or 'null'))) if r.method in ('PUT', 'PATCH') and '/config' in r.url else None)
    await fa.evaluate(SET, {'wl': '30', 'f': '15.2', 'trk': 'oma'}); await A.wait_for_timeout(900); await fa.evaluate("()=>pick(TACS[0].key)"); await A.wait_for_timeout(600); await apply(A, fa)
    c = cfg_of(K); check(len(W) == 1 and W[0][0] == 'PATCH' and c['cars']['12']['fpl'] == 15.2 and c['planner']['12']['v']['wl'] == '30' and c['plan']['cars']['12'].get('stints'), 'J2: käyttöönotto on yksi kirjoitus', str([(m, len(x)) for m, x in W]))
    check(c['cars']['14'] == base['cars']['14'] and json.dumps(c.get('models'), sort_keys=True) == m0, 'J2: #12:n käyttöönotto ei muuta #14:ää eikä automallin arvoja')
    check(await until(fa, "()=>!!document.getElementById('modBtn')"), 'J2: automallin arvojen päivitys tarjotaan erikseen')
    await B.wait_for_timeout(1500); v = await fb.evaluate("()=>[V('f'),V('wl'),VDIRTY]"); check(v == ['15.2', '30', False], 'J2: toinen avoin selain päivittää kenttänsä', str(v))
    # luonnos toisessa selaimessa: kysytään, ei ylikirjoiteta
    await fb.evaluate(SET, {'pl': '61'}); await B.wait_for_timeout(500); await fa.evaluate(SET, {'f': '15.4'}); await A.wait_for_timeout(500); await apply(A, fa); await B.wait_for_timeout(1500)
    n = await fb.inner_text('#draftNote'); v = await fb.evaluate("()=>[V('pl'),V('f')]"); check('toisesta selaimesta' in n and v == ['61', '15.2'], 'J2: ristiriita kysytään, luonnosta ei hävitetä', n[:150] + str(v))
    await fb.evaluate("()=>document.querySelector('[data-dr=kisa]').click()"); await B.wait_for_timeout(1500); v = await fb.evaluate("()=>[V('pl'),V('f'),VDIRTY]"); check(v == ['50', '15.4', False], 'J2: Käytä kisan arvoja', str(v))
    # vain arvot: taktiikka ei muutu
    p0 = cfg_of(K)['plan']['cars']['12']; await fb.evaluate(SET, {'pl': '55'}); await B.wait_for_timeout(500); await fb.evaluate("()=>document.getElementById('valBtn').click()"); await B.wait_for_timeout(1200)
    c = cfg_of(K); check(c['cars']['12']['loss'] == 55 and c['plan']['cars']['12'] == p0, 'J2: Tallenna vain arvot ei muuta taktiikkaa')
    # Pitwallin taulukko: vain muuttunut kohta kirjoitetaan, Kumoa palauttaa
    W.clear(); c0 = cfg_of(K); await A.wait_for_timeout(900)
    await A.evaluate("()=>{const e=document.querySelector('#plans input.lapin[data-n=\"3\"][data-num=\"12\"]');e.value=5;e.dispatchEvent(new Event('change',{bubbles:true}))}"); await A.wait_for_timeout(900)
    ks = list(W[0][1]) if W else []; c = cfg_of(K); check(len(W) == 1 and all(k.startswith('plan/cars/12/') for k in ks) and c['plan']['cars']['12']['stints'][2] == 5, 'J2: stintin pituus kirjoittaa vain oman auton muuttuneet kohdat', str(ks))
    check(await A.evaluate("()=>document.querySelector('#plans input.lapin[data-n=\"3\"][data-num=\"12\"]').closest('td').classList.contains('man')"), 'J2: käsin muutettu stintti merkitty')
    he = await A.evaluate("()=>PL.handEdits('12')"); check(any('stintti 3: 5 krs' in x for x in he['lost']), 'J2: lista käsin tehdyistä muutoksista', str(he))
    await fa.evaluate("()=>{const x=ALL.find(t=>t.kind!=='sp'&&t.r[0].np!==RS.config.plan.cars['12'].stints.length);pick(x.key)}"); await A.wait_for_timeout(500); await fa.evaluate(CLEAN); await A.wait_for_timeout(700)
    t = await fa.inner_text('#xferMsg'); check('stintti 3: 5 krs' in t, 'J2: käyttöönotto kertoo, mitä käsin tehtyä katoaa', t[:300])
    await fa.evaluate(CLEAN); await until(A, "()=>document.getElementById('undoBtn').textContent.includes('käyttöönotto')"); await A.wait_for_timeout(500); c1 = cfg_of(K); u = await A.inner_text('#undoBtn')
    await A.click('#undoBtn'); await A.wait_for_timeout(1200); c2 = cfg_of(K); st = lambda x: (x['plan']['cars']['12']['stints'], x['cars']['12'], x['planner']['12']['v'])
    check('käyttöönotto' in u and st(c1)[0] != st(c)[0] and st(c2) == st(c), 'J2: Kumoa palauttaa taktiikan, auton arvot ja kuluman', u + str([st(x)[0][:4] for x in (c, c1, c2)]))
    await A.click('#undoBtn'); await A.wait_for_timeout(1200); check(cfg_of(K)['plan']['cars']['12']['stints'] == c0['plan']['cars']['12']['stints'], 'J2: Kumoa uudelleen palauttaa stintin pituuden')
    check(not A.errs and not B.errs, 'J2: ei JS-virheitä', '; '.join(A.errs[:2] + B.errs[:2])); await A.context.close(); await B.context.close()
    # vanha avoin sivu pyytää päivittämään
    ctx = await b.new_context(viewport={'width': 1200, 'height': 800}); pg = await ctx.new_page()
    await pg.route('**/*', lambda r: r.fulfill(status=200, content_type='application/json', body='{"v":"9.9"}') if 'version.json' in r.request.url else r.continue_() if r.request.url.startswith((e2e.SITE, e2e.DB)) else r.abort())
    await pg.goto(e2e.SITE + f'/?view=kisa#k={K}'); await pg.wait_for_timeout(6000); check(await pg.evaluate("()=>!!document.getElementById('verNote')"), 'J2: vanha avoin sivu pyytää päivittämään'); await ctx.close()


async def j3(b):
    # säännöt 2, 3 ja 7: mitattu voittaa kisassa, viesti pysyy vastaukseen asti, oma arvo näkyy mitatun vieressä
    d = rt24.rt24(6.3); K = 'tk-j3-a1b2c3d4e5'; d['config']['cars']['12'].update(lap=490, fpl=18, tank=108.9, res=0.3, rate=1.85, tt=5, loss=50, to=0, sim=0)
    d['config']['plan'] = {'cars': {'12': {'stints': [6] * 24, 'tyres': [True] * 24, 'src': 'Testi'}}}; put(K, d)
    A = await show(b, f'?view=kisa#k={K}'); B = await show(b, f'?view=plan&auto=12#k={K}')
    P = "()=>{const c=PL.carP('12');return[+c.fpl.toFixed(2),c.sl,PL.buildPlan('12').rows.filter(x=>!x.past&&!x.cur).slice(0,3).map(x=>x.laps)]}"
    v = await A.evaluate(P); m = await A.inner_text('#valMsg')
    check(v[0] == 15.7 and v[2] == [6, 6, 6], 'J3: kisassa mitattu kulutus voittaa, suunnitelman stintit eivät muutu', str(v))
    check(v[1] == 6 and not m.strip(), 'J3: ei viestiä, kun tankillinen ei muutu (6 krs)', m)
    req('PATCH', f'/e/{K}/d/config/cars/12', {'fpl': 13}); await A.wait_for_timeout(1500); m = await A.inner_text('#valMsg'); m2 = await B.inner_text('#valMsg')
    check('#12: kulutus vaihtui mitattuun, 13,00 → 15,70 l/krs. Tankillinen riittää nyt 6 krs, oli 8.' in m and m2 == m, 'J3: selkeä viesti Pitwallissa ja Plannerissa', m)
    await A.wait_for_timeout(1500); check('#12' in await A.inner_text('#valMsg'), 'J3: viesti pysyy, kunnes siihen vastataan')
    D = await show(b, f'driver/?auto=12#k={K}'); check('vaihtui mitattuun' not in await D.inner_text('body'), 'J3: viesti ei näy kuskille')
    await A.click('#valMsg [data-val="own"]'); await A.wait_for_timeout(1300); v = await B.evaluate(P); t = await B.inner_text('#plans')
    check(v[0] == 13 and '13,00 l/krs oma arvo · mitattu 15,70 l/krs' in t.replace('\n', ' ') and not await A.is_visible('#valMsg'), 'J3: Pidä oma arvo voittaa, molemmat näkyvissä', str(v) + t[:0])
    await D.wait_for_timeout(500); check('13,00' in await D.inner_text('#main'), 'J3: oma arvo käytössä myös Driverissa')
    await B.click('#plans [data-val="free"]'); await B.wait_for_timeout(1300); v = await B.evaluate(P); check(v[0] == 15.7, 'J3: Käytä mitattua vapauttaa oman arvon', str(v))
    await A.click('#valMsg [data-val="ok"]'); await A.wait_for_timeout(1300); check(not await A.is_visible('#valMsg') and not await B.is_visible('#valMsg'), 'J3: OK kuittaa viestin kaikilta')
    # sääntö 7: kuskin vaihdon jälkeen kuskin aiempi arvo; yli 107 % pois; offtrack-kierros mukana
    r = await A.evaluate("""()=>{const mk=(L,sw)=>({laps:{'1':Object.fromEntries(L.map((x,i)=>['l'+(i+1),{t:x[0],fuel:x[1],ok:true,...(x[2]||{})}]))},drivers:{'1':{swaps:sw}},cars:{},session:{type:'Race',state:4}}),
      a=[...Array(12).fill([90,3]),...Array(8).fill([95,2.5]),[96,2.6]],S1=mk(a,[{lap:0,name:'A'},{lap:12,name:'B'}]),S2=mk([...a,[91,3.1],[89,2.9]],[{lap:0,name:'A'},{lap:12,name:'B'},{lap:21,name:'A'}]),S3=mk([...Array(9).fill([90,3]),[140,3],[130,2]],[{lap:0,name:'A'}]),S4=mk([...Array(9).fill([90,3,{wet:false}]),...Array(6).fill([100,2.6,{wet:true}])],[{lap:0,name:'A'}]),S5=mk(Array(4).fill([490,15]),[{lap:0,name:'A'}]);
      return[S1,S2,S3,S4,S5].map(s=>{const m=Sorsa.measured(s,'1');return[m.lt,m.fpl,m.basis]})}""")
    check(r[0][:2] == [95, 2.5] and r[1][0] == 90 and r[1][2] == 'kuski' and r[2][:2] == [90, 3] and r[3][:2] == [100, 2.6] and r[4][:2] == [490, 15], 'J3: mitattu arvo kuskeittain, kuiva/märkä erikseen, 107 % raja, pitkällä radalla 3 krs', str(r))
    await D.context.close()
    r = await A.evaluate("()=>{const S=SorsaPW.state();S.config.plan.cars['12'].stints=[6,6,6,6,6,6,6,6,9,8];return PL.shortStints('12')}"); check(r and r[0]['plan'] == 9 and r[0]['can'] == 8, 'J3: bensan riittämättömyys varoitetaan, ei lyhennetä hiljaa', str(r))
    # ylimääräinen pitti ei siirrä käsin valittuja renkaita eikä pituuksia
    r = await A.evaluate("""()=>{const S=SorsaPW.state(),q=S.config.plan.cars['12'];q.stints=[8,8,8,8,8];const f=(...s)=>{let l=0;return PL.planMap('12',s.map(x=>({laps:x,to:l+=x})))};return[f(8,8),f(8,3),f(8,5),f(16),f(8,3,8)].map(x=>[x.pi,x.next,x.shift])}""")
    check(r == [[[1, 2], 3, 0], [[1, None], 2, 3], [[1, 2], 3, -3], [[2], 3, 0], [[1, None, 2], 3, 3]], 'J3: suunnitelman pitit sidottu lähimpään pittikierrokseen', str(r))
    check(not A.errs and not B.errs, 'J3: ei JS-virheitä', '; '.join(A.errs[:2] + B.errs[:2])); await A.context.close(); await B.context.close()
    # sääntö 1: ennen kisaa käsin annettu voittaa harjoituksen mittauksen
    d = rt24.rt24(2.2, typ='Practice', remain=10800); K = 'tk-j3b-a1b2c3d4e5'; d['config']['cars']['12'].update(lap=500, fpl=16.4, tank=100, rate=1.85, tt=5, loss=61); put(K, d)
    A = await show(b, f'?view=plan&auto=12#k={K}'); v = await A.evaluate("()=>{const c=PL.carP('12');return[c.fpl,c.lt,c.tank]}"); check(v == [16.4, 500, 100], 'J3: ennen kisaa oma arvo voittaa mitatun', str(v))
    fr = await tac_frame(A); await fr.evaluate(SET, {'pl': '61.5', 'd3': '7.7'}); await A.wait_for_timeout(500); await fr.evaluate(SET, {'trk': 'nc'}); await A.wait_for_timeout(600)
    v = await fr.evaluate("()=>[V('pl'),V('f'),V('tslp'),V('d3'),document.getElementById('trkKept').innerText,srcOf('pl').k]"); check(v[0] == '61.5' and v[1] == '16.4' and v[2] == '0.48' and v[3] == '7.7' and 'pit lane loss' in v[4] and v[5] == 'oma', 'J3: pohja täyttää vain arviot, omat ja luokkaero säilyvät', str(v))
    await fr.evaluate("()=>document.getElementById('trkAll').click()"); await A.wait_for_timeout(400); check(await fr.evaluate("()=>V('pl')") == '50', 'J3: Korvaa myös nämä pohjalla')
    await fr.evaluate(SET, {'pl': '61.5'}); await A.wait_for_timeout(500); await apply(A, fr); c = cfg_of(K)['cars']['12']; check(c['src']['loss']['k'] == 'oma' and c['src']['loss']['t'] and c['vm'], 'J3: arvon lähde ja päiväys tallentuvat', str(c.get('src'))[:200])
    req('PATCH', f'/e/{K}/d/config/cars/12', {'model': 'Porsche 911 GT3 R (992)'}); req('PATCH', f'/e/{K}/d/field/rows/0', {'x': 1}); await A.wait_for_timeout(1800); t = await fr.inner_text('#modNote')
    check('Automalli vaihtui (Porsche 911 GT3 R' in t, 'J3: automallin vaihto huomataan', t[:200]); await A.context.close()


async def j4(b):
    c0 = rt24.rt24(0.1)['config']; tr = json.load(open(os.path.join(ROOT, 'templates', 'rt24h.json'), encoding='utf-8'))['track']
    # pelkkä kisalinkki: ennen kisaa Planner, kisassa Pitwall; oma valinta voittaa
    K = 'tk-j4-a1b2c3d4e5'; put(K, {'config': {**c0, 'name': 'J4', 'track': tr}})
    A = await show(b, f'#k={K}'); t = await A.inner_text('header.top .brand'); nav = await A.evaluate("()=>[...document.querySelectorAll('#snav a')].map(a=>a.textContent)")
    check('PLANNER' in t and await A.is_visible('#vPlan') and nav == ['Planner', 'Pitwall', 'Coach', 'Standings', 'Driver'] and await A.evaluate("()=>!document.getElementById('views')&&!!document.querySelector('.navsep')"), 'J4: kisalinkki avaa ennen kisaa Plannerin, valikko työjärjestyksessä', t + str(nav))
    R = await show(b, f'#k={KISA}'); check('PITWALL' in await R.inner_text('header.top .brand') and await R.is_visible('#vRace'), 'J4: kisassa linkki avaa Pitwallin'); await R.context.close()
    R = await show(b, f'?view=kisa#k={K}'); check(await R.is_visible('#vRace'), 'J4: itse valittu näkymä voittaa')
    await R.click('#snav a[href*="view=plan"]'); await R.wait_for_timeout(300); check(await R.is_visible('#vPlan') and 'view=plan' in R.url, 'J4: valikko vaihtaa näkymän ilman latausta'); await R.context.close()
    # seuraava askel ja pohja radan mukaan
    s = await A.inner_text('#planStat'); check('Seuraavaksi: Valitse taktiikka autolle #12' in s and '#105' in s and 'Lähtötarkastus' in s, 'J4: Seuraavaksi-rivi ja kolmen auton tila', s[:200])
    fr = await tac_frame(A); v = await fr.evaluate("()=>[$('trk').value,V('tslp'),V('lap'),V('f'),srcOf('f').k,$('trkNote').textContent]"); check(v[0] == 'nc' and v[1] == '0.48' and v[3] == '15.7' and v[4] == 'malli' and 'radan mukaan' in v[5], 'J4: pohja tulee radasta, automallin arvot voittavat', str(v)[:260])
    await A.click('#planStat [data-nxt^="car:12:"]'); await A.wait_for_timeout(1500); bn = await A.inner_text('#pvBan'); check('Nopein: 2' in bn and 'vaatii säästöä' in bn, 'J4: Avaa #12 näyttää nopeimman taktiikan esikatseluna', bn[:200])
    check(await A.evaluate("()=>{const f=document.getElementById('tacFrame').contentDocument;return getComputedStyle(f.getElementById('tac').closest('section')).display==='none'}"), 'J4: pitit ja vertailu vasta napista')
    # muokattava esikatselu: kolme autoa, muutokset vasta käyttöönotossa
    b0 = json.dumps(cfg_of(K), sort_keys=True); L = "#plans input.lapin[data-num='12'][data-n='2']"
    await A.evaluate("(q)=>{const e=document.querySelector(q);e.value=5;e.dispatchEvent(new Event('change',{bubbles:true}))}", L); await A.wait_for_timeout(500)
    await A.select_option("#plans select.rb[data-num='12'] >> nth=2", '5'); await A.wait_for_timeout(400)
    ds = "#plans select[data-f='d'][data-num='12'][data-n='4']"; await A.select_option(ds, 'Olli D'); await A.wait_for_timeout(900)
    check(json.dumps(cfg_of(K), sort_keys=True) == b0 and 'muokattu käsin' in await A.inner_text('#pvBan') and await A.evaluate("()=>document.querySelectorAll('#plans .uhead>div').length") == 3, 'J4: esikatselu on muokattava eikä tallennu')
    # käyttöönotto kestää hitaalla koneella yli sekunnin: odotetaan tulosta (esikatselu kiinni tai vahvistus), ei kiinteää aikaa
    for _ in range(2):
        await A.click('#pvBan [data-pv=apply]')
        await A.wait_for_function("k=>{const e=document.querySelector('#pvBan [data-pv=apply]');return !e||!e.checkVisibility()||(!k&&e.textContent==='Vahvista')}", arg=_, timeout=20000)
        if not await A.is_visible('#pvBan [data-pv=apply]'): break
    await A.wait_for_timeout(500)
    q = cfg_of(K)['plan']['cars']['12']; check(q['stints'][1] == 5 and q['over'].get('3', {}).get('t') == 5 and any(o.get('d') == 'Olli D' for o in q['over'].values()) and 'muokattu käsin' in q['src'], 'J4: käyttöönotto tallentaa käsin tehdyt muutokset', str({k: q[k] for k in ('stints', 'tmask', 'over', 'src')})[:300])
    # käyttöönoton jälkeen esikatselu on kiinni ja seuraava muutos tallentuu kisaan (ei jää luonnokseen)
    check(not await A.is_visible('#pvBan [data-pv=apply]') and 'pittiä, muokattu käsin' in q['src'], 'J4: käyttöönotto sulkee esikatselun', q['src'])
    await A.select_option("#plans select[data-f='d'][data-num='12'][data-n='5']", 'Olli D'); await A.wait_for_timeout(1000)
    check(sum(1 for o in cfg_of(K)['plan']['cars']['12']['over'].values() if o.get('d') == 'Olli D') == 2, 'J4: seuraava muutos menee kisaan')
    # muokattu esikatselu säilyy, kun laskurin arvo muuttuu, tai kertoo mitä poistui
    fr = await tac_frame(A); await fr.evaluate("()=>{const x=TACS.find(t=>t.key!==tselKey);pick(x.key)}"); await A.wait_for_timeout(900)
    if await A.is_visible('#pvBan [data-pv=reset]'):
        await A.evaluate("(q)=>{const e=document.querySelector(q);e.value=4;e.dispatchEvent(new Event('change',{bubbles:true}))}", L); await A.wait_for_timeout(500)
        await fr.evaluate("()=>{const e=$('wl');e.value=String(+e.value+7);e.dispatchEvent(new Event('input',{bubbles:true}))}"); await A.wait_for_timeout(1500)
        x = await A.evaluate("(q)=>{const t=document.getElementById('pvBan').innerText;return[/muokattu käsin/.test(t),+document.querySelector(q)?.value,t]}", L); check(x[0] and x[1] == 4 or 'poistuivat' in x[2], 'J4: arvon muutos ei hävitä käsin tehtyä kertomatta', str(x)[:300])
        await A.click('#pvBan [data-pv=reset]'); await A.wait_for_timeout(900)
    await A.wait_for_timeout(600); s = await A.inner_text('#planStat'); check('#14' in s.split('\n')[0] and '✓ käytössä' in s, 'J4: seuraava auto vuorossa', s[:160])
    # saman mallin auto saa kopion
    fr = await tac_frame(A); await A.click('#planStat .cars3 [data-nxt="car:14"]'); await A.wait_for_timeout(2500); v = await fr.evaluate("()=>[curCar(),$('trkNote').textContent,V('f')]"); check(v[0] == '14' and 'Kopio auton #12' in v[1], 'J4: saman automallin auto saa kopion arvoista', str(v)[:200])
    # lähtötarkastus ei estä ja kertoo puutteet
    await A.evaluate("()=>document.querySelector('#planStat details').open=true"); t = await A.inner_text('#planStat .chk'); check(all(x in t for x in ('Säännöt', 'Pituus ja alku', 'Automalli', 'ajorajat', 'Bensansäästö', 'Arviot', 'Taktiikat', 'Äänet')) and 'Laita päälle' in t, 'J4: lähtötarkastus', t[:300])
    g = await fr.evaluate("()=>{showTab('testi');return document.getElementById('gaL').innerText+document.getElementById('gaT').innerText}"); check('2 lentävää' in g and 'min' in g, 'J4: testiajo-ohje radan pituuden mukaan', g[:120])
    check(not A.errs, 'J4: ei JS-virheitä', '; '.join(A.errs[:2])); await A.context.close()
    # kisassa stint plan ylimpänä, Taktiikka kiinni, ajetut taitettu
    R = await show(b, f'?view=plan#k={KISA}'); v = await R.evaluate("()=>[document.getElementById('plans').getBoundingClientRect().top<document.getElementById('tacPanel').getBoundingClientRect().top,document.getElementById('tacDet').open,[...document.querySelectorAll('.pastrow')].filter(e=>e.offsetHeight).length,document.querySelectorAll('.pastrow').length]")
    check(v[0] and not v[1] and v[2] == 0 and v[3] >= 6, 'J4: kisassa stint plan ylimpänä, Taktiikka kiinni, ajetut stintit taitettu', str(v)); await R.click('[data-pfold]'); await R.wait_for_timeout(300)
    check(await R.evaluate("()=>[...document.querySelectorAll('.pastrow')].filter(e=>e.offsetHeight).length") >= 6, 'J4: ajetut stintit saa näkyviin'); await R.context.close()
    # IBT: yksi kierros riittää pitkällä radalla, kuluma ja rengasaika mukaan, kisan tankki säilyy
    ctx = await b.new_context(); pg = await ctx.new_page(); await pg.goto(e2e.SITE + '/planner/'); await pg.wait_for_timeout(1500)
    r = await pg.evaluate(IBT_JS); check(r['nClean'] == 1 and abs(r['lap'] - 480) < 2 and r['wear'] and abs(r['wear']['rate'][0] - 4) < 0.5, 'J4: IBT: 1 kierros riittää pitkällä radalla, kuluma mukana', json.dumps({k: r[k] for k in ('nClean', 'lap', 'wear', 'fuel')})); await ctx.close()


async def j5(b):
    A = await show(b, f'?view=kisa#k={KISA}')
    o = await A.evaluate("()=>[...document.querySelectorAll('#vRace [data-sec]')].map(e=>[e.dataset.sec,e.getBoundingClientRect().top]).sort((a,b)=>a[1]-b[1]).map(x=>x[0])")
    check(o[:3] == ['cars', 'follow', 'field'] and set(o[3:5]) == {'fc', 'map'} and o[5:] == ['rot', 'pits', 'gantt', 'laps', 'dw', 'events'], 'J5: paneelien järjestys', str(o))
    r = await A.evaluate("()=>['.big','.grid4','.tyres','.drv'].map(q=>new Set([...document.querySelectorAll('.car '+q)].map(e=>Math.round(e.getBoundingClientRect().top))).size)"); check(r == [1, 1, 1, 1], 'J5: korttien rivit kohdakkain', str(r))
    a = await A.evaluate("()=>[document.querySelectorAll('#alerts .grey').length,document.querySelector('#alerts .grey').innerText]"); check(a[0] == 1 and '#12' in a[1] and '#105' in a[1], 'J5: Bridge-versiot yhdellä rivillä', str(a))
    await A.evaluate("()=>scrollTo(0,1200)"); await A.wait_for_timeout(300); t = await A.evaluate("()=>[document.getElementById('alWrap').getBoundingClientRect().top,document.querySelector('header.top').getBoundingClientRect().bottom,getComputedStyle(document.querySelector('.kpi .n')).color,getComputedStyle(document.body).color]")
    check(abs(t[0] - t[1]) < 2 and t[2] == t[3], 'J5: hälytykset pysyvät näkyvissä, bensa valkoisena', str(t))
    c1 = await A.evaluate("()=>[...document.querySelectorAll('#lapCharts .legend span')].map(e=>[e.innerText,getComputedStyle(e.querySelector('i')).backgroundColor])")
    await A.click('#snav a[href*="view=plan"]'); await A.wait_for_timeout(500); c2 = await A.evaluate("()=>Object.fromEntries([...document.querySelectorAll('#plans .pchip')].map(e=>[e.innerText,getComputedStyle(e).backgroundColor]))")
    check(len(c1) >= 11 and all(c2.get(n) == c for n, c in c1), 'J5: kuskien värit samat kaaviossa ja stint planissa', str(c1[:3])); check(not A.errs, 'J5: ei JS-virheitä', '; '.join(A.errs[:2])); await A.context.close()
    P = await show(b, f'?view=kisa#k={IEC}'); w = dict(await P.evaluate("()=>[...document.querySelectorAll('#lapCharts .legend span')].map(e=>[e.innerText,getComputedStyle(e.querySelector('i')).backgroundColor])")); await P.context.close()
    C = await show(b, f'coach/#k={IEC}'); await C.click('#ta'); await C.wait_for_timeout(1500); c = dict(await C.evaluate("()=>[...document.querySelectorAll('#drv tbody tr')].map(r=>[r.cells[0].innerText.trim(),getComputedStyle(r.querySelector('.dot')).backgroundColor])"))
    check(len(c) >= 2 and all(w.get(n) == x for n, x in c.items()), 'J5: Coachissa samat kuskien värit', str(c) + str(w)); await C.context.close()
    M = await show(b, f'?view=plan#k={KISA}', 390, 844, True); v = await M.evaluate("()=>{document.getElementById('kmenu').open=true;const r=document.querySelector('.kmenu-l').getBoundingClientRect();return[r.left,r.right,innerWidth,document.querySelectorAll('#plans .pcar').length,document.documentElement.scrollWidth]}")
    check(v[0] >= 0 and v[1] <= v[2] and v[3] == 1 and v[4] <= v[2], 'J5: puhelin: valikko ruudulla, yksi auto kerrallaan', str(v)); await M.evaluate("()=>document.getElementById('kmenu').open=false")
    await M.click('#plans [data-nxt="car:14"]'); await M.wait_for_timeout(400); check('#14' in await M.inner_text('#plans .pcar h4'), 'J5: puhelin: auton vaihto'); await M.context.close()


class Rigi:
    """Bridgen lähde: 25 km:n rata, 8 min kierros. Toiminnot: aja(n kierrosta), pitti(bensa, renkaat), esc(), reset()."""
    def __init__(self, lap=480.0, fpl=15.0, num='354', sub=1, wear=(4, 3, 3.5, 2)):
        self.v = {'SessionTime': 0.0, 'IsOnTrack': True, 'IsSpectator': False, 'PlayerCarInPitStall': True, 'OnPitRoad': True, 'FuelLevel': 100.0, 'LapCompleted': 0, 'LapDistPct': 0.02, 'SessionFlags': 0, 'TrackWetness': 1, 'TrackTempCrew': 25, 'AirTemp': 18}
        self.lane = True; self.lap, self.fpl, self.w, self.shown, self.k = lap, fpl, [100.0] * 4, [100.0] * 4, wear
        self.i = {'WeekendInfo': {'SubSessionID': sub, 'TrackID': 252, 'TrackDisplayName': 'Nordschleife'}, 'SessionInfo': {'Sessions': [{'SessionType': 'Offline Testing'}]},
                  'DriverInfo': {'DriverCarIdx': 0, 'DriverCarFuelMaxLtr': 120, 'DriverCarMaxFuelPct': 0.9, 'Drivers': [{'CarIdx': 0, 'CarNumber': num, 'CarScreenName': 'McLaren 720S GT3 EVO', 'UserName': 'LAN-tili'}]},
                  'CarSetup': {'UpdateCount': 3, 'Chassis': {'Rear': {'RearWingAngle': '6 deg'}, 'LeftFront': {'LastHotPressure': '180 kPa', 'Camber': '-3 deg'}}}}
        self.out = {}

    def get(self, k, d=None):
        for i, c in enumerate(('LF', 'RF', 'LR', 'RR')):
            if k.startswith(c + 'wear'):
                return self.shown[i] / 100
        return self.v.get(k, d)

    def tick(self, R, dt=2.0):
        self.v['SessionTime'] += dt; self.t = getattr(self, 't', 1_800_000_000.0) + dt
        for i, r in R.step(self, self.i, 0, self.t):
            self.out[i] = json.loads(json.dumps(r))

    def aja(self, R, n, f=1.0, tf=1.0, pit_in=False):
        self.v.update(PlayerCarInPitStall=False); d = 0.0
        while d < n:
            s = 2.0 / (self.lap * tf) * (0.35 if (d < 0.05 and self.lane) or (pit_in and n - d < 0.02) else 1); d += s; p = self.v['LapDistPct'] + s
            if p >= 1:
                p -= 1; self.v['LapCompleted'] += 1
            self.v.update(LapDistPct=p, OnPitRoad=(self.lane and d < 0.05) or (pit_in and n - d < 0.02)); self.v['FuelLevel'] -= self.fpl * f * s; self.w = [w - k * s for w, k in zip(self.w, self.k)]; self.tick(R)

    def pitti(self, R, stall, bensa=None, renkaat=False):
        self.shown = list(self.w); self.v.update(PlayerCarInPitStall=True, OnPitRoad=True, PitSvFlags=0x1F if renkaat else 0x10); self.tick(R); n = int(stall / 2); k = 0
        for j in range(n):          # tankkaus 2,5 l/s, sitten rengas kerrallaan 5 s; kulumalukema jää vanhaksi seuraavaan ruutuun asti
            f = self.v['FuelLevel']
            if bensa and f < bensa: self.v['FuelLevel'] = min(bensa, f + 5.0)
            elif renkaat and self.v['PitSvFlags'] & 15:
                k += 1
                if k * 2 // 5 > (k - 1) * 2 // 5: self.v['PitSvFlags'] &= self.v['PitSvFlags'] - 1
                if not self.v['PitSvFlags'] & 15: self.w = [100.0] * 4
            self.v['PitstopActive'] = bool(bensa and self.v['FuelLevel'] < bensa or renkaat and self.v['PitSvFlags'] & 15); self.tick(R)
        self.v['PitstopActive'] = False

    def esc(self, R):
        self.v['IsOnTrack'] = False; self.tick(R); self.shown = list(self.w)
        for _ in range(6): self.tick(R)


async def j6(b):
    import importlib.util as iu
    sp = iu.spec_from_file_location('sb', os.path.join(ROOT, 'bridge', 'sorsa_bridge.py')); sb = iu.module_from_spec(sp); sp.loader.exec_module(sb)
    # Teemun ohjelma: 2 krs → pitti täyteen + 4 rengasta → 1 krs → ESC radalla
    g, R = Rigi(), sb.Runs('RIG 1'); [g.tick(R) for _ in range(3)]; g.aja(R, 3.96, pit_in=True); g.pitti(R, 60, 108, True); g.aja(R, 1.9); g.esc(R)
    L = sorted(g.out.values(), key=lambda r: r['ts']); r1, r2 = (L + [{}, {}])[:2]
    check(len(L) == 2 and [len(r['laps']) for r in L] == [2, 2] and r1['end'] == 'pit' and r2['end'] == 'esc' and r2['prev'] in g.out, 'J6: yksi rivi ajoa kohden', json.dumps(L)[:400])
    check(r1.get('w1') and abs(100 - r1['w1']['LF'] - 4 * 3.96) < 1 and r1['wsrc'] == 'pit' and r2.get('w1') and r2['wsrc'] == 'esc' and r1['pit']['add'] > 50 and r1['pit']['ch'] == ['LF', 'RF', 'LR', 'RR'] and r2['age0']['LF'] == 0, 'J6: kuluma pitistä ja ESC:stä, tankkaus ja renkaat', str({k: r1.get(k) for k in ('w1', 'pit')}))
    check(r1['wing'] == '6 deg' and len(r1['sh']) == 8 and r1['tp'] == 0.9 and 'Camber' not in json.dumps(L) and r1['v'] == sb.VERSION and r1['car'].startswith('McLaren') and r1['tid'] == 252, 'J6: siipi, setupin tunniste, tankki, malli ja versio')
    # reset ja eri numero: ajot eivät nollaudu eivätkä sekoitu
    g2 = Rigi(num='7', sub=2, lap=490, fpl=16); g2.t = g.t + 600; R2 = sb.Runs('RIG 2'); g2.tick(R2); g2.aja(R2, 4.2); g2.v.update(LapCompleted=0, LapDistPct=0.02, FuelLevel=100); g2.aja(R2, 2.2); g2.esc(R2)
    check(len(g2.out) == 2 and len(set(g.out) | set(g2.out)) == 4 and {r['num'] for r in g2.out.values()} == {'7'}, 'J6: reset aloittaa uuden ajon, koneet erikseen', str([(k, r['end'], len(r['laps'])) for k, r in g2.out.items()]))
    # saman kuskin ajot samoilla renkailla ja säästökierros
    g3 = Rigi(sub=3); g3.t = g2.t + 900; R3 = sb.Runs('RIG 1'); g3.tick(R3); g3.aja(R3, 4.96, pit_in=True); g3.pitti(R3, 44, 100); g3.lap = 482.4; g3.aja(R3, 4.02); g3.lane = False; g3.aja(R3, 1.0, f=0.9, tf=1.004); g3.aja(R3, 1.0, f=0.9, tf=1.004); g3.aja(R3, 0.5); g3.esc(R3)
    # Firebase: mallin arvot, kuskin kysely Driverissa, käyttö ja hyväksyntä Plannerissa
    c = rt24.rt24(0.1)['config']; tr = json.load(open(os.path.join(ROOT, 'templates', 'rt24h.json'), encoding='utf-8'))['track']; K = 'tk-j6-a1b2c3d4e5'; now = time.time(); off = now - g3.t - 5
    runs = {k: {**r, 'ts': int(r['ts'] + off), 'te': int(r['te'] + off)} for o in (g.out, g2.out, g3.out) for k, r in o.items()}
    m0 = json.dumps(c['models']); put(K, {'config': {**c, 'name': 'J6', 'track': tr}, 'runs': runs, 'session': {'ts': now, 'type': 'Offline Testing', 'tid': 252, 'sn': 0, 'state': 4, 'len': 0}, 'bridges': {'RIG 1': {'v': '3.24', 'ts': now, 'car': '354', 'user': 'LAN-tili', 'driving': True, 'ir': True}}})
    D = await show(b, f'driver/#k={K}', 1200, 800); await D.evaluate("()=>{const s=document.getElementById('car');s.value='354';s.dispatchEvent(new Event('change'))}"); await D.wait_for_timeout(600)
    check(await D.is_visible('#whoDlg') and 'Ei tiedossa' in await D.inner_text('#whoDlg'), 'J6: Driver kysyy, kuka ajaa'); await D.click('#whoDlg [data-who="Teemu A"]'); await D.wait_for_timeout(700)
    rw = req('GET', f'/e/{K}/d/runw') or {}; check(len(rw) == 1 and list(rw.values())[0]['d'] == 'Teemu A' and not await D.is_visible('#whoDlg'), 'J6: vastaus tallentuu ajolle', str(rw)); await D.context.close()
    for k, r in runs.items():
        req('PATCH', f'/e/{K}/d/runw/{k}', {'d': 'Ville B' if r['m'] == 'RIG-2' else 'Teemu A'})
    A = await show(b, f'?view=plan&auto=12#k={K}'); fr = await tac_frame(A); await fr.evaluate("()=>showTab('testi')"); await A.wait_for_timeout(600)
    V = await fr.evaluate("()=>JSON.parse(JSON.stringify(RUNF.Q))"); dv = V['drivers']
    check(abs(dv['Teemu A']['lap'] - 480) < 3 and abs(dv['Ville B']['fpl'] - 16) < 0.2 and abs(V['fpl'] - 15.5) < 0.35, 'J6: kuskien keskiarvo, ei yhden kuskin', str(dv) + str(V['fpl']))
    check(V.get('wear') and abs(V['wear']['rate'][0] - 4) < 0.6 and V.get('slow') and 0.2 < V['slow']['perLap'] < 1.0 and V.get('save') and V.get('loss') and V['loss'] > 10, 'J6: kuluma, renkaan hidastus ja säästön hinta saman kuskin peräkkäisistä ajoista', str({k: V.get(k) for k in ('wear', 'slow', 'save', 'loss', 'rate', 'tt')}))
    t = await fr.inner_text('#runBox'); check('Muuttuu:' in t and '→' in t and 'arvio, lyhyt ajo' in t, 'J6: vanha → uusi ja lyhyen ajon merkintä', t[:300])
    b0 = json.dumps(cfg_of(K), sort_keys=True); await fr.evaluate("()=>{$('runUse').click();if(RUNC)$('runUse').click()}"); await A.wait_for_timeout(900)
    v = await fr.evaluate("()=>[V('f'),srcOf('f').k,VDIRTY]"); check(json.dumps(cfg_of(K), sort_keys=True) == b0 and v[1] == 'mitattu' and v[2] and abs(float(v[0]) - V['fpl']) < 0.02, 'J6: käyttö täyttää luonnoksen, ei kisaa', str(v))
    await fr.evaluate("()=>document.getElementById('runModel').click()"); await A.wait_for_timeout(1200); c2 = cfg_of(K); mk = [k for k in c2['models'] if 'mclaren' in k][0]
    check(json.dumps(c2['models']) != m0 and abs(c2['models'][mk]['fpl'] - V['fpl']) < 0.01 and c2['models'][mk].get('p', {}).get('tslp') and c2['cars'] == c['cars'], 'J6: yksi hyväksyntä päivittää automallin, autot ennallaan', str(c2['models'][mk])[:300])
    await A.click('#undoBtn'); await A.wait_for_timeout(1000); check(json.dumps(cfg_of(K)['models'], sort_keys=True) == json.dumps(json.loads(m0), sort_keys=True), 'J6: hyväksynnän voi kumota')
    w = await A.evaluate("()=>{const S=SorsaPW.state();S.config.cars['12'].fpl=15.4;S.config.cars['12'].lap=480;S.config.cars['12'].tank=108.9;S.config.cars['12'].drivers=['Ville B','Teemu A'];S.config.plan={cars:{'12':{stints:Array(20).fill(7)}}};return PL.drvFuel('12')}")
    check(w and w[0]['d'] == 'Ville B' and w[0]['save'] > 0.5, 'J6: kuskin oma kulutus tarkistetaan stinttiin', str(w))
    check(not A.errs, 'J6: ei JS-virheitä', '; '.join(A.errs[:2])); await A.context.close()


async def j7(b):
    c = rt24.rt24(0.1)['config']; tr = json.load(open(os.path.join(ROOT, 'templates', 'rt24h.json'), encoding='utf-8'))['track']; K = 'tk-j7-a1b2c3d4e5'; now = time.time(); W = lambda v: dict(zip(('LF', 'RF', 'LR', 'RR'), v))
    base = {'v': '3.24', 'm': 'RIG-1', 'car': 'McLaren 720S GT3 EVO', 'num': '354', 'user': 'LAN-tili', 'tid': 252, 'st': 'Offline Testing', 'sub': 1, 'sn': 0, 'tank': 110, 'w0': W([100] * 4), 'age0': W([0] * 4)}
    r1 = {**base, 'ts': int(now - 300), 'te': int(now), 'f0': 100, 'laps': []}
    put(K, {'config': {**c, 'name': 'J7', 'track': tr}, 'session': {'ts': now, 'type': 'Offline Testing', 'tid': 252, 'sn': 0, 'state': 4}, 'runs': {'RIG-1-1': r1}, 'bridges': {'RIG-1': {'v': '3.24', 'ts': now, 'car': '354', 'user': 'LAN-tili', 'driving': True, 'ir': True}}})
    D = await show(b, f'driver/#k={K}', 1200, 800); await D.evaluate("()=>{const s=document.getElementById('car');s.value='354';s.dispatchEvent(new Event('change'))}"); await D.wait_for_timeout(500); await D.click('#whoDlg [data-who="Teemu A"]'); await D.wait_for_timeout(400)
    t = await D.inner_text('#main'); check('mitataan…' in t and 'Teemu A' in t and 'Aja vielä 3 kierrosta' in t and 'Tankkaa täyteen ja vaihda 4 rengasta' in t and 'puuttuu' in t, 'J7: ensimmäisellä kierroksella mitataan…, ja mitä seuraavaksi', t[:400])
    r1.update(te=int(now + 1), laps=[[560, None, 1, 1], [490, 15.5, 0, 1], [489, 15.4, 0, 1], [491, 15.6, 0, 1]], f1=38, end='pit', w1=W([84, 88, 86, 92]), wsrc='pit', used=W([16, 12, 14, 8]), wd=W([4] * 4), dist=4.0, pit={'stall': 60, 'add': 70, 'ft': 28, 'act': 48, 'ch': ['LF', 'RF', 'LR', 'RR'], 'lane': 95}); req('PUT', f'/e/{K}/d/runs/RIG-1-1', r1); await D.wait_for_timeout(700)
    t = await D.inner_text('#main'); check('NYT PITISSÄ' in t.upper() and '✓ Vauhti ja kulutus' in t and '✓ Kuluma' in t and '○ Pit lane loss' in t and 'vähintään 1 täysi kierros' in t, 'J7: pitissä mitattu, puuttuu ja mitä tehdään', t[:500])
    r2 = {**base, 'ts': int(now + 2), 'te': int(now + 9), 'f0': 108, 'prev': 'RIG-1-1', 'chg': ['LF', 'RF', 'LR', 'RR'], 'laps': [[610, None, 1, 1], [505, 15.5, 0, 1]]}; req('PUT', f'/e/{K}/d/runs/RIG-1-2', r2); await D.wait_for_timeout(700)
    t = await D.inner_text('#main'); check('✓ Pit lane loss' in t and 'ÄLÄ vaihda renkaita' in t and 'kisavauhtia?' not in t, 'J7: pitin jälkeen seuraava puuttuva mittaus', t[:500])
    r2['laps'] += [[506, 15.4, 0, 1]]; req('PUT', f'/e/{K}/d/runs/RIG-1-2', r2); await D.wait_for_timeout(700); t = await D.inner_text('#main'); check('Oliko tämä kisavauhtia?' in t, 'J7: kisavauhtia kysytään vain poikkeavasta ajosta')
    await D.click('[data-pace="1"]'); await D.wait_for_timeout(700); check((req('GET', f'/e/{K}/d/runw/RIG-1-2') or {}).get('x') == 1 and 'kisavauhtia?' not in await D.inner_text('#main'), 'J7: poikkeava ajo jää pois arvoista')
    check(not D.errs, 'J7: ei JS-virheitä', '; '.join(D.errs[:2])); await D.context.close()
    for w, h in ((844, 390), (390, 844)):
        D = await show(b, f'driver/?auto=354#k={K}', w, h, True); ov = await D.evaluate("()=>[document.documentElement.scrollWidth<=innerWidth,[...document.querySelectorAll('#main>.t')].every(e=>e.scrollHeight<=e.clientHeight+2)]"); check(all(ov), f'J7: harjoitusnäkymä mahtuu {w}×{h}', str(ov)); await D.context.close()


async def j8(b):
    # Laske loppu uudelleen: säästö kuten Plannerissa ja vanha → uusi ennen vahvistusta
    K = 'tk-j8-a1b2c3d4e5'; d = rt24.rt24(6.3); prof = {'v': {'clp': '0.500', 'cl2p': '0.700', 'fsp': '0.70', 'res': '0.3'}, 'F': {'save': True}}
    for n in ('12', '14'):
        d['config']['cars'][n].update(lap=493.5, fpl=15.7, tank=108.9, res=0.3, rate=1.85, tt=5, loss=50)
    d['config']['planner'] = {'12': prof}; put(K, d); A = await show(b, f'?view=plan#k={K}')
    s = await A.evaluate("()=>[PL.reoptPlan('12').stints,PL.reoptPlan('14').stints,document.querySelector('[data-reopt=\"12\"]').parentElement.innerText]")
    check(max(s[0][8:]) >= 7 and max(s[1][8:]) <= 6 and len(s[0]) < len(s[1]) and 'säästö enintään' in s[2], 'J8: optimi säästää bensaa vain, kun säästön hinta tiedetään', str(s)[:400])
    # optimi ei riipu siitä, missä kohdassa kierrosta auto on; myös kun bensaa on alle kierros
    r = await A.evaluate("""d=>{const o=[];for(const F of [80,48,16.2])for(const p of [0,.3,.6,.9]){const X=JSON.parse(JSON.stringify(d)),L=SorsaPlan.make(()=>X),cp=L.carP('14');X.cars['14'].fuel=F-p*cp.fpl;X.cars['14'].pct=p;X.session.remain=60000-p*cp.lt;X.session.ts=Sorsa.now();const x=L.reoptPlan('14');o.push(F+':'+(x?x.stints.slice(7).join(','):'null'))}return o}""", d)
    check(all(len(set(r[i:i + 4])) == 1 and 'null' not in r[i] for i in (0, 4, 8)), 'J8: optimi on sama kaikissa kierroksen kohdissa', str(r)[:900])
    await A.click('[data-reopt="12"]'); await A.wait_for_timeout(300); t = await A.inner_text('.cfn')
    check('pittejä jäljellä' in t and '→' in t and 'maali' in t and 'rengasvaihtoja' in t and 's nopeampi' in t and not (cfg_of(K).get('plan') or {}).get('cars', {}).get('12', {}).get('stints'), 'J8: vanha ja uusi ennen vahvistusta', t[:300])
    await A.wait_for_timeout(7000); check(await A.is_visible('.cfn'), 'J8: vertailun ehtii lukea')
    await A.click('[data-reopt="12"]'); await A.wait_for_timeout(1200); s[0] = cfg_of(K)['plan']['cars']['12']['stints']; z = await A.evaluate("()=>{const d=PL.reoptPlan('12');return[document.querySelector('[data-reopt=\"12\"]').parentElement.innerText,PL.buildPlan('12').rows.filter(x=>!x.past&&!x.isLast).length,d.stints.length-7]}"); check(len(s[0]) > 10 and z[1] == z[2] and 'pittiä (suunnitelma' not in z[0], 'J8: vahvistus tallentaa optimin, pittimäärä sama', str(z)); check(not A.errs, 'J8: ei JS-virheitä (Pitwall)', '; '.join(A.errs[:2]))
    # oma arvo: Käytä mitattua auton kortissa
    c = cfg_of(K)['cars']['12']; req('PATCH', f'/e/{K}/d/config/cars/12', {'fpl': 16.8, 'own': {**(c.get('own') or {}), 'fpl': time.time()}}); await A.goto(e2e.SITE + f'/?view=kisa#k={K}'); await A.reload(); await A.wait_for_timeout(3000)
    q = await A.query_selector('#cars [data-val="free"][data-num="12"]'); check(q is not None and '16,80' in await A.inner_text('#cars'), 'J8: Käytä mitattua auton kortissa')
    if q:
        await q.click(); await A.wait_for_timeout(1200); check(not (cfg_of(K)['cars']['12'].get('own') or {}).get('fpl') and not await A.query_selector('#cars [data-val="free"][data-num="12"]'), 'J8: oma arvo vapautuu kortista')
    await A.context.close()
    # yli 30 % muutos: Planner vahvistaa, Driver sanoo tarkista; kuskikysymyksessä omat ensin
    K = 'tk-j8b-a1b2c3d4e5'; c = rt24.rt24(0.1)['config']; tr = json.load(open(os.path.join(ROOT, 'templates', 'rt24h.json'), encoding='utf-8'))['track']; now = time.time(); W = lambda v: dict(zip(('LF', 'RF', 'LR', 'RR'), v)); C4 = ['LF', 'RF', 'LR', 'RR']
    mk = next(iter(c['models'])); c['models'][mk].update(rate=1.85, tt=5, lap=493.5, fpl=15.7)
    base = {'v': '3.24', 'm': 'RIG-1', 'car': 'McLaren 720S GT3 EVO', 'num': '12', 'user': 'LAN-tili', 'tid': 252, 'st': 'Offline Testing', 'sub': 1, 'sn': 0, 'tank': 110, 'w0': W([100] * 4), 'age0': W([0] * 4)}
    r1 = {**base, 'ts': int(now - 3000), 'te': int(now - 900), 'f0': 100, 'laps': [[560, None, 1, 1], [493, 15.7, 0, 1], [494, 15.6, 0, 1], [493, 15.8, 0, 1]], 'f1': 37, 'end': 'pit', 'w1': W([84, 88, 86, 92]), 'wsrc': 'pit', 'used': W([16, 12, 14, 8]), 'wd': W([4] * 4), 'dist': 4.0, 'pit': {'stall': 160, 'add': 70, 'ft': 140, 'act': 160, 'ch': C4, 'lane': 195}}
    r2 = {**base, 'user': 'Toinen tili', 'ts': int(now - 700), 'te': int(now), 'f0': 107, 'prev': 'RIG-1-1', 'chg': C4, 'laps': [[700, None, 1, 1], [493, 15.7, 0, 1]]}
    put(K, {'config': {**c, 'name': 'J8', 'track': tr}, 'session': {'ts': now, 'type': 'Offline Testing', 'tid': 252, 'sn': 0, 'state': 4}, 'runs': {'RIG-1-1': r1, 'RIG-1-2': r2}, 'runw': {'RIG-1-1': {'d': 'Teemu A'}}, 'bridges': {'RIG-1': {'v': '3.24', 'ts': now, 'car': '12', 'user': 'LAN-tili', 'driving': True, 'ir': True}}})
    D = await show(b, f'driver/?auto=12#k={K}', 1200, 800); t = await D.inner_text('#whoBtns'); check('Teemu A' in t and 'Anna G' not in t and 'Muut kuskit (7)' in t, 'J8: kuskikysymyksessä vain auton omat kuskit', t[:200])
    await D.click('[data-whoall]'); await D.set_viewport_size({'width': 390, 'height': 844}); await D.wait_for_timeout(300); y = await D.evaluate("()=>document.getElementById('whoDlg').getBoundingClientRect().top"); check(y >= 0, 'J8: Kuka ajaa? mahtuu puhelimeen', str(y)); await D.set_viewport_size({'width': 1200, 'height': 800}); check('#105' in await D.inner_text('#whoBtns'), 'J8: muut kuskit autoittain napin takana'); await D.click('[data-who="Teemu A"]'); await D.wait_for_timeout(700)
    t = await D.inner_text('#main'); check('⚠ Tankkaus ja renkaat' in t and 'tarkista: automallissa 1,85 l/s' in t and '✓ Vauhti ja kulutus' in t, 'J8: selvästi poikkeava mittaus: tarkista', t[-500:]); check(not D.errs, 'J8: ei JS-virheitä (Driver)', '; '.join(D.errs[:2])); await D.context.close()
    A = await show(b, f'?view=plan&auto=12#k={K}'); fr = await tac_frame(A); await fr.evaluate("()=>showTab('testi')"); await A.wait_for_timeout(700); r0 = await fr.evaluate("()=>V('rate')")
    await fr.evaluate("()=>$('runUse').click()"); await A.wait_for_timeout(300); x = await fr.evaluate("()=>[V('rate'),$('runBox').innerText]"); check(x[0] == r0 and 'Yli 30 % muutos: tankkausnopeus' in x[1] and 'Vahvista: käytä' in x[1], 'J8: yli 30 % muutos kysyy vahvistuksen', str(x)[:400])
    await fr.evaluate("()=>$('runUse').click()"); await A.wait_for_timeout(300); check(await fr.evaluate("()=>V('rate')") == '0.50', 'J8: vahvistettu arvo käyttöön'); check(not A.errs, 'J8: ei JS-virheitä (Planner)', '; '.join(A.errs[:2])); await A.context.close()


# synteettinen .ibt: ulostulo, 1 täysi kierros 480 s, varikolle, kuluma päivittyy ruudussa
IBT_JS = """async()=>{const V=[['SessionTime',5],['LapDistPct',4],['FuelLevel',4],['OnPitRoad',1],['Speed',4],['IsOnTrack',1],['Lap',2],...['LF','RF','LR','RR'].flatMap(c=>['L','M','R'].map(s=>[c+'wear'+s,4]))],SZ={1:1,2:4,4:4,5:8};let off=0;const vars=V.map(([n,t])=>{const o=off;off+=SZ[t];return{n,t,o}}),L=off,
 rows=[];let t=0,p=0.05,f=100;const D=1/480;for(;p<2.4;t+=0.25,p+=D*0.25){f-=15*D*0.25;const pit=p>2.3;rows.push([t,p%1,f,pit?1:0,pit&&p>2.35?0:50,1,Math.floor(p)+1,...[4,3,3.5,2].flatMap(w=>Array(3).fill(pit&&p>2.37?1-w*2.3/100:1))])}
 const info='WeekendInfo:\\n TrackDisplayName: Testirata\\n TrackID: 252\\nDriverInfo:\\n DriverCarIdx: 1\\n DriverCarFuelMaxLtr: 120.0\\n DriverCarMaxFuelPct: 1.0\\n',IB=new TextEncoder().encode(info),vo=144,io=vo+vars.length*144,bo=io+IB.length,buf=new ArrayBuffer(bo+rows.length*L),d=new DataView(buf);
 d.setInt32(8,4,true);d.setInt32(16,IB.length,true);d.setInt32(20,io,true);d.setInt32(24,vars.length,true);d.setInt32(28,vo,true);d.setInt32(36,L,true);d.setInt32(52,bo,true);d.setInt32(140,rows.length,true);
 vars.forEach((v,i)=>{const o=vo+i*144;d.setInt32(o,v.t,true);d.setInt32(o+4,v.o,true);d.setInt32(o+8,1,true);[...v.n].forEach((c,k)=>d.setUint8(o+16+k,c.charCodeAt(0)))});new Uint8Array(buf).set(IB,io);
 rows.forEach((r,i)=>vars.forEach((v,k)=>{const o=bo+i*L+v.o;v.t===5?d.setFloat64(o,r[k],true):v.t===4?d.setFloat32(o,r[k],true):v.t===2?d.setInt32(o,r[k],true):d.setUint8(o,r[k])}));
 return SorsaIBT.analyze(new Blob([buf]))}"""


async def main():
    from playwright.async_api import async_playwright
    e2e.serve(); seed(); sel = sys.argv[1:]
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--host-resolver-rules=MAP sorsa.test 127.0.0.1'])
        for n, f in OSAT.items():
            if not sel or n in sel:
                seed(); await f(b)
        await b.close()
    print(f'\n{len(e2e.FAILS)} virhettä' if e2e.FAILS else '\nKaikki työnkulun testit OK')
    sys.exit(1 if e2e.FAILS else 0)

async def j9(b):
    # 3.36 nostelu: hinnan käyrä, Plannerin valinta, siirto kisaan, Driverin tavoite ja Laske loppu uudelleen ilman kaksinkertaista säästöä
    c = rt24.rt24(0.1)['config']; K = 'tk-j9-a1b2c3d4e5'
    for n in ('12', '14'):
        c['cars'][n].update(lap=493.5, fpl=15.7, tank=108.9, rate=1.85, tt=5, loss=50, to=0, sim=0, res=0.3)
    c.pop('planner', None); put(K, {'config': {**c, 'name': 'J9'}}); A = await show(b, f'?view=plan&auto=12#k={K}'); fr = await tac_frame(A)
    v = await fr.evaluate("""()=>{const o={clp:'0.95',cl2p:'2.3',sfp:'0.5',fsp:'0.70',rate:'1.85'};const run=x=>{Object.entries({...o,svt:'',sim:'Ei',...x}).forEach(([k,v])=>$(k).value=v);F.save=true;calc();const q=TACS[0].r[0];return{l:q.lift,g:q.liftGain,t:q.tot,n:TACS[0].name}};
      const a=run({}),z=run({svt:'0'}),e=run({svt:'12'}),e2=run({svt:'abc'});const r={a,z,e,e2};F.save=false;calc();r.off=TACS[0].r[0].lift;run({});r.c=[.01,.02,.03,.05,.1,.126].map(D.price);r.rec=$('rec').innerText;return r}""")
    a = v['a']; check(0.012 < a['l'] < 0.022 and 'nostelu' not in a['n'] and '7 krs stintti: raja 15,51' in v['rec'] and 'Tavoite 15,4' in v['rec'] and 'Ilman säästöä nopein on' in v['rec'], 'J9: oletus on pakollinen säästö ja vara, raja ja tavoite näkyvät', str(v)[:900])
    check(v['z']['l'] == 0 and v['off'] == 0 and v['e']['g'] < -50 and 'nostelu 12,0' in v['e']['n'], 'J9: 0 = ei tavoitetta, käsin annettu tavoite käyttöön', str(v)[:600])
    check('24 pittiä' in a['n'] and '13,5' not in a['n'], 'J9: nopein pittimäärä löytyy', a['n'])
    check(v['c'][0] < 0.03 and 0.1 < v['c'][2] < 0.3 and all(x <= y for x, y in zip(v['c'], v['c'][1:])) and 4.3 < v['c'][5] < 5, 'J9: hinta kasvaa käyrällä', str(v['c']))
    await fr.evaluate("()=>{touchV();pick(TACS[0].key)}"); await A.wait_for_timeout(500)
    for _ in range(2):
        if await fr.evaluate("()=>{const b=$('xferBtn');if(/Käytössä kisassa/.test($('xferMsg').innerText))return 0;b.click();return 1}"):
            await A.wait_for_timeout(1500)
    q = (cfg_of(K).get('plan') or {}).get('cars', {}).get('12', {}); sf = q.get('sf'); same = ''
    for _ in range(12):
        same = await fr.evaluate("()=>$('activeTac').innerText")
        if 'valittu taktiikka on käytössä' in same:
            break
        await A.wait_for_timeout(500)
    check(sf and 15.38 < sf < 15.5 and 'valittu taktiikka on käytössä' in same, 'J9: nostelutavoite siirtyy kisaan', f'{sf} {same}'); check(not A.errs, 'J9: ei JS-virheitä (Planner)', '; '.join(A.errs[:2])); await A.context.close()
    # kisassa: tavoite Driverissa ja Pitwallissa, ja optimi
    K = 'tk-j9b-a1b2c3d4e5'; d = rt24.rt24(6.3); prof = {'v': {'clp': '0.65', 'cl2p': '1.3', 'sfp': '2.0', 'fsp': '0.70', 'res': '0.3'}, 'F': {'save': True}}
    for n in ('12', '14'):
        d['config']['cars'][n].update(lap=493.5, fpl=15.7, tank=108.9, res=0.3, rate=1.85, tt=5, loss=50, own={'fpl': time.time()})
    d['config']['planner'] = {'12': prof}; put(K, d); A = await show(b, f'?view=plan#k={K}')
    r = await A.evaluate("""d=>{const f=(sf,fpl)=>{const X=JSON.parse(JSON.stringify(d)),q=((X.config.plan=X.config.plan||{}).cars=X.config.plan.cars||{});q['12']={...(q['12']||{}),sf};X.config.cars['12'].own.fpl=1;if(fpl)Object.values(X.laps?.['12']||{}).forEach(l=>{if(l)l.fuel=fpl});const L=SorsaPlan.make(()=>X),o=L.reoptPlan('12'),t=L.fuelTarget('12');return[o.sf,o.stints.slice(7).join('+'),t&&t.t0,t&&t.lift,t&&t.cur]};return[f(null),f(15.1)]}""", d)
    check(r[0][0] and 15.3 < r[0][0] < 15.5 and r[1][0] == r[0][0], 'J9: Laske loppu uudelleen antaa pakollisen säästön tavoitteen', str(r))
    await A.click('[data-reopt="12"]'); await A.wait_for_timeout(300); await A.click('[data-reopt="12"]'); await A.wait_for_timeout(1500); q = cfg_of(K)['plan']['cars']['12']; t = await A.inner_text('#plans'); check(q.get('sf') and 'Säästötavoite 15,4' in t, 'J9: tavoite näkyy stint planissa', str(q.get('sf')))
    await A.context.close(); D = await show(b, f'driver/?auto=12#k={K}', 1200, 800); f = await D.evaluate("()=>{const x=DPL.fuelTarget('12');return x&&[x.lift,x.t0,x.cur]}"); t = await D.inner_text('#main')
    check(f and (not f[0] or 'tavoite' in t.lower()) and 'raja' in t.lower(), 'J9: Driver näyttää rajan ja tavoitteen', f'{f} {t[:300]}'); check(not D.errs, 'J9: ei JS-virheitä (Driver)', '; '.join(D.errs[:2])); await D.context.close()


async def j10(b):
    # 3.37 nostelulista: laskenta tunnetulla autolla ja radalla, .ibt:n luku, lista Coachissa
    A = await show(b, 'coach/', 1300, 1000); await A.evaluate("()=>document.getElementById('ta').click()"); await A.wait_for_timeout(700)
    r = await A.evaluate("""async()=>{const P=210,D=5e-4,H=10,t=[],v=[],th=[],br=[];let x=30,T=0;for(let i=0;i<1200;i++){const k=i%200,b=k>=175,a=b?-13:P/x-0.2-D*x*x;t.push(T);v.push(x*3.6);th.push(b?0:100);br.push(b?90:0);const n=Math.sqrt(Math.max(900,x*x+2*a*H));T+=2*H/(x+n);x=n}
      const tr={dm:10,t,v,th,br,lt:T},A=SorsaLift.analyze(tr,{fpl:5}),z=A.zones,tau=.5,V=v[174]/3.6,dd=P/V+45/V,m=tau*V,c=z[0].c,i=c.findIndex(q=>q.m>=m),w=(m-c[i-1].m)/(c[i].m-c[i-1].m),s=c[i-1].s+w*(c[i].s-c[i-1].s),ref=.5*dd*tau*tau*(1+dd/(13-dd))/V;
      const p=[.05,.1,.2,.4].map(q=>SorsaLift.pick(A,q)),few=SorsaLift.pick(A,.2,2);
      /* sama kierros .ibt-tiedostona 60 Hz, kaksi kokonaista kierrosta */
      const Vv=[['SessionTime',5],['LapDistPct',4],['Speed',4],['Throttle',4],['Brake',4],['FuelLevel',4],['OnPitRoad',1],['IsOnTrack',1]],SZ={1:1,4:4,5:8};let off=0;const vars=Vv.map(([n,y])=>{const o=off;off+=SZ[y];return{n,y,o}}),R=[],len=12000;let st=0,j=0;
      for(let q=0;q<2.6*T*60;q++){const tt=q/60,l=Math.floor(tt/T),u=tt-l*T;if(u<(t[j]||0))j=0;while(j<1199&&t[j+1]<=u)j++;const z1=j<1199?t[j+1]:T,f=(u-t[j])/(z1-t[j]),pos=(j+f)*10/len;R.push([tt,Math.min(.99999,pos),(v[j]+f*((v[j+1]??v[0])-v[j]))/3.6,th[j]/100,br[j]/100,60-5*(l+u/T),0,1])}
      const info=new TextEncoder().encode('WeekendInfo:\\n TrackDisplayName: Testi\\n TrackID: 1\\n TrackLength: 12.00 km\\nDriverInfo:\\n DriverCarIdx: 1\\n'),vo=144,io=vo+vars.length*144,bo=io+info.length,d=new DataView(new ArrayBuffer(bo+R.length*off));
      [[8,60],[16,info.length],[20,io],[24,vars.length],[28,vo],[36,off],[52,bo],[140,R.length]].forEach(([o,x])=>d.setInt32(o,x,true));vars.forEach((q,k)=>{const o=vo+k*144;d.setInt32(o,q.y,true);d.setInt32(o+4,q.o,true);d.setInt32(o+8,1,true);[...q.n].forEach((c,m)=>d.setUint8(o+16+m,c.charCodeAt(0)))});new Uint8Array(d.buffer).set(info,io);
      R.forEach((r,q)=>vars.forEach((z,k)=>{const o=bo+q*off+z.o;z.y===5?d.setFloat64(o,r[k],true):z.y===4?d.setFloat32(o,r[k],true):d.setUint8(o,r[k])}));
      const dt=new DataTransfer();dt.items.add(new File([d.buffer],'testi.ibt'));const I=document.getElementById('liftFile');I.files=dt.files;I.dispatchEvent(new Event('change'));
      return{n:z.length,P:A.fit.P,ok:A.fit.ok,s,ref,cost:p.map(q=>q.s),l:p.map(q=>q.l),few:[few.list.length,few.s,few.l],T}}""")
    check(r['n'] == 6 and r['ok'] and abs(r['P'] - 210) < 15 and abs(r['s'] / r['ref'] - 1) < 0.25, 'J10: noston hinta vastaa käsin laskettua', str(r)[:400])
    c = r['cost']; check(c[0] < c[1] < c[2] < c[3] and c[2] / max(c[1], 1e-9) > 2.5 and all(abs(x - y) < 0.002 for x, y in zip(r['l'], (.05, .1, .2, .4))) and r['few'][0] == 2 and r['few'][1] > c[2], 'J10: hinta kasvaa kiihtyvästi, ja harvempi jarrutus maksaa enemmän', str(r)[:400])
    await A.wait_for_timeout(1500); t = await A.inner_text('#liftsum'); o = await A.evaluate("()=>[document.getElementById('liftSrc').value,document.querySelectorAll('#lifttab tbody tr').length]")
    check('Säästää 0,10 l/krs' in t and o[0].startswith('ibt|') and o[1] == 6, 'J10: .ibt-tiedosto listaksi', f'{t} {o}')
    y = await A.inner_text('#lifttab tfoot'); check('Yhteensä' in y and '0,100 l' in y and ' m' in y, 'J10: yhteensä-rivi', y)
    await A.select_option('#liftSrc', index=2); await A.click("[data-lm='5']"); await A.click("[data-lp='0.04']"); t = await A.inner_text('#lifttab'); n = await A.evaluate("()=>[document.querySelectorAll('#lifttab tbody tr').length,document.getElementById('liftCopy').dataset.fbcopy]")
    check(1 <= n[0] <= 5 and 'T' in t and 'aiemmin' in n[1], 'J10: lista telemetriakierroksesta, enintään 5 jarrutusta', str(n)); check(not A.errs, 'J10: ei JS-virheitä', '; '.join(A.errs[:2])); await A.context.close()


async def j11(b):
    # 3.38: säästöstintin jälkeen tankataan tarpeeksi, hälytys suunnitellulla kierroksella, viimeinen tankkaus oikealle pituudelle, pitin tarkistus litran tarkkuudella
    K = 'tk-j11-a1b2c3d4e5'; d = rt24.rt24(6.3); d['config']['cars']['12'].update(lap=493.5, fpl=15.7, tank=108.9, res=0.3, rate=1.85, tt=5, loss=50); put(K, d); A = await show(b, f'?view=plan#k={K}')
    r = await A.evaluate("""d=>{const t=493.5,mk=(o)=>{const X=JSON.parse(JSON.stringify(d)),laps=o.laps;X.config.plan={cars:{'12':{stints:o.st,tyres:o.st.map(()=>true),sf:o.sf||null}}};X.config.planner={'12':{v:{clp:'0.95',cl2p:'2.3',sfp:'0.5',fsp:'0.7',res:'0.3'},F:{save:true}}};if(o.own)X.config.cars['12'].own={fpl:1};X.pits['12']={};(o.past||[]).reduce((a,n)=>{X.pits['12']['l'+(a+n)]={lap:a+n,stintStart:a,stintLaps:n};return a+n},0);X.stops={};X.drivers={};X.laps['12']={};for(let i=1;i<=laps;i++)X.laps['12']['l'+i]={t,ok:true,fuel:o.use,...(o.wet?{wet:true}:{})};
        Object.assign(X.cars['12'],{ts:Sorsa.now(),laps,fuel:o.fuel,stint:o.stint,pct:0.01,fuelEst:null,onPit:false,fpl:o.use,nFpl:9,svF:o.svF??0,svB:31,avg3:t});X.session.remain=(o.rem??170-laps)*t;X.session.ts=Sorsa.now();const L=SorsaPlan.make(()=>X),n=L.nextPit('12'),f=L.fuelTarget('12'),R=L.buildPlan('12').rows.filter(x=>!x.past);return{need:n&&n.need,to:n&&n.nextTo-n.lap,lap:n&&n.lap,call:L.fuelCall('12'),raw:Sorsa.planCall(X,'12',X.cars['12'],o.use),ft:f&&{t0:f.t0,aim:f.aim,st:f.state,must:f.must,cur:f.cur},chk:(L.pitCheck('12')?.W||[]).filter(w=>w.k==='fuel').length,rows:R.map(x=>[x.laps,x.need]),msg:L.valueMsgs().length,sf:L.reoptPlan('12')?.sf}};
        const S8=[8,...Array(22).fill(7)],S7=Array(24).fill(7),F=108.9;return{
          kova:mk({st:S8,laps:6,stint:6,use:13.58,fuel:F-6*13.58}),tav:mk({st:S7,sf:15.44,laps:3,stint:3,use:15.44,fuel:F-3*15.44}),yli:mk({st:S7,sf:15.44,laps:3,stint:3,use:15.7,fuel:F-3*15.7}),
          loppu:mk({st:Array(27).fill(6),laps:156,stint:0,past:Array(26).fill(6),use:15.7,fuel:94.5,rem:13}),oma:mk({st:S7,sf:15.44,laps:3,stint:3,use:15.44,fuel:F-3*15.44,own:1}),marka:mk({st:S7,sf:15.44,laps:3,stint:3,use:13.2,fuel:F-3*13.2,wet:1}),kevyt:mk({st:S7,laps:4,stint:4,use:14.2,fuel:F-4*14.2}),
          v4:mk({st:Array(28).fill(6),laps:5,stint:5,use:15.7,fuel:15.9,svF:90}),v0:mk({st:Array(28).fill(6),laps:5,stint:5,use:15.7,fuel:15.9,svF:95})}}""", d)
    k = r['kova']; check(k['to'] == 7 and k['need'] > 108.5 and k['call'] == 2 and k['lap'] == 8 and k['ft']['must'], 'J11: kovan säästöstintin jälkeen tankki täyteen, hälytys vasta pittikierroksella', str(k))
    t = r['tav']; check(t['need'] > 108.2 and t['call'] == 4 and t['raw'] == 4 and t['ft']['st'] == 'ok', 'J11: tavoitteessa ajava kuski', str(t)); check(t['msg'] == 0 and 15.4 < t['sf'] < 15.5, 'J11: säästö ei muuta tankillisen pituutta eikä laske kahteen kertaan', str(t))
    y = r['yli']; check(y['ft']['st'] == 'must' and y['ft']['must'], 'J11: rajan yli = säästä', str(y)); o = r['oma']; check(abs(o['ft']['cur'] - 15.44) < 0.01, 'J11: tavoitetta verrataan mitattuun, vaikka oma arvo on käytössä', str(o))
    L = r['loppu']['rows']; check(any(len(x) > 1 for x in L) and all(L[i][1] is None or L[i][1] >= min(108.9, L[i + 1][0] * 15.7 + 0.3) - 0.1 for i in range(len(L) - 1)) and L[-1][0] == 7, 'J11: viimeinen tankkaus riittää todelliselle stintille', str(L))
    check(r['marka']['need'] < 96 and r['kevyt']['need'] < 101, 'J11: märkä rata ja auton oma pieni kulutus sellaisenaan', str([r['marka']['need'], r['kevyt']['need']])); check(r['v4']['chk'] == 1 and r['v0']['chk'] == 0, 'J11: 4 litran vaje varoittaa', str([r['v4'], r['v0']])[:500]); check(not A.errs, 'J11: ei JS-virheitä', '; '.join(A.errs[:2])); await A.context.close()
    # nostelulista ennen ensimmäistä kierrosta, taktiikan tavoite .ibt:lle
    K = 'tk-j11b-a1b2c3d4e5'; c = rt24.rt24(0.1)['config']; c['cars']['12'].update(fpl=15.7); c['plan'] = {'cars': {'12': {'stints': [7] * 24, 'sf': 15.44}}}; put(K, {'config': {**c, 'name': 'J11'}}); A = await show(b, f'coach/#v=ana&k={K}', 1300, 900)
    v = await A.evaluate("()=>[document.getElementById('liftIbt').offsetParent!==null,[...document.querySelectorAll('#vana>section')].filter(e=>e.offsetParent).map(e=>e.id)]"); check(v[0] and v[1] == ['telsec'], 'J11: .ibt-nappi näkyy ennen ensimmäistä kierrosta', str(v)); check(not A.errs, 'J11: ei JS-virheitä (Coach)', '; '.join(A.errs[:2])); await A.context.close()


async def j12(b):
    # 3.40 kilpailijoiden kuskit RacePalmista: oletuksena pois, päällä kierrokset jakautuvat kuskeittain
    J = json.load(open(os.path.join(ROOT, 'coach', 'iec_race_demo.json'), encoding='utf-8')); d, K = J['d'], 'tk-j12-a1b2c3d4e5'
    own = '125'; cls = next(r['cls'] for r in d['field']['rows'] if str(r['num']) == own); rv = next(r for r in d['field']['rows'] if r['cls'] == cls and str(r['num']) != own and len(J['s']['sec']['3'].get(str(r['num']), {})) > 100); n = str(rv['num'])
    d['drivers'][n] = {'swaps': {'rp1': {'lap': 0, 'name': 'Kilpailija <b>A', 'ts': 1, 'at': 1, 'src': 'racepalm'}, 'rp2': {'lap': 60, 'name': 'Kilpailija B', 'ts': 2, 'at': 2, 'src': 'racepalm'}}}
    for on in (False, True):
        d['config']['rules'] = {**(d['config'].get('rules') or {}), 'rivalDrv': on}; put(K, d); req('PUT', f'/e/{K}/s', J['s'])
        C = await show(b, f'coach/#k={K}&v=ana', 1300, 1000); await C.wait_for_timeout(2500); vis = await C.is_visible('#fdsec')
        S_ = await show(b, f'standings/#k={K}', 1600, 1200); st = await S_.inner_text('#rows'); P = await show(b, f'?view=kisa#k={K}', 1440, 1000); f = await P.inner_text('#field')
        await P.evaluate("n=>openCarHist(n)", n); ch = await P.inner_text('#chBody')
        if not on:
            check(not vis and 'Kilpailija' not in st + f + ch, 'J12: oletuksena kilpailijoiden kuskeja ei näytetä')
        else:
            t = await C.inner_text('#fdtab'); check(vis and 'Kilpailija <b>A' in t and 'Kilpailija B · ajaa nyt' in t and 'Kilpailija B (tili)' not in t and '▶' in t, 'J12: Coach, kentän kuskit', t[:300])
            k = await C.evaluate("()=>[...document.querySelectorAll('#fdtab tbody tr')].filter(r=>/Kilpailija/.test(r.innerText)).map(r=>+r.cells[2].innerText.replace(/[^0-9]/g,''))"); check(len(k) == 2 and min(k) > 20 and sum(k) > 100, 'J12: kierrokset jakautuvat kahdelle', str(k))
            await C.click('#fdtab tr:has-text("Kilpailija B")'); u = await C.inner_text('#fdcmp'); check('Kilpailija B #' in u and 's/krs' in u and u.count(' s') > 5, 'J12: osuudet oman kuskin vieressä', u[:200])
            check('Kilpailija B' in st and 'Kilpailija B' in f, 'J12: Standings ja Kenttä näyttävät nykyisen kuskin')
            check('Ajaa nyt: Kilpailija B' in ch and 'Kilpailija <b>A 60 krs' in ch and 'KUSKI ULOS' in ch.upper(), 'J12: auton historia', ch[:300])
            if os.environ.get('KUVAT'): await C.locator('#fdsec').screenshot(path='/tmp/fd.png'); await P.locator('#carHist').screenshot(path='/tmp/ch.png')
            await P.evaluate("()=>{document.getElementById('carHist').close();document.getElementById('cfgBtn').click()}"); v0 = await P.input_value('#rivDrv'); await P.evaluate("()=>document.getElementById('cfgSave').click()"); await P.wait_for_timeout(900); v1 = cfg_of(K)['rules'].get('rivalDrv')
            await P.evaluate("()=>{document.getElementById('cfgBtn').click();document.getElementById('rivDrv').value='false';document.getElementById('cfgSave').click()}"); await P.wait_for_timeout(900); check(v0 == 'true' and v1 is True and not cfg_of(K)['rules'].get('rivalDrv'), 'J12: asetus tallentuu ja sen saa pois', f'{v0} {v1}')
        check(not C.errs and not S_.errs and not P.errs, 'J12: ei JS-virheitä', str(C.errs[:1] + S_.errs[:1] + P.errs[:1])); [await x.context.close() for x in (C, S_, P)]


OSAT = {'j12': j12, 'nakyvyys': nakyvyys, 'j1': j1, 'j2': j2, 'j3': j3, 'j4': j4, 'j5': j5, 'j6': j6, 'j7': j7, 'j8': j8, 'j9': j9, 'j10': j10, 'j11': j11}
if __name__ == '__main__':
    asyncio.run(main())
