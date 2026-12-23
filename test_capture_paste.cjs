// Run with node test_capture_paste.cjs. Minimal controls for testing the inline client.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
class Control {
  children=[];value='';classList={toggle(){}};
  get options(){return this.children;}
  get selectedOptions(){return [{textContent:this.value}];}
  append(...items){this.children.push(...items);}
  prepend(item){this.children.unshift(item);}
  replaceChildren(...items){this.children=items;}
  getContext(){return {};}
  cloneNode(){return Object.assign(new Control(),this);}
  addEventListener(){}
  setAttribute(){}
  removeAttribute(){}
  showModal(){this.open=true;}
  close(){this.open=false;this.onclose();}
}
const html=fs.readFileSync('data_capture_preview.html','utf8');
const controls=Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(m=>[m[1],new Control()]));
controls.scope.append(Object.assign(new Control(),{value:'1'}));
controls.scope.value='1';
const document={getElementById:id=>controls[id],createElement:()=>new Control(),
  createTextNode:s=>s,addEventListener(){}};
const context=vm.createContext({document,window:new Control(),setInterval(){}});
const run=code=>vm.runInContext(code,context);
run(html.split('<script>')[1].split('</script>')[0].replace('__CAPTURE_CATALOG__',JSON.stringify({'TEST-123':'SAMPLE ITEM'})));
const preview=(text,group='1')=>context.preview(text,group);
const selected=()=>controls.suggestions.children.filter(c=>c.children[0].children[0].checked).length;
preview('15,16,17A');
assert.equal(selected(),3);
controls.applyRows.onclick();
const notes='FL 12 Test\r\nFL 13 LINE ONE\nLINE TWO\n-\nFL14 OTHER\nFL 15 Torque seal resistance\nFL16 sample\nFL 17A Test';
preview(notes);
assert.equal(selected(),3);
assert.equal(controls.suggestions.children[1].children[1].value,'FL 13 LINE ONE\nLINE TWO\n-');
assert.match(controls.suggestions.children[3].children[2].textContent,/BOND \/ SEAL \/ TORQUE/);
controls.applyRows.onclick();
assert.equal(run('entries.length'),6);
preview(notes);
assert.equal(selected(),0);
controls.allRows.onclick();
controls.applyRows.onclick();
assert.equal(run('entries.length'),9);
preview(notes,'2');
assert.equal(selected(),0);
controls.cancelRows.onclick();
preview('PN: TEST-123\nABC-001 SHT 3 REV B\nNOMENCLATURE: EXAMPLE');
assert.equal(selected(),3);
controls.applyRows.onclick();
assert.equal(run("entries.slice(-3).map(e=>e.kind).join()"),'part,drawing,nomenclature');
assert.equal(run('entries.some(e=>e.verified)'),false);
console.log('Paste and draft checks passed');

run("routeCapture('FL 31, FL 32','1')");
assert.equal(run("entries.filter(e=>e.kind==='flag_id'&&['FL 31','31','FL 32','32'].includes(e.value)).length"),2);
run("routeCapture('FL 31 SAMPLE ONLY\\nFL 32 OTHER SAMPLE','1')");
assert.equal(run("entries.filter(e=>e.kind==='flag_definition'&&['31','32'].includes(e.flag)).length"),2);
run("routeCapture('IDENTIFIER TEST-123 IN VIEW','1')");
assert.equal(run("catalogMatches('IDENTIFIER TEST-123 IN VIEW').join()"),'TEST-123');
assert.equal(run("catalogMatches('TEST-1234').length"),0);
assert.equal(run('entries.some(e=>e.verified)'),false);
console.log('Automatic draft checks passed');
