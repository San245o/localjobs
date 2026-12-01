// Pure frontend contracts in Node. Live browser checks are separate.
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
function app() {
  const elements = new Map();
  const element = s => {
    if (!elements.has(s)) elements.set(s, {value:'',hidden:false,textContent:'',innerHTML:'',addEventListener(){},classList:{toggle(){}},setAttribute(){}});
    return elements.get(s);
  };
  const storage = new Map();
  const ctx = vm.createContext({console,URL,Blob,Intl,Date,setTimeout,clearTimeout,
    document:{querySelector:element,querySelectorAll:()=>[],addEventListener(){}},
    window:{addEventListener(){}},
    localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
  });
  const source = fs.readFileSync(path.join(__dirname,'../docs/app.js'),'utf8').replace(/init\(\);\s*$/, '');
  vm.runInContext(source,ctx);
  return {run:s=>vm.runInContext(s,ctx),element};
}
test('renders untrusted strings as text and blocks script URLs',()=>{
  const a=app();assert.equal(a.run(`esc('<script>')`),'&lt;script&gt;');
  assert.equal(a.run(`safeURL('javascript:alert(1)')`),'#');
  assert.equal(a.run(`safeURL('https://example.com/job')`),'https://example.com/job');
});
test('discovery date rolls over at India midnight',()=>{
  const a=app();assert.equal(a.run(`dayOf('2026-11-28T18:29:59Z')`),'2026-11-28');
  assert.equal(a.run(`dayOf('2026-11-28T18:30:00Z')`),'2026-11-29');
});
test('progress survives storage and import rejects foreign keys',()=>{
  const a=app();a.run(`progress={'12345678901234567890':{saved:true,applied:true,notes:'Resume A',appliedDate:'2026-11-28'}};persist();progress={};readProgress();`);
  assert.equal(a.run(`progress['12345678901234567890'].notes`),'Resume A');
  assert.equal(a.run(`Object.keys(validateProgress({'__proto__':{},bad:{applied:true}})).length`),0);
});
test('default open excludes closed/stale; applied keeps historical roles',()=>{
  const a=app();a.run(`jobs=[{id:'1',company:'A',title:'Intern',level:'Internship',status:'closed',last_seen:'2020-01-01',first_seen:'2020-01-01'}];progress={'1':{applied:true}}`);
  assert.equal(a.run('filteredJobs().length'),0);
  a.run(`view='applied'`);assert.equal(a.run('filteredJobs().length'),1);
});
test('filters compose without duplicating jobs',()=>{
  const a=app();a.run(`jobs=[{id:'1',company:'A',title:'Software Intern',level:'Internship',status:'open',last_seen:new Date().toISOString(),first_seen:new Date().toISOString(),emails:[{address:'jobs@example.com'}]},{id:'2',company:'B',title:'Marketing Intern',level:'Internship',status:'open',last_seen:new Date().toISOString(),first_seen:new Date().toISOString(),emails:[]}];filters=new Set(['open','tech','email']);`);
  assert.equal(a.run('filteredJobs().length'),1);
  a.element('#search').value='no match';assert.equal(a.run('filteredJobs().length'),0);
});
test('CSV neutralizes spreadsheet formulas and escapes quoted notes',()=>{
  const a=app();a.run(`filtered=[{id:'1',company:'=HYPERLINK("bad")',title:'Intern'}];progress={'1':{notes:'a "quote"'}};download=(n,c)=>globalThis.csv=c;exportList();`);
  const csv=a.run('csv');assert.ok(csv.includes(`"'=HYPERLINK(""bad"")"`));assert.ok(csv.includes('"a ""quote"""'));
});

test('default freshness requires a recent employer date, not a recent discovery date',()=>{
  const a=app();a.run(`jobs=[
    {id:'old',company:'A',title:'Intern',level:'Internship',status:'open',last_seen:new Date().toISOString(),first_seen:new Date().toISOString(),posted_at:'2020-01-01'},
    {id:'unknown',company:'B',title:'Intern',level:'Internship',status:'open',last_seen:new Date().toISOString(),first_seen:new Date().toISOString(),posted_at:null},
    {id:'recent',company:'C',title:'Intern',level:'Internship',status:'open',last_seen:new Date().toISOString(),first_seen:'2020-01-01',posted_at:new Date().toISOString()}
  ]`);
  assert.equal(a.run('filteredJobs().length'),1);
  assert.equal(a.run('filteredJobs()[0].id'),'recent');
  assert.equal(a.run('fresh(jobs[0])'),false);
  assert.equal(a.run('fresh(jobs[1])'),false);
  a.run(`filters.delete('recent')`);assert.equal(a.run('filteredJobs().length'),3);
});

test('stale community snapshot does not become fresh through local rediscovery',()=>{
  const a=app();
  assert.equal(a.run(`stale({verification:'community snapshot',last_seen:new Date().toISOString(),upstream_source:{observed_at:'2020-01-01'}})`),true);
});

test('startup project filter excludes generic organizations and old repositories',()=>{
  const a=app();a.element('#oss-project').value='product';
  a.run(`oss={repositories:[
    {full_name:'acme/tool',startup_project:true,last_push:new Date().toISOString(),checked_at:new Date().toISOString()},
    {full_name:'community/tool',last_push:new Date().toISOString(),checked_at:new Date().toISOString()},
    {full_name:'old/tool',startup_project:true,last_push:'2020-01-01',checked_at:new Date().toISOString()}
  ]}`);
  assert.equal(a.run('ossRows().length'),1);
  assert.equal(a.run('ossRows()[0].full_name'),'acme/tool');
  a.element('#oss-project').value='';assert.equal(a.run('ossRows().length'),2);
});

test('OSS filters show current beginner issue leads only',()=>{
  const a=app();a.run("oss={repositories:[{full_name:'acme/test',organization:'acme',language:'Python',india_verified:true,bengaluru:true,checked_at:new Date().toISOString(),last_push:new Date().toISOString(),issues_checked_at:new Date().toISOString(),issues:[{beginner:true,title:'Fix docs',labels:[],updated_at:new Date().toISOString()}]}]}");
  a.element('#oss-kind').value='beginner';a.element('#oss-location').value='bengaluru';
  assert.equal(a.run('ossRows().length'),1);
  a.element('#oss-language').value='Rust';assert.equal(a.run('ossRows().length'),0);
  a.element('#oss-language').value='';a.run("oss.repositories[0].issues_checked_at='2020-01-01'");
  assert.equal(a.run('ossRows().length'),0);
});


test('an old issue stays hidden even when its repository snapshot is fresh',()=>{
  const a=app();
  assert.equal(a.run(`currentIssues({issues_checked_at:new Date().toISOString(),issues:[{updated_at:'2020-01-01'}]}).length`),0);
});

test('found today and employer-posted today are separate facts',()=>{
  const a=app();a.run(`jobs=[{id:'discovered',company:'A',title:'Intern',level:'Internship',status:'open',last_seen:new Date().toISOString(),first_seen:new Date().toISOString(),posted_at:'2020-01-01'}];view='found'`);
  assert.equal(a.run('foundToday(jobs[0])'),true);
  assert.equal(a.run('fresh(jobs[0])'),false);
  assert.equal(a.run('filteredJobs().length'),1);
  a.run(`view='new'`);assert.equal(a.run('filteredJobs().length'),0);
});
