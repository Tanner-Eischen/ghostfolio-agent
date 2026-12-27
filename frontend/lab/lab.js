'use strict';
const $=id=>document.getElementById(id);
const records=JSON.parse($('records').textContent);
function add(parent,tag,text,style){
  const e=document.createElement(tag);
  e.textContent=text;
  if(style)e.className=style;
  parent.append(e);
  return e;
}
function showStage(stages,index){
  const [label,heading,description,field]=stages[index];
  [...$('steps').children].forEach((node,i)=>node.setAttribute('aria-pressed',String(i===index)));
  const target=$('stage');
  target.replaceChildren();
  add(target,'h3',heading||label);
  add(target,'p',description);
  if(field)add(target,'div',field,'claim');
}
function trace(item){
  $('query').textContent=item.query;
  $('previous').textContent=item.context.length?'Previous question · '+item.context.join(' / '):'';
  const recovery=item.id==='followup-4';
  const stages=[
    ['Question','User request',item.query,item.context[0]?'Earlier · '+item.context[0]:null],
    ['Draft',item.draft_ok?'Supported model draft':'Proposed answer',item.draft],
    ['Check',item.draft_ok?'Draft accepted':'Draft withheld',item.reason],
    ['Answer',item.verified?'Final checks passed':'Could not verify',item.final],
    ['History',item.history?'Saved and restored':'History mismatch','The test read the session back and compared both the displayed answer and its verification decision.']
  ];
  if(item.tools.length)stages.splice(recovery?3:1,0,['Lookup',recovery?'A fresh lookup by the app':'Tool evidence',item.tools.map(t=>t.name).join(', '),item.field+' → '+item.observed]);
  else stages.splice(1,0,['Scope','No account selected','Portfolio tools and previous balances were withheld for this turn.']);
  $('steps').replaceChildren();
  stages.forEach(([title],i)=>{
    const button=add($('steps'),'button',title);
    button.type='button';
    const n=document.createElement('span');n.textContent='0'+(i+1);button.prepend(n);
    button.onclick=()=>showStage(stages,i);
  });
  showStage(stages,stages.findIndex(s=>s[0]==='Check'));
  $('draft').textContent=item.draft;
  $('final').textContent=item.final;
  $('stats').replaceChildren();
  for(const [n,label] of [[item.seconds.toFixed(2)+' s','conversation'],[item.usage.length,'model calls'],[item.usage.reduce((s,c)=>s+c.total_tokens,0).toLocaleString('en-US'),'tokens'],['$0','provider charges']]){
    const st=add($('stats'),'span','');add(st,'strong',String(n));st.append(label);
  }
  $('usage').textContent=JSON.stringify({model:item.model,calls:item.usage},null,2);
  $('evidence').textContent=JSON.stringify({calls:item.tools,results:item.outputs},null,2);
  $('provenance').textContent='RC3 · '+item.id+' · Repeat 1. Stage order reconstructed from the recorded events. Time and tokens cover the whole conversation.';
}
records.traces.forEach((r,i)=>$('example').add(new Option(r.title,String(i))));
$('example').onchange=()=>trace(records.traces[Number($('example').value)]);
trace(records.traces[0]);

const modes=[
  ['alone','Model alone','A separate call with the question and no portfolio or tools. This measures what the model does without access to the data.'],
  ['tools','Tools available','Raw response with access to tools except on ambiguous account requests. Models can skip a lookup. A JSON submission is shown as generated.'],
  ['verified','Verification only','The same draft after the first gate, before any repair. Rejections are withheld. The grader scores the proposed facts, before the app adds gap labels.'],
  ['full','Final answer','What the user saw after verification, formatting and any recovery. Open the evidence to inspect individual calls.']
];
let mode='full';
function metric(label,n){return n+' '+label}
function fillCompare(){
  const group=records.comparison[$('panelGroup').value];
  const task=group.cases[Number($('task').value)];
  $('prompt').textContent=task.query;
  $('topic').textContent=($('panelGroup').value==='recheck'?'RC4 after fix · ':'RC4 study · ')+task.id+' / '+task.topic;
  $('expected').textContent=JSON.stringify(task.key,null,2)+'\n\n'+(task.review||'Fixed automatic key. No human grade for this question.');
  $('answers').replaceChildren();
  $('totals').replaceChildren();
  $('viewNote').textContent=modes.find(m=>m[0]===mode)[2];
  [...$('views').children].forEach(b=>b.setAttribute('aria-pressed',String(b.value===mode)));
  $('groupTotal').textContent=modes.find(m=>m[0]===mode)[1]+' · '+group.cases.length+' questions per model';
  $('scoreNote').textContent=mode==='alone'?'Cost and time cover the independent baseline calls.':'The draft, verification and final views share one model run. Time and tokens below cover the complete app request, including verification.';
  for(const item of task.models){
    const box=add($('answers'),'article','','panel');
    add(box,'h3',item.name);
    const state=item.grades[mode];
    add(box,'div',state==='unsupported'?'flagged':state,'status '+state);
    const fallback=state==='error'?'Request failed. This attempt stays in the denominator.':state==='withheld'?'Draft withheld by the app.':'No answer submitted.';
    add(box,'p',item[mode].trim()||fallback,'answer');
    const detail=add(box,'details','');
    add(detail,'summary',mode==='alone'?'Call receipt':'Evidence and timing');
    const audit=mode==='alone'?item.baseline:{format:item.format,fields:item.refs,saved:item.restored,error:item.error,inputs:item.toolsUsed,outputs:item.evidence,execution:item.trace,usage:item.usage};
    add(detail,'pre',JSON.stringify(audit,null,2));
    const scores=group.totals.models['koboldcpp/'+item.name][mode];
    const summary=add($('totals'),'article','','panel');
    add(summary,'h3',item.name);
    add(summary,'div',scores.pass+' / '+scores.attempts+' passed','count');
    const bar=add(summary,'div','','track');
    add(bar,'i','').style.width=(scores.pass/scores.attempts*100)+'%';
    add(summary,'p',['unsupported','incomplete','withheld','error'].filter(k=>scores[k]).map(k=>metric(k==='error'?(scores[k]===1?'failed request':'failed requests'):k==='unsupported'?'flagged':k,scores[k])).join(' · ')||'Every answer matched the key.');
    const time=group.totals.models['koboldcpp/'+item.name][mode==='alone'?'alone':'full'];
    add(summary,'p',time.median_seconds==null?'No timing reported':time.median_seconds+' s median · '+time.p95_seconds+' s p95','note');
    add(summary,'small',scores.tokens.toLocaleString('en-US')+' reported tokens · $0 charged');
  }
}
function fillTasks(){
  const group=records.comparison[$('panelGroup').value];
  $('task').replaceChildren();
  group.cases.forEach((item,i)=>$('task').add(new Option(item.id+' · '+item.query,String(i))));
  $('task').value=String(Math.max(0,group.cases.findIndex(t=>t.id==='split'||t.id==='partial'||t.id==='total')));
  fillCompare();
}
for(const [key,name] of modes){
  const button=add($('views'),'button',name);
  button.value=key;button.type='button';button.onclick=()=>{mode=key;fillCompare()};
}
$('panelGroup').onchange=fillTasks;
$('task').onchange=fillCompare;
function display(compare){
  $('compare').hidden=!compare;
  $('execution').hidden=compare;
  $('showTrace').setAttribute('aria-pressed',String(!compare));
  $('showCompare').setAttribute('aria-pressed',String(compare));
}
$('showCompare').onclick=()=>{display(true);history.replaceState(null,'','#models')};
$('showTrace').onclick=()=>{display(false);history.replaceState(null,'','#trace')};
fillTasks();
display(location.hash==='#models');
