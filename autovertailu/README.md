# RT24h autovertailu

Sorsa Pitwallin erillinen työkalu, selaimessa Rengas Turku 24h 2027 -kisan autovalintaan. Se lukee iRacingin `.ibt`-telemetriatiedostot ja vertailee GT3-autoja Nürburgring Combined – Gesamtstrecke 24h -radalla.

- Kierrosajat, kulutus, kierroksia per tankki ja renkaiden kuluminen stintin aikana
- Kuljettajatasoitettu vertailu: jokaisen kuljettajan oma taso vähennetään, joten nopea kuski ei nosta autoa
- Tarkistaa jokaisesta tiedostosta radan ja BoP:n (teho, lisäpaino, tankki %)
- Kaikki kierrokset mukana, myös offit; vain varikon sisään- ja ulostulokierrokset sekä resetit jätetään pois
- Testiohjeet, referenssikeli ja BoP 2027 samalla sivulla
- Telemetria luetaan selaimessa eikä sitä lähetetä minnekään

## Käyttö

Avaa `autovertailu/index.html` selaimessa ja pudota `.ibt`-tiedostot sivulle. Tiedostot löytyvät kansiosta `Dokumentit\iRacing\telemetry`; tallennus päälle autossa Alt+L.

## Rakenne

| Tiedosto | Sisältö |
| --- | --- |
| `index.html` | Valmis sivu (generoitu, älä muokkaa suoraan) |
| `src/index.src.html` | Sivun pohja |
| `src/parser.js` | .ibt-jäsennin |
| `src/analysis.js` | Kuljettajatasoitettu vertailu |
| `src/sample.json` | Esimerkkidata |
| `tools/build.py` | Kokoaa `index.html`:n: `python3 tools/build.py` |
| `tools/make_test_ibt.py` | Tekee keinotekoisia .ibt-testitiedostoja |
| `tests/*.ibt` | Pienet testitiedostot savutesteille (`tests/smoke.py` repon juuressa) |

