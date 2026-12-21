# RT24h autovertailu

Sorsa Pitwallin erillinen työkalu, selaimessa Rengas Turku 24h 2027 -kisan autovalintaan. Se lukee iRacingin `.ibt`-telemetriatiedostot ja vertailee GT3-autoja Nürburgring Combined – Gesamtstrecke 24h -radalla.

- Kisavauhti stinteistä ja hotlap-ajat erikseen; ajon tyyppi tunnistetaan lähtötankista
- Kierrosajat, kulutus, kierroksia per tankki ja vauhdin muutos stintin aikana
- Kuljettajatasoitettu vertailu: jokaisen kuljettajan oma taso vähennetään, joten nopea kuski ei nosta autoa
- Tarkistaa jokaisesta tiedostosta radan, tehon ja lisäpainon (telemetriasta) sekä lähtötankin BoP-taulukkoa vasten
- Kaikki kierrokset mukana, myös offit; vain varikon sisään- ja ulostulokierrokset sekä resetit jätetään pois
- Testiohjeet, referenssikeli ja BoP 2027 samalla sivulla
- Telemetria luetaan selaimessa; raakatelemetriaa ei lähetetä minnekään
- Ajot, joiden rata, BoP tai keli poikkeaa, jäävät oletuksena pois vertailusta (ruksilla mukaan)
- Jaettu vertailu: `?k=rt24h-2027-xxxxxxxxxx`-linkillä kuka tahansa linkin avannut näkee tulokset ja voi ladata omia tiedostojaan. Lasketut kierrokset tallentuvat Sorsan Firebaseen polkuun `av/<avain>` (poisto-oikeus vain lataajalla, `avo/<avain>`).

## Käyttö

Avaa https://thiimu.github.io/sorsa-pitwall/autovertailu/ ja pudota test driven `.ibt`-tiedostot sivulle. Testiohjeet, referenssikeli ja BoP ovat sivulla.

## Rakenne

| Tiedosto | Sisältö |
| --- | --- |
| `index.html` | Valmis sivu (generoitu, älä muokkaa suoraan) |
| `src/index.src.html` | Sivun pohja |
| `src/parser.js` | .ibt-jäsennin |
| `src/analysis.js` | Kuljettajatasoitettu vertailu |
| `src/sample.json` | Esimerkkidata |
| `tools/build.py` | Kokoaa `index.html`:n: `python3 tools/build.py` |
| `tools/make_test_ibt.py` | Tekee keinotekoisia .ibt-testitiedostoja; `python3 tools/make_test_ibt.py kansio` tekee esimerkkidatan ajot |
| `tools/simulate.js` | Testaa luottamusvälin ja laskee ohjeiden taulukon: `node tools/simulate.js` |
| `tests/*.ibt` | Pienet testitiedostot savutesteille (`tests/smoke.py` repon juuressa) |

