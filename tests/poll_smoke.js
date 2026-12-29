const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const elements = {};
function element() { return {value:'', textContent:'', disabled:false, children:[], addEventListener(){}, setAttribute(){}, append(...x){this.children.push(...x)}, replaceChildren(...x){this.children=x}}; }
for (const id of ['runs','graph','report','status','refresh']) elements[id] = element();
let timer, phase = 0, graphLoads = 0;
const jobs = [{state:'idle'}, {state:'running'}, {state:'completed',run_id:'run1',devices:[]}];
const context = {
  document: {querySelector(s){return elements[s.slice(1)]}, createElement(){return element()}, createElementNS(){return element()}},
  Option: function(label,value){this.label=label;this.value=value},
  fetch: async url => ({ok:true,status:200,json:async()=>{
    if(url === '/api/runs') return phase < 2 ? [] : [{id:'run1'}];
    if(url === '/api/collect/status') return jobs[phase];
    if(url.includes('/graph')) { graphLoads++; return {nodes:[],edges:[]}; }
    throw Error(url);
  }}),
  setTimeout(fn){timer=fn;return 1}, clearTimeout(){timer=null}, window:{confirm(){return false}}, console
};
vm.runInNewContext(fs.readFileSync('app/static/graph.js','utf8'),context);
const flush = () => new Promise(resolve => setImmediate(resolve));
(async()=>{
  await flush(); assert(timer, 'idle must schedule next poll');
  phase=1; timer(); await flush(); assert(elements.refresh.disabled); assert(timer);
  phase=2; timer(); await flush(); assert(!elements.refresh.disabled); assert.equal(graphLoads,1); assert(timer);
  timer(); await flush(); assert.equal(graphLoads,1, 'unchanged completion must not reload'); assert(timer);
  console.log('idle -> running -> completed polling passed');
})().catch(err=>{console.error(err);process.exitCode=1});
