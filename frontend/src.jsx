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
  ['Welcome','grid'], ['Guided demo','flow'], ['Overview','grid'], ['Call simulator','phone'], ['Agent workflow','flow'],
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
const agentSteps=[
  ['Calling agent','Reads the keypad or message and identifies the customer’s intent.'],
  ['Detail agent','Extracts the language, problem, landmark and any specific time.'],
  ['Decision agent','Checks rules and evidence, then updates the schedule or asks a human.']
];
const keyHelp=[['1','Confirm the current visit'],['2','Cancel and release the current slot'],
  ['3','Request a different time'],['7','Invalid key; ask the customer to retry'],['No answer','Record an unanswered call for follow-up']];
const actionHelp={
  close:'Close this review without changing the booking.',
  confirm:'Confirm the existing slot after the customer agrees.',
  cancel:'Cancel the visit after the customer agrees. The freed slot may be offered to the next eligible waiting customer.',
  reschedule:'Move the visit to the selected available slot after the customer agrees. The old slot may be offered onward.'
};
function Tip({children}) {return <span className="tip" tabIndex={0} title={children} aria-label={children}>i</span>;}
const slotDay=value=>value?new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(value)):'';
const slotLabel=s=>scheduleDate(s.starts_at)+' · '+time(s.starts_at)+' · '+s.technician;
const slotStatus=s=>s.offer_status==='pending'?'held':s.status==='reschedule_needed'?'held':s.status||'available';
function SlotPicker({slots,visitId,value,onChange,consent,onConsent}) {
  const current=slots.find(s=>s.visit_id===visitId);
  const available=slots.filter(s=>slotStatus(s)==='available' && current && slotDay(s.starts_at)===slotDay(current.starts_at));
  return <div className="slotpicker">
    <label>Available time<select value={value||''} onChange={e=>onChange(e.target.value)}>
      <option value="">Choose a slot</option>{available.map(s=><option key={s.slot_id} value={s.slot_id}>{slotLabel(s)}</option>)}
    </select></label>
    {!available.length&&<small>No available slots on this visit’s day.</small>}
    <label className="checkline"><input type="checkbox" checked={!!consent} onChange={e=>onConsent(e.target.checked)}/> I am simulating the customer’s consent to this change.</label>
  </div>;
}
function App() {
  const [page,setPage]=useState('Welcome'), [data,setData]=useState(null), [schedule,setSchedule]=useState([]), [reviews,setReviews]=useState([]);
  const [error,setError]=useState(''), [visit,setVisit]=useState('v1'), [text,setText]=useState(''), [history,setHistory]=useState([]);
  const [busy,setBusy]=useState(false), [cases,setCases]=useState(null), [evidence,setEvidence]=useState(null), [resolution,setResolution]=useState({});
  const [liveStages,setLiveStages]=useState([]), [streaming,setStreaming]=useState(false);
  const [pendingRequest,setPendingRequest]=useState(null);
  const [table,setTable]=useState({slots:[],offers:[]}), [editing,setEditing]=useState(null);
  const [choice,setChoice]=useState(''), [consent,setConsent]=useState(false), [guide,setGuide]=useState({});
  const refreshState=useRef({last:0,pending:null});
  async function loadTable() {try {setTable(await request('/timetable'));}catch(e){setError(e.message);}}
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
  useEffect(()=>{if(['Technician schedule','Human review'].includes(page)) loadTable();},[page]);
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
    if((r.action||'close')==='reschedule' && (!r.slot||!r.consent)) {setError('Choose an available slot and confirm customer consent.');return;}
    if(['confirm','cancel'].includes(r.action) && !r.consent) {setError('Confirm the customer agreed before changing the booking.');return;}
    setBusy(true);
    try {const out=await request('/reviews/'+encodeURIComponent(id)+'/resolve',{action:r.action||'close',note:r.note,event_id:crypto.randomUUID(),selected_slot_id:r.slot||null,customer_consent:!!r.consent});setHistory(h=>[out,...h]);await refresh(true);await loadTable();setError(out.next_step==='human_review'?out.reason:'');}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  async function simulate(visitId,reply,extra={}) {
    return request('/calls',{visit_id:visitId,text:reply,event_id:crypto.randomUUID(),...extra});
  }
  async function offerReply(offer,key) {
    setBusy(true);setError('');
    try {const out=await simulate(offer.visit_id,key);setHistory(h=>[out,...h]);await refresh(true);await loadTable();}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  async function saveSlot() {
    if(!editing||!choice||!consent) return;
    setBusy(true);setError('');
    try {const out=await simulate(editing,'Customer requests a reschedule',{selected_slot_id:choice,customer_consent:true});
      setHistory(h=>[out,...h]);setEditing(null);setChoice('');setConsent(false);await refresh(true);await loadTable();if(out.next_step==='human_review')setError(out.reason);}
    catch(e){setError(e.message);}finally{setBusy(false);}
  }
  async function runGuide(kind) {
    setBusy(true);setError('');
    try {
      const [fresh,current]=await Promise.all([request('/timetable'),data?Promise.resolve(data):request('/overview')]);
      const candidate=fresh.slots.find(s=>s.visit_id && !s.offer_status && ['booked','confirmed'].includes(s.status));
      if(!candidate) throw new Error('No active visit is available for this example.');
      if(kind==='cancel') {
        if(!current.waiting.some(w=>w.status==='waiting')) throw new Error('No waiting customers remain for this example.');
        const out=await simulate(candidate.visit_id,'2');setHistory(h=>[out,...h]);setGuide(g=>({...g,cancel:out}));
      } else {
        const first=await simulate(candidate.visit_id,'1');
        if(first.next_step!=='confirmed') throw new Error(first.reason);
        const second=await simulate(candidate.visit_id,'Actually, I will not be home');
        setHistory(h=>[second,first,...h]);setGuide(g=>({...g,unavailable:{first,second}}));
      }
      await refresh(true);
    } catch(e){setError(e.message);}finally{setBusy(false);}
  }
  const latest=history[0];
  const navigate=p=>{setPage(p);setError('');window.scrollTo({top:0});if(p==='Database evidence')loadEvidence();};
  const scheduleTable=<div className="techgrid">{(data?.technicians||[]).map(t=><div className="techcard" key={t.id}>
    <div className="techname"><span className="avatar">{t.name.split(' ').map(x=>x[0]).join('')}</span><div><b>{t.name}</b><small>Technician {t.id.toUpperCase()}</small></div></div>
    {schedule.filter(s=>s.technician===t.name).map(s=><div className="slot" key={s.visit_id}><span>{time(s.starts_at)}</span><div><b>{s.customer}</b><small>{s.visit_id}</small></div><Pill>{s.status}</Pill></div>)}
  </div>)}</div>;
  const fullSchedule=<div className="timetable">{(data?.technicians||[]).map(t=><section className="timegroup" key={t.id}>
    <div className="techname"><span className="avatar">{t.name.split(' ').map(x=>x[0]).join('')}</span><div><b>{t.name}</b><small>Technician timetable</small></div></div>
    <div className="tablewrap"><table><thead><tr><th>Time (IST)</th><th>Customer</th><th>Status</th><th>Action</th></tr></thead><tbody>
      {table.slots.filter(s=>s.technician_id===t.id).map(s=><tr key={s.slot_id}>
        <td>{time(s.starts_at)} – {time(s.ends_at)}<small>{scheduleDate(s.starts_at)}</small></td>
        <td>{s.customer||'—'}{s.visit_id&&<small>{s.visit_id}</small>}</td>
        <td><Pill>{slotStatus(s)}</Pill>{s.offer_status==='pending'&&<small>Simulated offer</small>}</td>
        <td>{s.visit_id&&s.offer_status!=='pending'&&['booked','confirmed','reschedule_needed'].includes(s.status)&&
          <button className="secondary compact" onClick={()=>{setEditing(s.visit_id);setChoice('');setConsent(false);}}>Reschedule</button>}</td>
      </tr>)}</tbody></table></div></section>)}</div>;
  const timeline=streaming?<><div className="timeline">{liveStages.map((s,i)=><div className="stage" key={i}><span>{i+1}</span><div><b>{s.replaceAll('_',' ')}</b><small>Completed</small></div></div>)}<div className="stage"><span>…</span><div><b>Processing</b><small>Request in progress</small></div></div></div></>:latest?<><div className="timeline">{latest.stages.map((s,i)=><div className="stage" key={i}><span>{i+1}</span><div><b>{s.replaceAll('_',' ')}</b><small>Completed</small></div></div>)}</div>
    <div className="decision"><Pill>{latest.next_step}</Pill><p>{latest.reason}</p></div></>:<p className="empty">Run a simulated response to see the agent stages.</p>;
  return <div className="shell"><aside><div className="brand"><span className="brandmark">R</span><div><strong>RepairFlow</strong><small>AI WORKSPACE</small></div></div>
    <div className="navlabel">WORKSPACE</div><nav>{links.map(([label,icon])=><button key={label} className={page===label?'active':''} onClick={()=>navigate(label)}><Icon name={icon}/>{label}</button>)}</nav>
    <div className="asidefoot"><span className="online"/> Local simulation<small>Synthetic data only</small></div></aside>
    <main><div className="topbar"><span>Workspace / <b>{page}</b></span><div className="topactions"><span className="date">{scheduleDate(schedule[0]?.starts_at)}</span>{(demoToken||publicToken)&&<button className="secondary" onClick={async()=>{if(publicToken){try{await request('/public/close',{});}catch{}}lockWorkspace();}}>Lock workspace</button>}</div></div>
    <div className="content"><div className="heading"><div className="eyebrow">SHRAMII · REPAIR OPERATIONS</div><h1>{page}</h1>
    <p>{({'Welcome':'A guided introduction to the repair booking assistant.','Guided demo':'Walk through two realistic customer conversations.','Overview':'Scheduled visits and technician workload at a glance.','Call simulator':'Read the company’s opening message, then play the customer.','Agent workflow':'Inspect the stages and structured output from your latest run.','Technician schedule':'See every slot, including available times and held offers.','Human review':'Resolve requests that need a person to make the decision.','Test scenarios':'Run the eight assignment cases against isolated database schemas.','Database evidence':'Inspect the live PostgreSQL query and MongoDB documents.'})[page]}</p></div>
    {error&&<div className="error" role="alert">{error} {pendingRequest&&<button className="secondary" disabled={busy} onClick={()=>runCall(pendingRequest)}>Retry same event</button>}</div>}
    {page==='Welcome'&&<>
      <section className="welcomehero"><div className="eyebrow">HOW IT WORKS</div><h2>From a customer reply to a safe booking decision</h2>
        <p>RepairFlow Home Repairs calls customers about their appliance visits, collects their replies and manages bookings. This workspace simulates the conversation using synthetic data.</p>
        <div className="heroactions"><button className="primary" onClick={()=>navigate('Guided demo')}>Start guided demo →</button>
          <button className="secondary" onClick={()=>navigate('Call simulator')}>Try a call</button></div></section>
      <Panel title="The three agents" sub="Each step has a clear responsibility.">
        <div className="agentflow">{agentSteps.map(([name,description],i)=><div className="flowcard" key={name}>
          <span className="stepnumber">{i+1}</span><h3>{name}</h3><p>{description}</p></div>)}</div>
      </Panel>
      <Panel title="Explore the workspace"><div className="exploregrid">
        {[['Overview','See the current bookings and waiting list.'],['Technician schedule','Inspect available, booked and held times.'],
          ['Human review','Resolve requests that need a person.'],['Test scenarios','Run all eight assignment cases.'],
          ['Database evidence','Inspect the stored SQL and MongoDB evidence.']].map(([name,desc])=>
          <button className="explore" key={name} onClick={()=>navigate(name)}><b>{name} →</b><small>{desc}</small></button>)}
      </div></Panel></>}
    {page==='Guided demo'&&<>
      <Panel title="1 · Cancellation and waiting list" sub="Simulate a customer cancelling an existing visit. The released slot is held for the next eligible waiting customer.">
        <p>The waiting customer has not accepted yet. Open the timetable to accept or decline the simulated offer.</p>
        <div className="heroactions"><button className="primary" disabled={busy||!!guide.cancel} onClick={()=>runGuide('cancel')}>Simulate cancellation</button>
          <button className="secondary" onClick={()=>navigate('Technician schedule')}>View offers and timetable</button></div>
        {guide.cancel&&<div className="decision"><Pill>{guide.cancel.next_step}</Pill><p>{guide.cancel.reason}</p>
          <small>{guide.cancel.promoted_visit?'Offer held for '+guide.cancel.promoted_visit+'. Acceptance is still required.':'No eligible waiting customer was available.'}</small></div>}
      </Panel>
      <Panel title="2 · Confirmed customer becomes unavailable" sub="A later reply supersedes the earlier confirmation. The current slot stays held for human review.">
        <div className="heroactions"><button className="primary" disabled={busy||!!guide.unavailable} onClick={()=>runGuide('unavailable')}>Simulate both replies</button>
          <button className="secondary" onClick={()=>navigate('Human review')}>Open human review</button></div>
        {guide.unavailable&&<div className="decision"><p><b>First reply:</b> {guide.unavailable.first.message}</p>
          <p><b>Later reply:</b> {guide.unavailable.second.message}</p><Pill>{guide.unavailable.second.next_step}</Pill>
          <p>{guide.unavailable.second.reason}</p></div>}
      </Panel><p className="mutedtext">Examples change only this workspace’s synthetic records. No calls or messages are sent.</p></>}
    {page==='Overview'&&<>
      <div className="metrics">{[['Scheduled visits',data?.visits,'calendar'],['Technicians',data?.technicians.length,'person'],['Waiting customers',data?.waiting.filter(w=>w.status==='waiting').length,'flow'],['Human review',data?.reviews,'check']].map(([label,n,icon])=><div className="metric" key={label}><div className="metricicon"><Icon name={icon}/></div><strong>{n??'—'}</strong><small>{label}</small></div>)}</div>
      <Panel title="Scheduled visit status" sub="Active assignments only. These counts add up to scheduled visits. Cancelled history is excluded.">
        {data?.status_counts.map(x=><div className="statusrow" key={x.status}><Pill>{x.status}</Pill><b>{x.count}</b></div>)}
        <div className="statusrow historycount"><span>Cancelled records · not scheduled</span><b>{data?.cancelled_visits??'—'}</b></div>
      </Panel>
      <Panel title="Technician schedule" sub="Assignments by technician" action={<button className="secondary" onClick={()=>navigate('Technician schedule')}>View schedule →</button>}>{scheduleTable}</Panel>
      <Panel title="Start a simulation" sub="Choose a customer and send a keypad or text response." action={<button className="primary" onClick={()=>navigate('Call simulator')}>Open simulator →</button>}/></>}
    {page==='Call simulator'&&<><Panel title="Company opening message" sub="This is the message the calling agent uses in the simulation.">
      <div className="messagebubble"><small>REPAIRFLOW HOME REPAIRS</small><p>{data?.opening_message||'Loading opening message…'}</p></div></Panel>
      <Panel title="You are simulating the CUSTOMER’s reply" sub="Choose a keypad response or type a message in Hindi or English.">
      <label>Visit / customer<select value={visit} onChange={e=>setVisit(e.target.value)}>{data?.customers.map(c=><option value={c.visit_id} key={c.visit_id}>{c.name} · {c.visit_id} · {c.status}{c.opted_out?' · opted out':''}</option>)}</select></label>
      <div className="keypad">{[['1','Confirm'],['2','Cancel'],['3','Reschedule'],['7','Invalid key'],['no answer','No answer']].map(([key,label])=><button disabled={busy} key={key} onClick={()=>send(key)}><b>{key==='no answer'?'—':key}</b><small>{label}</small></button>)}</div>
      <div className="keyhelp">{keyHelp.map(([key,meaning])=><div key={key}><b>{key}</b><span>{meaning}</span></div>)}</div>
      <form onSubmit={e=>{e.preventDefault();send();}}><label>Free-text response<textarea value={text} onChange={e=>setText(e.target.value)} placeholder="Problem: fridge cooling poorly, landmark: City Mall, 2 PM"/></label><button className="primary" disabled={busy}>Send response</button></form>
      <div className="samples"><small>QUICK EXAMPLES</small>{samples.map(s=><button key={s} onClick={()=>setText(s)}>{s}</button>)}</div></Panel>
      <Panel title="AI response and decision" sub="The response is simulated. The reason explains the action taken.">{timeline}
        {latest&&<div className="messagebubble"><small>ASSISTANT RESPONSE</small><p>{latest.message}</p><b>Why</b><p>{latest.reason}</p></div>}</Panel></>}
    {page==='Agent workflow'&&<><Panel title="Execution timeline" action={<button className="secondary" onClick={()=>navigate('Call simulator')}>Simulate call</button>}>{timeline}</Panel>
      <Panel title="Structured JSON"><pre>{latest?JSON.stringify(latest.details,null,2):'No run yet.'}</pre></Panel>
      {latest&&<Panel title="Run history">{history.map(h=><div className="statusrow" key={h.event_id}><span>{h.visit_id} · {h.reason}</span><Pill>{h.next_step}</Pill></div>)}</Panel>}</>}
    {page==='Technician schedule'&&<><Panel title="Full timetable" sub={<>All slots in Indian Standard Time. Held slots await a decision. <Tip>A held offer reserves a slot until the customer accepts, declines or the offer expires.</Tip></>}>
      <div className="legend"><span><Pill>available</Pill> Open for selection</span><span><Pill>booked</Pill> Awaiting confirmation</span>
        <span><Pill>confirmed</Pill> Customer agreed</span><span><Pill>held</Pill> Awaiting a decision</span></div>
      {fullSchedule}
      {editing&&<div className="review"><h3>Reschedule {editing}</h3><p>Choose an available slot on the same day. The current booking stays in place until the change is confirmed.</p>
        <SlotPicker slots={table.slots} visitId={editing} value={choice} onChange={setChoice} consent={consent} onConsent={setConsent}/>
        <div className="heroactions"><button className="primary" disabled={busy||!choice||!consent} onClick={saveSlot}>Confirm reschedule</button>
          <button className="secondary" onClick={()=>setEditing(null)}>Back</button></div></div>}
      </Panel>
      <Panel title="Simulated offers" sub="A released slot is held for 15 minutes. Accepting confirms the assignment. Declining or expiry releases it to the next eligible customer. No notification is sent.">
        {!table.offers.length&&<p className="empty">No offers yet. Cancel a visit in the guided demo to create one.</p>}
        {table.offers.map(o=><div className="review" key={o.visit_id}><div className="statusrow"><b>{o.customer} · {o.technician}</b><Pill>{o.status}</Pill></div>
          <p>{scheduleDate(o.starts_at)} · {time(o.starts_at)} · Expires {time(o.expires_at)} IST</p>
          {o.status==='pending'&&<div className="heroactions"><button className="primary" disabled={busy} onClick={()=>offerReply(o,'1')}>Simulate acceptance</button>
            <button className="secondary" disabled={busy} onClick={()=>offerReply(o,'2')}>Simulate decline</button></div>}</div>)}
      </Panel>
      <Panel title="Waiting list" sub="Only eligible customers without an existing assignment receive an offer.">
        {data?.waiting.map(w=><div className="statusrow" key={w.id}><span>{w.priority}. {w.name}</span><Pill>{w.offer_status||w.status}</Pill></div>)}</Panel></>}
    {page==='Human review'&&<Panel title="Open reviews" sub="A ticket appears when the assistant needs clarification, follow-up or a safety decision. Each resolution is recorded.">{!reviews.length&&<p className="empty">No open reviews. Try the guided unavailable example or simulate an unanswered call.</p>}
      {reviews.map(r=>{
        const form=resolution[r.event_id]||{}, action=form.action||'close';
        const update=patch=>setResolution(old=>({...old,[r.event_id]:{...old[r.event_id],...patch}}));
        return <div className="review" key={r.event_id}><Pill>human_review</Pill><h3>{r.visit_id} · {r.reason}</h3>
          <div className="messagebubble"><small>CUSTOMER REPLY</small><p>{r.transcript}</p></div>
          <label>Resolution action <Tip>Choose the action agreed with the customer. Close leaves the booking unchanged.</Tip>
            <select value={action} onChange={e=>update({action:e.target.value,slot:'',consent:false})}>
              {['close','confirm','cancel','reschedule'].map(a=><option key={a} value={a}>{a[0].toUpperCase()+a.slice(1)}</option>)}</select></label>
          <p className="mutedtext">{actionHelp[action]}</p>
          {action==='reschedule'&&<SlotPicker slots={table.slots} visitId={r.visit_id} value={form.slot}
            onChange={slot=>update({slot})} consent={form.consent} onConsent={consent=>update({consent})}/>}
          {['confirm','cancel'].includes(action)&&<label className="checkline"><input type="checkbox" checked={!!form.consent}
            onChange={e=>update({consent:e.target.checked})}/> The customer agreed to this action.</label>}
          <label>Resolution note<textarea placeholder="Record what the customer said and why you chose this action."
            value={form.note||''} onChange={e=>update({note:e.target.value})}/></label>
          <button className="primary" disabled={busy} onClick={()=>resolve(r.event_id)}>Save resolution</button></div>;
      })}</Panel>}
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
