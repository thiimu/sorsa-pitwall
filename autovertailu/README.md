# RT24h autovertailu

Sorsa Pitwallin erillinen työkalu, selaimessa Rengas Turku 24h 2027 -kisan autovalintaan. Se lukee iRacingin `.ibt`-telemetriatiedostot ja vertailee GT3-autoja Nürburgring Combined – Gesamtstrecke 24h -radalla.

- Kisavauhti stinteistä ja hotlap-ajat erikseen; ajon tyyppi tunnistetaan lähtötankista
- Kierrosajat, kulutus, kierroksia per tankki ja vauhdin muutos stintin aikana
- Kuljettajatasoitettu vertailu: jokaisen kuljettajan oma taso vähennetään, joten nopea kuski ei nosta autoa
- Tarkistaa jokaisesta tiedostosta radan, tehon ja lisäpainon (telemetriasta) sekä lähtötankin BoP-taulukkoa vasten
- Kaikki kierrokset mukana, myös offit; vain varikon sisään- ja ulostulokierrokset sekä resetit jätetään pois
- Kaksi referenssikeliä (iltapäivä 15:00 ja ilta 20:00), jotka tunnistetaan tiedostosta; autoja verrataan vain saman kelin sisällä, ja sama kuski kahdessa kelissä lasketaan yhdeksi kuskiksi
- Huippunopeudet ja Döttinger Höhen keskinopeus autoittain, erikseen kelin ja siipikulman mukaan
- Jokaisen ajon parhaan kierroksen nopeuskäyrä tallentuu (piste 25 m välein, kaksi base-36-merkkiä, 0,25 km/h:n tarkkuus; purku `unpackTrace`)
- Autot ja setupit -näkymä: jokainen auto + setup on oma kilpailijansa järjestyslistalla. Setup tunnistetaan garage-arvoista (ei nimestä, bensasta, renkaiden kulumasta eikä ajon aikana säädettävistä); setupit rinnakkain ja vain eroavat säädöt
- Sektorit: 25 osuutta mutkanumeroin (rajat jarrutusten alussa) ja 100 m minisektorit, ratakartta, mutkatyypit, eron kertyminen ja vauhdin muutos stintissä. Kartta ja mutkat luetaan koonnissa tiedostosta `core/tracks/252.json`
- Rengaskuluma renkaittain (%/kierros), pinta tankin lopussa ja ero samoilla kuskeilla. iRacing päivittää lukeman vain omassa varikkoruudussa, joten ajo pitää päättää siihen
- Testiohjeet, referenssikelit ja BoP 2027 samalla sivulla
- Telemetria luetaan selaimessa; raakatelemetriaa ei lähetetä minnekään
- Ajot, joiden rata, BoP tai keli poikkeaa, jäävät oletuksena pois vertailusta (ruksilla mukaan)
- Jaettu vertailu: `?k=rt24h-2027-xxxxxxxxxx`-linkillä kuka tahansa linkin avannut näkee tulokset ja voi ladata omia tiedostojaan. Lasketut kierrokset tallentuvat Sorsan Firebaseen polkuun `av/<avain>` (poisto-oikeus vain lataajalla, `avo/<avain>`). Tallennettua ajoa ei voi muuttaa, joten saman tiedoston täydellisempi luenta (nopeudet, sektorit, setup, rengaskuluma) tallentuu viereen päätteellä `_v2`–`_v5`, ja sivu yhdistää ne yhdeksi ajoksi. Setupin säädöt tallentuvat vain, jos lataaja valitsee *Jaa myös setupin säädöt*.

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
| `tools/simulate_weather.js` | Sama kahdella kelillä: `node tools/simulate_weather.js` |
| `tools/simulate_sectors.js` | Kuinka usein yhtä nopeat autot tai setupit näyttävät eroa osuuksittain |
| `tools/make_sample.js` | Tekee `src/sample.json`:n esimerkkiajoista |
| `tests/*.ibt` | Pienet testitiedostot savutesteille (`tests/smoke.py` repon juuressa) |

