"use strict";
const $=id=>document.getElementById(id);
let token="",state={},busy=true;
const commands=[...document.querySelectorAll("[data-command]")];
const allowed={empty:["seed"],seeded:["seed","revoke"],revoked:["seed","plan"],planned:["seed","apply"],recovered:["seed","commit","tamper"],completed:["seed","tamper"]};
const ns="http://www.w3.org/2000/svg";
const color={VALID:"#B9F442",INVALID:"#fa8d8d",UNKNOWN:"#f0c575"};
function element(name,text,parent){const el=document.createElement(name);el.textContent=text;parent.append(el);return el}
function svgEl(name,attrs,parent){const el=document.createElementNS(ns,name);Object.entries(attrs).forEach(([key,value])=>el.setAttribute(key,value));parent.append(el);return el}
function renderGraph(){
 const target=$("graph");target.replaceChildren();
 if(!state.nodes?.length){element("p","Seed the sandbox to begin.",target);return}
 const levels=new Map(state.nodes.map(n=>[n.id,0]));
 for(let i=0;i<state.nodes.length;i++){
  let changed=false;
  for(const e of state.edges){const next=levels.get(e.source)+1;if(next>levels.get(e.target)){levels.set(e.target,next);changed=true}}
  if(!changed)break;
 }
 const columns=new Map();for(const n of state.nodes){const l=levels.get(n.id);if(!columns.has(l))columns.set(l,[]);columns.get(l).push(n)}
 const width=Math.max(680,columns.size*175),height=Math.max(330,...[...columns.values()].map(v=>v.length*66+28));
 const svg=svgEl("svg",{viewBox:"0 0 "+width+" "+height,role:"group","aria-label":"Causal dependency graph"},target);
 const pos=new Map();
 for(const [l,nodes] of columns){nodes.forEach((n,i)=>pos.set(n.id,{x:85+l*(width-170)/Math.max(1,columns.size-1),y:(i+1)*height/(nodes.length+1)}))}
 for(const e of state.edges){const a=pos.get(e.source),b=pos.get(e.target);if(!a||!b)continue;const middle=(a.x+b.x)/2;svgEl("path",{d:"M"+a.x+" "+a.y+" C"+middle+" "+a.y+" "+middle+" "+b.y+" "+b.x+" "+b.y,fill:"none",stroke:"#52525B","stroke-width":1.3},svg)}
 for(const n of state.nodes){
  const p=pos.get(n.id),g=svgEl("g",{tabindex:0,role:"button","aria-label":n.label+" "+(n.status||"justification")},svg);
  const c=color[n.status]||"#A1A1AA";
  svgEl("rect",{x:p.x-69,y:p.y-19,width:138,height:38,rx:n.kind==="justification"?18:6,fill:"#202024",stroke:c},g);
  const t=svgEl("text",{x:p.x,y:p.y-2,"text-anchor":"middle","font-size":10,fill:"#F5F5F5"},g);t.textContent=n.label.length>25?n.label.slice(0,24)+"…":n.label;
  const sub=svgEl("text",{x:p.x,y:p.y+12,"text-anchor":"middle","font-size":8,fill:c},g);sub.textContent=n.status||"AND group";
  const inspect=()=>{$("selection").textContent=n.label+" · "+(n.status||"AND justification")+" · requires: "+state.edges.filter(e=>e.target===n.id).map(e=>state.nodes.find(x=>x.id===e.source)?.label||e.source).join(", ")};
  g.addEventListener("click",inspect);g.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();inspect()}});
 }
}
function line(parent,label,value){const row=element("div","",parent);row.className="line";element("b",label+": ",row);element("span",String(value),row)}
function render(){
 $("phase").textContent=state.phase?.toUpperCase()||"EMPTY";
 $("revision").textContent=state.revision??"—";
 const vals=Object.values(state.statuses||{});
 $("valid").textContent=vals.length?vals.filter(v=>v==="VALID").length:"—";
 $("invalid").textContent=vals.length?vals.filter(v=>v!=="VALID").length:"—";
 $("stale").textContent=state.stale_action||"—";
 $("stale").classList.toggle("blocked",state.stale_action==="BLOCKED");
 $("invalid").classList.toggle("blocked",vals.some(v=>v!=="VALID"));
 commands.forEach(b=>b.disabled=busy||!((allowed[state.phase]||[]).includes(b.dataset.command)||missionAllowed(state,b.dataset.command)));
 $("bench").disabled=busy;
 $("download").hidden=!state.proof_digest;
 renderGraph();
 const r=$("recovery");r.replaceChildren();
 if(!state.plan)element("p","No recovery plan yet.",r);
 else{
  line(r,"Solver",state.plan.status);line(r,"Cost",state.plan.cost??"No solution");line(r,"Combinations explored",state.plan.explored);line(r,"Selected",state.plan.selected.join(", "));
  for(const o of state.catalog||[])line(r,o.id,o.cost+" credits");
  line(r,"Affected at incident",(state.affected||[]).join(", "));
  if(state.proof_digest){line(r,"Independent verification",state.verified?"PASS":"FAIL");line(r,"Proof digest",state.proof_digest)}
  if(state.tampered_verified!==null&&state.tampered_verified!==undefined)line(r,"Tamper challenge",state.tampered_verified?"UNEXPECTED ACCEPT":"REJECTED");
  if(state.fresh_action)line(r,"Fresh action",state.fresh_action);
 }
 const log=$("events");log.replaceChildren();for(const e of state.events||[])element("li","r"+e.revision+" · "+e.message,log);
 renderMission(state,busy);
}
async function request(path,post=false){
 const response=await fetch(path,post?{method:"POST",headers:{"X-Retract-Token":token}}:{});
 const data=await response.json();if(!response.ok)throw new Error(data.error||"Request failed");return data;
}
async function command(name){
 if(busy)return;busy=true;$("error").textContent="";render();
 try{state=await request("/api/command/"+name,true)}
 catch(e){$("error").textContent=e.message;try{state=(await request("/api/state")).state}catch(_){}}
 finally{busy=false;render()}
}
commands.forEach(b=>b.addEventListener("click",()=>command(b.dataset.command)));
$("bench").addEventListener("click",async()=>{
 if(busy)return;busy=true;render();const out=$("bench-results");out.textContent="Running…";
 try{const data=await request("/api/bench",true);out.replaceChildren();const table=element("table","",out);const head=element("tr","",element("thead","",table));["Size","Workload","Affected","Reduction","Incremental ms","Full ms","Correct"].forEach(x=>element("th",x,head));const body=element("tbody","",table);for(const m of data.measurements){const tr=element("tr","",body);[m.size,m.workload,m.affected,(100*m.reduction).toFixed(1)+"%",(m.incremental_ns/1e6).toFixed(3),(m.full_ns/1e6).toFixed(3),m.correct?"YES":"NO"].forEach(x=>element("td",String(x),tr))}}
 catch(e){out.textContent=e.message}finally{busy=false;render()}
});
initMission();
render();
request("/api/state").then(data=>{token=data.token;state=data.state;busy=false;render()}).catch(e=>{$("error").textContent=e.message;render()});
