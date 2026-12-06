// Execute the actual save function against a deferred HTTP response.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync(__dirname + '/../arvix/web/static/app.js', 'utf8');
const source = app.slice(app.indexOf('async function inkSave('), app.indexOf('\nfunction inkHidden('));
let finish, payload, stored = new Map();
const first = {t:'pen', c:'#000000', w:2, p:[10,10,500]};
const note = {path:'note.md', dir:'pages', rev:'old', pages:[{bg:'grid',strokes:[first]}]};
const sandbox = {
  ink:{note, saving:false, saved:1, page:0, dirty:new Set([0])},
  clearTimeout(){}, setTimeout(){return 1},
  $(){return {textContent:''}},
  inkPng(page){return JSON.stringify(page)},
  api(url, body){ payload = body.json; return new Promise(resolve => {finish=resolve}); },
  localStorage:{setItem:(k,v)=>stored.set(k,v),removeItem:k=>stored.delete(k)},
  inkKey:p=>p, assetCache:new Map(), URL:{revokeObjectURL(){}},
  notify(){}, toast(){}, confirm(){return true}
};
vm.createContext(sandbox); vm.runInContext(source,sandbox);
(async()=>{
  const saving = sandbox.inkSave(false,true);
  note.pages[0].strokes.push({...first,p:[20,20,500]});
  finish({rev:'new',pages:payload.pages,status:{}});
  assert.equal(await saving,false,'not all current strokes were saved');
  assert.equal(payload.pages[0].strokes.length,1,'in-flight snapshot must not mutate');
  assert.equal(note.pages[0].strokes.length,2);
  assert.equal(sandbox.ink.dirty.has(0),true);
  assert.equal(JSON.parse(stored.get('note.md')).pages[0].strokes.length,2);
  const next = sandbox.inkSave(false,true);
  finish({rev:'newer',pages:payload.pages,status:{}});
  assert.equal(await next,true);
  assert.equal(sandbox.ink.dirty.size,0);
  assert.equal(stored.has('note.md'),false);
  console.log('ink save race: passed');
})().catch(err=>{console.error(err);process.exitCode=1});
