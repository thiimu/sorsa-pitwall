"""Kokoaa index.html tiedostosta src/index.src.html: upottaa parserin, analyysin ja esimerkkidatan."""
import json, pathlib
r = pathlib.Path(__file__).resolve().parent.parent / 'src'
s = (r / 'index.src.html').read_text(encoding='utf-8')
p = (r / 'parser.js').read_text(encoding='utf-8').replace("if (typeof module !== 'undefined') module.exports = { parseIbt, parseSessionInfo, fixText, unpackTrace };", "")
a = (r / 'analysis.js').read_text(encoding='utf-8').replace("if (typeof module !== 'undefined') module.exports = { analyse, median };", "")
smp = json.loads((r / 'sample.json').read_text(encoding='utf-8'))
for x in smp: x.pop('size', None)
s = s.replace('/*PARSER*/', p).replace('/*ANALYSIS*/', a).replace('/*SAMPLE*/', json.dumps(smp, separators=(',', ':'), ensure_ascii=False))
(r.parent / 'index.html').write_text(s, encoding='utf-8')
print('index.html kirjoitettu')
