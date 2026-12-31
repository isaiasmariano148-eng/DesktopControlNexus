
const L=document.documentElement.lang,f=n=>Number(n).toLocaleString(L),
 p=(i,v)=>{const e=document.getElementById(i);if(e&&v!=null)e.textContent=f(v)},
 j=u=>fetch(u).then(r=>{if(!r.ok)throw r.status;return r.json()});
async function gh(){const k='dcn-rel',c=JSON.parse(localStorage.getItem(k)||'null');
 if(c&&Date.now()-c.t<6e5)return c.n;let n=0;
 for(let g=1;g<6;g++){const r=await j('https://api.github.com/repos/isaiasmariano148-eng/DesktopControlNexus/releases?per_page=100&page='+g);
  r.forEach(x=>x.assets.forEach(a=>{if(/\.(exe|mcpb)$/.test(a.name))n+=a.download_count}));if(r.length<100)break}
 localStorage.setItem(k,JSON.stringify({t:Date.now(),n}));return n}
if(document.getElementById('n-inst')){
 gh().then(n=>p('n-inst',n)).catch(()=>{});
 j('https://desktop-control-nexus-telemetry.nexus-befree.workers.dev/api/telemetry/summary').then(d=>p('n-ativ',d.total_active)).catch(()=>{});
 j('https://api.npmjs.org/downloads/range/2026-08-01:'+new Date().toISOString().slice(0,10)+'/desktop-control-nexus').then(d=>p('n-npm',d.downloads.reduce((a,x)=>a+x.downloads,0))).catch(()=>{});
}
const visto=sessionStorage.getItem('v'),teste=/[?&]teste/.test(location.search)||navigator.webdriver;
j('https://abacus.jasoncameron.dev/'+(visto||teste?'get':'hit')+'/dcn-nexus-site/visits').then(d=>{if(!teste)sessionStorage.setItem('v',1);p('n-vis',d.value)}).catch(()=>{});
if(/Android|iPhone|iPad|iPod/i.test(navigator.userAgent))document.querySelectorAll('.ph').forEach(e=>{e.hidden=false;e.querySelector('button').onclick=()=>navigator.share?navigator.share({title:document.title,url:location.href}).catch(()=>{}):navigator.clipboard.writeText(location.href)});
document.querySelectorAll('.cmd button').forEach(b=>b.onclick=()=>navigator.clipboard.writeText(b.previousElementSibling.textContent).then(()=>{const t=b.textContent;b.textContent=b.dataset.ok;setTimeout(()=>b.textContent=t,1600)}));
