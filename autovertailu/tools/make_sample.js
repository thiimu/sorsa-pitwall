// Tekee esimerkkidatan: python3 tools/make_test_ibt.py kansio && node tools/make_sample.js kansio
const fs=require('fs'),path=require('path');const {parseIbt}=require(path.resolve('src/parser.js'));
(async()=>{const dir=process.argv[2],out=[];const fl=fs.readdirSync(dir).sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
for(const f of fl){const b=fs.readFileSync(path.join(dir,f));const r=await parseIbt(async(s,l)=>b.buffer.slice(b.byteOffset+s,b.byteOffset+s+l),b.length,f);
r.sample=true;r.id='sample-'+f;r.date=Date.UTC(2026,11,21,16)+out.length*1800e3;r.fileName='esimerkki-'+f;delete r.size;delete r.trace;for(const l of r.laps)delete l.ms;out.push(r);}
fs.writeFileSync('src/sample.json',JSON.stringify(out));console.log(out.length,'ajoa',fs.statSync('src/sample.json').size,'tavua');})()
