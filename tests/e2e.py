"""Sorsa: käytännön testit Pitwallin ja Plannerin yhteispelistä paikallista tietokantaa vasten (GitHub Actions ja paikallisesti).

Käynnistää muistissa toimivan Firebase-korvikkeen (tests/fakedb.py) ja sivuston, jonka tietokantaosoite ohjataan siihen.
Avaa Pitwallin Stint plan -näkymän, jossa laskuri on Taktiikka-paneelina, kuten tiimi kisapäivänä ja tarkistaa:
  K. Planner kisan linkillä ohjaa Stint plan -näkymään; paneeli latautuu; Peru; Asetusten linkki avaa paneelin auton kohdalta
  A. laskuri lataa kisan arvot, valittu taktiikka näkyy stint planissa esikatseluna, käyttöönotto ei muuta kisan pituutta (stintit, renkaat, kisan loppu)
  B. siirto pyytää vahvistuksen, jos se muuttaisi Asetuksissa olevia auton arvoja
  C. Pitwallin kuskivalinta näkyy Plannerin haussa heti, uusi siirto nollaa rengasvalinnat ja säilyttää kuskit
  D. harjoituksen aikana stint plan suunnittelee koko kisan, ei harjoituksen jäljellä olevaa aikaa
  E. kisan aikana (29.11. Okayaman data): pitit yhdistyvät pysähdyksiin, tankkausnopeus mitataan, ei 1–2 kierroksen stinttejä
Ajo: python tests/e2e.py   (vaatii: pip install playwright && python -m playwright install chromium)
"""
import asyncio, functools, http.server, json, os, re, sys, threading, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import fakedb  # noqa: E402

DBP, WEBP = 8921, 8922
DB = f'http://127.0.0.1:{DBP}'
SITE = f'http://sorsa.test:{WEBP}'   # ei 127.0.0.1: Planner kohtelee sitä Bridgen paikallisena sivuna
FAILS = []
PROD_DB = b'https://sorsa-pitwall-default-rtdb.europe-west1.firebasedatabase.app'


def same(got, st):
    """Stintit samat maalikierrosta myöten (sama pittiaika ja tankkaus kuin laskurissa; maalissa alkanut kierros ajetaan loppuun)."""
    return got == st


def check(ok, name, info=''):
    print(('OK   ' if ok else 'FAIL ') + name + (f'  ({info})' if info else ''))
    if not ok:
        FAILS.append(name)


def serve():
    fakedb.ThreadingHTTPServer.daemon_threads = True
    db = fakedb.ThreadingHTTPServer(('127.0.0.1', DBP), fakedb.H)
    threading.Thread(target=db.serve_forever, daemon=True).start()

    class Site(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k): super().__init__(*a, directory=ROOT, **k)
        def log_message(self, *a): pass
        def do_GET(self):
            if self.path.split('?')[0].endswith('core/sorsa-core.js'):
                b = open(os.path.join(ROOT, 'core/sorsa-core.js'), 'rb').read().replace(PROD_DB, DB.encode())
                self.send_response(200); self.send_header('Content-Type', 'application/javascript'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
            super().do_GET()
    web = http.server.ThreadingHTTPServer(('127.0.0.1', WEBP), Site)
    threading.Thread(target=web.serve_forever, daemon=True).start()


def req(method, path, data=None):
    r = urllib.request.Request(DB + path + '.json', data=None if data is None else json.dumps(data).encode(), method=method)
    return json.loads(urllib.request.urlopen(r).read() or b'null')


def race(key, tpl, extra=None):
    """Kisa kuten Pitwallin Uusi kisa -dialogi pohjasta."""
    base = json.load(open(os.path.join(ROOT, 'templates', tpl + '.json')))
    cfg = {'type': base.get('type', 'lan'), 'raceLen': base.get('raceLen'), 'rules': base.get('rules', {}), 'cars': base.get('cars', {}),
           'pitcal': base.get('pitcal', {}), 'plan': {}, 'planner': {}, 'forecast': [], 'name': 'E2E ' + tpl, 'created': 1}
    cfg.update(extra or {})
    req('PUT', f'/e/{key}/c', {'ts': 1}); req('PUT', f'/e/{key}/d/config', cfg)
    return cfg


def ROWS(sel='#plans'):
    return """()=>[...document.querySelectorAll('SEL table.uni tbody tr')].map(r=>{const td=[...r.querySelectorAll('td')];if(!td.length)return null;
  const b=td[6].querySelector('.rb'),sl=td[0].querySelector('select');return{d:(sl?(sl.value||sl.options[0].textContent):td[0].innerText).replace('↻ ','').trim(),man:td[0].classList.contains('man'),
  laps:td[3].querySelector('input')?+td[3].querySelector('input').value:parseInt(td[3].innerText),end:td[5].innerText.trim(),r:b?(b.dataset.on||(b.getAttribute('aria-pressed')==='true'?'1':'0'))==='1':false,last:/maali/.test(td[6].innerText)}}).filter(Boolean)""".replace('SEL', sel)


async def open_page(b, path, w=1440, h=900):
    pg = await b.new_page(viewport={'width': w, 'height': h})
    errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)[:200]))
    await pg.route('**/*', lambda r: r.abort() if not (r.request.url.startswith(SITE) or r.request.url.startswith(DB)) else r.continue_())
    await pg.goto(SITE + '/' + path)
    await pg.wait_for_timeout(2500)
    return pg, errs


# toinen taktiikka, jonka stintit tai renkaat eroavat käytössä olevasta (sama stinttijako ei ole esikatseltavaa)
OTHER = """()=>{const q=RS.config.plan.cars[curCar()]||{},k=JSON.stringify([q.stints||[],(q.tyres||[]).map(Boolean)]);
  const x=ALL.find(t=>t.kind!=='sp'&&JSON.stringify([t.r[0].st.slice(0,-1).map(s=>Math.round(s.l)),t.r[0].pits.map(p=>!!p.m)])!==k);pick(x.key)}"""


async def tac_frame(pg):
    """Stint plan -näkymän Taktiikka-paneeli (upotettu laskuri), kun se on ladannut auton."""
    for _ in range(60):
        fr = next((f for f in pg.frames if 'embed=1' in f.url), None)
        if fr:
            try:
                if await fr.evaluate("()=>typeof selT==='function'&&!!document.getElementById('xferCar').value&&PROFREADY"):
                    return fr
            except Exception:
                pass
        await pg.wait_for_timeout(250)
    return None


async def main():
    from playwright.async_api import async_playwright
    serve()
    async with async_playwright() as p:
        b = await p.chromium.launch(args=[f'--host-resolver-rules=MAP sorsa.test 127.0.0.1'])
        # ---------- A–C: IEC Barcelona ennen kisaa ----------
        K = 'e2e-iec-a1b2c3d4e5'
        race(K, 'iec-barcelona')
        # Planner kisan linkillä → Pitwallin Stint plan -näkymä, jossa laskuri on Taktiikka-paneelina
        rd, e0 = await open_page(b, 'planner/?auto=125#k=' + K)
        u = rd.url
        check('view=plan' in u and '/planner/' not in u and await rd.evaluate("()=>!document.getElementById('vPlan').hidden"), 'K Planner kisan linkillä avaa Pitwallin Stint plan -näkymän', u[-60:])
        await rd.close()
        pw, e1 = await open_page(b, '?view=kisa#k=' + K)
        await pw.click('#snav a[href*="view=plan"]')
        pl = await tac_frame(pw)
        check(pl is not None, 'K Taktiikka-paneeli (upotettu laskuri) latautuu Stint plan -näkymään')
        await pw.wait_for_timeout(1200)
        v = await pl.evaluate("()=>({lap:V('lap'),f:V('f'),tank:V('tank'),race:V('race'),dis:$('race').disabled,car:$('xferCar').value,tab:document.querySelector('#tabs [aria-pressed=true]')?.dataset.t})")
        check(v['lap'] == '1:31.000' and v['f'] == '3.09' and v['race'] == '360' and v['dis'] and v['car'] == '125', 'A Taktiikka-paneeli lataa kisan arvot', str(v))
        check(v['tab'] == 'taktiikka' and await pl.evaluate("()=>getComputedStyle(document.querySelector('header.top')).display==='none'&&getComputedStyle(document.querySelector('#tabs [data-t=kisa]')).display==='none'"), 'K upotettuna Taktiikka-välilehti auki, oma yläpalkki ja Kisa-välilehti piilossa')
        check(await pw.evaluate("()=>document.getElementById('pvBan').hidden&&!!document.querySelector('#plans input.lapin')"), 'K avattaessa ei esikatselua ennen kuin taktiikka valitaan (stint plan muokattavissa)')
        await pl.evaluate("()=>pick(TACS[0].key)"); await pw.wait_for_timeout(500)
        tac = await pl.evaluate("()=>{const x=selT(),q=x.r[0];return{key:x.key,st:q.st.map((s,i,a)=>i<a.length-1?Math.round(s.l):Math.ceil(s.l-1e-9)),m:q.pits.map(p=>!!p.m),name:x.name}}")
        pv = await pw.evaluate(ROWS())
        ban = await pw.evaluate("()=>{const b=document.getElementById('pvBan');return b.hidden?'':b.innerText}")
        check(same([r['laps'] for r in pv], tac['st']) and tac['name'] in ban and await pw.evaluate("()=>!!document.querySelector('#plans .pvplan')"), 'A valittu taktiikka näkyy stint planissa esikatseluna', f"{[r['laps'] for r in pv]} vs {tac['st']} / {ban[:60]}")
        check('muutettu' not in await pl.inner_text('#activeTac'), 'A avattaessa ei väitetä auton arvoja muutetuiksi')
        check(await pw.evaluate("()=>!!document.querySelector('#plans .pvplan input.lapin')&&!document.querySelector('#plans [data-reopt]')"), 'A esikatselu on muokattavissa (3.28), Laske loppu uudelleen vain käytössä olevassa')
        lk = await pl.evaluate("()=>['race','clock','mp','fsr','inc','cn3'].filter(id=>!$(id).disabled)")
        req('PATCH', f'/e/{K}/d/config', {'startReal': '12:30'}); await pw.wait_for_timeout(800)
        st1 = (await pw.evaluate("()=>[...document.querySelectorAll('#plans table.uni tbody tr td:nth-child(5)')].map(t=>t.innerText)"))[:1]
        check(st1 and 'irl 12.30' in st1[0], 'A Asetusten oikea alkuaika näyttää irl-ajat ennen kisaa', str(st1))
        req('PATCH', f'/e/{K}/d/config', {'startReal': None}); await pw.wait_for_timeout(500)
        check(not lk, 'A kisasta tulevat kentät ovat laskurissa lukittuja (ei syötetä kahteen paikkaan)', str(lk))
        check(await pw.evaluate("()=>!document.getElementById('pcRate')"), 'A Asetuksissa ei ole erillisiä pittiarvoja (syötetään Taktiikka-paneelissa)')
        bad = []
        for key, st in await pl.evaluate("()=>TACS.map(x=>[x.key,x.r[0].st.map((s,i,a)=>i<a.length-1?Math.round(s.l):Math.ceil(s.l-1e-9))])"):
            await pl.evaluate(f"()=>pick({json.dumps(key)})"); await pw.wait_for_timeout(250)
            got = [r['laps'] for r in await pw.evaluate(ROWS())]
            if not same(got, st):
                bad.append(f'{key}: {got} vs {st}')
        check(not bad, 'A esikatselu = taktiikan stintit kaikilla taktiikoilla (viimeinen stintti ei pilkkoudu)', '; '.join(bad[:2]))
        await pl.evaluate("k=>pick(k)", tac.get('key') or await pl.evaluate("()=>TACS[0].key")); await pw.wait_for_timeout(400)
        tac = await pl.evaluate("()=>{const x=selT(),q=x.r[0];return{st:q.st.map((s,i,a)=>i<a.length-1?Math.round(s.l):Math.ceil(s.l-1e-9)),m:q.pits.map(p=>!!p.m),name:x.name}}")
        pv = await pw.evaluate(ROWS())
        await pw.click('#pvBan [data-pv="apply"]'); await pw.wait_for_timeout(1500)
        msg = await pl.inner_text('#xferMsg')
        toast = await pw.evaluate("()=>document.getElementById('note0')?.textContent||''")
        check('Käytössä kisassa' in msg and 'Käytössä kisassa' in toast, 'A Ota käyttöön esikatselun palkista ilman vahvistusta, kun arvot ovat samat', msg[:80])
        d = req('GET', f'/e/{K}/d/config')
        check(d['raceLen'] == 21600 and d['cars']['125']['lap'] == 91, 'A käyttöönotto ei muuta kisan pituutta eikä auton arvoja', f"{d['raceLen']} {d['cars']['125'].get('lap')}")
        rows = await pw.evaluate(ROWS())
        check(same([r['laps'] for r in rows], tac['st']), 'A stint plan = valittu taktiikka', f"{[r['laps'] for r in rows]} vs {tac['st']}")
        check([r['r'] for r in rows[:-1]] == tac['m'], 'A renkaat siirtyvät', f"{[r['r'] for r in rows[:-1]]} vs {tac['m']}")
        check(rows and rows[-1]['last'] and rows[-1]['end'] in ('klo 20.00', 'klo 20.01', 'klo 20.02'), 'A kisa päättyy ajallaan (pitit mukana)', rows[-1]['end'] if rows else '')
        check([r['d'] for r in pv] == [r['d'] for r in rows], 'A esikatselun kuskit = käytössä olevan suunnitelman kierto', f"{[r['d'][:5] for r in pv]} vs {[r['d'][:5] for r in rows]}")
        check(await pw.evaluate("()=>document.getElementById('pvBan').hidden&&!document.querySelector('#plans .pvplan')&&!!document.querySelector('#plans input.lapin')"), 'A käyttöönoton jälkeen esikatselu poistuu ja stint plan on muokattavissa')
        act = await pl.inner_text('#activeTac')
        check('valittu taktiikka on käytössä' in act and await pl.evaluate("()=>ALL.some(x=>x.kind==='sp')"), 'A käytössä oleva taktiikka näkyy laskurissa', act[:90])
        check(tac['name'] in await pw.inner_text('#tacInfo'), 'A käytössä oleva taktiikka näkyy paneelin otsikossa', await pw.inner_text('#tacInfo'))
        # Peru: toinen taktiikka esikatseluun ja perutaan → laskuri palaa käytössä olevaan, ei esikatselua
        await pl.evaluate(OTHER); await pw.wait_for_timeout(500)
        shown = await pw.evaluate("()=>!document.getElementById('pvBan').hidden")
        await pw.click('#pvBan [data-pv="reset"]'); await pw.wait_for_timeout(700)
        check(shown and await pw.evaluate("()=>document.getElementById('pvBan').hidden&&!document.querySelector('#plans .pvplan')") and await pl.evaluate("()=>selT().kind==='sp'"), 'K Peru poistaa esikatselun ja laskuri palaa käytössä olevaan taktiikkaan')
        # puuttuva auton arvo (esim. GT3-esiasetus ilman tankkia): ei esikatselua eikä käyttöönottoa
        await pl.evaluate("()=>{const e=$('tank');e.value='';e.dispatchEvent(new Event('input',{bubbles:true}))}"); await pw.wait_for_timeout(700)
        bad = await pw.evaluate("()=>{const b=document.getElementById('pvBan');return b.hidden?'':b.innerText}")
        check(await pl.evaluate("()=>$('xferBtn').disabled&&!!BADIN") and 'tankin koko' in bad and await pw.evaluate("()=>!document.querySelector('#plans .pvplan')"), 'M puuttuva tankki estää esikatselun ja käyttöönoton', bad[:90])
        await pl.evaluate("()=>{const e=$('tank');e.value='75';e.dispatchEvent(new Event('input',{bubbles:true}))}"); await pw.wait_for_timeout(700)
        check(await pl.evaluate("()=>!$('xferBtn').disabled&&!BADIN") and await pw.evaluate("()=>document.getElementById('pvBan').hidden"), 'M arvon korjaus palauttaa laskennan (ei esikatselua, koska käytössä oleva taktiikka on valittuna)')
        # Asetusten muutokset näkyvät avoimessa laskurissa heti
        req('PATCH', f'/e/{K}/d/config/rules', {'incidentLimit': 65})
        await pw.wait_for_timeout(1200)
        check(await pl.evaluate("()=>V('inc')") == '65', 'A Asetusten muutos (inc-raja) näkyy avoimessa laskurissa heti')
        # B: Asetuksissa muutettu tankki → esikatselu (auton arvot eroavat) → vahvistus palkissa
        req('PATCH', f'/e/{K}/d/config/cars/125', {'tank': 72})
        await pw.wait_for_timeout(1200)
        await pw.click('#pvBan [data-pv="apply"]'); await pw.wait_for_timeout(900)
        ban = await pw.inner_text('#pvBan')
        t1 = req('GET', f'/e/{K}/d/config/cars/125/tank')
        check('Vahvista' in ban and 'tankki 72' in ban and t1 == 72, 'B käyttöönotto pyytää vahvistuksen ennen auton arvojen muuttamista', ban[:120].replace('\n', ' '))
        await pw.click('#pvBan [data-pv="apply"]'); await pw.wait_for_timeout(900)
        check(req('GET', f'/e/{K}/d/config/cars/125/tank') == 75, 'B vahvistettu käyttöönotto tallentaa')
        # C: kuskivalinta Pitwallissa sidotaan kellonaikaan; uusi taktiikka säilyttää kuskin ja nollaa rengasvalinnat
        await pw.wait_for_timeout(900)
        opts = await pw.evaluate("()=>[...document.querySelector('#plans select[data-f=\"d\"][data-n=\"3\"]').options].map(o=>o.text)")
        who = [o for o in opts[1:] if o != opts[0].replace('↻ ', '')][0]
        await pw.select_option('#plans select[data-f="d"][data-n="3"]', index=opts.index(who, 1)); await pw.wait_for_timeout(500)
        await pw.select_option('#plans select.rb[data-n="1"]', '5'); await pw.wait_for_timeout(600)
        ov = req('GET', f'/e/{K}/d/config/plan/cars/125/over') or {}
        ak = [k for k, o in ov.items() if o.get('d') == who]
        check(ak and ak[0].startswith('a') and 'el' in ov[ak[0]], 'C kuskivalinta sidotaan suunniteltuun alkuaikaan', json.dumps(ov))
        await pl.evaluate(OTHER); await pw.wait_for_timeout(500)
        await pw.click('#pvBan [data-pv="apply"]'); await pw.wait_for_timeout(900)
        ban = await pw.inner_text('#pvBan')   # 3.26: kertoo ensin, mitä käsin tehtyä katoaa, ja pyytää vahvistuksen
        check('pitti 1: Vasen renkaat' in ban and 'kuskit ja spotterit säilyvät' in ban, 'C käyttöönotto luettelee katoavat käsivalinnat', ban[-260:].replace('\n', ' '))
        await pw.click('#pvBan [data-pv="apply"]'); await pw.wait_for_timeout(1200)
        ov = req('GET', f'/e/{K}/d/config/plan/cars/125/over') or {}
        check(any(o.get('d') == who for o in ov.values()) and not any('t' in o for o in ov.values()), 'C uusi taktiikka: kuski säilyy, rengasvalinnat nollautuvat', json.dumps(ov))
        # ylimääräinen pysähdys alussa (lyhyt 1. stintti): valittu kuski pysyy samassa kellonajassa, ei stintin numerossa
        await pw.wait_for_timeout(600)
        before = await pw.evaluate(ROWS())
        i0 = [i for i, r in enumerate(before) if r['man']][0]
        st = req('GET', f'/e/{K}/d/config/plan/cars/125/stints')
        req('PATCH', f'/e/{K}/d/config/plan/cars/125', {'stints': [st[0] // 2, st[0] - st[0] // 2] + st[1:]})
        await pw.wait_for_timeout(900)
        after = await pw.evaluate(ROWS())
        check(after[i0 + 1]['d'] == who and after[i0 + 1]['man'] and not after[i0]['man'], 'C ylimääräinen pysähdys ei siirrä kuskivalintaa väärään stinttiin',
              f"ennen stintti {i0 + 1}, jälkeen {[r['d'][:6] + ('*' if r['man'] else '') for r in after[:i0 + 3]]}")
        req('PATCH', f'/e/{K}/d/config/plan/cars/125', {'stints': st})
        await pw.wait_for_timeout(700)
        ty = req('GET', f'/e/{K}/d/config/plan/cars/125/tyres') or []
        ti = next((i for i, t in enumerate(ty) if t), None)
        if ti is not None:
            e0r = (await pw.evaluate(ROWS()))[-1]['end']
            mk = [0] * len(ty); mk[ti] = 3
            req('PATCH', f'/e/{K}/d/config/plan/cars/125', {'tmask': mk}); await pw.wait_for_timeout(900)
            lbl = await pw.evaluate(f"()=>document.querySelector('#plans select.rb[data-n=\"{ti + 1}\"]').selectedOptions[0].textContent")
            e1r = (await pw.evaluate(ROWS()))[-1]['end']
            check('Etu' in lbl, 'M taktiikan rengasvalinta (mitkä renkaat) näkyy stint planissa', lbl.replace('\n', ' '))
            req('PATCH', f'/e/{K}/d/config/plan/cars/125', {'tmask': None}); await pw.wait_for_timeout(500)
        req('PATCH', f'/e/{K}/d/config/plan/cars/125/over', {'a500': {'d': 'Henry Salmén', 'el': 30000}}); await pw.wait_for_timeout(900)
        orp = await pw.evaluate("()=>[...document.querySelectorAll('#plans .bad')].map(e=>e.innerText).find(t=>/ei osu enää/.test(t))||''")
        await pw.click('#plans [data-orphan="125"]'); await pw.wait_for_timeout(900)
        gone = not (req('GET', f'/e/{K}/d/config/plan/cars/125/over') or {}).get('a500')
        check('Henry' in orp and gone and not await pw.evaluate("()=>[...document.querySelectorAll('#plans .bad')].some(e=>/ei osu enää/.test(e.innerText))"), 'M osumaton käsin valittu kuski varoitetaan ja valinnan voi poistaa', orp[:90])
        # D: harjoitus käynnissä → koko kisa
        now = time.time()
        req('PUT', f'/e/{K}/d/session', {'ts': now, 'remain': 1100, 'len': 1800, 'type': 'Practice', 'tod': 50400})
        await pw.wait_for_timeout(1000)
        rows = await pw.evaluate(ROWS())
        tot = sum(r['laps'] for r in rows)
        check(len(rows) >= 8 and 220 <= tot <= 240, 'D harjoituksen aikana suunnitelma kattaa koko kisan', f'{len(rows)} stinttiä, {tot} krs')
        check(not e1 and not e0, 'A–D: ei JS-virheitä (Pitwall ja upotettu laskuri)', '; '.join((e1 + e0)[:2]))
        # H: stintin pituus suoraan stint planissa (bensa tarkistetaan)
        await pw.fill('#plans input.lapin[data-n="2"]', '20'); await pw.press('#plans input.lapin[data-n="2"]', 'Enter'); await pw.wait_for_timeout(300)
        await pw.evaluate("()=>document.activeElement.blur()"); await pw.wait_for_timeout(700)
        st2 = req('GET', f'/e/{K}/d/config/plan/cars/125/stints') or []
        rows = await pw.evaluate(ROWS())
        check(len(st2) > 1 and st2[1] == 20 and rows[1]['laps'] == 20, 'H stintin pituuden muutos stint planissa', f"{st2[:4]} / {[r['laps'] for r in rows[:4]]}")
        await pw.fill('#plans input.lapin[data-n="3"]', '60'); await pw.press('#plans input.lapin[data-n="3"]', 'Enter'); await pw.wait_for_timeout(300)
        await pw.evaluate("()=>document.activeElement.blur()"); await pw.wait_for_timeout(700)
        st3 = req('GET', f'/e/{K}/d/config/plan/cars/125/stints') or []
        check(len(st3) > 2 and 24 <= st3[2] <= 28 and 'ei riitä' in (await pw.evaluate("()=>document.getElementById('note0')?.textContent||''")), 'H liian pitkä stintti rajataan bensan mukaan ja siitä ilmoitetaan', str(st3[:4]))
        check(await pw.evaluate("()=>document.getElementById('pvBan').hidden"), 'H käsin muokattu stintti ei avaa esikatselua (laskuri seuraa käytössä olevaa)')
        # J: automallin profiili autolle, jolla ei ole omia arvoja
        req('PATCH', f'/e/{K}/d/config/cars', {'126': {'crew': 'Testi', 'drivers': ['A Kuski', 'B Kuski'], 'model': 'Dallara P217'}})
        req('PUT', f'/e/{K}/d/config/models/dallara-p217', {'name': 'Dallara P217', 'lap': 92, 'fpl': 3.1, 'tank': 75, 'rate': 1.85})
        await pw.wait_for_timeout(900)
        cp = await pw.evaluate("()=>{const c=PL.carP('126');return{lt:c.lt,fpl:c.fpl,miss:c.miss}}")
        check(cp['lt'] == 92 and abs(cp['fpl'] - 3.1) < 1e-6 and not cp['miss'], 'J automallin profiili antaa arvot autolle ilman omia arvoja', json.dumps(cp))
        tr = await pl.evaluate("()=>[V('cn3'),V('cng')]")
        check('Hypercar' in tr and 'GT3 PRO' in tr, 'J laskurin liikenneluokat Pitwallin luokista', str(tr))
        # Asetusten auton rivin linkki avaa Taktiikka-paneelin kyseiselle autolle
        await pw.evaluate("()=>document.getElementById('cfgBtn').click()"); await pw.wait_for_timeout(400)
        await pw.click('#cfgCars a[data-tac="126"]'); await pw.wait_for_timeout(1500)
        check(await pw.evaluate("()=>!document.getElementById('cfg').open&&!document.getElementById('vPlan').hidden&&document.getElementById('tacDet').open") and await pl.evaluate("()=>$('xferCar').value") == '126', 'K Asetusten linkki avaa Taktiikka-paneelin auton kohdalta', await pl.evaluate("()=>$('xferCar').value"))
        await pw.wait_for_timeout(600)
        at = await pl.inner_text('#activeTac')
        check('täydet tankit' in at and 'valittu taktiikka on käytössä' not in at, 'M auton vaihdon jälkeen käytössä oleva -tila on uuden auton', at[:90])
        await pl.evaluate("()=>{$('xferCar').value='125';loadCar('125')}"); await pw.wait_for_timeout(800)
        req('PUT', f'/e/{K}/d/config/cars/126', None); await pw.wait_for_timeout(500)
        await pw.evaluate("()=>document.getElementById('helpBtn').click()"); await pw.wait_for_timeout(300)
        check(await pw.evaluate("()=>!document.getElementById('vHelp').hidden&&document.getElementById('vPlan').hidden&&/Asenna Bridge/.test(document.getElementById('vHelp').innerText)&&/view=ohje/.test(location.search)"), 'K Ohje-välilehti näyttää käyttöohjeen')
        await pw.click('#snav a[href*="view=plan"]'); await pw.wait_for_timeout(300)
        # F: puhelimessa stint plan kortteina, sivu ei leviä
        ph, e4 = await open_page(b, '?view=kisa#k=' + K, 390, 844)
        await ph.click('#snav a[href*="view=plan"]'); await ph.wait_for_timeout(700)
        m = await ph.evaluate("()=>({cards:document.querySelectorAll('#plans .pcards .pcard').length,vis:getComputedStyle(document.querySelector('#plans .pcards')).display,ov:document.documentElement.scrollWidth-innerWidth})")
        check(m['cards'] >= 8 and m['vis'] != 'none' and m['ov'] <= 1, 'F puhelimessa stint plan kortteina ilman sivuttaisvieritystä', json.dumps(m))
        await ph.close()
        # G: Asetusten tallennus ei kirjoita Plannerin arvojen tai suunnitelman päälle
        await pw.evaluate("()=>document.getElementById('cfgBtn').click()"); await pw.wait_for_timeout(400)
        req('PATCH', f'/e/{K}/d/config/cars/125', {'lap': 92.5})
        await pw.fill('#cfgCars [name="crew"]', 'HAVU testi')
        await pw.evaluate("()=>document.getElementById('cfgSave').click()"); await pw.wait_for_timeout(900)
        c125 = req('GET', f'/e/{K}/d/config/cars/125')
        check(c125.get('crew') == 'HAVU testi' and c125.get('lap') == 92.5 and req('GET', f'/e/{K}/d/config/plan/cars/125/stints'), 'G Asetusten tallennus säilyttää samaan aikaan muutetut auton arvot', json.dumps({k: c125.get(k) for k in ('crew', 'lap')}))
        check(not e4, 'F puhelin: ei JS-virheitä', '; '.join(e4[:2]))
        await pw.close()

        # ---------- E: kisan aikana, 29.11. Okayaman oikea data ----------
        K2 = 'e2e-okayama-a1b2c3d4e5'
        demo = json.load(open(os.path.join(ROOT, 'demo', 'okayama.json')))
        cfg = race(K2, 'clicra', {'cars': {'54': {'crew': 'Purple4', 'drivers': ['Teemu Korhonen', 'Ossi Peltola'], 'tank': 60, 'lap': 104.4, 'fpl': 1.09}}, 'raceLen': 14400})
        for k, val in demo.items():
            if k in ('_demo', 'config'):
                continue
            req('PUT', f'/e/{K2}/d/{k}', val)
        now = time.time()
        req('PATCH', f'/e/{K2}/d/session', {'ts': now})
        req('PATCH', f'/e/{K2}/d/cars/54', {'ts': now})
        pw, e3 = await open_page(b, '?view=kisa#k=' + K2)
        cal = await pw.evaluate("()=>{const c=pitCal();return{n:c.n,src:c.src,rate:PL.carRate('54')}}")
        check(cal['n'] >= 2 and cal['rate'] != 2, 'E omat pitit yhdistyvät pysähdyksiin (tankkausnopeus mitataan)', json.dumps(cal))
        own = await pw.evaluate("()=>[...document.querySelectorAll('#pitSum tr.own')].map(r=>r.innerText).join(' / ')")
        check('54' in own and '~' not in own.split('54')[-1][:80], 'E oman auton tankkaus mitattuna, ei arvauksena', own[:120])
        await pw.click('#snav a[href*="view=plan"]'); await pw.wait_for_timeout(500)
        rows = await pw.evaluate(ROWS())
        fut = [r for r in rows if r['laps'] and not r['last']]
        check(rows and all(r['laps'] >= 3 for r in rows if not r['last']), 'E ei lyhyitä välistinttejä', str([r['laps'] for r in rows]))
        tx = await pw.evaluate("()=>{const r=document.querySelector('#plans table.uni tbody td.cur')?.closest('tr');return r?r.innerText:''}")
        check('irl' in tx and 'jäljellä' in tx and 'ajettu' in tx, 'E kisan aikana simuajan rinnalla oikea kellonaika (irl), ajossa olevalla stintillä jäljellä ja ajettu', tx.replace('\n', ' ')[:120])
        # I: Laske loppu uudelleen (kaksivaiheinen) → optimi nykytilasta suunnitelmaksi
        req('PATCH', f'/e/{K2}/d/config/plan/cars/54', {'stints': [41, 30, 30], 'src': 'Sorsa Planner: testi'}); await pw.wait_for_timeout(900)
        hint = await pw.evaluate("()=>[...document.querySelectorAll('#plans .warn')].map(e=>e.innerText).find(t=>/suunnitelmassa/.test(t))||''")
        check('Pitti 2' in hint and '+5' in hint, 'M suunnitelmasta poikennut pitti näytetään ja ohjataan Laske loppu uudelleen -toimintoon', hint[:100])
        await pw.click('#plans [data-reopt="54"]'); await pw.wait_for_timeout(200)
        req('PATCH', f'/e/{K2}/d/cars/54', {'ts': time.time(), 'fuel': 20.5}); await pw.wait_for_timeout(900)   # live-päivitys piirtää taulukon uudelleen
        check('Vahvista' in await pw.inner_text('#plans [data-reopt="54"]'), 'M Laske loppu uudelleen -vahvistus säilyy live-päivityksessä')
        await pw.click('#plans [data-reopt="54"]'); await pw.wait_for_timeout(1000)
        q = req('GET', f'/e/{K2}/d/config/plan/cars/54') or {}
        rows2 = await pw.evaluate(ROWS())
        check(not await pw.evaluate("()=>[...document.querySelectorAll('#plans .warn')].some(e=>/suunnitelmassa/.test(e.innerText))"), 'M Laske loppu uudelleen poistaa poikkeamahuomautuksen')
        check(str(q.get('src', '')).startswith('Optimi loppukisaan') and len(q.get('stints') or []) >= 2 and len(rows2) >= 3, 'I Laske loppu uudelleen tallentaa optimin suunnitelmaksi', f"{q.get('src')} {q.get('stints')} / {[r['laps'] for r in rows2]}")
        await pw.click('#snav a[href*="view=kisa"]'); await pw.wait_for_timeout(300)
        await pw.evaluate("()=>document.getElementById('repBtn').click()"); await pw.wait_for_timeout(500)
        rep = await pw.inner_text('#repBody')
        check('24,7' in rep or '24.7' in rep, 'E kisaraportissa pitin tankkaus', rep[-200:].replace('\n', ' '))
        # fuel target: bensa miinus varabensa jaettuna matkalla suunniteltuun pittiin (kierroksen osat mukana) ja +1
        req('PATCH', f'/e/{K2}/d/cars/54', {'fuel': 20.0, 'pct': 0.5, 'ts': time.time()}); await pw.wait_for_timeout(800)
        ft = await pw.evaluate("()=>{const f=PL.fuelTarget('54'),r=PL.buildPlan('54').rows.find(x=>x.cur),cp=PL.carP('54');return f&&{t0:f.t0,t1:f.t1,res:f.res,laps:r.laps,lt:cp.lt}}")
        if ft:
            exp0 = (20.0 - ft['res']) / (ft['laps'] - 0.5); exp1 = (20.0 - ft['res']) / (ft['laps'] + 0.5)
            check(abs(ft['t0'] - exp0) < 0.02 and abs(ft['t1'] - exp1) < 0.02 and ft['res'] == 0.3, 'M fuel target suunniteltuun pittiin ja +1 (varabensa mukana)', json.dumps(ft))
        else:
            check(False, 'M fuel target suunniteltuun pittiin ja +1 (varabensa mukana)', 'ei tulosta')
        check('Fuel target' in await pw.evaluate("()=>{document.querySelector('#snav a[href*=\"view=kisa\"]')?.click();return document.body.innerText}"), 'M fuel target näkyy Pitwallin auton kortissa')
        await pw.evaluate("()=>document.querySelector('#snav a[href*=view\\\\=plan]').click()"); await pw.wait_for_timeout(300)
        # ratin nappi: Bridge kirjoittaa ui/{auto}/page, Driver vaihtaa sivua (vain uusista painalluksista)
        dv, e5 = await open_page(b, 'driver/#k=' + K2)
        await dv.evaluate("()=>{const s=document.getElementById('car');if(s){s.value='54';s.dispatchEvent(new Event('change'))}}"); await dv.wait_for_timeout(1200)
        f0 = await dv.evaluate("()=>document.body.classList.contains('field')")
        req('PUT', f'/e/{K2}/d/ui/54/page', {'ts': time.time(), 'm': 'TESTI'}); await dv.wait_for_timeout(1800)
        f1 = await dv.evaluate("()=>document.body.classList.contains('field')")
        check(f0 != f1 and not e5, 'M ratin napin painallus vaihtaa Driverin sivua', f'{f0} -> {f1} {e5[:1]}')
        await dv.close()
        # tiimin toinen auto ilman omaa Bridgeä: pitit ja nykyinen stintti kenttädatasta
        req('PATCH', f'/e/{K2}/d/config/cars', {'44': {'crew': 'Purple4 Las Palmas', 'drivers': ['Jan Ülle', 'B Kuski'], 'tank': 60, 'lap': 104.4, 'fpl': 1.09}}); await pw.wait_for_timeout(900)
        fs = await pw.evaluate("()=>{const p=PL.pastStints('44'),r=PL.buildPlan('44').rows.find(x=>x.cur);return{past:p.map(x=>x.laps),done:r&&r.done,laps:r&&r.laps}}")
        check(fs['past'] == [50, 13] and fs['done'] == 17 and fs['laps'] <= 55 - 17 + 1, 'E toisen auton (ei omaa Bridgeä) pitit ja stintti kenttädatasta', json.dumps(fs))
        # irl-aika palvelimen kellosta: katsojan selaimen kello 10 min pielessä ei siirrä irl-aikoja
        import re as _re
        sk = await b.new_page(viewport={'width': 1440, 'height': 900}); e6 = []
        sk.on('pageerror', lambda e: e6.append(str(e)[:200]))
        await sk.add_init_script("(()=>{const O=Date,off=600000;class D extends O{constructor(...a){if(a.length)super(...a);else super(O.now()+off)}static now(){return O.now()+off}};window.Date=D})()")
        await sk.goto(SITE + '/?view=kisa#k=' + K2); await sk.wait_for_timeout(2000)
        for _ in range(4):
            req('PATCH', f'/e/{K2}/d/session', {'ts': time.time()}); await sk.wait_for_timeout(300)
        await sk.evaluate("()=>document.querySelector('#snav a[href*=view\\\\=plan]').click()"); await pw.evaluate("()=>document.querySelector('#snav a[href*=view\\\\=plan]').click()"); await sk.wait_for_timeout(800)
        CUR = "()=>{const r=document.querySelector('#plans table.uni tbody td.cur')?.closest('tr');return r?r.innerText:''}"
        ta, tb = await pw.evaluate(CUR), await sk.evaluate(CUR)
        ma, mb = _re.search(r'irl (\d{1,2})\.(\d{2})', ta), _re.search(r'irl (\d{1,2})\.(\d{2})', tb)
        dm = abs((int(ma[1]) * 60 + int(ma[2])) - (int(mb[1]) * 60 + int(mb[2]))) % 1440 if ma and mb else 99
        check(min(dm, 1440 - dm) <= 1 and not e6, 'O irl-aika palvelimen ajasta (selaimen kello 10 min pielessä)', f'{ma and ma[0]} / {mb and mb[0]} {e6[:1]}')
        await sk.close()
        await pw.evaluate("()=>document.querySelector('#snav a[href*=view\\\\=kisa]').click()")
        # incident-raja: iRacingin "unlimited" (0) ei ohita Asetusten rajaa; palvelimen raja voittaa, kun se on luku
        req('PATCH', f'/e/{K2}/d/config/rules', {'incidentLimit': 50}); req('PATCH', f'/e/{K2}/d/session', {'incLim': 0, 'ts': time.time()}); req('PATCH', f'/e/{K2}/d/cars/54', {'inc': 45, 'ts': time.time()})
        await pw.wait_for_timeout(1000)
        check('incidentit 45/50' in await pw.inner_text('body'), 'N incident-raja: iRacingin unlimited ei ohita Asetusten rajaa (sarjan sääntö)')
        req('PATCH', f'/e/{K2}/d/session', {'incLim': 40, 'ts': time.time()}); await pw.wait_for_timeout(1000)
        check('incident-raja täynnä (45/40)' in await pw.inner_text('body'), 'N incident-raja: iRacingin palvelimen raja voittaa, kun siellä on raja')
        # uusi auto: ilmoitus vain Bridgestä, joka on ajanut autolla (ei ajamattoman koneen omaa harjoitusautoa)
        BR = f'/e/{K2}/d/bridges/THIIMU'
        req('PUT', BR, {'v': '3.14', 'machine': 'THIIMU', 'ts': time.time(), 'car': '98', 'driving': False}); await pw.wait_for_timeout(1000)
        n0 = 'autosta #98' in await pw.inner_text('body')
        req('PATCH', BR, {'driving': True, 'ts': time.time()}); await pw.wait_for_timeout(1000)
        n1 = 'autosta #98' in await pw.inner_text('body')
        req('PATCH', BR, {'driving': False, 'ts': time.time()}); await pw.wait_for_timeout(1000)
        n2 = 'autosta #98' in await pw.inner_text('body')
        check(not n0 and n1 and n2, 'N auton lisäysilmoitus vain ajaneesta Bridgestä, pysyy varikolla', f'ei ajanut {n0}, ajaa {n1}, varikolla {n2}')
        await pw.evaluate("()=>{document.getElementById('repDlg')?.close();document.querySelector('[data-addcar=\"98\"]').click()}"); await pw.wait_for_timeout(800)
        check('98' in (req('GET', f'/e/{K2}/d/config/cars') or {}), 'N Lisää tiimin autoksi lisää auton Asetuksiin')
        # 3.22: yhteysvahti kertoo koneen vian syyn
        req('PATCH', BR, {'ts': time.time(), 'ir': True, 'user': 'Testi Kuski', 'q': 95.2, 'png': 210, 'rxh': 18, 'txh': 1.2}); await pw.wait_for_timeout(1200)
        await pw.evaluate("()=>document.getElementById('netBtn').click()"); await pw.wait_for_timeout(500)
        w1 = await pw.inner_text('#netList')
        req('PATCH', BR, {'ts': time.time(), 'q': 99.9, 'png': 33, 'qage': 130, 'err': 'HTTP 503', 'queue': 42}); await pw.wait_for_timeout(3500)
        w2 = await pw.inner_text('#netList'); await pw.evaluate("()=>document.getElementById('netDlg').close()")
        check('iRacing-yhteys heikko' in w1 and '95,2 %' in w1 and 'Gt' in w1 and 'lähetys jumittaa 2 min' in w2 and 'HTTP 503' in w2, 'Y 3.22: yhteysvahti erottaa heikon iRacing-yhteyden ja jumittavan lähetyksen', w2[:200].replace('\n', ' '))
        req('PATCH', BR, {'q': None, 'png': None, 'qage': None, 'err': None, 'queue': 0})
        # yläpalkin tila: Live vain kun Bridge lähettää ja session aika päivittyy; koneen nimeä ei näytetä
        LT = "()=>[document.getElementById('liveTxt').textContent,document.getElementById('liveTxt').title,document.getElementById('liveDot').className]"
        req('PATCH', BR, {'ts': time.time(), 'user': 'Testi Kuski'}); req('PATCH', f'/e/{K2}/d/session', {'ts': time.time()}); await pw.wait_for_timeout(2300)
        l1 = await pw.evaluate(LT)
        req('PATCH', f'/e/{K2}/d/session', {'ts': time.time() - 60}); await pw.wait_for_timeout(2300)
        l2 = await pw.evaluate(LT)
        req('PATCH', BR, {'ts': time.time() - 300}); await pw.wait_for_timeout(2300)
        l3 = await pw.evaluate(LT)
        check(l1[0] == 'Live' and '#98 Testi Kuski' in l1[1] and 'THIIMU' not in l1[1] and 'on' in l1[2], 'P tila Live: Bridge lähettää, tooltip kuski ilman koneen nimeä', str(l1))
        check(l2[0].startswith('Data jäässä') and 'warn' in l2[2], 'P tila Data jäässä, kun session aika ei päivity', str(l2))
        check(l3[0] == 'Ei dataa Bridgeltä' and 'Viimeksi #98 Testi Kuski' in l3[1] and 'warn' in l3[2], 'P tila Ei dataa Bridgeltä (yhteys palvelimeen päällä)', str(l3))
        req('PATCH', f'/e/{K2}/d/session', {'ts': time.time()})
        req('DELETE', BR)
        # Standings: auto, jossa ei ole kuskia (iRacing -1, Bridge pudottaa rivin), pysyy listalla merkinnällä
        stp = await b.new_page(viewport={'width': 1440, 'height': 900}); e7 = []
        stp.on('pageerror', lambda e: e7.append(str(e)[:200]))
        await stp.goto(SITE + '/standings/#k=' + K2); await stp.wait_for_timeout(2000)
        fr = (req('GET', f'/e/{K2}/d/field') or {}).get('rows') or []
        me54 = next((r for r in fr if str(r.get('num')) == '54'), {})
        near = sorted((r for r in fr if str(r.get('num')) not in ('54', '44') and r.get('cls') == me54.get('cls')), key=lambda r: abs((r.get('pos') or 99) - (me54.get('pos') or 0)))
        gone = near[0] if near else None
        before = 'ei kuskia autossa' in await stp.inner_text('body')
        req('PATCH', f'/e/{K2}/d/field', {'ts': time.time(), 'rows': [r for r in fr if r is not gone]}); await stp.wait_for_timeout(1200)
        txt = await stp.inner_text('body')
        check(gone and not before and 'ei kuskia autossa' in txt and ' '.join((gone.get('team') or '').split()) in ' '.join(txt.split()) and not e7, 'Q Standings: auto ilman kuskia pysyy listalla', f"{gone and gone.get('num')} {e7[:1]}")
        req('PATCH', f'/e/{K2}/d/field', {'ts': time.time(), 'rows': fr}); await stp.wait_for_timeout(1000)
        check('ei kuskia autossa' not in await stp.inner_text('body'), 'Q Standings: merkintä poistuu, kun kuski palaa')
        await stp.close()
        # pittilista täydennetään pysähdyksistä (kuskinvaihdon pitti puuttui 3.15:n pittilistasta, IEC 19.12.)
        ms = await pw.evaluate("""()=>{const st={stops:{'125':{a:{lap:26},b:{lap:31},c:{lap:59}}},pits:{'125':{l26:{lap:26,stintLaps:26},l31:{lap:31,stintLaps:5}}},
          cars:{'125':{pits:1,prevStint:58,stint:11}},field:{rows:[{num:'125',pits:1,prevStint:58,stint:11},{num:'7',pits:2}]}};Sorsa.mergeStops(st);
          return [Object.keys(st.pits['125']).length,st.pits['125'].l59&&st.pits['125'].l59.stintLaps,st.cars['125'].pits,st.cars['125'].prevStint,st.field.rows[0].pits,st.field.rows[0].prevStint,st.field.rows[1].pits]}""")
        fx = await pw.evaluate("""()=>{const now=Sorsa.now(),st={session:{tod:50000,ts:now},laps:{'125':{}},drivers:{'125':{swaps:[{lap:0,name:'Henry',ts:(now-9000)*1000,auto:true},{lap:59,name:'Ville',auto:true,ts:(now-3000)*1000},{lap:0,name:'Henry',auto:true,ts:(now-500)*1000}]}}};
          for(let n=1;n<=126;n++)st.laps['125']['l'+n]={tod:50000-9000+n*70};Sorsa.fixSwaps(st);const sw=st.drivers['125'].swaps;return [sw.map(s=>s.lap+s.name).join(','),Sorsa.driverAt(sw,126,'?'),Sorsa.driverAt(sw,60,'?')]}""")
        m3 = await pw.evaluate("""()=>{const now=Sorsa.now(),st={pits:{'125':{l26:{lap:26,stintLaps:26}}},pitsx:{'125':{l59:{lap:59,stintLaps:33}}},pitsfuel:{'125':{l59:{fuelAdded:74.5}}},
          drivers:{'125':{swaps:{k0_H:{lap:0,name:'H'},k59_V:{lap:59,name:'V'}}}},bridges:{a:{ts:now,passive:'toinen sessio',user:'X',car:'125'}},session:{ts:now}};
          Sorsa.mergeStops(st);Sorsa.fixSwaps(st);const ls=Sorsa.liveState(st,{ok:true,seen:true});
          return [st.pits['125'].l59&&st.pits['125'].l59.fuelAdded,Array.isArray(st.drivers['125'].swaps),st.drivers['125'].swaps.map(x=>x.name).join(''),ls.txt,/Ei kisan sessiossa/.test(ls.tip)]}""")
        check(m3 == [74.5, True, 'HV', 'Ei dataa Bridgeltä', True], 'S 3.16-data: pitsx/pitsfuel, vaihdot avaimilla, passiivinen Bridge', str(m3))
        check(fx == ['0Henry,59Ville,121Henry', 'Henry', 'Ville'], 'S kuskinvaihdon kierros 0 korjataan kirjausajasta', str(fx))
        check(ms == [3, 28, 3, 28, 3, 28, 2], 'S pittilista täydennetään pysähdyksistä (pittimäärä ja edellinen stintti)', str(ms))
        # pittihistoria: kortissa avattava taulukko, kenttälistan klikkaus avaa auton historian, turva-auto + varikko kiinni
        await pw.evaluate("()=>{document.querySelector('#snav a[href*=\"view=kisa\"]').click()}"); await pw.wait_for_timeout(500)
        await pw.evaluate("()=>{const d=document.querySelector('details.phist');d.open=true}"); await pw.wait_for_timeout(500)
        nph = await pw.evaluate("()=>document.querySelectorAll('details.phist table.ph tbody tr').length")
        await pw.evaluate("()=>document.querySelector('#field tr[data-hist]').click()"); await pw.wait_for_timeout(400)
        ch = await pw.evaluate("()=>[document.getElementById('carHist').open,document.getElementById('chBody').innerText.slice(0,200)]")
        await pw.evaluate("()=>document.getElementById('carHist').close()")
        check(nph > 0 and ch[0] and ('Pit lane' in ch[1] or 'Ei vielä pittejä' in ch[1]), 'T pittihistoria kortissa ja auton historia kenttälistasta', f'{nph} riviä, {ch[1][:60]!r}')
        req('PATCH', f'/e/{K2}/d/session', {'flags': 0x4000, 'ts': time.time()}); await pw.wait_for_timeout(1200)
        a1 = await pw.inner_text('#alerts'); b1 = await pw.inner_text('#plState')
        await pw.click('#plBtn'); await pw.wait_for_timeout(300); await pw.click('#plBtn'); await pw.wait_for_timeout(1200)   # 3.18: vahvistus
        a2 = await pw.inner_text('#alerts'); b2 = await pw.inner_text('#plState')
        check('Varikko kiinni' in a1 and 'KIINNI' in b1 and 'Varikko kiinni' not in a2 and 'auki' in b2, 'T turva-auto: varikko oletetaan kiinni, Merkitse varikko auki -painike', f'{b1}/{b2}')
        req('PATCH', f'/e/{K2}/d/session', {'flags': 0, 'ts': time.time()})
        # Driver Kenttä: oletuksena vain oma luokka, kaikki valittavissa; nopeamman luokan auto takana varoituksena
        dv = await b.new_page(viewport={'width': 1600, 'height': 900}); e8 = []
        dv.on('pageerror', lambda e: e8.append(str(e)[:200]))
        await dv.goto(SITE + '/driver/?nakyma=kentta#k=' + K2); await dv.wait_for_timeout(1500)
        await dv.evaluate("()=>{const s=document.getElementById('car');s.value='54';s.dispatchEvent(new Event('change'))}"); await dv.wait_for_timeout(800)
        fr = (req('GET', f'/e/{K2}/d/field') or {}).get('rows') or []
        me = next(r for r in fr if str(r.get('num')) == '54'); oth = [r for r in fr if r.get('cls') != me.get('cls')]
        nums = lambda: dv.evaluate("()=>[...document.querySelectorAll('.ft tbody tr:not(.gap) .no')].map(e=>e.textContent)")
        n1 = await nums()
        own_only = bool(n1) and all(str(r.get('num')) not in n1 for r in oth)
        await dv.click('#clsBtn'); await dv.wait_for_timeout(600)
        n2 = await nums()
        check(own_only and oth and any(str(r.get('num')) in n2 for r in oth) and not e8, 'R Driver Kenttä: oletuksena oma luokka, Kaikki luokat näyttää muut', f'{len(n1)} -> {len(n2)} {e8[:1]}')
        await dv.click('#clsBtn'); await dv.wait_for_timeout(400)
        if oth:
            fast = dict(oth[0]); fast['best'] = (me.get('best') or 100) * 0.9; fast['last'] = fast['best']; fast['onPit'] = False; fast['away'] = False
            fast['prog'] = (me.get('prog') or 10) - 0.02
            rows2 = [fast if r is oth[0] else r for r in fr]
            for r in rows2:
                if r.get('cls') == fast.get('cls'): r['best'] = fast['best']
            req('PATCH', f'/e/{K2}/d', {'session/ts': time.time(), f"cars/{me.get('num')}/ts": time.time()})   # tuore data: vanhentuneesta ei varoiteta
            req('PATCH', f'/e/{K2}/d/field', {'ts': time.time(), 'rows': rows2}); await dv.wait_for_timeout(1000)
            w = await dv.evaluate("()=>document.getElementById('trBan').hidden?'':document.getElementById('trBan').textContent")
            check(f"#{fast.get('num')}" in w and 'TAKANA' in w, 'R Driver: nopeamman luokan auto takana näkyy varoituksena', w[:80])
            req('PATCH', f'/e/{K2}/d/field', {'ts': time.time(), 'rows': fr})
        await dv.reload(); await dv.wait_for_timeout(1200)
        check(await dv.evaluate("()=>document.getElementById('clsBtn').textContent") == 'Kaikki luokat', 'R Driver: luokkavalinta muistetaan')
        await dv.close()
        # U RT24h (LAN): Driver kysyy pitissä seuraavan kuskin ja kirjaa vaihdon; pohjan automallit ja varabensa 0
        K3 = 'e2e-rt24h-' + str(int(time.time()))
        race(K3, 'rt24h', {'cars': {'7': {'drivers': ['Aino Ajaja', 'Pekka Pilotti'], 'model': 'McLaren 720S GT3 EVO', 'cls': 'Pro'}},
                           'models': json.load(open(os.path.join(ROOT, 'templates', 'rt24h.json')))['models']})
        now = time.time()
        req('PATCH', f'/e/{K3}/d', {'session': {'type': 'Race', 'ts': now, 'tid': 252}, 'cars': {'7': {'laps': 12, 'fuel': 30, 'ts': now}},
                                     'field': {'ts': now, 'rows': [{'num': '7', 'pos': 1, 'cls': 'Pro', 'laps': 12, 'onPit': True, 'driver': 'Aino Ajaja', 'car': 'McLaren 720S GT3 EVO'}]}})
        dv = await b.new_page(viewport={'width': 1600, 'height': 900}); e9 = []
        dv.on('pageerror', lambda e: e9.append(str(e)[:200]))
        await dv.goto(SITE + '/driver/#k=' + K3); await dv.wait_for_timeout(2000)
        vis = await dv.evaluate("()=>!document.getElementById('nextDrv').hidden")
        btns = await dv.evaluate("()=>[...document.querySelectorAll('#ndBtns button')].map(b=>b.textContent)")
        res0 = await dv.evaluate("()=>DPL?DPL.carP('7').res:null")
        check(vis and len(btns) == 2 and any('jatkaa' in x for x in btns) and res0 == 0, 'U RT24h: Driver kysyy pitissä seuraavan kuskin, varabensa 0 automallista', f'{vis} {btns} res={res0}')
        await dv.click('#ndBtns button[data-nd="Pekka Pilotti"]'); await dv.wait_for_timeout(1200)
        sw = req('GET', f'/e/{K3}/d/drivers/7/swaps') or {}
        hid = await dv.evaluate("()=>document.getElementById('nextDrv').hidden")
        drv = await dv.inner_text('#drv')
        check(any(v.get('name') == 'Pekka Pilotti' and v.get('lap') == 12 for v in sw.values()) and hid and 'Pekka' in drv and not e9, 'U RT24h: valinta kirjaa vaihdon ja piilottaa kysymyksen', f'{sw} {hid} {drv!r} {e9[:1]}')
        req('PATCH', f'/e/{K3}/d/field', {'ts': time.time(), 'rows': [{'num': '7', 'pos': 1, 'cls': 'Pro', 'laps': 13, 'onPit': False, 'driver': 'Aino Ajaja'}]}); await dv.wait_for_timeout(1000)
        req('PATCH', f'/e/{K3}/d/field', {'ts': time.time(), 'rows': [{'num': '7', 'pos': 1, 'cls': 'Pro', 'laps': 20, 'onPit': True, 'driver': 'Aino Ajaja'}]}); await dv.wait_for_timeout(1000)
        check(await dv.evaluate("()=>!document.getElementById('nextDrv').hidden"), 'U RT24h: seuraavassa pitissä kysytään uudestaan')
        await dv.close()
        # V Bridge 3.17: kenttä autoittain ja muutoksina (PATCH cars/n7/laps), kartan sijainnit p/pos; sivuilla sama näkymä kuin taulukolla
        K4 = 'e2e-patch-' + str(int(time.time()))
        race(K4, 'vapaa', {'cars': {'7': {'drivers': ['Aino Ajaja'], 'tank': 100}}})
        now = time.time()
        rows = [{'num': '7', 'pos': 1, 'cls': 'GT3', 'team': 'Tiimi Seitsemän', 'driver': 'Aino Ajaja', 'laps': 10, 'prog': 10.5, 'last': 100.1, 'best': 99.5, 'pits': 1, 'stint': 4},
                {'num': '22', 'pos': 2, 'cls': 'GT3', 'team': 'Kaksikymmentäkaksi', 'driver': 'Bertta B', 'laps': 10, 'prog': 10.2, 'last': 101.0, 'best': 100.0, 'pits': 1, 'stint': 4},
                {'num': '5', 'pos': 3, 'cls': 'GT3', 'team': 'Viitonen', 'driver': 'Cecilia C', 'laps': 9, 'prog': 9.9, 'last': 102.0, 'best': 101.0, 'pits': 2, 'stint': 2}]
        req('PATCH', f'/e/{K4}/d', {'session': {'type': 'Race', 'ts': now, 'sn': 0, 'tid': 166}, 'field': {'ts': now, 'w': 'RIG1', 'cars': {'n' + r['num']: r for r in rows}}})
        pages = {}
        for nm, path in [('pw', '/'), ('drv', '/driver/?auto=7&nakyma=kentta'), ('st', '/standings/')]:
            pg = await b.new_page(viewport={'width': 1500, 'height': 1000}); ev = []
            pg.on('pageerror', lambda e, ev=ev: ev.append(str(e)[:200]))
            sep = '&' if '?' in path else '?'
            await pg.goto(SITE + path + ('?view=kisa' if nm == 'pw' else '') + '#k=' + K4); pages[nm] = (pg, ev)
        await pages['pw'][0].wait_for_timeout(2500)
        txt = lambda pg: pg.evaluate("()=>document.body.innerText")
        t0 = {nm: await txt(pg) for nm, (pg, ev) in pages.items()}
        check(all('Kaksikymmentäkaksi' in t and 'Viitonen' in t for t in t0.values()), 'V 3.17: kenttä autoittain näkyy Pitwallissa, Driverissa ja Standingsissa', str({k: len(v) for k, v in t0.items()}))
        # ohitus ja kierros muutoksina: #22 ohittaa #7, #5 kierros 10
        req('PATCH', f'/e/{K4}/d/field', {'ts': time.time(), 'w': 'RIG1', 'cars/n22/pos': 1, 'cars/n22/prog': 10.6, 'cars/n7/pos': 2, 'cars/n5/laps': 10, 'cars/n5/last': 98.765, 'cars/n5/pits': None})
        await pages['pw'][0].wait_for_timeout(1500)
        pw = pages['pw'][0]
        order = await pw.evaluate("()=>[...document.querySelectorAll('#field tr')].map(r=>r.getAttribute('data-hist'))")
        st_ord = await pages['st'][0].evaluate("()=>[...document.body.innerText.matchAll(/Kaksikymmentäkaksi|Tiimi Seitsemän/g)].map(m=>m[0])")
        t1 = await txt(pw)
        check(order[:3] == ['22', '7', '5'] and '1:38.765' in t1 and st_ord[:2] == ['Kaksikymmentäkaksi', 'Tiimi Seitsemän'], 'V 3.17: muutokset (ohitus, uusi kierros, poistettu arvo) päivittyvät oikeille autoille', f'{order} {st_ord[:2]} {"1:38.765" in t1}')
        # kartta: p/pos ladataan, kun kartta näkyy; Driver ei avaa sijaintistriimiä
        req('PUT', f'/e/{K4}/p/pos', {'ts': time.time(), 'cars': [['22', 0.61, 0], ['7', 0.6, 0], ['5', 0.9, 1]]})
        await pw.wait_for_timeout(2500)
        dots = await pw.evaluate("()=>document.querySelectorAll('#map circle').length")
        streams = lambda: [x for x in json.loads(urllib.request.urlopen(DB + '/__streams').read() or b'[]') if x.endswith(K4 + '/p/pos')]
        live = streams()
        errs = [e for _, (pg, ev) in pages.items() for e in ev]
        await pages['pw'][0].close(); await pages['st'][0].close(); await pages['drv'][0].wait_for_timeout(9000)   # fakedb huomaa suljetun striimin elonmerkistä (2 s)
        left = streams()
        check(dots >= 3 and live and not left, 'V 3.17: kartan sijainnit p/pos vain karttanäkymiin', f'karttamerkkejä {dots}, p/pos-striimit {len(live)} → vain Driver auki: {len(left)}')
        check(not errs, 'V 3.17: ei JS-virheitä', '; '.join(errs[:2]))
        await pages['drv'][0].close()
        # W 3.18: turva-auto ja järjestäjän varikon tila. Kuski merkitsee varikon auki Driverista (kaksi napautusta) ja
        # ratin varikkonapilla (Bridge kirjoittaa ui/{auto}/pit); tila näkyy Pitwallissa, kuka merkitsi; iRacingin tila erikseen
        K5 = 'e2e-sc-' + str(int(time.time()))
        race(K5, 'vapaa', {'cars': {'7': {'drivers': ['Aino Ajaja', 'Bea B'], 'tank': 100}}})
        now = time.time()
        req('PATCH', f'/e/{K5}/d', {'session': {'type': 'Race', 'ts': now, 'sn': 0, 'flags': 0x4000, 'pitsOpen': True},
                                    'field': {'ts': now, 'rows': [{'num': '7', 'pos': 1, 'cls': 'GT3', 'team': 'T7', 'driver': 'Aino Ajaja', 'laps': 10, 'prog': 10.5}]},
                                    'cars': {'7': {'ts': now, 'num': '7', 'laps': 10, 'fuel': 50}}})
        dv = await b.new_page(viewport={'width': 1400, 'height': 900}); ev5 = []
        dv.on('pageerror', lambda e: ev5.append(str(e)[:200]))
        await dv.goto(SITE + '/driver/?auto=7#k=' + K5); await dv.wait_for_timeout(2500)
        ban = await dv.evaluate("()=>{const b=document.getElementById('scBan');return b.hidden?'':b.innerText}")
        check('TURVA-AUTO' in ban and 'KIINNI' in ban and 'odotetaan' in ban, 'W 3.18: Driver näyttää turva-auton ja varikon kiinni (odotetaan pit openia)', ban.replace('\n', ' '))
        await dv.click('#plMark'); await dv.wait_for_timeout(300)
        armed = await dv.evaluate("()=>document.getElementById('plMark').textContent")
        await dv.click('#plMark'); await dv.wait_for_timeout(1500)
        pl = json.loads(urllib.request.urlopen(DB + f'/e/{K5}/d/pitlane.json').read() or b'null') or {}
        check('Vahvista' in armed and pl.get('open') is True and '#7' in (pl.get('by') or ''), 'W 3.18: kuski merkitsee varikon auki (vahvistus) ja merkintä tallentuu kenen tekemänä', f'{armed} → {pl}')
        pw5 = await b.new_page(viewport={'width': 1400, 'height': 900})
        await pw5.goto(SITE + '/?view=kisa#k=' + K5); await pw5.wait_for_timeout(2500)
        st5 = await pw5.evaluate("()=>document.getElementById('plState').textContent+' | '+document.getElementById('scTxt').textContent")
        check('✓ Varikko auki' in st5 and 'Aino' in st5 and 'iRacing: varikko auki' in st5, 'W 3.18: Pitwall näyttää merkinnän (kuka) ja iRacingin oman tilan erikseen', st5)
        # ratin varikkonappi: Bridge kirjoittaa ui/7/pit → Driver merkitsee kiinni kerran
        req('PUT', f'/e/{K5}/d/ui/7/pit', {'ts': time.time() + 1, 'm': 'RIG1'})
        await dv.wait_for_timeout(2500)
        pl2 = json.loads(urllib.request.urlopen(DB + f'/e/{K5}/d/pitlane.json').read() or b'null') or {}
        st6 = await pw5.evaluate("()=>document.getElementById('plState').textContent")
        check(pl2.get('open') is False and 'ratin nappi' in (pl2.get('by') or '') and 'KIINNI' in st6, 'W 3.18: ratin varikkonappi merkitsee varikon kiinni', f'{pl2} | {st6}')
        # 3.20: kaksi ihmistä merkitsee saman tilan yhtä aikaa: toinen vahvistus ei käännä sitä takaisin
        await dv.click('#plMark'); await pw5.click('#plBtn'); await dv.wait_for_timeout(300)
        await dv.click('#plMark'); await dv.wait_for_timeout(1200); await pw5.click('#plBtn'); await pw5.wait_for_timeout(800)
        pl3 = json.loads(urllib.request.urlopen(DB + f'/e/{K5}/d/pitlane.json').read() or b'null') or {}
        check(pl3.get('open') is True and 'Aino' in (pl3.get('by') or ''), 'W 3.20: samanaikainen varikkomerkintä ei kumoa itseään', str(pl3))
        # 3.20: pittikierros ja tankkaus pysyvät samoina koko kierroksen ajan
        npl = []
        for pc, fu in ((0.05, 24.5), (0.5, 20.0), (0.95, 15.5)):
            req('PATCH', f'/e/{K5}/d', {'cars/7': {'ts': time.time(), 'num': '7', 'laps': 10, 'fuel': fu, 'pct': pc, 'fpl': 10, 'nFpl': 5, 'tank': 100, 'last': 100, 'avg3': 100, 'estLap': 100}, 'session/remain': 5000 - pc * 100, 'session/ts': time.time(), 'session/len': 6000})
            await pw5.wait_for_timeout(1500)
            npl.append(await pw5.evaluate("()=>(document.querySelector('#cars .np')||{}).innerText||''"))
        lp = [re.search(r'Pitti krs\s+(\d+)', x, re.I) for x in npl]; fu3 = [re.search(r'~(\d+) l', x) for x in npl]
        check(all(lp) and len({m.group(1) for m in lp}) == 1 and all(fu3) and len({m.group(1) for m in fu3}) == 1, 'W 3.20: seuraava pitti ei vaihdu kesken kierroksen', str([(a and a.group(1), f and f.group(1)) for a, f in zip(lp, fu3)]))
        # 3.21: black boxin tilaus, korjausaika varikolla ja pitin jälkeinen tarkistus
        car7 = {'num': '7', 'laps': 10, 'fuel': 24.5, 'pct': 0.05, 'fpl': 10, 'nFpl': 5, 'tank': 100, 'last': 100, 'avg3': 100, 'estLap': 100, 'svF': 90, 'svB': 0}
        async def st7(**k):
            car7.update(k); req('PUT', f'/e/{K5}/d/cars/7', {**car7, 'ts': time.time()}); req('PATCH', f'/e/{K5}/d/session', {'ts': time.time()})
            await pw5.wait_for_timeout(1700); await dv.wait_for_timeout(300)
            return (await pw5.evaluate("()=>document.querySelector('#cars article').innerText+' ## '+document.getElementById('alerts').innerText")) + ' ## ' + await dv.evaluate("()=>document.getElementById('hmsg').innerText")
        req('PATCH', f'/e/{K5}/d/session', {'flags': 0}); req('PUT', f'/e/{K5}/d/msg', None)   # viesti kuskille olisi palkissa ensin
        o1 = await st7(); o2 = await st7(svB=16)
        check('bensaa ei ole tilattu' in o1 and 'BENSAA EI OLE TILATTU' in o1 and 'ei ole tilattu' not in o2.lower() and 'Tilattu black boxissa' in o2, 'X 3.21: väärä bensatilaus näkyy Pitwallissa ja Driverissa', o1[-200:].replace('\n', ' '))
        o3 = await st7(onPit=True, laps=12, pct=0.01, fuel=5.0, rep=45, opt=200, frA=0)
        check('0:45' in o3 and '3:20' in o3 and 'ei fast repairia' in o3 and 's/krs' in o3, 'X 3.21: korjausaika varikolla', '')
        for k in ('rep', 'opt'): car7.pop(k)
        o4 = await st7(onPit=False, pct=0.1, fuel=30.0); o5 = await st7(fuel=99.0)
        check('tankattu bensa riittää krs' in o4 and 'tankattu bensa riittää krs' not in o5, 'X 3.21: pitin jälkeen vajaa tankkaus huomataan', o4[-200:].replace('\n', ' '))
        # iRacing sulkee varikon: kiinni riippumatta merkinnästä
        req('PATCH', f'/e/{K5}/d/session', {'pitsOpen': False, 'ts': time.time()})
        req('PUT', f'/e/{K5}/d/pitlane', {'open': True, 'ts': time.time() + 2, 'by': 'testi'})
        await pw5.wait_for_timeout(2000)
        st7 = await pw5.evaluate("()=>document.getElementById('plState').textContent")
        check('KIINNI' in st7 and 'iRacing' in st7, 'W 3.18: iRacingin sulkema varikko näkyy kiinni, vaikka merkintä olisi auki', st7)
        check(not ev5, 'W 3.18: ei JS-virheitä', '; '.join(ev5[:2]))
        await dv.close(); await pw5.close()
        # X 3.20: Coach lukee telemetrian hakemiston ja hakee vain valitut kierrokset, kukin kerran (kaista)
        K6 = 'e2e-tel-' + str(int(time.time()))
        race(K6, 'vapaa', {'cars': {'125': {'drivers': ['Henry Salmén', 'Ville Iivanainen'], 'tank': 75}}})
        J = json.load(open(os.path.join(ROOT, 'coach/iec_race_demo.json'), encoding='utf-8'))
        sn6 = str(J['d']['session']['sn'])
        tel6 = J['tel'][sn6]['125']
        for k6 in tel6:
            for kd in tel6[k6]: tel6[k6][kd]['ts'] = 1000 + len(kd)
        req('PATCH', f'/e/{K6}/d', {'session': {**J['d']['session'], 'ts': time.time()}, 'field': {'ts': time.time(), 'rows': J['d']['field']['rows'] if isinstance(J['d']['field'].get('rows'), list) else []}})
        req('PUT', f'/e/{K6}/s', {'sec': {sn6: {c: J['s']['sec'][sn6][c] for c in ('125', '101')}}, 'track': J['s']['track']})
        req('PUT', f'/e/{K6}/p', {'tel': {sn6: {'125': tel6}}, 'telx': {sn6: {'125': {k: {kd: {q: v[q] for q in ('n', 'lt', 'd', 'ts')} for kd, v in o.items()} for k, o in tel6.items()}}}})
        co = await b.new_page(viewport={'width': 1400, 'height': 900}); ec = []; gets = []
        co.on('pageerror', lambda e: ec.append(str(e)[:200])); co.on('request', lambda r: gets.append(r.url) if '/p/tel' in r.url else None)
        await co.goto(SITE + '/coach/#k=' + K6 + '&v=ana'); await co.wait_for_timeout(6000)
        tx = await co.evaluate("()=>[document.getElementById('telsum').textContent,document.querySelectorAll('#telfig path').length]")
        n0 = len(gets); req('PATCH', f'/e/{K6}/d/session', {'ts': time.time()}); await co.wait_for_timeout(2500)
        check('hitaampi' in tx[0] and tx[1] >= 11 and len(gets) == n0 <= 4 and not ec, 'X 3.20: Coach hakee telemetrian hakemiston ja vain valitut kierrokset kerran', f"{tx[0][:60]} | {[u.split('/p/')[1][:50] for u in gets]} {ec[:2]}")
        await co.close()
        # 3.23: ennuste renkaittain, vain kuluneet renkaat stint planiin, rengasvalinta valikosta ja mitattu kuluma laskuriin
        K7 = 'e2e-ty-' + str(int(time.time())); now = time.time(); C4 = ('LF', 'RF', 'LR', 'RR')
        req('PUT', f'/e/{K7}/d', {'config': {'name': 'Rengas', 'raceLen': 21600, 'start': '14:00', 'cars': {'7': {'crew': 'A', 'cls': 'GT3', 'drivers': ['Aino', 'Bea'], 'tank': 75, 'lap': 90, 'fpl': 2.7}}},
            'session': {'type': 'Race', 'state': 4, 'sn': 0, 'ts': now, 'len': 21600, 'remain': 14000, 'tod': 57600},
            'cars': {'7': {'ts': now, 'num': '7', 'laps': 82, 'stint': 1, 'pct': 0.1, 'fuel': 72, 'fpl': 2.7, 'nFpl': 5, 'tank': 75, 'last': 90, 'avg3': 90, 'avg5': 90, 'best': 89}},
            'pits': {'7': {f'l{l}': {'ts': now, 'lap': l, 'stintStart': l - 27, 'stintLaps': 27, 'wear': {'LF': 69, 'RF': 79, 'LR': 74, 'RR': 83}, 'age': {c: 27 for c in C4}, 'changed': list(C4), 'fuelAdded': 72, 'track': 22} for l in (27, 54, 81)}}})
        ty7 = await b.new_page(viewport={'width': 1400, 'height': 900}); e7t = []
        ty7.on('pageerror', lambda e: e7t.append(str(e)[:200]))
        await ty7.goto(SITE + '/?auto=7#k=' + K7); await ty7.wait_for_timeout(3000)
        fc7 = await ty7.inner_text('#fc')
        await ty7.goto(SITE + '/?view=plan&auto=7&x=1#k=' + K7); await ty7.wait_for_timeout(3000)
        PM = "()=>[...document.querySelectorAll('#plans table.uni select.rb')].map(x=>x.selectedOptions[0].textContent)"
        pm = await ty7.evaluate(PM)
        check('Seuraava pitti' in fc7 and 'Vaihda viimeistään' in fc7 and pm[0] == '–' and pm[1].startswith('LF') and 'Kaikki' not in pm, 'Z 3.23: ennuste renkaittain, stint plan vaihtaa vain kuluneet renkaat', str(pm))
        await ty7.select_option('#plans select.rb >> nth=0', '10'); await ty7.wait_for_timeout(900)
        ot = [o.get('t') for o in (req('GET', f'/e/{K7}/d/config/plan/cars/7/over') or {}).values() if isinstance(o, dict)]
        check(ot == [10] and (await ty7.evaluate(PM))[0] == 'Oikea', 'Z 3.23: renkaat valitaan stint planissa', str(ot))
        f7 = await tac_frame(ty7); m7 = await f7.evaluate("()=>document.getElementById('measT').innerText")
        await f7.evaluate("()=>document.getElementById('measB').click()"); await ty7.wait_for_timeout(1200)
        s7 = await f7.evaluate("()=>[V('sLF'),V('sRR'),F.corner,document.getElementById('measT').innerText]")
        check('Mitattu tästä kisasta (3 stinttiä)' in m7 and float(s7[0]) > 30 and float(s7[1]) < 20 and s7[2] and 'Käytössä' in s7[3] and not e7t, 'Z 3.23: mitattu kuluma renkaittain Taktiikka-paneeliin', f'{s7[:3]} {e7t[:1]}')
        await ty7.close()
        check(not e3, 'E Pitwall: ei JS-virheitä', '; '.join(e3[:2]))
        await b.close()
    print(f'\n{len(FAILS)} virhettä' if FAILS else '\nKaikki e2e-testit OK')
    sys.exit(1 if FAILS else 0)


if __name__ == '__main__':
    asyncio.run(main())
