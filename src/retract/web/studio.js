"use strict";
const $=id=>document.getElementById(id);
let token="",state={},busy=true;
const commands=[...document.querySelectorAll("[data-command]")];
const allowed={empty:["seed"],seeded:["seed","revoke"],revoked:["seed","plan"],planned:["seed","apply"],recovered:["seed","commit","tamper"],completed:["seed","tamper"]};
const ns="http://www.w3.org/2000/svg";
const color={VALID:"#B9F442",INVALID:"#fa8d8d",UNKNOWN:"#f0c575"};
function element(name,text,parent){const el=document.createElement(name);el.textContent=text;parent.append(el);return el}
function svgEl(name,attrs,parent){const el=document.createElementNS(ns,name);Object.entries(attrs).forEach(([key,value])=>el.setAttribute(key,value));parent.append(el);return el}
function renderDemo(){
 const p=state.phase||"empty", results=state.incident_statuses||{};
 const recovered=!!state.proof_digest&&state.verified===true;
 const blocked=state.stale_action==="BLOCKED";
 const committed=state.fresh_action==="COMMITTED";
 const main=$("demo-main");
 main.disabled=busy;
 main.textContent=p==="revoked"?"Recover affected decisions":p==="planned"?"Apply and verify recovery":p==="recovered"||p==="completed"?"Run recovery demo again":"Run recovery demo";
 let title="Preparing the incident.", message="Loading the native Relate graph.";
 if(p==="seeded"){
  title="A $100 simulated settlement is pending.";
  message="The primary approval supports three dependent decisions. Revoke it to see what RETRACT blocks.";
 }else if(committed){
  title="Fresh simulated settlement committed.";
  message="The backup justification is verified. The original authorization remains blocked.";
 }else if(recovered){
  title="Settlement authorization recovered.";
  message="The backup justification is verified. A fresh authorization can now execute.";
 }else if(blocked){
  title="Stale $100 simulated settlement blocked.";
  message="The approval was revoked before any simulated transfer.";
 }
 $("demo-title").textContent=title;
 $("demo-message").textContent=message;
 $("demo-block").textContent=blocked?"BLOCKED":p==="seeded"?"Pending":"—";
 $("demo-block").className=blocked?"result-red":"";
 $("demo-backup").textContent=state.plan?.selected?.includes("backup-review")?(recovered?"COMMITTED":"SELECTED")+" · "+state.plan.cost+" credits":"Pending";
 $("demo-backup").className=state.plan?.selected?.includes("backup-review")?"result-lime":"";
 $("demo-proof").textContent=state.proof_digest?(state.verified?"VERIFIED":"FAILED"):"Pending";
 $("demo-proof").className=state.proof_digest?(state.verified?"result-lime":"result-red"):"";
 const count=Object.values(results).filter(x=>x==="INVALID").length;
 $("demo-impact").textContent=blocked?count+" invalidated / "+Object.values(results).filter(x=>x==="VALID").length+" preserved":"Awaiting incident";
 $("native-path").textContent=state.store_path||"Not initialized";
 const path=$("incident-path");path.replaceChildren();
 const steps=state.focus_path||[];
 if(!steps.length)element("p","No native incident path loaded.",path);
 for(const [i,n] of steps.entries()){
  const card=element("article","",path);card.className="path-node";
  if(n.status==="INVALID"||n.status==="REVOKED")card.classList.add("path-invalid");
  else if(n.status==="VALID")card.classList.add("path-valid");
  element("small",i===0?"EVIDENCE":i===3?"PAYMENT DECISION":"DECISION",card);
  element("strong",n.name,card);
  element("span",n.status,card).className="path-status";
 }
 const preserved=$("demo-preserved");preserved.replaceChildren();
 if(blocked){
  element("strong","Stayed valid through the incident",preserved);
  for(const [key,status] of Object.entries(results))if(status==="VALID")element("span",key,preserved);
 }else element("span","Unrelated decisions will be tracked through the incident.",preserved);
}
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
 const invalidNodes=new Set(state.nodes.filter(n=>n.status==="INVALID").map(n=>n.id));
 const affectedGroups=new Set(state.edges.filter(e=>invalidNodes.has(e.target)&&e.source.startsWith("group:")).map(e=>e.source));
 for(const e of state.edges){const a=pos.get(e.source),b=pos.get(e.target);if(!a||!b)continue;const middle=(a.x+b.x)/2;
  const incident=(invalidNodes.has(e.source)&&affectedGroups.has(e.target))||(affectedGroups.has(e.source)&&invalidNodes.has(e.target));
  svgEl("path",{d:"M"+a.x+" "+a.y+" C"+middle+" "+a.y+" "+middle+" "+b.y+" "+b.x+" "+b.y,fill:"none",stroke:incident?"#fa8d8d":"#52525B","stroke-width":incident?3:1.3,"data-incident":incident?"true":"false"},svg)}
 for(const n of state.nodes){
  const p=pos.get(n.id),g=svgEl("g",{tabindex:0,role:"button","aria-label":n.label+" "+(n.status||"justification")},svg);
  const c=color[n.status]||"#A1A1AA";
  svgEl("rect",{x:p.x-75,y:p.y-25,width:150,height:50,rx:n.kind==="justification"?20:6,fill:"#202024",stroke:c},g);
  const name=svgEl("text",{"text-anchor":"middle","font-size":12,fill:"#F5F5F5"},g);
  const separator=n.label.indexOf(" / ");
  if(separator===-1){
   svgEl("tspan",{x:p.x,y:p.y-3},name).textContent=n.label;
  }else{
   svgEl("tspan",{x:p.x,y:p.y-12},name).textContent=n.label.slice(0,separator);
   svgEl("tspan",{x:p.x,y:p.y+2},name).textContent=n.label.slice(separator+1);
  }
  const sub=svgEl("text",{x:p.x,y:p.y+17,"text-anchor":"middle","font-size":10,fill:c},g);sub.textContent=n.status||"AND group";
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
 renderDemo();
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
$("demo-main").addEventListener("click",async()=>{
 if(busy)return;
 busy=true;$("error").textContent="";$("demo-error").textContent="";render();
 try{
  if(state.phase==="revoked"){
   state=await request("/api/command/plan",true);render();
   state=await request("/api/command/apply",true);
  }else if(state.phase==="planned"){
   state=await request("/api/command/apply",true);
  }else{
   if(state.phase!=="seeded"){state=await request("/api/command/seed",true);render()}
   state=await request("/api/command/revoke",true);
  }
 }catch(e){
  $("demo-error").textContent=e.message;
  try{state=(await request("/api/state")).state}catch(_){}
 }finally{busy=false;render()}
});
$("bench").addEventListener("click",async()=>{
 if(busy)return;busy=true;render();const out=$("bench-results");out.textContent="Running…";
 try{const data=await request("/api/bench",true);out.replaceChildren();const table=element("table","",out);const head=element("tr","",element("thead","",table));["Size","Workload","Affected","Reduction","Incremental ms","Full ms","Correct"].forEach(x=>element("th",x,head));const body=element("tbody","",table);for(const m of data.measurements){const tr=element("tr","",body);[m.size,m.workload,m.affected,(100*m.reduction).toFixed(1)+"%",(m.incremental_ns/1e6).toFixed(3),(m.full_ns/1e6).toFixed(3),m.correct?"YES":"NO"].forEach(x=>element("td",String(x),tr))}}
 catch(e){out.textContent=e.message}finally{busy=false;render()}
});
initMission();
render();
request("/api/state").then(data=>{token=data.token;state=data.state;busy=false;render()}).catch(e=>{$("error").textContent=e.message;render()});
