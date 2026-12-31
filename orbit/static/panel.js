'use strict';
/* The panel. It shows only what the server says happened: jobs, helpers and messages come from
   the real event stream, or from a recorded one that is clearly labelled as a replay. */
const P=new URLSearchParams(location.search);
if(P.has('embed'))document.documentElement.classList.add('embed');
/* Inside the Windows app the card is the whole window. */
if(P.has('app')){document.documentElement.classList.add('app');
  /* The window listens for these two words. */
  for(const what of ['fold','quit']){const b=document.getElementById(what);b.hidden=false;b.onclick=()=>console.log('orbit-app:'+what)}
  document.getElementById('mark').hidden=false}
const $=q=>document.querySelector(q),EM=document.documentElement.classList.contains('embed'),still=matchMedia('(prefers-reduced-motion:reduce)').matches;
const INK='#1d1941',K=[{n:'Scout',j:'finds things out',c:'#ffd062',d:'#e9b23a',r:60},{n:'Builder',j:'makes it',c:'#7fd9c4',d:'#54b9a2',r:93},{n:'Breaker',j:'tries to break it',c:'#ff9f8a',d:'#e87860',r:125},{n:'Orbit',c:'#9b96f8',d:'#7a74e0'}];
const EY=(a,b)=>`<g fill="none" stroke="${INK}" stroke-width="2.200" stroke-linecap="round" stroke-linejoin="round"><path d="${a}"/><path d="${b}"/></g>`,dot=(r,y=-1)=>`<ellipse class="bl" cx="-5.500" cy="${y}" rx="${r*.85}" ry="${r}" fill="${INK}"/><ellipse class="bl" cx="5.500" cy="${y}" rx="${r*.85}" ry="${r}" fill="${INK}"/>`,mo=d=>`<path d="${d}" fill="none" stroke="${INK}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>`,bad=(t,c,f)=>`<g transform="translate(15 -15)"><g class="bd"><circle r="8.500" fill="${c}" stroke="#211d49" stroke-width="2"/>${t}</g></g>`,wh='#fff';
const FACE={idle:EY('M-8.500 -1q3 2.800 6 0','M2.500 -1q3 2.800 6 0')+mo('M-2 5.500h4')+'<g transform="translate(13 -12)" fill="#fff" style="font:600 11px Hand"><text class="z">z</text><text class="z b">z</text></g>',
work:`<g class="look">${dot(2.700)}</g>${mo('M-2.500 6q2.500 1.600 5 0')}`,
found:dot(3.600)+'<path d="M-4.500 4.500h9a4.500 4.500 0 0 1 -9 0z" fill="'+INK+'"/>'+bad('<path d="M0 -4.500v5M0 4v.1" stroke="#211d49" stroke-width="2.800" stroke-linecap="round"/>','#ffe07a'),
need:dot(3.400,-3)+`<circle cy="6" r="2.300" fill="${INK}"/>`+bad('<path d="M-2.500 -2.200a2.600 2.600 0 1 1 3.800 2.300q-1.300 .7 -1.300 1.900M0 4.900v.1" fill="none" stroke="#211d49" stroke-width="2.200" stroke-linecap="round"/>','#ffb648'),
stuck:dot(2.600,0)+mo('M-9 -5.500l5 -2.200M9 -5.500l-5 -2.200')+mo('M-4.500 7q1.500 -2.500 3 0t3 0t3 0')+'<g transform="translate(13 -9)"><path class="sw" d="M0 0q3.500 4.500 0 6.200q-3.500 -1.700 0 -6.200z" fill="#8fd4ff"/></g>',
caught:dot(2.600,0)+mo('M-9 -7l5.500 2.800M9 -7l-5.500 2.800')+`<path d="M-6 4.500h12q-1 5 -6 5t-6 -5z" fill="#fff" stroke="${INK}" stroke-width="1.600" stroke-linejoin="round"/>`+bad('<path d="M-3 -3l6 6M3 -3l-6 6" stroke="#fff" stroke-width="2.600" stroke-linecap="round"/>','#e5484d'),
done:EY('M-8.500 .5l3 -3l3 3','M2.500 .5l3 -3l3 3')+mo('M-4.500 4.500q4.500 5 9 0')+bad('<path d="M-3.500 0l2.500 2.800l4.500 -5" fill="none" stroke="#fff" stroke-width="2.600" stroke-linecap="round" stroke-linejoin="round"/>','#2f9e83')};
FACE.focus=dot(2.700,1)+mo('M-9 -5.500l5.500 2M9 -5.500l-5.500 2')+mo('M-3 6.500h6');FACE.max=`<g class="sh">${dot(2.500,1)}${mo('M-9.500 -7l6 3.500M9.500 -7l-6 3.500')}<rect x="-5" y="5" width="10" height="4.600" rx="1.600" fill="#fff" stroke="${INK}" stroke-width="1.600"/><path d="M-1.700 5v4.600M1.700 5v4.600" stroke="${INK}" stroke-width="1.200"/></g><g fill="#fff"><circle class="stm" cx="-17" cy="-8" r="3"/><circle class="stm b" cx="17" cy="-8" r="3"/></g>`;
const HAT=['',`<path d="M-13 -9.500a13 11 0 0 1 26 0z" fill="#ffb648"/><path d="M-16 -9.500h32" stroke="#d98a1c" stroke-width="3" stroke-linecap="round"/>`,`<path d="M-13 -10l-2 -9l8 5zM13 -10l2 -9l-8 5z" fill="#e87860"/>`,''],HAND=f=>[`<g transform="translate(13 10)"><circle r="5.200" fill="#ffffff55" stroke="#fff" stroke-width="2"/><path d="M4 4l5 5" stroke="#fff" stroke-width="2.600" stroke-linecap="round"/></g>`,`<g transform="translate(19 13)"><g class="${f==='work'||f==='focus'||f==='max'?'hm':''}"><path d="M0 0v-10" stroke="#fff" stroke-width="2.400" stroke-linecap="round"/><path d="M-4 -11h8" stroke="#ffb648" stroke-width="5" stroke-linecap="round"/></g></g>`,'',''];
const body=(k,f)=>`<circle r="17" fill="${K[k].c}"/><path d="M-13.500 9.500a17 17 0 0 0 27 0q-6 -3 -13 -.8t-14 .8z" fill="${K[k].d}" opacity=".75"/>${HAT[k]}<g class="fc"><g class="${f==='caught'?'sh':''}">${FACE[f]}</g></g>${HAND(f)[k]}`;
$('#lg').innerHTML=[['idle','asleep',0],['work','working',1],['found','found it',0],['stuck','stuck',1],['caught','broke it',2],['need','needs you',3],['done','done',1]].map(([f,t,k])=>`<div><svg viewBox="-26 -26 52 50">${body(k,f)}</svg>${t}</div>`).join('');
const CX=186,CY=130,sky=$('#sky');
sky.innerHTML=K.slice(0,3).map(k=>`<ellipse class="rg" cx="${CX}" cy="${CY}" rx="${k.r*1.300}" ry="${k.r*.86}"/>`).join('')+`<g id="hs"></g><g transform="translate(${CX} ${CY}) scale(1.500)"><g id="of"></g></g><circle id="mn" r="4.500" fill="#ffb648"/><g id="pks"></g>`;
const DK=[['Pinecone','What Orbit has learned','Helpers read it before they build.','#c9b8ff','M-1.500 -8c-5 -2.500 -9.500 1.500 -7.500 5c-3 2 -2 7 1.500 7c1 4 6 4.500 6 1zM1.500 -8c5 -2.500 9.500 1.500 7.500 5c3 2 2 7 -1.500 7c-1 4 -6 4.500 -6 1z',true]].filter(d=>d[5]).map(([n,j,d,c,p,on])=>({n,j,d,c,p,on,x:186,y:288}));
let dsel=null,pk=[];
const icon=(d,q=1)=>`<path d="${d.p}" stroke="${d.c}" transform="scale(${q})"/>`;
function dshut(){$('#dc').classList.remove('on');dsel=null}
/* A dot travels between memory and Orbit when something is really read or saved. */
function fly(){const b=$('#brain');if(still||document.hidden)return;b.classList.add('use');setTimeout(()=>b.classList.remove('use'),1500)}

let me={owner:false,visitors:false,replay:false},team={roles:{},models:[],always_all:false};
let live=[],sel=null,spd=.1,moon=0,last=0,over=false,st='off';
/* cur is the id of the job on screen, or '' for the team with no job. */
let cur='',draft=false,rp=null,feedSource=null,ready=false,limited=false,note='';
/* What had finished before this was opened is not shown until asked for. */
const before_=new Set();let chatting=null;
const tuck=()=>{for(const x of jobs.values())if(!['work','need'].includes(stOf(x)))before_.add(x.id);chatting=null};
const jobs=new Map();
const NAMES=['scout','builder','breaker'];
const RUNNING=['queued','planning','working','checking'];
const stOf=j=>!j?'off':RUNNING.includes(j.state)?'work':j.state==='question'||j.state==='waiting_for_you'?'need':j.state==='done'?'done':j.state==='failed'?'bad':'off';
/* Keeps the newer of what it has and what just arrived. */
function take(j){const old=jobs.get(j.id);if(old&&old.seq>j.seq)return old;jobs.set(j.id,j);if(old&&old.state!==j.state&&['done','failed','question','waiting_for_you'].includes(j.state))readOut(j.say);
  /* A file you asked to be taken to opens by itself, in the app, once. */
  const to=P.has('app')&&old&&old.state!=='done'&&j.state==='done'&&j.say.startsWith('Opening it in Box.')&&/https:\/\/app\.box\.com\/file\/\d+/.exec(JSON.stringify([j.say,j.messages]));
  if(to)console.log('orbit-app:open:'+to[0]);
  return j}
const job=()=>rp?rp.job:jobs.get(cur)||null;
const newest=()=>[...jobs.values()].reverse();
/* The team as the settings have it, asleep, for when no job is on screen. */
const idleTeam=()=>NAMES.flatMap((r,k)=>{const n=team.roles[r]?team.roles[r].count:1;return Array.from({length:n},(_,i)=>({name:K[k].n+(n>1?' '+(i+1):''),kind:k,face:'idle'}))});

async function api(method,path,body){
  const r=await fetch(path,{method,headers:{'X-Orbit':'1',...(body?{'Content-Type':'application/json'}:{})},body:body?JSON.stringify(body):undefined});
  let found={};try{found=await r.json()}catch{}
  if(!r.ok){const e=new Error(typeof found.detail==='string'?found.detail:'Something went wrong. Try again.');e.status=r.status;e.replay=found.replay;throw e}
  return found}

const WORDS={idle:'asleep',work:'working',found:'found something',stuck:'stuck',caught:'broke it',need:'needs you',done:'done'};
function face(h,f){h.f=f;if(h.g){h.g.querySelector('.in').innerHTML=body(h.k,f);h.g.setAttribute('aria-label',`${h.name}, ${WORDS[f]||f}`)}}
let of_='';function orb(f){if(f===of_)return;of_=f;const r=`<path d="M-24.500 4.500C-34 14 10 10 25 -5.500c5 -6 -3 -6 -9 -3.500" fill="none" stroke="#cfcbff" stroke-width="2" stroke-linecap="round"/>`;$('#of').innerHTML=body(3,f)+r;$('#tn').innerHTML=`<svg viewBox="-34 -34 68 68">${body(3,f)}${r}</svg>`}
function ring(k){const r=live.filter(h=>h.k===k&&!h.out);r.forEach((h,i)=>{h.to=(r[0].t>0?r[0].a:k*2.100+.5)+i*2*Math.PI/r.length;if(h.t===0||still)h.a=h.to})}
function put(h){const g=document.createElementNS('http://www.w3.org/2000/svg','g');g.setAttribute('class','h');g.setAttribute('role','button');g.setAttribute('tabindex',0);g.innerHTML='<circle class="bb" r="24"/><g class="in"></g>';$('#hs').append(g);h.g=g;h.t=still?1:0;h.out=0;face(h,h.f);g.onclick=()=>open_(h);g.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open_(h)}};g.onpointerenter=()=>over=true;g.onpointerleave=()=>over=false;live.push(h)}
/* Make the sky match a list of helpers: newcomers fly out, leavers fly in, faces change. */
function sync(list,key){
  const changed=new Set();
  live.forEach(h=>{if(!h.out&&!(h.key===key&&list.some(x=>x.name===h.name))){h.out=1;changed.add(h.k);if(sel===h)shut()}});
  list.forEach(x=>{const h=live.find(o=>!o.out&&o.key===key&&o.name===x.name);if(h){if(h.f!==x.face)face(h,x.face)}else{put({key,name:x.name,k:x.kind,f:x.face,a:0,to:0,t:0});changed.add(x.kind)}});
  changed.forEach(ring);
  if(still){live.filter(h=>h.out).forEach(h=>h.g.remove());live=live.filter(h=>!h.out)}}
function place(dt){const tgt=sel||over?0:st==='work'?.42:.07;spd+=(tgt-spd)*Math.min(1,dt*3);moon+=dt*(st==='work'?2.400:1);live.forEach(h=>{const R=K[h.k].r,d=spd*dt*(h.k===1?-1:1)*(1-h.k*.16);if(!still){h.a+=d;h.to+=d;h.a+=(h.to-h.a)*Math.min(1,dt*5);h.t=h.out?Math.min(1,h.t)-dt*4:Math.min(1,h.t+dt*1.700)}const q=1-(1-Math.max(0,h.t))**3,m=h.out?1:q,b=h.f==='work'&&!still?Math.sin(last/210+h.a*3)*1.500:0,x=CX+Math.cos(h.a)*R*1.300*m,y=CY+Math.sin(h.a)*R*.86*m+b;h.X=x;h.Y=y;h.g.setAttribute('transform',`translate(${x.toFixed(2)} ${y.toFixed(2)}) scale(${((h.out?q:.4+.6*q)*.86).toFixed(3)})`)});live=live.filter(h=>{if(h.out&&h.t<=0){h.g.remove();return false}return true});pk=pk.filter(p=>{p.t+=dt/1.250;if(p.t>=1||(p.h&&p.h.out)){p.g.remove();return false}const q=p.t<.5?2*p.t*p.t:1-(2-2*p.t)**2/2,u=p.back?1-q:q,d=DK[p.i],tx=p.h?.X??CX,ty=p.h?.Y??CY,y0=d.y-20;p.g.setAttribute('transform',`translate(${(d.x+(tx-d.x)*u).toFixed(1)} ${(y0+(ty-y0)*u-Math.sin(u*Math.PI)*26).toFixed(1)}) scale(${(Math.min(1,p.t*6,(1-p.t)*6)).toFixed(2)})`);return true});const s=Math.sin(moon);$('#mn').setAttribute('transform',`translate(${(CX+Math.cos(moon)*42).toFixed(2)} ${(CY+s*9-Math.cos(moon)*9).toFixed(2)}) scale(${(1+s*.2).toFixed(2)})`);$('#mn').style.opacity=s<0&&Math.abs(Math.cos(moon))<.6?0:1}
function frame(t){const dt=Math.min(.05,(t-last)/1000||0);last=t;place(dt);requestAnimationFrame(frame)}

function ui(){
  const j=job();st=stOf(j);
  const all=newest(),need=all.filter(x=>stOf(x)==='need').length,wk=all.filter(x=>stOf(x)==='work').length;
  $('#tt').textContent=rp?'Replay':need?`${need} need${need>1?'':'s'} you`:wk?`${wk} working`:'Orbit';
  /* In the app the logo already says the name; the line under it is only for news. */
  $('#tt').hidden=!$('#mark').hidden&&$('#tt').textContent==='Orbit';
  orb(st==='need'?'need':st==='work'?'work':st==='done'?'done':st==='bad'?'found':'idle');
  tries(j);
  chats();
  sync(j?j.helpers:idleTeam(),j?j.id:'team');
  $('#banner').hidden=!rp;
  if(rp)$('#banner').textContent=`Replay of a real run recorded ${rp.recorded}. No AI is used.`;
  write($('#say'),note||(j?j.say:hello()));
  buttons(j);list();foot(j);
  if(view)feed()}
function hello(){
  if(!ready)return'Connecting…';
  if(!me.owner&&!me.visitors)return'Sign in to use Orbit.';
  if(draft)return me.owner?'Added. Your team wakes up when there is a job.':'One Scout, one Builder, one Breaker and Orbit.';
  if(!me.owner&&me.visitors)return me.left_today?`${me.left_today} free job${me.left_today>1?'s':''} left for you today.`:'No free jobs left today. The replay is free.';
  return'Tell Orbit what to do.'}
function act(list){const a=$('#act'),key=list.map(x=>x[0]).join('|')+cur+(rp?'r':'');a.classList.toggle('on',!!list.length);if(a.dataset.k!==key){a.dataset.k=key;a.innerHTML='';list.forEach(([t,f])=>{const b=document.createElement('button');b.type='button';b.textContent=t;b.onclick=f;a.append(b)})}}
function buttons(j){
  if(rp)return act([['Watch again',()=>play(rp.data)],['Leave the replay',leave]]);
  const out=[];
  if(j&&j.state==='waiting_for_you'&&me.owner)out.push(['Yes',()=>post('approve')],['No',()=>post('reject')]);
  if(j&&j.mail&&me.owner&&!rp)out.push(['Open in my mail app',()=>{location.href=`mailto:${encodeURIComponent(j.mail.to).replace('%40','@')}?subject=${encodeURIComponent(j.mail.subject)}&body=${encodeURIComponent(j.mail.body)}`}]);
  if(j&&j.state==='question')out.push(['Stop',()=>post('stop')]);
  if(!j&&me.replay&&!draft)out.push(['Watch a real run',watch]);
  if(limited&&me.replay&&j)out.push(['Watch the replay',watch]);
  act(out)}
function list(){
  const L=$('#jobs');let show=rp?[]:newest().filter(x=>!before_.has(x.id)).slice(0,2);
  const c=!rp&&jobs.get(cur);if(c&&!show.includes(c))show=[c,show[0]].filter(Boolean);
  show.forEach((x,i)=>{let b=L.children[i];if(!b){b=document.createElement('button');b.type='button';b.innerHTML='<svg viewBox="-24 -24 48 48" aria-hidden="true"></svg><span><u style="text-decoration:none"></u><small></small></span><i></i>';L.append(b)}
    const s=stOf(x),lead=x.helpers.length?x.helpers[x.helpers.length-1].kind:3,f=s==='need'?'need':s==='work'?'work':s==='bad'?'caught':s==='done'?'done':'idle';
    b.className='job '+s;b.setAttribute('aria-pressed',x.id===cur);
    if(b.dataset.f!==f+lead){b.dataset.f=f+lead;b.firstChild.innerHTML=body(lead,f)}
    b.querySelector('u').textContent=x.request;b.querySelector('small').textContent=x.say;b.onclick=()=>{open_job(x.id)}});
  while(L.children.length>show.length)L.lastChild.remove()}
/* Several answers side by side. A page is shown where nothing in it can run. */
let triedAs='';
function tries(j){
  const list=!rp&&j&&j.tries?j.tries:[],key=list.length?j.id+j.picking+JSON.stringify(list):'';
  $('#w').classList.toggle('picking',!!list.length&&!view);$('#tries').hidden=!list.length||!!view;
  if(P.has('app')&&!!triedAs!==!!key)console.log(key?'orbit-app:wide':'orbit-app:narrow');
  if(key===triedAs)return;triedAs=key;
  $('#tries').replaceChildren(...list.map(t=>{
    const card=document.createElement('article'),head=document.createElement('b');head.textContent=t.title;
    let body;if(t.kind==='page'){body=document.createElement('iframe');body.sandbox='';body.title=t.title;body.srcdoc=t.body}
    else{body=document.createElement('p');body.textContent=t.body}
    card.append(head,body);
    if(j.picking){if(t.button){const keep=document.createElement('button');keep.type='button';keep.textContent=t.button;
      keep.onclick=()=>post('answer',{answer:t.reply,task_id:null});card.append(keep)}}
    else{const copy=document.createElement('button');copy.type='button';copy.textContent=t.kind==='page'?'Copy the code':'Copy';
      copy.onclick=async()=>{try{await navigator.clipboard.writeText(t.body);copy.textContent='Copied'}catch{copy.textContent='Could not copy'}};card.append(copy)}
    return card}))}

/* What was said before, as a chat: yours on the right, Orbit's on the left. */
function chats(){
  const b=$('#past'),box=$('#chats');b.hidden=!me.owner||!!rp;b.setAttribute('aria-pressed',!!chatting);
  $('#w').classList.toggle('chatting',!!chatting);box.hidden=!chatting;
  if(!chatting){box.replaceChildren();return}
  if(box.childElementCount)return;
  if(!chatting.length){const p=document.createElement('p');p.textContent='Nothing yet.';box.append(p);return}
  let day='';
  for(const c of chatting){
    const when=new Date(c.time).toLocaleDateString([],{day:'numeric',month:'short'});
    if(when!==day){day=when;const d=document.createElement('time');d.textContent=when;box.append(d)}
    const mine=document.createElement('div');mine.className='mine';mine.textContent=c.request;box.append(mine);
    const its=document.createElement(c.id?'button':'div');its.className='its';its.textContent=c.answer||'…';
    if(c.id){its.type='button';its.onclick=async()=>{try{if(!jobs.has(c.id))take(await api('GET','/api/jobs/'+c.id));before_.delete(c.id);chatting=null;open_job(c.id)}catch(e){note=e.message;chatting=null;ui()}}}
    box.append(its)}
  box.scrollTop=box.scrollHeight}
$('#past').onclick=async()=>{if(chatting){chatting=null;return ui()}
  try{chatting=await api('GET','/api/history')}catch(e){note=e.message}
  ui()};

function foot(j){
  const q=$('#q'),go=$('#go'),asking=!!(j&&j.state==='question'),running=!rp&&!!(j&&stOf(j)==='work');
  const off=!!rp||(!me.owner&&!me.visitors);
  q.disabled=off||running;go.disabled=off;
  /* Enter sends, so the button is only here to stop a job. */
  go.hidden=!running;
  q.placeholder=rp?'This is a replay':running?'Working on it':asking?'Your answer':'Tell Orbit what to do';
  q.maxLength=8000;
  $('#add').hidden=!me.owner||!!rp;voiceUi();grow()}
function open_job(id){note='';limited=false;cur=id;draft=false;shut();ui()}
async function post(what,body){
  const id=cur;note='';
  try{take(await api('POST',`/api/jobs/${id}/${what}`,body))}catch(e){note=e.message}
  ui()}
async function begin(text){
  note='';limited=false;$('#go').disabled=true;
  try{const made=await api('POST','/api/jobs',{request:text});take(made);cur=made.id;draft=false;$('#q').value='';await whoami()}
  catch(e){note=e.message;limited=!!e.replay;cur='';draft=false;if(e.replay)me.replay=true}
  ui();if(limited&&!job())act([['Watch the replay',watch]])}
async function whoami(){try{me=await api('GET','/api/me')}catch{}}
async function loadTeam(){try{team=await api('GET','/api/team')}catch{}}

const A3=['low','medium','high'];
let MD={};
const DX=186,DY=134,DR=86,pol=(a,R)=>[DX+Math.cos(a*Math.PI/180)*R,DY+Math.sin(a*Math.PI/180)*R],ang=(i,n)=>150+240*i/(n-1);
function dial(){const l=MD[sel.m]&&MD[sel.m].length?MD[sel.m]:(MD[sel.m]=A3);if(!l.includes(sel.e))sel.e=l[l.length-1];const [x0,y0]=pol(150,DR),[x1,y1]=pol(390,DR),arc=`M${x0} ${y0}A${DR} ${DR} 0 1 1 ${x1} ${y1}`;$('#dial').innerHTML=`<circle class="gl" cx="${DX}" cy="${DY}" r="50" fill="#ffb648" opacity="0"/><path class="tr" d="${arc}"/><path class="pg" d="${arc}" pathLength="100" stroke-dasharray="100 200"/>${l.map((e,i)=>{const a=ang(i,Math.max(2,l.length)),[x,y]=pol(a,DR),[tx,ty]=pol(a,DR+23),c=Math.cos(a*Math.PI/180);return `<g class="st" data-i="${i}"><circle cx="${x}" cy="${y}" r="3.500" fill="#fff" opacity=".7"/><text x="${tx}" y="${ty+5}" style="text-anchor:${c<-.25?'end':c>.25?'start':'middle'}">${e}</text></g>`}).join('')}<g transform="translate(${DX} ${DY}) scale(2.250)"><g id="big"></g></g><text x="${DX}" y="${DY+84}" text-anchor="middle" style="font:600 21px Hand;fill:#fff">${sel.k===3?'Orbit':'All '+K[sel.k].n+'s'}</text><g class="hd" role="slider" tabindex="0" aria-label="How hard it thinks" aria-valuemin="0" aria-valuemax="${l.length-1}"><circle cx="${DX+DR}" cy="${DY}" r="13" fill="#ffb648" stroke="#211d49" stroke-width="3.500"/></g>`;level(l.indexOf(sel.e));const d=$('#mn2');d.textContent='';const span=document.createElement('span'),small=document.createElement('small');span.textContent=sel.m;small.textContent=team.models.length>1?'connected':'the connected model';span.append(small);d.append(span)}
let bigF='';function level(i){const l=MD[sel.m],q=i/(l.length-1),f=q>.99&&l.length>3?'max':q>.6?'focus':q>.2?'work':'idle';sel.e=l[i];$('#dial .hd').style.transform=`rotate(${ang(i,l.length)}deg)`;$('#dial .hd').setAttribute('aria-valuenow',i);$('#dial .hd').setAttribute('aria-valuetext',l[i]);$('#dial .pg').style.strokeDashoffset=100-q*100+(i?0:.01);$('#dial .pg').style.opacity=i?1:0;const g=$('#dial .gl');g.setAttribute('r',46+q*22);g.style.opacity=q*.28;document.querySelectorAll('.st').forEach((e,k)=>e.classList.toggle('is',k===i));const F=q>.6&&f!=='max'?'focus':f;$('#big').innerHTML=body(sel.k,F)}
function open_(h){
  if(rp||!me.owner){only=h.k;who();setView(1);return}
  fan(false);dshut();sel&&sel.g&&sel.g.classList.remove('sel');sel=h;h.g.classList.add('sel');
  const r=team.roles[h.k===3?'orbit':NAMES[h.k]];if(!r)return;sel.m=r.model;sel.e=r.effort;
  $('#fx').style.transformOrigin=`${((h.X||CX)/3.72).toFixed(1)}% ${(((h.Y||CY)+48)/4.34).toFixed(1)}%`;
  dial();$('#sm').textContent='Save';$('#rm').textContent='Remove one';$('#rm').hidden=r.count<2;$('#fx').classList.add('on')}
{const D=$('#dial'),near=e=>{const R=D.getBoundingClientRect(),q=372/R.width,x=(e.clientX-R.left)*q-DX,y=(e.clientY-R.top)*q-DY;let a=Math.atan2(y,x)*180/Math.PI;if(a<90)a+=360;const n=MD[sel.m].length;return Math.max(0,Math.min(n-1,Math.round((Math.max(150,Math.min(390,a))-150)/240*(n-1))))};let dr=false,lastI=-1;const mv=e=>{const i=near(e);if(i!==lastI){lastI=i;level(i)}};D.onpointerdown=e=>{if(!sel)return;dr=true;lastI=-1;D.setPointerCapture(e.pointerId);mv(e)};D.onpointermove=e=>dr&&mv(e);D.onpointerup=D.onpointercancel=()=>dr=false;D.onkeydown=e=>{const n=MD[sel.m].length,i=MD[sel.m].indexOf(sel.e),k={ArrowRight:1,ArrowUp:1,ArrowLeft:-1,ArrowDown:-1}[e.key];if(k){e.preventDefault();level(Math.max(0,Math.min(n-1,i+k)))}}
const sw=k=>{if(!sel||!team.models.length)return;const L=team.models.map(m=>m.name);sel.m=L[(L.indexOf(sel.m)+k+L.length)%L.length];$('#mn2').style.setProperty('--dx',k*16+'px');dial()};$('#pv').onclick=()=>sw(-1);$('#nxm').onclick=()=>sw(1)}
function shut(){sel&&sel.g&&sel.g.classList.remove('sel');sel=null;over=false;$('#fx').classList.remove('on')}
async function change(path,body){note='';try{team=await api('PUT',path,body);models()}catch(e){note=e.message}ui()}
function models(){MD=Object.fromEntries(team.models.map(m=>[m.name,[...m.levels]]))}
async function save(){const h=sel;if(!h)return;const role=h.k===3?'orbit':NAMES[h.k],r=team.roles[role],m=h.m,e=h.e;shut();if(r&&(r.model!==m||r.effort!==e))await change('/api/team/'+role,{model:m,effort:e})}

const WHO=[['Scout','#ffd062'],['Builder','#7fd9c4'],['Breaker','#ff9f8a'],['Orbit','#b9b5ff'],['You','#ffb648'],['Memory','#c9b8ff'],['Checks, plain code','#8fd4ff']];
const ico=(w,f)=>w<4?`<svg viewBox="-24 -26 48 48" aria-hidden="true">${body(w,f||'work')}</svg>`:`<svg viewBox="-24 -24 48 48" aria-hidden="true"><circle r="18" fill="${WHO[w][1]}"/>${w===5?`<path d="${DK[0].p}" fill="none" stroke="${INK}" stroke-width="2" stroke-linejoin="round"/>`:w===6?`<path d="M-8 -5h16M-8 0h7M2 4l3 3l6 -7" fill="none" stroke="${INK}" stroke-width="2.600" stroke-linecap="round" stroke-linejoin="round"/>`:`<circle cy="-4" r="5" fill="${INK}"/><path d="M-9 10q9 -12 18 0" fill="${INK}"/>`}</svg>`;
let view=0,only=-1,drawn='',shown=0,again=null;
/* Text is set as text, never as markup. Addresses in it become links. */
function write(el,text){el.textContent='';String(text).split(/(https?:\/\/[^\s"<>)\]]+)/).forEach((part,i)=>{if(i%2){const a=document.createElement('a');const url=part.replace(/[.,:;!?]+$/,'');a.href=url;a.textContent=url;a.target='_blank';a.rel='noopener noreferrer nofollow';a.onclick=e=>e.stopPropagation();el.append(a,part.slice(url.length))}else if(part)el.append(part)})}
function bubble(p,i){const b=document.createElement('div');b.tabIndex=0;b.className='m'+(p.who===4?' you':'');b.style.setProperty('--c',WHO[p.who][1]);if(p.detail){b.setAttribute('role','button');b.setAttribute('aria-expanded','false')}
  b.innerHTML=ico(p.who,p.face)+`<span class="bu"><b></b><span class="tx"></span>${p.detail?'<span class="dt"></span>':''}</span>`;b.querySelector('b').textContent=p.name||WHO[p.who][0];write(b.querySelector('.tx'),p.text);if(p.detail)write(b.querySelector('.dt'),p.detail);b.dataset.i=i;
  if(p.detail){const flip=()=>b.setAttribute('aria-expanded',b.getAttribute('aria-expanded')!=='true');b.onclick=flip;b.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();flip()}}}
  return b}
function feed(force){
  const F=$('#feed'),j=job(),log=j?j.messages:[],key=(j?j.id:'')+':'+only+(rp?'r':'');
  const end=again&&again.id===key?again.n:log.length;
  if(force||drawn!==key||shown>end){drawn=key;shown=0;F.innerHTML=''}
  const bottom=F.scrollHeight-F.scrollTop-F.clientHeight<40,before=shown;
  F.querySelectorAll('.typing,.empty,#again').forEach(e=>e.remove());
  for(;shown<end;shown++){const p=log[shown];if(only<0||p.who===only)F.append(bubble(p,shown))}
  if(!F.querySelector('.m'))F.insertAdjacentHTML('beforeend',`<p class="empty">${only<0?'Nothing posted yet.<br>Give Orbit a job.':WHO[only][0]+' has not posted yet.'}</p>`);
  if(st==='work'||(again&&again.id===key))F.insertAdjacentHTML('beforeend','<span class="typing" aria-label="Someone is writing"><u></u><u></u><u></u></span>');
  else if(log.length>2&&!rp){const a=document.createElement('button');a.id='again';a.type='button';a.textContent='Scroll through it again';a.onclick=()=>{const r=again={id:key,n:0};feed(true);const step=()=>{if(again!==r)return;if(++r.n>=log.length)again=null;if(view)feed();if(again===r)setTimeout(step,850)};setTimeout(step,500)};F.append(a)}
  if(bottom||force||shown-before>0&&bottom)F.scrollTop=F.scrollHeight}
function who(){$('#who').querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',only<0||+x.dataset.w===only))}
$('#who').innerHTML=[3,0,1,2,6,5,4].map(w=>`<button type="button" data-w="${w}" aria-pressed="true" aria-label="${WHO[w][0]}" title="${WHO[w][0]}">${ico(w,'work')}</button>`).join('');
$('#who').onclick=e=>{const b=e.target.closest('button');if(!b)return;const w=+b.dataset.w;only=only===w?-1:w;who();feed(true)};
const setView=v=>{view=v;shut();dshut();$('#w').classList.toggle('board',!!v);$('#vh').setAttribute('aria-pressed',!v);$('#vb').setAttribute('aria-pressed',!!v);if(v){$('#nw').classList.remove('new');feed(true)}ui()};
$('#vh').onclick=()=>setView(0);$('#vb').onclick=()=>setView(1);

async function dopen(i){fan(false);shut();const d=dsel=DK[i];$('#dn').textContent=d.n+(d.on?'':' · coming');$('#dd').textContent=d.d;$('#dt').hidden=true;$('#dw').hidden=true;
  /* The card drops from the header, where its button is. */
  const e=$('#dc');e.style.left=Math.max(12,$('#w').clientWidth-268-12)+'px';e.style.top='52px';e.style.bottom='auto';e.classList.add('on');
  if(!d.on||rp)return;
  $('#dd').textContent='Looking…';
  try{const m=await api('GET','/api/memory');if(dsel!==d)return;remembered(m)}
  catch(err){if(dsel===d)$('#dd').textContent=err.message}}
/* What is remembered. The owner can delete any of it: a second press does it. */
function remembered(m){
  const k={lessons:'Lesson',tools:'Program',likes:'Your answer'},P=$('#dd');
  P.textContent=m.off?'Memory cannot be reached.':m.items.length?'':'Nothing remembered yet.';
  if(m.off)return;
  m.items.slice(0,me.owner?30:4).forEach(x=>{const row=document.createElement('span');row.className='mem';
    const text=document.createElement('span');text.textContent=`${k[x.kind]}: ${x.text.slice(0,120)}`;
    const from=[x.job&&`job: ${x.job}`,x.file&&`file: ${x.file}`].filter(Boolean).join(' · ');
    if(from){const s=document.createElement('small');s.textContent=from;text.append(s)}
    row.append(text);
    if(me.owner&&x.id){const b=document.createElement('button');b.type='button';b.textContent='Delete';
      b.onclick=async()=>{if(b.textContent==='Delete'){b.textContent='Sure?';return}b.disabled=true;
        try{await api('DELETE',`/api/memory/${x.kind}/${x.id}`);row.remove()}catch(err){b.disabled=false;b.textContent=err.message}};
      row.append(b)}
    P.append(row)})}

$('#cx').onclick=()=>save();$('#sm').onclick=()=>save();
$('#rm').onclick=()=>{const h=sel;if(!h||h.k===3)return;const role=NAMES[h.k],n=team.roles[role].count;shut();if(n>1)change('/api/team/'+role,{count:n-1})};
const fan=v=>{v=v&&me.owner;$('#fan').classList.toggle('on',v);$('#add').setAttribute('aria-expanded',v);$('#add').setAttribute('aria-label',v?'Done adding':'Add a helper');if(v){cur='';draft=true;note='';ui();fanState()}};
$('#add').onclick=()=>fan(!$('#fan').classList.contains('on'));
function fanState(){[...$('#fan').children].forEach((b,k)=>{if(k<3)b.disabled=(team.roles[NAMES[k]]?.count||1)>5})}
[0,1,2,3].forEach(k=>{const b=document.createElement('button');b.type='button';b.innerHTML=`<svg viewBox="-26 -26 52 52" aria-hidden="true">${body(k,k===3?'done':'work').replace(/<g transform="translate\(15 -15\).*?<\/g><\/g>/,'')}</svg>${k===3?'Auto':K[k].n}`;b.setAttribute('aria-label',k===3?'Let Orbit pick how many helpers a job needs':'Add a '+K[k].n);
  b.onclick=async()=>{if(k===3){await change('/api/auto',{always_all:false});note='Orbit will use only as many as a job needs.';fan(false);return ui()}const role=NAMES[k],n=team.roles[role]?.count||1;if(n<6)await change('/api/team/'+role,{count:n+1});fanState()};$('#fan').append(b)});
/* The box grows with what is in it, to six lines, so that spoken words can be read and fixed. */
function grow(){const q=$('#q');q.style.height='46px';if(q.value)q.style.height=Math.min(146,q.scrollHeight)+'px';q.scrollTop=q.scrollHeight}
$('#q').addEventListener('input',grow);
/* Enter sends. Shift+Enter starts a new line, and a pasted program keeps its lines. */
$('#q').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('#ask').requestSubmit()}};
$('#ask').onsubmit=e=>{e.preventDefault();fan(false);shut();const j=job(),v=$('#q').value.trim();
  if(rp)return;
  if(j&&stOf(j)==='work')return post('stop');
  if(j&&j.state==='question'){if(!v)return;$('#q').value='';return post('answer',{answer:v,task_id:j.question?.task||null})}
  if(!v){note='Write what you want done.';return ui()}
  begin(v)};

/* The replay: a recorded run, played back. It calls nothing but the file the server holds. */
async function watch(){
  note='';try{const data=await api('GET','/api/replay');play(data)}catch(e){note=e.message;ui()}}
function play(data){
  if(rp)clearTimeout(rp.timer);
  const run=rp={data,recorded:data.recorded.slice(0,10),i:-1,job:null,timer:0};only=-1;who();drawn='';
  const step=()=>{if(rp!==run)return;const f=data.frames[++run.i];if(!f)return;
    const before=run.job?run.job.messages.length:0;
    run.job={...f,messages:data.messages.slice(0,f.shown)};
    if(data.messages.slice(before,f.shown).some(m=>m.who===5))fly(0);
    ui();
    const next=data.frames[run.i+1];if(next){const gap=(next.at-f.at)*1000,shows=next.shown>f.shown?900:250;run.timer=setTimeout(step,still?40:Math.max(shows,Math.min(2200,gap/3)))}};
  step()}
function leave(){if(!rp)return;clearTimeout(rp.timer);rp=null;drawn='';cur='';note='';limited=false;connect();ui()}

/* The live stream of this person's own jobs. The sign-in travels in a cookie, not the address. */
function connect(){
  if(feedSource||(!me.owner&&!me.visitors))return;
  const s=feedSource=new EventSource('/api/feed');
  s.onmessage=e=>{const j=JSON.parse(e.data),old=jobs.get(j.id);
    if(old){const fresh=j.messages.slice(old.messages.length);if(fresh.some(m=>m.who===5))fly(0);if(!view&&fresh.length&&j.id===cur)$('#nw').classList.add('new')}
    take(j);if(ready&&!rp)ui();
    if(old&&RUNNING.includes(old.state)&&!RUNNING.includes(j.state))whoami().then(()=>ui())};
  s.addEventListener('ready',()=>{const first=!ready;ready=true;if(first&&!rp){tuck();const busy=newest().find(x=>['work','need'].includes(stOf(x)));cur=busy?busy.id:''}if(!rp)ui()});
  s.onopen=()=>{if(note===LOST){note='';ui()}};
  s.onerror=()=>{if(s.readyState===2){feedSource=null;note=LOST;ui();setTimeout(connect,8000)}}}
const LOST='Lost the connection. Trying again.';
function disconnect(){feedSource&&feedSource.close();feedSource=null}
/* A hidden page lets go after a while, so that an idle Orbit can sleep. */
let away=0;document.addEventListener('visibilitychange',()=>{clearTimeout(away);if(document.hidden)away=setTimeout(disconnect,120000);else connect()});

function signin(){const d=$('#in');d.hidden=!d.hidden;$('#inf').hidden=me.owner;$('#out').hidden=!me.owner;$('#inm').textContent=me.owner?'Signed in as the owner.':'The owner signs in with the key.';if(!d.hidden&&!me.owner)$('#key').focus()}
$('#own').onclick=signin;

/* Voice, for the owner. With the mic button the words land in the box, to be sent by hand. Nothing is stored. */
let taping=null,aloud=false;
try{aloud=localStorage.getItem('aloud')==='1'}catch{}
/* The app forgets the page's storage when it closes, so it keeps this itself. It speaks unless told not to. */
if(P.has('app'))aloud=P.get('aloud')!=='0';
function voiceUi(){$('#mic').hidden=$('#loud').hidden=!me.voice||!!rp;$('#loud').setAttribute('aria-pressed',aloud);
  $('#mic').classList.toggle('on',!!taping);$('#mic').setAttribute('aria-label',taping?'Stop recording':'Speak')}
/* With `bar` the app is listening: it stops by itself when you do, and takes the words itself. */
let dropped=false;
async function record(bar){
  if(taping){taping.stop();return}
  hush();
  const said=document.body.dataset;dropped=false;note='';
  let stream;try{if(!me.voice)throw 0;stream=await navigator.mediaDevices.getUserMedia({audio:true})}catch{if(bar===true){said.voice='failed';return}note='I cannot use the microphone. Allow it in the browser.';return ui()}
  const rec=new MediaRecorder(stream),parts=[],limit=setTimeout(()=>rec.state==='recording'&&rec.stop(),60000);
  const q=$('#q'),before=q.value?q.value+' ':'';let asking=false,last='',changed=Date.now(),misses=0;
  const heard=async()=>{const kind=(rec.mimeType||'audio/webm').split(';')[0];
    const r=await fetch('/api/listen',{method:'POST',headers:{'X-Orbit':'1','Content-Type':kind},body:new Blob(parts,{type:kind})});
    const found=await r.json().catch(()=>({}));
    if(!r.ok)throw new Error(found.detail||'Something went wrong. Try again.');
    return found.words};
  const show=words=>{said.heard=words;if(bar!==true){q.value=before+words;grow()}};
  /* While the recording runs, everything so far is written out again about once a second. */
  rec.ondataavailable=async e=>{parts.push(e.data);
    if(asking||rec.state!=='recording')return;asking=true;
    try{const words=await heard();if(rec.state==='recording'){
      if(words&&words!==last){last=words;changed=Date.now();show(words)}
      /* Words that have stopped changing mean you have stopped; none at all means nothing was said. */
      else if(bar===true&&Date.now()-changed>(last?1600:7000))rec.stop()}misses=0}
    catch{if(bar===true&&++misses===3&&rec.state==='recording')rec.stop()}
    asking=false};
  rec.onstop=async()=>{clearTimeout(limit);stream.getTracks().forEach(t=>t.stop());taping=null;
    if(dropped){said.voice='';said.heard='';note='';return ui()}
    said.voice='writing';note='Writing your words…';ui();
    let how='done';
    try{const words=await heard();note=words?'Check the words, then press Enter.':'I heard no words.';
      if(words){show(words);if(bar!==true)q.focus()}else said.heard=''}
    catch(err){note=err.message;how='failed'}
    if(bar===true)note='';said.voice=bar===true?how:'';ui()};
  rec.start(900);taping=rec;said.voice='listening';said.heard='';note='Listening. Press the mic again to stop.';ui()}
/* What the Windows app calls. */
window.orbitListen=()=>{hush();if(!taping)record(true)};
window.orbitStop=()=>{taping&&taping.stop()};
window.orbitCancel=()=>{hush();dropped=true;taping&&taping.stop();document.body.dataset.voice=''};
window.orbitSay=text=>readOut(text);
window.orbitHush=()=>hush();
window.orbitFresh=()=>{if(rp)return;tuck();const busy=newest().find(x=>['work','need'].includes(stOf(x)));cur=busy?busy.id:'';draft=false;note='';ui()};
window.orbitShow=id=>{before_.delete(id);cur=id;draft=false;note='';ui()};
/* Whatever is being said can be cut off: one voice at a time, and none once you start to talk. */
let speaking=null,said_=0;
function hush(){said_++;if(speaking){speaking.pause();speaking=null}}
async function readOut(text){
  if(!aloud||!me.voice||rp||!text||text.length>500)return;
  hush();const mine=said_;
  try{const r=await fetch('/api/speak',{method:'POST',headers:{'X-Orbit':'1','Content-Type':'application/json'},body:JSON.stringify({text})});
    if(!r.ok)return;const url=URL.createObjectURL(await r.blob());
    if(mine!==said_)return URL.revokeObjectURL(url);
    speaking=new Audio(url);speaking.onended=()=>URL.revokeObjectURL(url);await speaking.play()}catch{}}
addEventListener('keydown',e=>{if(e.key==='Escape')hush()});
$('#mic').onclick=()=>record(false);
$('#loud').onclick=()=>{aloud=!aloud;try{localStorage.setItem('aloud',aloud?'1':'0')}catch{}if(P.has('app'))console.log(aloud?'orbit-app:aloud':'orbit-app:silent');note=aloud?'I will read short answers aloud.':'I will stay quiet.';ui()};
$('#inf').onsubmit=async e=>{e.preventDefault();try{await api('POST','/api/login',{key:$('#key').value});$('#key').value='';location.reload()}catch(err){$('#inm').textContent=err.message}};
$('#out').onclick=async()=>{try{await api('POST','/api/logout')}catch{}location.reload()};

let z=1;$('#gr').onpointerdown=e=>{e.target.setPointerCapture(e.pointerId);const y=e.clientY,z0=z;e.target.onpointermove=m=>{z=Math.max(.75,Math.min(1.350,z0+(m.clientY-y)/600));$('#w').style.transform=`scale(${z})`};e.target.onpointerup=()=>e.target.onpointermove=null};
$('#mi').onclick=()=>{shut();fan(false);$('#w').classList.add('tiny');$('#tn').focus()};$('#tn').onclick=()=>$('#w').classList.remove('tiny');
$('#brain').onclick=()=>{dsel?dshut():dopen(0)};addEventListener('pointerdown',e=>{if(dsel&&!e.target.closest('#dc,#brain'))dshut()});
addEventListener('keydown',e=>{if(e.key==='Escape'){$('#in').hidden=true;if(dsel)dshut();else if(sel)shut();else fan(false)}});

place(0);if(!still)requestAnimationFrame(frame);
(async()=>{
  await whoami();await loadTeam();models();
  if(!me.owner&&!me.visitors){ready=true;ui();signin();return}
  /* A replay on show needs no live stream, so it holds no connection open. */
  if(P.has('replay')&&me.replay){ready=true;await watch()}else{connect();ui()}
})();
