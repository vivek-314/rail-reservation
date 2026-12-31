// Behaviour only. Change the look in theme.css and hero.svg.
const $=i=>document.getElementById(i),keys={};let tok='',role='',query,view=0,timer;
const say=t=>{msg.textContent=t;clearTimeout(timer);timer=setTimeout(()=>msg.textContent='',5000)};
async function api(p,body,key){const r=await fetch('/api/'+p,{method:body?'POST':'GET',headers:{'Content-Type':'application/json',Authorization:'Bearer '+tok,...(key&&{'Idempotency-Key':key})},body:body&&JSON.stringify(body)});const j=await r.json().catch(()=>({}));if(!r.ok){const m=typeof j.detail=='string'?j.detail:'Check your input and retry';say(m);throw Error(m)}return j}
async function once(id,p,body){keys[id]??=crypto.randomUUID();try{const r=await api(p,body,keys[id]);delete keys[id];return r}catch(e){if(e.message=='Payment declined')delete keys[id];throw e}}
const el=(t,c,...k)=>{const e=document.createElement(t);e.className=c;e.append(...k);return e};
const btn=(t,f,c='')=>{const b=el('button',c,t);b.onclick=async()=>{b.disabled=true;try{await f()}catch{}b.disabled=false};return b};
async function search(){const l=await api('search?'+new URLSearchParams(query));res.replaceChildren(...l.map(t=>el('article','panel',el('h2','',`${t.name} · ${t.number}`),el('p','times',`${query.source} ${t.departs} → ${query.destination} ${t.arrives}`),el('div','classes',...t.classes.map(c=>btn(`${c.cls} · ₹${c.fare} · ${c.available?c.available+' seats':'Join waitlist'}`,()=>book(t,c),c.available?'cls':'cls full'))))));if(!l.length)res.append(el('p','panel','No trains on this route.'))}
async function book(t,c){if(!tok)return au.showModal();const p=names.value.split(',').map(s=>s.trim()).filter(Boolean);if(!p.length||p.length>6){names.focus();return say('Enter 1 to 6 passenger names')}
const b={train_id:t.id,cls:c.cls,...query,passengers:p,waitlist:!c.available};await once(JSON.stringify(b),'bookings',b);say(b.waitlist?'Added to waitlist. Pay to stay in the queue.':'Seats held. Pay to confirm.');show(1)}
async function bookings(){const all=view==2,l=await api(all?'admin/bookings':'bookings');list.replaceChildren(...l.map(b=>{const a=el('div','classes');
if(!all&&!b.paid&&['HELD','WAITLISTED'].includes(b.status)){a.append(el('span','',`Pay within ${Math.max(0,Math.ceil((b.expires_at*1000-Date.now())/60000))} min`));for(const[n,o]of[['Pay ₹'+b.amount,'success'],['Simulate decline','fail']])a.append(btn(n,async()=>{await once(b.ref+o,`bookings/${b.ref}/pay`,{outcome:o});bookings()},o=='success'?'primary':''))}
if(!all&&['HELD','CONFIRMED','WAITLISTED'].includes(b.status))a.append(btn('Cancel',async()=>{if(!confirm('Cancel booking '+b.ref+'?'))return;await api(`bookings/${b.ref}/cancel`,{});bookings()}));
return el('article','panel ticket',el('h2','',`${b.src} → ${b.dst}`),el('p','',`${b.ref} · ${b.date} · ${b.cls} · ${b.seats.length?'seats '+b.seats.join(', '):'no seat yet'} · ${b.passengers.join(', ')}`),el('b','badge '+b.status,b.status+(b.status=='WAITLISTED'&&b.paid?' (paid)':'')),el('p','',b.refund?`Refunded ₹${b.refund}`:`Fare ₹${b.amount}`),a)}));if(!l.length)list.append(el('p','panel','No bookings yet.'))}
function show(v){view=v;home.hidden=v>0;list.hidden=!v;if(v)bookings();else if(query)search()}
t0.onclick=()=>show(0);t1.onclick=()=>tok?show(1):au.showModal();t2.onclick=()=>show(2);
acct.onclick=()=>tok?location.reload():au.showModal();
af.onsubmit=async e=>{e.preventDefault();const b={email:em.value,password:pw.value};try{if(e.submitter.value=='new')await api('register',b);({token:tok,role}=await api('login',b));acct.textContent='Logout';t2.hidden=role!='admin';au.close();say('Logged in')}catch(x){au.close()}};
sf.onsubmit=e=>{e.preventDefault();query={source:src.value,destination:dst.value,date:dt.value};search()};
swap.onclick=()=>[src.value,dst.value]=[dst.value,src.value];
const root=document.documentElement;try{root.dataset.theme=localStorage.theme||(matchMedia('(prefers-color-scheme:dark)').matches?'dark':'light')}catch{}
mode.onclick=()=>{root.dataset.theme=root.dataset.theme=='dark'?'light':'dark';try{localStorage.theme=root.dataset.theme}catch{}};
const day=n=>new Date(Date.now()+n*864e5).toLocaleDateString('en-CA');dt.min=day(0);dt.value=day(1);
api('stations').then(l=>st.append(...l.map(s=>new Option(s,s))));
setInterval(()=>{if(document.hidden)return;if(view)bookings();else if(query)search()},5000); // live updates
