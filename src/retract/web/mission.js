"use strict";
function missionAllowed(state,name){
 const m=state.mission||{}, phase=state.phase, finance=m.finance_phase;
 if(name==="agent-gemini")return !!m.gemini?.configured;
 if(name==="verify-history")return !!m.journal?.length;
 if(name==="branch-backup"||name==="branch-enhanced")return phase==="planned";
 if(name==="promote-branch")return phase==="planned"&&!!m.branches?.find(b=>b.name==="backup-review"&&!b.parent_is_stale);
 if(name==="finance-seed"||name==="agent-demo")return !!state.phase;
 if(name==="finance-revoke")return finance==="seeded";
 if(name==="finance-compensate")return finance==="revoked"&&!m.finance_outcomes?.compensation;
 if(name==="finance-escalate")return finance==="revoked"&&!m.finance_outcomes?.escalation;
 if(name==="finance-verify")return !!m.finance;
 return false;
}
let inspectedHead=null;
function renderMission(state,busy){
 const m=state.mission||{};
 const g=m.gemini;
 $("gemini-model").textContent=g?.model||"gemini-3.8-flash";
 $("gemini-status").textContent=g?.error?"Failed · "+g.error:busy?"Operation in progress…":g?.configured?(m.agent?.provider==="gemini"?"Live challenge completed":"Key configured · not yet tested"):"Set GEMINI_API_KEY in .env and restart the studio";
 $("gemini-status").classList.toggle("blocked",!!g?.error);
 const history=m.journal||[], head=history.at(-1)?.hash||null;
 if(head!==inspectedHead){$("historical-result").textContent="Select a revision to reconstruct.";inspectedHead=head}
 const journal=$("journal");journal.replaceChildren();
 if(!history.length)element("p","No committed mutations yet.",journal);
 for(const e of history){
  const row=element("div","",journal);row.className="journal-row";
  element("span","r"+e.revision,row);element("strong",e.kind,row);element("code",e.hash.slice(0,12),row);
 }
 const select=$("history-revision"), previous=select.value;
 select.replaceChildren();
 for(let i=0;i<=history.length;i++){const opt=element("option",i===0?"0 / Genesis":i+" / "+history[i-1].kind,select);opt.value=String(i)}
 select.value=Number(previous)<=history.length?previous:String(history.length);
 if(select.value==="")select.value="0";
 select.disabled=busy||!history.length;$("inspect-history").disabled=busy||!history.length;
 const verification=$("history-verification");verification.replaceChildren();
 if(m.history_verification){line(verification,"Native replay","PASS");line(verification,"Verified head",m.history_verification.head)}
 else element("span","Full replay not verified for this revision.",verification);
 const branches=$("branches");branches.replaceChildren();
 if(!m.branches?.length)element("p","No branches yet.",branches);
 for(const branch of m.branches||[]){
  const card=element("article","",branches);card.className="branch-card";
  element("h3",branch.name,card);line(card,"Cost",branch.cost+" credits");
  line(card,"Parent",branch.parent_is_stale?"STALE":"UNCHANGED");
  line(card,"Restored",Object.entries(branch.changes).filter(([k,v])=>v.after==="VALID").map(([k])=>k).join(", ")||"None");
  line(card,"Verified proof",branch.proof_digest);
 }
 const finance=$("finance");finance.replaceChildren();
 if(!m.finance)element("p","Seed the payment sandbox to begin.",finance);
 else{
  const metrics=element("div","",finance);metrics.className="finance-metrics";
  for(const [account,amount] of Object.entries(m.finance.balances)){
   const card=element("article","",metrics);element("small",account,card);element("strong",new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(amount/100),card)
  }
  const total=Object.values(m.finance.balances).reduce((a,b)=>a+b,0);
  line(finance,"Ledger conservation",total===Object.values(m.finance.policy.opening).reduce((a,b)=>a+b,0)?"PASS":"FAIL");
  for(const item of m.finance.obligations)line(finance,item.action_id,item.status+" · "+item.reason);
  if(m.finance_outcomes?.irreversible_attempt)line(finance,"Irreversible compensation",m.finance_outcomes.irreversible_attempt);
  if(m.finance_outcomes?.history_verification)line(finance,"Native replay","PASS");
  const table=element("table","",finance);const th=element("tr","",element("thead","",table));
  ["Action","Kind","Account","Minor units"].forEach(x=>element("th",x,th));
  const tbody=element("tbody","",table);
  for(const p of m.finance.postings){const tr=element("tr","",tbody);[p.action_id,p.kind,p.account,p.delta].forEach(x=>element("td",String(x),tr))}
 }
 const agent=$("agent-result");agent.replaceChildren();
 if(!m.agent)element("p","No agent challenge executed.",agent);
 else{
  const a=m.agent;
  line(agent,"Agent",a.agent_name||"RETRACT Recovery Agent");
  line(agent,"Provider",a.provider);
  if(a.model)line(agent,"Model",a.model);
  for(const entry of a.activity||[])line(agent,"Model selection @ r"+entry.observed_revision,entry.outcome+" · "+(entry.selected_action||"none"));
  line(agent,"Original proposal",a.original_selection+" @ r"+a.original_revision);
  line(agent,"Stale action",a.stale_action);
  line(agent,"Recovery",a.recovery.status+" / "+a.recovery.cost+" credits");
  line(agent,"Fresh proposal",a.fresh_selection+" @ r"+a.fresh_revision);
  line(agent,"Fresh action",a.fresh_action);
  line(agent,"Proof digest",a.proof_digest);
  line(agent,"Verified replay head",a.history.head);
 }
}
function initMission(){
 $("inspect-history").addEventListener("click",async()=>{
  if(busy)return;
  const revision=$("history-revision").value;
  busy=true;render();
  const out=$("historical-result");out.textContent="Reconstructing native graph…";
  try{
   const result=await request("/api/history/"+encodeURIComponent(revision));
   out.replaceChildren();line(out,"Revision",result.revision);line(out,"History head",result.head);
   for(const [key,value] of Object.entries(result.statuses))line(out,key,value);
  }catch(e){out.textContent=e.message}finally{busy=false;render()}
 });
}
