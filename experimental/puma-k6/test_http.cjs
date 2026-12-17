// Evaluate bench with in-memory mocks. No k6 process or network.
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const script = fs.readFileSync(__dirname+'/bench.js','utf8').replace(/^import .*;$/mg,'').replace(/export /g,'');
function load(mode='smoke',path='health') {
 const calls=[],checks=[]; let response;
 const c={__ENV:{K6_MODE:mode,K6_PATH:path,K6_RATE:'1'},http:{get:(url,options)=>{calls.push({url,options});return response;}},check:(r,tests)=>checks.push(Object.values(tests).every(t=>t(r)))};
 vm.createContext(c);vm.runInContext(script,c);
 return {c,calls,checks,run:r=>{response=r;c.hit();return checks.at(-1);}};
}
let t=load();
for(const status of [0,301,400,500,503]) assert.equal(t.run({status,body:'',json:()=>({status:'ok',checks:{database:'ok',migrations:'ok'}})}),false);
assert.equal(t.run({status:200,json:()=>({status:'ok',checks:{database:'ok',migrations:'ok'}})}),true);
assert.equal(t.run({status:200,json:()=>{throw Error('bad json')}}),false);
assert.equal(t.calls[0].options.redirects,0);assert.equal(t.calls[0].options.timeout,'30s');
t=load('smoke','login');assert.equal(t.run({status:200,body:'<form><input type="password"></form>'}),true);assert.equal(t.run({status:200,body:'error'}),false);
t=load('benchmark');const summary=JSON.parse(t.c.handleSummary({metrics:{}}).stdout);assert.equal(summary.complete,false);assert.equal(summary.warmup_excluded,true);assert.equal(summary.measure['http_reqs{phase:measure}'],null);
assert.equal(vm.runInContext("options.thresholds['http_req_duration{phase:measure}'][0]",t.c),'p(95)>=0');
assert.equal(vm.runInContext("options.scenarios.measure.tags.phase",t.c),'measure');
assert.equal(vm.runInContext("options.scenarios.warmup.tags.phase",t.c),'warmup');
console.log('HTTP mocks: status, invalid JSON/body, timeout, no redirects, missing measure: OK');
// Additional RED cases: checks must influence exit status, empty summaries are not evidence.
t=load('smoke');
assert.equal(vm.runInContext("options.thresholds.checks[0]",t.c),'rate==1');
t=load('benchmark');
const emptyMetrics={};
for(const key of vm.runInContext('PHASE_METRICS',t.c)) emptyMetrics[key]={values:{}};
assert.equal(JSON.parse(t.c.handleSummary({metrics:emptyMetrics}).stdout).complete,false);
for(const key of Object.keys(emptyMetrics)) emptyMetrics[key]={values:{count:0,rate:0,'p(95)':0}};
assert.equal(JSON.parse(t.c.handleSummary({metrics:emptyMetrics}).stdout).complete,false);
console.log('Additional guards: failing checks affect thresholds; empty/zero-sample measure is inconclusive: OK');
assert.equal(vm.runInContext("options.scenarios.warmup.gracefulStop",t.c),'0s');
assert(vm.runInContext("options.summaryTrendStats.includes('p(99)')",t.c));
const metrics={checks:{values:{rate:1}}};
for(const [k,v] of Object.entries({http_req_duration:{'p(95)':1,'p(99)':2},http_reqs:{count:60},iterations:{count:60},checks:{rate:1},http_req_failed:{rate:0},dropped_iterations:{count:0}}))metrics[k+'{phase:measure}']={values:v};
const summaryFor=()=>JSON.parse(t.c.handleSummary({metrics}).stdout);
assert.equal(summaryFor().complete,true);
delete metrics['dropped_iterations{phase:measure}'];
assert.equal(summaryFor().complete,false);
assert.equal(summaryFor().drops_observed,false);
console.log('Boundary, percentiles and zero versus absent drops OK');
