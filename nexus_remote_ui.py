"""Page part of the attended remote control: HTML and JavaScript placed inside nexus_ui.HTML_TEMPLATE.

The code typed by the guest never leaves the two PCs. It is turned (PBKDF2) into a room number and a key;
the meeting point only sees notes encrypted with that key. Video, input and files then go straight from
one browser to the other (WebRTC, DTLS). The controlled PC re-checks every action in nexus_remote_session.
"""

REMOTE_HTML = r'''
<div id="meshPairPanel" class="note hidden" style="margin-top:10px;padding:14px;border:1px solid rgba(56,189,248,.38);border-radius:12px">
  <div class="row" style="justify-content:space-between;align-items:center;margin:0 0 10px">
    <strong style="font-size:14.5px" data-rs="title"></strong>
    <button id="btnClosePairPanel" class="btn" type="button" style="padding:3px 8px" aria-label="Fechar">✕</button>
  </div>
  <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px">
    <div style="border:1px solid var(--border);border-radius:10px;padding:12px">
      <strong data-rs="hostTitle"></strong>
      <p style="font-size:12px;margin:6px 0 10px" data-rs="hostHelp"></p>
      <button id="rsHostStart" class="btn primary" type="button" data-rs="hostBtn"></button>
      <button id="rsHostEnd" class="btn danger hidden" type="button" data-rs="end"></button>
      <div id="rsCode" class="hidden" style="font-size:25px;font-weight:800;letter-spacing:1.5px;margin:12px 0 2px;color:#38bdf8;user-select:all"></div>
      <button id="rsRepLast" class="btn" type="button" data-rs="repLast"></button>
      <div id="rsHostMsg" role="status" aria-live="polite" style="font-size:12.5px;margin-top:8px"></div>
    </div>
    <div style="border:1px solid var(--border);border-radius:10px;padding:12px">
      <strong data-rs="guestTitle"></strong>
      <p style="font-size:12px;margin:6px 0 10px" data-rs="guestHelp"></p>
      <input id="rsGuestName" class="field" maxlength="60" autocomplete="off" style="margin:0 0 8px">
      <input id="rsGuestCode" class="field" maxlength="16" autocomplete="off" placeholder="XXXX-XXXX-XXXX" style="margin:0 0 8px;text-transform:uppercase">
      <button id="rsGuestGo" class="btn primary" type="button" data-rs="guestBtn"></button>
      <div id="rsGuestMsg" role="status" aria-live="polite" style="font-size:12.5px;margin-top:8px"></div>
    </div>
  </div>
</div>
'''

REMOTE_OVERLAYS = r'''
<div id="rsAsk" class="modal-backdrop hidden" role="dialog" aria-modal="true" aria-labelledby="rsAskTitle" style="z-index:9998">
  <div class="card" style="max-width:480px;width:92%;margin:auto;padding:20px">
    <h3 id="rsAskTitle" style="margin:0 0 8px" data-rs="askTitle"></h3>
    <p style="font-size:14px;line-height:1.5;margin:0 0 6px"><strong id="rsAskWho"></strong> <span data-rs="askText"></span></p>
    <p style="font-size:12.5px;margin:0 0 12px;color:#fca5a5" data-rs="askWarn"></p>
    <div id="rsPerms" style="display:grid;gap:7px;font-size:13.5px;margin-bottom:12px">
      <label><input type="radio" name="rsLevel" value="view"> <span data-rs="lvView"></span></label>
      <label><input type="radio" name="rsLevel" value="part" checked> <span data-rs="lvPart"></span></label>
      <div id="rsPart" style="padding-left:24px;display:grid;gap:5px">
        <label><input type="checkbox" value="control" checked> <span data-rs="pControl"></span></label>
        <label><input type="checkbox" value="clipboard"> <span data-rs="pClip"></span></label>
        <label><input type="checkbox" value="files"> <span data-rs="pFiles"></span></label>
      </div>
      <label><input type="radio" name="rsLevel" value="full"> <span data-rs="lvFull"></span></label>
      <label><span data-rs="time"></span> <select id="rsMinutes" class="sel"><option value="15">15 min</option><option value="30" selected>30 min</option><option value="60">1 h</option><option value="120">2 h</option><option value="240">4 h</option></select></label>
    </div>
    <p style="font-size:12px;margin:0 0 12px" data-rs="askNext"></p>
    <div class="row" style="justify-content:flex-end;margin:0">
      <button id="rsRefuse" class="btn danger" type="button" data-rs="refuse"></button>
      <button id="rsAccept" class="btn primary" type="button" data-rs="accept"></button>
    </div>
  </div>
</div>
<div id="rsReport" class="modal-backdrop hidden" role="dialog" aria-modal="true" aria-labelledby="rsRepTitle" style="z-index:9997">
  <div class="card" style="max-width:680px;width:94%;max-height:86vh;margin:auto;padding:20px;display:flex;flex-direction:column">
    <h3 id="rsRepTitle" style="margin:0 0 6px" data-rs="repTitle"></h3>
    <div id="rsRepHead" role="status" aria-live="polite" style="font-size:13.5px;margin-bottom:8px"></div>
    <div id="rsRepList" style="overflow:auto;flex:1;min-height:0"></div>
    <div class="row" style="justify-content:flex-end;margin:12px 0 0"><button id="rsRepSave" class="btn hidden" type="button"></button><button id="rsRepClose" class="btn primary" type="button" data-rs="repClose"></button></div>
  </div>
</div>
<div id="rsView" class="hidden" style="position:fixed;inset:0;z-index:9999;background:#020617;display:flex;flex-direction:column">
  <div class="row" style="margin:0;padding:7px 12px;gap:8px;align-items:center;flex-wrap:wrap;background:#0f172a">
    <strong id="rsViewWho" style="color:#e2e8f0"></strong><span id="rsViewInfo" style="font-size:12px;color:#94a3b8;flex:1"></span>
    <button id="rsCtrlBtn" class="btn" type="button"></button>
    <button id="rsClipGet" class="btn" type="button" data-rs="clipGet"></button>
    <button id="rsClipSet" class="btn" type="button" data-rs="clipSet"></button>
    <button id="rsFilesBtn" class="btn" type="button" data-rs="files"></button>
    <button id="rsCad" class="btn" type="button">Win</button>
    <button id="rsFull" class="btn" type="button" data-rs="full"></button>
    <button id="rsLeave" class="btn danger" type="button" data-rs="end"></button>
  </div>
  <div id="rsStage" style="position:relative;flex:1;min-height:0;display:flex;align-items:center;justify-content:center;overflow:hidden">
    <video id="rsVideo" autoplay playsinline muted style="max-width:100%;max-height:100%;outline:none"></video>
    <textarea id="rsKeys" aria-label="Teclado remoto" autocomplete="off" autocapitalize="off" spellcheck="false" style="position:absolute;left:0;top:0;width:1px;height:1px;opacity:0;border:0;padding:0;resize:none"></textarea>
    <div id="rsFiles" class="hidden" style="position:absolute;right:0;top:0;bottom:0;width:min(420px,95%);background:#0f172a;color:#e2e8f0;padding:12px;overflow:auto;border-left:1px solid #334155">
      <div class="row" style="margin:0 0 8px;gap:6px"><button id="rsUp" class="btn" type="button">↑</button><button id="rsSend" class="btn primary" type="button" data-rs="sendFile"></button><input id="rsPick" type="file" class="hidden"></div>
      <div id="rsPath" style="font-size:12px;word-break:break-all;margin-bottom:6px"></div>
      <div id="rsFileMsg" role="status" style="font-size:12px;color:#7dd3fc;min-height:18px"></div>
      <div id="rsList"></div>
    </div>
  </div>
</div>
'''

REMOTE_JS = r'''
// --- Attended remote control between two PCs (WebRTC). The controlled PC re-checks everything in Python. ---
const RS=(()=>{
const T={
pt:{title:'Controle remoto entre dois computadores',hostTitle:'Permitir que controlem ESTE PC',hostHelp:'Gere um código e passe só para quem você conhece. Nada acontece sem você aceitar.',hostBtn:'Gerar código',end:'Encerrar',guestTitle:'Controlar OUTRO PC',guestHelp:'Peça o código à pessoa que está no outro computador, com o Desktop Control Nexus aberto. Basta um dos dois ter o plano Pro, Ultra ou Empresas.',guestBtn:'Conectar',yourName:'Seu nome (a outra pessoa vai ver)',
askTitle:'Permitir o controle deste computador?',askText:'quer acessar este computador. Tem certeza que deseja aceitar?',askWarn:'Banco, suporte técnico ou empresa que ligou para você não precisa disso. Se não conhece a pessoa, recuse.',lvView:'Só ver a tela',lvPart:'Acesso parcial. Escolha o que liberar:',lvFull:'Acesso total: mouse, teclado, copiar e colar, arquivos de todas as pastas, instalar e desinstalar',pControl:'Usar mouse e teclado',pClip:'Copiar e colar texto',pFiles:'Ver, baixar e enviar arquivos nas pastas autorizadas no app',time:'Encerrar sozinho depois de',askNext:'Depois de aceitar, o navegador pergunta qual tela mostrar: escolha "Tela inteira". Uma faixa vermelha fica embaixo da tela. Seu mouse e seu teclado sempre têm prioridade. Para cortar na hora: botão Encerrar ou tecla Esc 3 vezes. Só você pode dar mais tempo, no botão +30 min ou com Ctrl+Shift+F9. No fim, você recebe um relatório do que mudou.',refuse:'Recusar',accept:'Aceitar e escolher a tela',
clipGet:'Copiar de lá',clipSet:'Colar lá',files:'Arquivos',full:'Tela cheia',sendFile:'Enviar arquivo',wait:'Passe este código. Aguardando a outra pessoa (vale 5 minutos)…',opening:'Abrindo o aviso na tela…',connecting:'Conectando…',on:'está conectado a este PC. Para parar, use o aviso vermelho ou o botão Encerrar.',asking:'Pedido enviado. Aguarde a pessoa aceitar no outro computador…',refused:'A pessoa recusou o acesso.',plan:'Para usar o controle remoto, um dos dois computadores precisa ter o plano Pro, Ultra ou Empresas. Basta um.',badcode:'Código com 12 letras e números, por favor.',noanswer:'Ninguém respondeu. Confira o código ou peça um novo.',failed:'Não foi possível ligar os dois computadores direto. A rede de um deles bloqueia esse tipo de conexão. Tente outra rede ou o celular como roteador.',over:'Sessão encerrada.',time_limit:'Sessão encerrada: o tempo acabou.',connection_lost:'Sessão encerrada: a conexão caiu.',expired_code:'O código venceu. Gere outro.',ended_here:'Sessão encerrada neste PC.',owner_key:'Sessão encerrada: você apertou Esc 3 vezes.',ownerUsing:'O dono do computador está usando o mouse ou o teclado. Aguarde.',repTitle:'O que mudou neste computador',repLast:'Último relatório',repWait:'Comparando o computador antes e depois do acesso. Pode levar alguns minutos…',repNone:'Ainda não houve acesso remoto para mostrar.',repFail:'Não foi possível montar o relatório. Faça uma verificação completa no antivírus.',repClean:'Nenhuma mudança encontrada.',repMiss:'Não foi possível conferir:',repNote:'O relatório ajuda, mas não garante que não haja ameaça. Atualizações automáticas e programas que você mesmo abriu também podem aparecer. Cópia salva em:',repClose:'Fechar',todo:'O que fazer:',danger:'Verifique já',check:'Duvidoso',ok:'Parece seguro',nDanger:'para verificar já',nCheck:'duvidosos',nOk:'parecem seguros',needscreen:'Escolha "Tela inteira" para o mouse funcionar. A sessão foi encerrada.',ctlOn:'Controle: ligado',ctlOff:'Controle: desligado',nocontrol:'Só visualização',copied:'Texto copiado para este PC.',pasted:'Texto enviado para lá.',downloading:'Baixando',sending:'Enviando',done:'Pronto',browser:'Use o Chrome ou o Edge para compartilhar a tela.',privacy:'* Não recebemos seus arquivos, telas, teclas nem comandos. O app envia um aviso anônimo de ativação (identificador da instalação, plano, versão e origem), no máximo a cada 12 horas ou quando a conta ou o plano muda. Licenças pagas e atualizações também usam a internet. Detalhes na Política de Privacidade.'},
en:{title:'Remote control between two computers',hostTitle:'Let someone control THIS PC',hostHelp:'Create a code and give it only to someone you know. Nothing happens until you accept.',hostBtn:'Create code',end:'End',guestTitle:'Control ANOTHER PC',guestHelp:'Ask for the code from the person at the other computer, with Desktop Control Nexus open. Only one of the two needs the Pro, Ultra or Business plan.',guestBtn:'Connect',yourName:'Your name (the other person will see it)',
askTitle:'Allow control of this computer?',askText:'wants to access this computer. Are you sure you want to accept?',askWarn:'A bank, tech support or company that called you never needs this. If you do not know the person, refuse.',lvView:'View the screen only',lvPart:'Partial access. Choose what to allow:',lvFull:'Full access: mouse, keyboard, clipboard, files in every folder, install and uninstall',pControl:'Use mouse and keyboard',pClip:'Copy and paste text',pFiles:'See, download and send files in the folders authorized in the app',time:'End automatically after',askNext:'After you accept, the browser asks which screen to share: choose "Entire screen". A red bar stays at the bottom. Your own mouse and keyboard always take priority. To cut access at once: the Stop button or Esc 3 times. Only you can add time, with +30 min or Ctrl+Shift+F9. At the end you get a report of what changed.',refuse:'Refuse',accept:'Accept and choose screen',
clipGet:'Copy from there',clipSet:'Paste there',files:'Files',full:'Full screen',sendFile:'Send file',wait:'Share this code. Waiting for the other person (valid for 5 minutes)…',opening:'Opening the on-screen notice…',connecting:'Connecting…',on:'is connected to this PC. To stop, use the red notice or the End button.',asking:'Request sent. Wait for the person to accept on the other computer…',refused:'The person refused access.',plan:'Remote control needs the Pro, Ultra or Business plan on one of the two computers. One is enough.',badcode:'Please enter the 12 letters and numbers of the code.',noanswer:'No answer. Check the code or ask for a new one.',failed:'The two computers could not connect directly. One of the networks blocks this kind of connection. Try another network or a phone hotspot.',over:'Session ended.',time_limit:'Session ended: time is up.',connection_lost:'Session ended: connection lost.',expired_code:'The code expired. Create another.',ended_here:'Session ended on this PC.',owner_key:'Session ended: you pressed Esc 3 times.',ownerUsing:'The owner is using the mouse or keyboard. Please wait.',repTitle:'What changed on this computer',repLast:'Last report',repWait:'Comparing the computer before and after access. This may take a few minutes…',repNone:'There has been no remote access yet.',repFail:'The report could not be made. Run a full antivirus scan.',repClean:'No change found.',repMiss:'Could not check:',repNote:'The report helps but does not guarantee there is no threat. Automatic updates and programs you opened yourself may also appear. Copy saved at:',repClose:'Close',todo:'What to do:',danger:'Check now',check:'Doubtful',ok:'Looks safe',nDanger:'to check now',nCheck:'doubtful',nOk:'look safe',needscreen:'Choose "Entire screen" so the mouse works. The session was ended.',ctlOn:'Control: on',ctlOff:'Control: off',nocontrol:'View only',copied:'Text copied to this PC.',pasted:'Text sent.',downloading:'Downloading',sending:'Sending',done:'Done',browser:'Use Chrome or Edge to share the screen.',privacy:'* We never receive your files, screens, keystrokes or commands. The app sends an anonymous activation notice (installation identifier, plan, version and origin), at most every 12 hours or when the account or plan changes. Paid licenses and updates also use the internet. See the Privacy Policy.'}};
const t=k=>(T[currentLang==='pt'?'pt':'en'][k]||k);
const say=(id,msg)=>{const e=$(id);if(e)e.textContent=msg||'';};
const show=(id,v)=>$(id)?.classList.toggle('hidden',!v);
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
function label(){
  document.querySelectorAll('[data-rs]').forEach(e=>{e.textContent=t(e.dataset.rs);});
  if($('rsGuestName')) $('rsGuestName').placeholder=t('yourName');
}
// meeting point: every note is AES-GCM with a key that only comes from the code
const b64=u=>{let s='';for(let i=0;i<u.length;i+=8192)s+=String.fromCharCode(...u.subarray(i,i+8192));return btoa(s);};
const unb64=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
async function meet(code,side){
  const raw=code.toUpperCase().replace(/[^A-Z0-9]/g,'');
  const base=await crypto.subtle.importKey('raw',new TextEncoder().encode(raw),'PBKDF2',false,['deriveBits']);
  const bits=new Uint8Array(await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',salt:new TextEncoder().encode('dcn-remote-v1'),iterations:600000},base,384));
  const room=[...bits.subarray(0,16)].map(x=>x.toString(16).padStart(2,'0')).join('');
  const key=await crypto.subtle.importKey('raw',bits.subarray(16),'AES-GCM',false,['encrypt','decrypt']);
  const other=side==='host'?'guest':'host';
  const aad=s=>new TextEncoder().encode(room+'|'+s);
  let after=0;
  return {
    async put(obj){
      const iv=crypto.getRandomValues(new Uint8Array(12));
      const enc=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:aad(side)},key,new TextEncoder().encode(JSON.stringify(obj))));
      const all=new Uint8Array(12+enc.length);all.set(iv);all.set(enc,12);
      await api('remote-session/meeting',{op:'put',room,side,blob:b64(all)});
    },
    async wait(kinds,limit,alive){
      const end=Date.now()+limit;let miss=0;
      while(Date.now()<end&&alive()){
        let r;
        try{r=await api('remote-session/meeting',{op:'get',room,side:other,after});miss=0;}
        catch(e){if(++miss>=4)throw e;await sleep(1500);continue;}
        for(const m of r.msgs||[]){
          after=Math.max(after,m.n);
          try{
            const a=unb64(m.blob);
            const o=JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({name:'AES-GCM',iv:a.subarray(0,12),additionalData:aad(other)},key,a.subarray(12))));
            if(kinds.includes(o.k)) return o;
          }catch{}
        }
        await sleep(1200);
      }
      return null;
    }
  };
}
const newPeer=()=>new RTCPeerConnection({iceServers:[{urls:['stun:stun.cloudflare.com:3478','stun:stun.l.google.com:19302']}]});
const gathered=pc=>new Promise(r=>{
  if(pc.iceGatheringState==='complete')return r();
  const end=setTimeout(r,3000);
  pc.addEventListener('icegatheringstatechange',()=>{if(pc.iceGatheringState==='complete'){clearTimeout(end);r();}});
});

// ---------------- controlled PC ----------------
let H=null,G=null;
function hostStop(msg){
  const h=H;H=null;window.__dcnRemoteBusy=!!G;
  if(h){h.dc?.close();h.pc?.close();h.stream?.getTracks().forEach(x=>x.stop());clearInterval(h.timer);}
  $('rsCode').textContent='';show('rsAsk',false);show('rsCode',false);show('rsHostEnd',false);show('rsHostStart',true);
  document.title=h?.title||document.title;
  say('rsHostMsg',msg);
}
async function hostEnd(msg){const had=!!H?.sid;try{await api('remote-session/end',{});}catch{}hostStop(msg||t('ended_here'));if(had)report();}
// what changed on this PC, from the local app
const COLOR={danger:'#b91c1c',check:'#a16207',ok:'#15803d'};
let reportOpen=false;
async function report(){
  if(reportOpen)return;reportOpen=true;
  show('rsReport',true);$('rsRepList').replaceChildren();say('rsRepHead',t('repWait'));show('rsRepSave',false);
  try{
    let r;
    for(let i=0;i<240&&reportOpen;i++){r=await api('remote-session/report').catch(()=>null);if(r&&r.state!=='building')break;await sleep(1500);}
    if(!reportOpen)return;
    if(!r||r.state!=='ready')return say('rsRepHead',t(r&&r.state==='none'?'repNone':'repFail'));
    say('rsRepHead',r.session.peer+' · '+r.count.danger+' '+t('nDanger')+' · '+r.count.check+' '+t('nCheck')+' · '+r.count.ok+' '+t('nOk'));
    const line=(tag,css,txt)=>{const e=document.createElement(tag);e.style.cssText=css;e.textContent=txt;return e;};
    const all=r.items.map(i=>{const d=document.createElement('div');d.style.cssText='border-left:5px solid '+COLOR[i.level]+';padding:7px 11px;margin:8px 0;background:rgba(148,163,184,.12);border-radius:6px;overflow-wrap:anywhere';
      d.append(line('strong','font-size:12px;padding:1px 7px;border-radius:5px;color:#fff;background:'+COLOR[i.level],t(i.level)),line('div','font-weight:700;margin:4px 0 2px',i.kind+': '+i.name),line('div','font-size:12.5px',i.detail));
      if(i.do)d.append(line('div','font-size:12.5px;margin-top:3px',t('todo')+' '+i.do));return d;});
    if(!all.length)all.push(line('p','',t('repClean')));
    for(const f of r.session.files||[])all.push(line('div','font-size:12.5px;overflow-wrap:anywhere',(f.event==='file_sent'?'⬆ ':'⬇ ')+f.path));
    if(r.not_checked?.length)all.push(line('p','font-size:12.5px',t('repMiss')+' '+r.not_checked.join(', ')));
    all.push(line('p','font-size:11.5px;color:var(--muted)',t('repNote')+' '+r.file));
    $('rsRepList').replaceChildren(...all);
  }finally{if(!reportOpen)show('rsReport',false);}
}
async function hostStart(){
  if(!navigator.mediaDevices?.getDisplayMedia||!window.RTCPeerConnection) return say('rsHostMsg',t('browser'));
  try{
    const r=await api('remote-session/host-start',{});
    const h=H={title:document.title,covered:r.covered};window.__dcnRemoteBusy=true;
    show('rsHostStart',false);show('rsHostEnd',true);show('rsCode',true);$('rsCode').textContent=r.code;say('rsHostMsg',t('wait'));
    h.meet=await meet(r.code,'host');
    const hello=await h.meet.wait(['hello'],r.seconds*1000,()=>H===h);
    if(H!==h) return;
    if(!hello) return hostEnd(t('expired_code'));
    if(!h.covered&&hello.covered===false){await h.meet.put({k:'refused',why:'plan'});return hostEnd(t('plan'));}
    const q=await api('remote-session/host-request',{name:hello.name,pc:hello.pc});
    show('rsCode',false);say('rsHostMsg','');
    $('rsAskWho').textContent=q.request.name+' ('+q.request.pc+')';
    document.title='● '+t('askTitle');
    show('rsAsk',true);$('rsRefuse').focus();
    h.askTimer=setTimeout(()=>{if(H===h&&!h.sid&&!h.busy)refuse();},115000);
  }catch(e){hostStop(e.message);}
}
async function refuse(){
  const h=H;if(!h)return;
  try{await api('remote-session/host-refuse',{});await h.meet.put({k:'refused'});}catch{}
  hostStop('');
}
async function accept(){
  const h=H;if(!h||h.busy)return;h.busy=true;
  const lvl=document.querySelector('input[name=rsLevel]:checked').value;
  const perms=lvl==='full'?['control','clipboard','files','files_all']:lvl==='view'?[]:[...document.querySelectorAll('#rsPart input:checked')].map(x=>x.value);
  try{
    // must be called straight from the click; the browser itself asks which screen
    const stream=await navigator.mediaDevices.getDisplayMedia({video:{displaySurface:'monitor',frameRate:{ideal:30,max:30},cursor:'always'},audio:false,monitorTypeSurfaces:'include',surfaceSwitching:'exclude',selfBrowserSurface:'exclude'});
    h.stream=stream;
    const track=stream.getVideoTracks()[0],set=track.getSettings();
    if(set.displaySurface&&set.displaySurface!=='monitor'&&perms.includes('control')){await refuse();return say('rsHostMsg',t('needscreen'));}
    show('rsAsk',false);say('rsHostMsg',t('opening'));
    const r=await api('remote-session/host-accept',{perms,minutes:Number($('rsMinutes').value)});
    if(H!==h){await api('remote-session/end',{});return;}
    h.sid=r.sid;clearTimeout(h.askTimer);
    const dpr=await api('remote-session/screen',{sid:h.sid,width:set.width||0,height:set.height||0});
    track.contentHint='detail';
    track.onended=()=>{if(H===h)hostEnd();};
    say('rsHostMsg',t('connecting'));
    const pc=h.pc=newPeer();
    pc.addTrack(track,stream);
    const dc=h.dc=pc.createDataChannel('nexus',{ordered:true});
    let queue=[],running=false;
    const pump=async()=>{
      if(running)return;running=true;
      try{
        while(queue.length&&H===h){
          const part=[];let size=0;
          while(queue.length&&part.length<150&&(size+=queue[0].length)<140000||(!part.length&&queue.length))part.push(JSON.parse(queue.shift()));
          const res=await api('remote-session/apply',{sid:h.sid,events:part});
          for(const x of res.replies){
            while(dc.bufferedAmount>2e6&&H===h)await sleep(20);
            if(dc.readyState==='open')dc.send(JSON.stringify(x));
          }
        }
      }catch(e){if(H===h)hostStop(t('over'));}
      finally{running=false;}
    };
    dc.onopen=()=>{
      if(H!==h)return;
      dc.send(JSON.stringify({t:'hi',perms:r.perms,control:dpr.control&&r.perms.includes('control'),pc:($('devHostname')?.textContent||'PC')}));
      say('rsHostMsg',$('rsAskWho').textContent+' '+t('on'));
      document.title='● '+$('rsAskWho').textContent;
    };
    dc.onmessage=ev=>{
      if(typeof ev.data!=='string'||ev.data.length>130000||queue.length>4000)return;
      if(ev.data==='ping'){
        api('remote-session/beat',{sid:h.sid}).then(b=>dc.readyState==='open'&&dc.send(JSON.stringify({t:'left',s:b.seconds_left}))).catch(()=>H===h&&hostStop(t('over')));
        return;
      }
      if(ev.data==='bye')return void hostEnd(t('over'));
      queue.push(ev.data);pump();
    };
    dc.onclose=()=>{if(H===h)hostEnd(t('connection_lost'));};
    pc.onconnectionstatechange=()=>{if(H===h&&pc.connectionState==='failed')hostEnd(t('failed'));};
    await pc.setLocalDescription(await pc.createOffer());
    await gathered(pc);
    await h.meet.put({k:'offer',sdp:pc.localDescription.sdp,covered:h.covered});
    // the local app is the one that decides; the page only follows its state
    h.timer=setInterval(async()=>{
      try{const s=await api('remote-session/status');h.miss=0;if(H===h&&s.state!=='active'){if(dc.readyState==='open')dc.send(JSON.stringify({t:'end',why:s.reason}));setTimeout(()=>{if(H===h){hostStop(t(s.reason||'over'));report();}},150);}}catch{if((h.miss=(h.miss||0)+1)>=3&&H===h)hostStop(t('over'));}
    },1000);
    const ans=await h.meet.wait(['answer'],60000,()=>H===h);
    if(H!==h)return;
    if(!ans)return hostEnd(t('noanswer'));
    await pc.setRemoteDescription({type:'answer',sdp:ans.sdp});
    const until=Date.now()+30000;
    while(H===h&&dc.readyState!=='open'&&Date.now()<until)await sleep(250);
    if(H===h&&dc.readyState!=='open')hostEnd(t('failed'));
  }catch(e){
    if(H===h){
      const denied=e.name==='NotAllowedError';
      if(!h.sid)try{await h.meet.put({k:'refused'});await api('remote-session/host-refuse',{});}catch{}
      await hostEnd(denied?t('ended_here'):e.message);
    }
  }
}

// ---------------- controlling PC ----------------
let seq=0;
const waits=new Map();
function guestStop(msg){
  const g=G;G=null;window.__dcnRemoteBusy=!!H;
  if(g){clearInterval(g.ping);g.dc?.close();g.pc?.close();}
  waits.forEach(w=>w.no(Error(t('over'))));waits.clear();
  if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
  show('rsView',false);show('rsFiles',false);$('rsVideo').srcObject=null;$('rsGuestGo').disabled=false;
  say('rsGuestMsg',msg);
}
const send=o=>{if(G?.dc?.readyState==='open')G.dc.send(JSON.stringify(o));};
const ask=o=>new Promise((ok,no)=>{const id=++seq;waits.set(id,{ok,no});send({...o,id});setTimeout(()=>{if(waits.delete(id))no(Error(t('noanswer')));},60000);});
function guestMessage(raw){
  const m=JSON.parse(raw),g=G;if(!g)return;
  if(m.t==='hi'){
    g.perms=m.perms;g.canControl=m.control;g.control=m.control;
    $('rsViewWho').textContent=m.pc;say('rsGuestMsg','');show('rsView',true);
    $('rsClipGet').disabled=$('rsClipSet').disabled=!m.perms.includes('clipboard');
    $('rsFilesBtn').disabled=!m.perms.includes('files');$('rsCad').disabled=!m.control;
    ctl();$('rsKeys').focus();
  }else if(m.t==='left'){g.seen=Date.now();say('rsViewInfo',Math.floor(m.s/60)+':'+String(m.s%60).padStart(2,'0'));}
  else if(m.t==='owner')say('rsViewInfo',t('ownerUsing'));
  else if(m.t==='end')guestStop(t(m.why&&m.why!=='ended_here'?m.why:'over'));
  else if(m.id&&waits.has(m.id)){const w=waits.get(m.id);waits.delete(m.id);m.error?w.no(Error(m.error)):w.ok(m);}
  else if(m.error)say('rsViewInfo',m.error);
}
function ctl(){$('rsCtrlBtn').textContent=G?.canControl?t(G.control?'ctlOn':'ctlOff'):t('nocontrol');$('rsCtrlBtn').disabled=!G?.canControl;$('rsVideo').style.cursor=G?.control?'none':'default';}
async function guestStart(){
  const code=$('rsGuestCode').value.toUpperCase().replace(/[^A-Z0-9]/g,'');
  if(code.length!==12)return say('rsGuestMsg',t('badcode'));
  $('rsGuestGo').disabled=true;
  const g=G={};window.__dcnRemoteBusy=true;
  try{
    const me=await api('remote-session/guest-start',{});
    say('rsGuestMsg',t('connecting'));
    const m=await meet(code,'guest');
    await m.put({k:'hello',name:$('rsGuestName').value.trim()||me.pc,pc:me.pc,covered:me.covered});
    say('rsGuestMsg',t('asking'));
    const offer=await m.wait(['offer','refused'],420000,()=>G===g);
    if(G!==g)return;
    if(!offer)return guestStop(t('noanswer'));
    if(offer.k==='refused')return guestStop(t(offer.why==='plan'?'plan':'refused'));
    if(!me.covered&&!offer.covered){await m.put({k:'bye'});return guestStop(t('plan'));}  // the other PC has an older version
    say('rsGuestMsg',t('connecting'));
    const pc=g.pc=newPeer();
    pc.ontrack=ev=>{$('rsVideo').srcObject=ev.streams[0]||new MediaStream([ev.track]);if('playoutDelayHint' in ev.receiver)ev.receiver.playoutDelayHint=0;};
    pc.ondatachannel=ev=>{
      g.dc=ev.channel;
      g.dc.onmessage=x=>guestMessage(x.data);
      g.dc.onclose=()=>{if(G===g)guestStop(t('over'));};
      g.seen=Date.now();
      g.ping=setInterval(()=>{if(g.dc.readyState==='open')g.dc.send('ping');if(Date.now()-g.seen>20000&&G===g)guestStop(t('connection_lost'));},3000);
      const hi=()=>g.dc.send('ping');g.dc.readyState==='open'?hi():g.dc.onopen=hi;
    };
    pc.onconnectionstatechange=()=>{if(G===g&&pc.connectionState==='failed')guestStop(t('failed'));};
    await pc.setRemoteDescription({type:'offer',sdp:offer.sdp});
    await pc.setLocalDescription(await pc.createAnswer());
    await gathered(pc);
    await m.put({k:'answer',sdp:pc.localDescription.sdp});
    const until=Date.now()+40000;
    while(G===g&&!g.perms&&Date.now()<until)await sleep(250);
    if(G===g&&!g.perms)guestStop(t('failed'));
  }catch(e){if(G===g)guestStop(e.message);}
}
function leave(){if(G?.dc?.readyState==='open')G.dc.send('bye');setTimeout(()=>guestStop(t('over')),200);}
// mouse and keyboard
const V=$('rsVideo'),K=$('rsKeys');
const pos=e=>{const r=V.getBoundingClientRect();return{x:Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),y:Math.min(1,Math.max(0,(e.clientY-r.top)/r.height))};};
let lastMove=0,held=new Set();
V.addEventListener('pointermove',e=>{if(!G?.control)return;const n=performance.now();if(n-lastMove<25)return;lastMove=n;send({t:'m',...pos(e)});});
V.addEventListener('pointerdown',e=>{if(!G?.control)return;e.preventDefault();K.focus();V.setPointerCapture(e.pointerId);if(e.button<3)send({t:'b',n:e.button,d:true,...pos(e)});});
V.addEventListener('pointerup',e=>{if(!G?.control)return;e.preventDefault();if(e.button<3)send({t:'b',n:e.button,d:false,...pos(e)});});
V.addEventListener('contextmenu',e=>e.preventDefault());
V.addEventListener('wheel',e=>{if(!G?.control)return;e.preventDefault();const u=e.deltaMode===1?40:e.deltaMode===2?400:1;if(e.deltaY)send({t:'w',v:-Math.round(e.deltaY*u)});if(e.deltaX)send({t:'w',h:true,v:Math.round(e.deltaX*u)});},{passive:false});
K.addEventListener('keydown',e=>{
  if(!G?.control)return;
  const alt=e.getModifierState('AltGraph');
  const typed=e.key.length===1&&!e.metaKey&&(alt||(!e.ctrlKey&&!e.altKey));
  if(e.isComposing||e.key==='Dead'||e.key==='AltGraph'||e.key==='Process'||typed)return; // the text box composes accents
  e.preventDefault();
  if(e.keyCode>=8&&e.keyCode<=254){held.add(e.keyCode);send({t:'k',v:e.keyCode,d:true});}
});
K.addEventListener('keyup',e=>{if(held.delete(e.keyCode)){e.preventDefault();send({t:'k',v:e.keyCode,d:false});}});
const flush=()=>{if(K.value){if(G?.control)send({t:'x',s:K.value});K.value='';}};
K.addEventListener('input',e=>{if(!e.isComposing)flush();});
K.addEventListener('compositionend',flush);
const letGo=()=>{held.forEach(v=>send({t:'k',v,d:false}));held.clear();};
K.addEventListener('blur',letGo);window.addEventListener('blur',letGo);
// clipboard and files
const info=e=>say('rsViewInfo',e.message||e);
const kb=n=>n>1048576?(n/1048576).toFixed(1)+' MB':Math.ceil(n/1024)+' KB';
async function list(path){
  try{
    const r=await ask({t:'ls',path:path||''});G.dir=r.path;G.up=r.up;$('rsPath').textContent=r.path||'—';$('rsSend').disabled=!r.path;
    $('rsList').replaceChildren(...r.items.map(i=>{const b=document.createElement('button');b.type='button';b.className='btn';b.style.cssText='display:block;width:100%;text-align:left;margin:3px 0;overflow:hidden;text-overflow:ellipsis';b.textContent=(i.dir?'📁 ':'⬇ ')+i.name+(i.dir?'':'  ·  '+kb(i.size));b.addEventListener('click',()=>i.dir?list(i.path):download(i));return b;}));
  }catch(e){say('rsFileMsg',e.message);}
}
async function download(i){
  try{
    const parts=[];let off=0,size=i.size;
    do{const r=await ask({t:'get',path:i.path,off});size=r.size;const u=unb64(r.data);if(!u.length&&off<size)throw Error(t('connection_lost'));parts.push(u);off+=u.length;say('rsFileMsg',t('downloading')+' '+i.name+' '+(size?Math.floor(off*100/size):100)+'%');}while(off<size);
    const url=URL.createObjectURL(new Blob(parts));liveDownload(url,i.name);setTimeout(()=>URL.revokeObjectURL(url),30000);say('rsFileMsg',t('done')+': '+i.name);
  }catch(e){say('rsFileMsg',e.message);}
}
async function upload(f){
  try{
    const dir=G.dir,s=await ask({t:'put',dir,name:f.name,size:f.size});
    for(let off=0;off<f.size;off+=65536){await ask({t:'data',up:s.up,data:b64(new Uint8Array(await f.slice(off,off+65536).arrayBuffer()))});say('rsFileMsg',t('sending')+' '+f.name+' '+Math.floor(Math.min(f.size,off+65536)*100/f.size)+'%');}
    const d=await ask({t:'done',up:s.up});say('rsFileMsg',t('done')+': '+d.name);if(G?.dir===dir)list(dir);
  }catch(e){say('rsFileMsg',e.message);}
}
on('rsHostStart','click',hostStart);on('rsHostEnd','click',()=>H?.sid||!H?.meet?hostEnd():(H.busy?hostEnd():refuse()));
on('rsRepClose','click',()=>{reportOpen=false;show('rsReport',false);});on('rsRepLast','click',report);
on('rsRefuse','click',refuse);on('rsAccept','click',accept);
on('rsGuestGo','click',guestStart);on('rsLeave','click',leave);
on('rsCtrlBtn','click',()=>{if(G){G.control=!G.control;letGo();ctl();K.focus();}});
on('rsCad','click',()=>{send({t:'k',v:91,d:true});send({t:'k',v:91,d:false});K.focus();});
on('rsFull','click',()=>document.fullscreenElement?document.exitFullscreen():$('rsView').requestFullscreen());
on('rsClipGet','click',()=>ask({t:'cb_get'}).then(r=>navigator.clipboard.writeText(r.text)).then(()=>info(t('copied'))).catch(info));
on('rsClipSet','click',()=>navigator.clipboard.readText().then(x=>ask({t:'cb_set',text:x})).then(()=>info(t('pasted'))).catch(info));
on('rsFilesBtn','click',()=>{const v=$('rsFiles').classList.contains('hidden');show('rsFiles',v);if(v)list('');});
on('rsUp','click',()=>list(G?.up||''));on('rsSend','click',()=>$('rsPick').click());
on('rsPick','change',()=>{const f=$('rsPick').files[0];$('rsPick').value='';if(f)upload(f);});
document.querySelectorAll('input[name=rsLevel]').forEach(r=>r.addEventListener('change',()=>show('rsPart',document.querySelector('input[name=rsLevel]:checked').value==='part')));
window.addEventListener('pagehide',()=>{if(H?.sid)navigator.sendBeacon&&H.dc?.close();});
label();
return {label};
})();
'''
