"""Sorsa: työnkulun ja näkyvyyden testit (24 h kisan testidata, tests/rt24.py).

Näkyvyys: jokaisen kaavion tekstit piirtyvät viivojen päällä, eivät mene päällekkäin eivätkä leikkaudu (iso näyttö ja puhelin).
J1: samat tavoiteluvut, säännöt, ajoraja, puuttuvat arvot, Driverin syy ja matala ikkuna.
Ajo: python tests/tyonkulku.py [nakyvyys|j1|...]
"""
import asyncio, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e2e, rt24  # noqa: E402
e2e.DBP, e2e.WEBP = 8931, 8932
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


async def show(b, path, w=1440, h=900, mobile=False, ctx=None):
    ctx = ctx or await b.new_context(viewport={'width': w, 'height': h}, is_mobile=mobile, has_touch=mobile)
    pg = await ctx.new_page(); pg.errs = []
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
        for n, p in (('Pitwall IEC', f'#k={IEC}'), ('Pitwall RT24h', f'#k={KISA}'), ('Standings', f'standings/#k={IEC}')):
            pg = await show(b, p, w, h, m); await pg.evaluate(OPEN); await pg.wait_for_timeout(400)
            r = await pg.evaluate(AUD); check(not r and not pg.errs, f'Näkyvyys: {n} {w}', ' | '.join(r[:4] + pg.errs[:1])); await pg.context.close()


async def j1(b):
    # Suunnitelma, jonka stintit vaativat säästöä ja varabensa on 5 l: sama tavoite kortissa, stint planissa ja Driverissa
    d = rt24.rt24(6.3); d['config']['cars']['12'].update(lap=495, fpl=15.7, tank=108.9, res=5, rate=1.85, tt=5, loss=50)
    d['config']['cars']['14'].update(lap=495, fpl=15.7, tank=108.9)
    d['config']['plan'] = {'cars': {'12': {'stints': [6] * 7 + [8] * 15, 'tyres': [True] * 22, 'src': 'Testi'}}}
    K = 'tk-j1-a1b2c3d4e5'; put(K, d); pg = await show(b, f'#k={K}')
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


async def main():
    from playwright.async_api import async_playwright
    e2e.serve(); seed(); sel = sys.argv[1:]
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--host-resolver-rules=MAP sorsa.test 127.0.0.1'])
        for n, f in OSAT.items():
            if not sel or n in sel:
                await f(b)
        await b.close()
    print(f'\n{len(e2e.FAILS)} virhettä' if e2e.FAILS else '\nKaikki työnkulun testit OK')
    sys.exit(1 if e2e.FAILS else 0)


OSAT = {'nakyvyys': nakyvyys, 'j1': j1}
if __name__ == '__main__':
    asyncio.run(main())
