import React, {useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

const API = '/api';
let demoToken = sessionStorage.getItem('repairflow-demo-token') || '';
let publicToken = sessionStorage.getItem('repairflow-public-session') || '';
const accessHeaders = () => publicToken ? {'X-Public-Session':publicToken} : demoToken ? {'X-Demo-Token':demoToken} : {};
function lockWorkspace() {
  sessionStorage.removeItem('repairflow-demo-token'); sessionStorage.removeItem('repairflow-public-session');
  demoToken=''; publicToken=''; location.reload();
}
const links = [
  ['Overview','grid'], ['Call simulator','phone'], ['Agent workflow','flow'],
  ['Technician schedule','calendar'], ['Human review','person'], ['Test scenarios','check'], ['Database evidence','database']
];
const paths = {
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  phone:'M6 3l4 5-3 3c2 3 3 4 6 6l3-3 5 4c-1 3-3 4-5 3C9 18 5 14 3 8 2 6 3 4 6 3z',
  flow:'M9 3h6v5H9z M3 16h6v5H3z M15 16h6v5h-6z M12 8v4 M6 16v-4h12v4',
  calendar:'M3 6h18v15H3z M7 3v6 M17 3v6 M3 11h18',
  person:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M4 21c0-5 4-7 8-7s8 2 8 7',
  check:'M4 12l5 5L20 6 M4 4h9',
  database:'M4 6c0-4 16-4 16 0s-16 4-16 0z M4 6v12c0 4 16 4 16 0V6 M4 12c0 4 16 4 16 0'
};
function Icon({name, size=20}) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>; }
async function request(path, body) {
  const response = await fetch(API+path, body === undefined ? {headers:accessHeaders()} : {
    method:'POST', headers:{'Content-Type':'application/json',...accessHeaders()}, body:JSON.stringify(body)
  });
  if (!response.ok) { const err = await response.json().catch(()=>({})); throw new Error(typeof err.detail === 'string' ? err.detail : 'Request failed ('+response.status+')'); }
  return response.json();
}
async function streamCall(body, onStage) {
  const response = await fetch(API+'/calls/stream', {method:'POST',headers:{'Content-Type':'application/json',...accessHeaders()},body:JSON.stringify(body)});
  if (!response.ok || !response.body) throw new Error('Unable to start the workflow.');
  const reader=response.body.getReader(), decoder=new TextDecoder();
  let buffer='', result=null;
  while (true) {
    const {value,done}=await reader.read();
    buffer+=decoder.decode(value,{stream:!done});
    const blocks=buffer.split('\n\n'); buffer=blocks.pop();
    for (const block of blocks) {
      const lines=block.split('\n'), kind=lines.find(l=>l.startsWith('event: '))?.slice(7);
      const data=lines.find(l=>l.startsWith('data: '));
      if(!data) continue;
      const parsed=JSON.parse(data.slice(6));
      if(kind==='stage') onStage(parsed.stage);
      if(kind==='result') result=parsed;
      if(kind==='error') throw new Error(parsed.message);
    }
    if(done) break;
  }
  if(!result) throw new Error('The workflow connection ended before a result arrived.');
  return result;
}
const time = value => new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',hour:'numeric',minute:'2-digit'}).format(new Date(value));
const scheduleDate = value => value ? new Intl.DateTimeFormat('en-IN',{
  timeZone:'Asia/Kolkata',weekday:'short',day:'numeric',month:'short',year:'numeric'
}).format(new Date(value)) : 'Demo schedule';
const samples = ['7','no answer','Actually, I will not be home','Come sometime after lunch, maybe','Please reschedule to 9 AM','There is a burning smell from the appliance','How much will the repair cost?','Do not call me again','What is the inspection fee?','मुझे दोपहर 3 बजे चाहिए'];
function Pill({children}) { const s=String(children); return <span className={'pill '+(['human_review','urgent','reschedule_needed'].includes(s)?'amber':['blocked','cancelled','opt_out'].includes(s)?'mutedpill':'')}>{s.replaceAll('_',' ')}</span>; }
function Panel({title, sub, children, action}) {return <section className="panel"><div className="panelhead"><div><h2>{title}</h2>{sub&&<p>{sub}</p>}</div>{action}</div>{children}</section>;}
function App() {
  const [page,setPage]=useState('Overview'), [data,setData]=useState(null), [schedule,setSchedule]=useState([]), [reviews,setReviews]=useState([]);
  const [error,setError]=useState(''), [visit,setVisit]=useState('v1'), [text,setText]=useState(''), [history,setHistory]=useState([]);
  const [busy,setBusy]=useState(false), [cases,setCases]=useState(null), [evidence,setEvidence]=useState(null), [resolution,setResolution]=useState({});
  const [liveStages,setLiveStages]=useState([]), [streaming,setStreaming]=useState(false);
  const [pendingRequest,setPendingRequest]=useState(null);
  const refreshState=useRef({last:0,pending:null});
  async function refresh(force=false) {
    const state=refreshState.current;
    if(state.pending) {await state.pending;if(!force) return;}
    state.pending=(async()=>{
      try { const [a,b,c]=await Promise.all([request('/overview'),request('/schedule'),request('/reviews')]); setData(a);setSchedule(b);setReviews(c);setError(old=>old.endsWith('Check the backend and PostgreSQL services.')?'':old);state.last=Date.now(); }
      catch(e){setError(e.message+' · Check the backend and PostgreSQL services.');}
    })();
    try {await state.pending;} finally {state.pending=null;}
  }
  useEffect(()=>{
    refresh();
    const onReturn=()=>{if(document.visibilityState==='visible' && Date.now()-refreshState.current.last>60000) refresh();};
    window.addEventListener('focus',onReturn);document.addEventListener('visibilitychange',onReturn);
    return ()=>{window.removeEventListener('focus',onReturn);document.removeEventListener('visibilitychange',onReturn);};
  },[]);
  async function send(value=text) {
    if (!value.trim() || busy) return;
    await runCall({visit_id:visit,text:value,event_id:crypto.randomUUID()});
  }
  async function runCall(payload) {
    setBusy(true);setStreaming(true);setError('');setLiveStages([]);
    try {const r=await streamCall(payload,stage=>setLiveStages(s=>[...s,stage]));setHistory(h=>[r,...h]);setPendingRequest(null);setText('');await refresh(true);}
    catch(e){setPendingRequest(payload);setError(e.message);} finally{setBusy(false);setStreaming(false);}
  }
  async function runTests() {setBusy(true);try{setCases(await request('/scenarios',{}));setError('');}catch(e){setError(e.message);}finally{setBusy(false);}}
  async function loadEvidence(){try{setEvidence(await request('/evidence'));setError('');}catch(e){setError(e.message);}}
  async function resolve(id) {
    const r=resolution[id]||{};
    if(!r.note?.trim()) {setError('Enter a resolution note first.');return;}
    setBusy(true);
    try {const out=await request('/reviews/'+encodeURIComponent(id)+'/resolve',{action:r.action||'close',note:r.note,event_id:crypto.randomUUID()});setHistory(h=>[out,...h]);await refresh(true);}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  const latest=history[0];
  const navigate=p=>{setPage(p);setError('');if(p==='Database evidence')loadEvidence();};
  const scheduleTable=<div className="techgrid">{(data?.technicians||[]).map(t=><div className="techcard" key={t.id}>
    <div className="techname"><span className="avatar">{t.name.split(' ').map(x=>x[0]).join('')}</span><div><b>{t.name}</b><small>Technician {t.id.toUpperCase()}</small></div></div>
    {schedule.filter(s=>s.technician===t.name).map(s=><div className="slot" key={s.visit_id}><span>{time(s.starts_at)}</span><div><b>{s.customer}</b><small>{s.visit_id}</small></div><Pill>{s.status}</Pill></div>)}
  </div>)}</div>;
  const timeline=streaming?<><div className="timeline">{liveStages.map((s,i)=><div className="stage" key={i}><span>{i+1}</span><div><b>{s.replaceAll('_',' ')}</b><small>Completed</small></div></div>)}<div className="stage"><span>…</span><div><b>Processing</b><small>Request in progress</small></div></div></div></>:latest?<><div className="timeline">{latest.stages.map((s,i)=><div className="stage" key={i}><span>{i+1}</span><div><b>{s.replaceAll('_',' ')}</b><small>Completed</small></div></div>)}</div>
    <div className="decision"><Pill>{latest.next_step}</Pill><p>{latest.reason}</p></div></>:<p className="empty">Run a simulated response to see the agent stages.</p>;
  return <div className="shell"><aside><div className="brand"><span className="brandmark">R</span><div><strong>RepairFlow</strong><small>AI WORKSPACE</small></div></div>
    <div className="navlabel">WORKSPACE</div><nav>{links.map(([label,icon])=><button key={label} className={page===label?'active':''} onClick={()=>navigate(label)}><Icon name={icon}/>{label}</button>)}</nav>
    <div className="asidefoot"><span className="online"/> Local simulation<small>Synthetic data only</small></div></aside>
    <main><div className="topbar"><span>Workspace / <b>{page}</b></span><div className="topactions"><span className="date">{scheduleDate(schedule[0]?.starts_at)}</span>{(demoToken||publicToken)&&<button className="secondary" onClick={async()=>{if(publicToken){try{await request('/public/close',{});}catch{}}lockWorkspace();}}>Lock workspace</button>}</div></div>
    <div className="content"><div className="heading"><div className="eyebrow">SHRAMII · REPAIR OPERATIONS</div><h1>{page}</h1>
    <p>{({'Overview':'Scheduled visits and technician workload at a glance.','Call simulator':'Simulate a customer response and inspect the decision.','Agent workflow':'Inspect the stages and structured output from your latest run.','Technician schedule':'Live assignments and waiting-list status.','Human review':'Resolve requests that need a person to make the decision.','Test scenarios':'Run the eight assignment cases against isolated database schemas.','Database evidence':'Inspect the live PostgreSQL query and MongoDB documents.'})[page]}</p></div>
    {error&&<div className="error" role="alert">{error} {pendingRequest&&<button className="secondary" disabled={busy} onClick={()=>runCall(pendingRequest)}>Retry same event</button>}</div>}
    {page==='Overview'&&<>
      <div className="metrics">{[['Scheduled visits',data?.visits,'calendar'],['Technicians',data?.technicians.length,'person'],['Waiting customers',data?.waiting.filter(w=>w.status==='waiting').length,'flow'],['Human review',data?.reviews,'check']].map(([label,n,icon])=><div className="metric" key={label}><div className="metricicon"><Icon name={icon}/></div><strong>{n??'—'}</strong><small>{label}</small></div>)}</div>
      <Panel title="Visit status" sub="Current records in PostgreSQL">{data?.status_counts.map(x=><div className="statusrow" key={x.status}><Pill>{x.status}</Pill><b>{x.count}</b></div>)}</Panel>
      <Panel title="Technician schedule" sub="Assignments by technician" action={<button className="secondary" onClick={()=>navigate('Technician schedule')}>View schedule →</button>}>{scheduleTable}</Panel>
      <Panel title="Start a simulation" sub="Choose a customer and send a keypad or text response." action={<button className="primary" onClick={()=>navigate('Call simulator')}>Open simulator →</button>}/></>}
    {page==='Call simulator'&&<><Panel title="Customer response" sub="Press a key or enter a Hindi or English message.">
      <label>Visit / customer<select value={visit} onChange={e=>setVisit(e.target.value)}>{data?.customers.map(c=><option value={c.visit_id} key={c.visit_id}>{c.name} · {c.visit_id} · {c.status}{c.opted_out?' · opted out':''}</option>)}</select></label>
      <div className="keypad">{[['1','Confirm'],['2','Cancel'],['3','Reschedule'],['7','Invalid key'],['no answer','No answer']].map(([key,label])=><button disabled={busy} key={key} onClick={()=>send(key)}><b>{key==='no answer'?'—':key}</b><small>{label}</small></button>)}</div>
      <form onSubmit={e=>{e.preventDefault();send();}}><label>Free-text response<textarea value={text} onChange={e=>setText(e.target.value)} placeholder="Problem: fridge cooling poorly, landmark: City Mall, 2 PM"/></label><button className="primary" disabled={busy}>Send response</button></form>
      <div className="samples"><small>QUICK EXAMPLES</small>{samples.map(s=><button key={s} onClick={()=>setText(s)}>{s}</button>)}</div></Panel>
      <Panel title="Latest decision">{timeline}{latest&&<p>{latest.message}</p>}</Panel></>}
    {page==='Agent workflow'&&<><Panel title="Execution timeline" action={<button className="secondary" onClick={()=>navigate('Call simulator')}>Simulate call</button>}>{timeline}</Panel>
      <Panel title="Structured JSON"><pre>{latest?JSON.stringify(latest.details,null,2):'No run yet.'}</pre></Panel>
      {latest&&<Panel title="Run history">{history.map(h=><div className="statusrow" key={h.event_id}><span>{h.visit_id} · {h.reason}</span><Pill>{h.next_step}</Pill></div>)}</Panel>}</>}
    {page==='Technician schedule'&&<><Panel title="Technician schedule" sub="Changes appear after each committed decision.">{scheduleTable}</Panel>
      <Panel title="Waiting list">{data?.waiting.map(w=><div className="statusrow" key={w.id}><span>{w.priority}. {w.name}</span><Pill>{w.status}</Pill></div>)}</Panel></>}
    {page==='Human review'&&<Panel title="Open reviews" sub="Every resolution is recorded as a new event.">{!reviews.length&&<p className="empty">No open reviews.</p>}
      {reviews.map(r=><div className="review" key={r.event_id}><Pill>human_review</Pill><h3>{r.visit_id} · {r.reason}</h3><p>{r.transcript}</p>
        <select value={resolution[r.event_id]?.action||'close'} onChange={e=>setResolution({...resolution,[r.event_id]:{...resolution[r.event_id],action:e.target.value}})}>
          {['close','confirm','cancel','reschedule'].map(a=><option key={a}>{a}</option>)}</select>
        <input placeholder="Resolution note or specific time" value={resolution[r.event_id]?.note||''} onChange={e=>setResolution({...resolution,[r.event_id]:{...resolution[r.event_id],note:e.target.value}})}/>
        <button className="primary" disabled={busy} onClick={()=>resolve(r.event_id)}>Save resolution</button></div>)}</Panel>}
    {page==='Test scenarios'&&<Panel title="Assignment cases" action={<button className="primary" disabled={busy} onClick={runTests}>{busy?'Running…':'Run all 8 cases'}</button>}>
      {!cases&&<p className="empty">Each case starts with a fresh seed in a temporary PostgreSQL schema.</p>}
      {cases?.map((c,i)=><div className="case" key={c.case}><b>{i+1}. {c.case}</b><small>Expected {c.expected} · Actual {c.actual}</small><Pill>{c.passed?'pass':'fail'}</Pill></div>)}</Panel>}
    {page==='Database evidence'&&<><Panel title="PostgreSQL schedule query" action={<button className="secondary" onClick={loadEvidence}>Refresh</button>}><pre>{evidence?.sql||'Loading…'}</pre><small>{evidence?.schedule.length??0} rows returned</small></Panel>
      <Panel title="MongoDB decision document" action={<button className="secondary" onClick={async()=>{try{await request('/logs/flush',{});await loadEvidence();}catch(e){setError(e.message);}}}>Retry pending logs</button>}><pre>{JSON.stringify(evidence?.mongo_document??null,null,2)}</pre><small>{evidence?.pending??0} pending deliveries</small></Panel>
      <Panel title="Human handoff query"><pre>{'db.decision_logs.find({next_step: "human_review"})'}</pre><pre>{JSON.stringify(evidence?.mongo_handoffs??[],null,2)}</pre></Panel></>}
    </div></main></div>;
}
function AccessGate() {
  const [state,setState]=useState('loading'), [value,setValue]=useState(''), [error,setError]=useState('');
  const [publicEnabled,setPublicEnabled]=useState(false), [busy,setBusy]=useState(false);
  async function check() {
    try {const session=await request('/session');setPublicEnabled(!!session.public_demo);setState(session.authorized?'ready':'locked');return session.authorized;}
    catch(e){setError(e.message);setState('error');return false;}
  }
  useEffect(()=>{check();},[]);
  async function unlock(e) {
    e.preventDefault();setError('');setBusy(true);
    if(publicEnabled && value.trim()==='1234') {
      try {
        const session=await request('/public/session',{pin:value.trim()});
        demoToken='';sessionStorage.removeItem('repairflow-demo-token');publicToken=session.token;
        sessionStorage.setItem('repairflow-public-session',publicToken);setValue('');setState('ready');
      } catch(e){setError(e.message);} finally {setBusy(false);}
      return;
    }
    demoToken=value.trim();publicToken='';sessionStorage.removeItem('repairflow-public-session');
    if(await check()) {sessionStorage.setItem('repairflow-demo-token',demoToken);setValue('');setError('');}
    else {demoToken='';sessionStorage.removeItem('repairflow-demo-token');setError('Access token was not accepted.');}
    setBusy(false);
  }
  if(state==='ready') return <App/>;
  return <main><div className="content"><section className="panel gate"><div className="eyebrow">REPAIRFLOW AI</div>
    <h1>{publicEnabled?'Demo workspace — Access token: 1234':'Demo workspace'}</h1>{state==='loading'?<p>Checking access…</p>:<form onSubmit={unlock}>
    <p>{publicEnabled?'Enter 1234 for an isolated public demo, or use your secure owner token.':'Enter the demo access token provided by the project owner.'}</p>
    <label>Access token<input type="password" autoComplete="off" value={value} onChange={e=>setValue(e.target.value)} required/></label>
    <button className="primary" disabled={busy}>Open workspace</button>{error&&<p role="alert">{error}</p>}</form>}</section></div></main>;
}
createRoot(document.getElementById('root')).render(<AccessGate/>);
