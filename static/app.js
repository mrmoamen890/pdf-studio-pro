// SPDX-License-Identifier: AGPL-3.0-or-later
import {normalize, pageRange, blankCount} from './pdf-ranges.js';
import {pause, readJob} from './network.js';
import {tools,categories,dict} from './tools.js';
import {makeImages,pad} from './local-image.js';
const $=id=>document.getElementById(id);const el=(tag,cls,txt)=>{let e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e};
const KEY='pdf-studio-pro-settings-v1';let prefs={lang:'ar',theme:'light',favorites:[],counts:{},options:{},calc:{}};try{Object.assign(prefs,JSON.parse(localStorage.getItem(KEY)||'{}'))}catch{};
let lang=prefs.lang==='en'?'en':'ar',cat='all',current=null,files=[],options={},busy=false,job=null,controller=null,worker=null,localCancelled=false,results=[],engineOnline=false,installPrompt=null,previewURL=null,dragId=null,insertAt=null;const isBrowser=()=>current?.mode==='browser'&&!((current?.localPDF||current?.id==='image-pdf')&&options.engineMode==='server');const localHost=['localhost','127.0.0.1','::1','[::1]'].includes(location.hostname);const tr=(ar,en)=>lang==='ar'?ar:en;const T=k=>dict[k]?.[lang==='ar'?0:1]||k;const savePrefs=()=>{try{localStorage.setItem(KEY,JSON.stringify(prefs))}catch{}};const fmt=b=>{if(b<1000)return `${b} B`;if(b<1e6)return `${(b/1000).toFixed(1)} KB`;return `${(b/1e6).toFixed(2)} MB`};const uid=()=>globalThis.crypto?.randomUUID?.()||`${Date.now()}-${Math.random()}`;const imageFile=f=>f.type.startsWith('image/')||/\.(jpe?g|png|webp|bmp|tiff?|heic|heif)$/i.test(f.name);const pdfFile=f=>f.type==='application/pdf'||/\.pdf$/i.test(f.name);const toolName=t=>t?.[lang]||'';const btn=(text,fn,cls='icon-btn',title='')=>{let b=el('button',cls,text);b.type='button';if(title)b.title=title,b.setAttribute('aria-label',title);b.onclick=fn;return b};const setHidden=(id,hide)=>$(id).hidden=hide;
function setLanguage(){document.documentElement.lang=lang;document.documentElement.dir=lang==='ar'?'rtl':'ltr';$('lang').textContent=lang==='ar'?'EN':'عربي';document.querySelectorAll('[data-i]').forEach(e=>{if(e.tagName==='LABEL'&&e.querySelector('input')){for(const n of e.childNodes)if(n.nodeType===3){n.textContent=T(e.dataset.i);break}}else e.textContent=T(e.dataset.i)});document.querySelectorAll('[data-ph]').forEach(e=>e.placeholder=T(e.dataset.ph));renderHome();if(current){updateHeading();if(current.id==='calculator')renderCalculator();else{renderOptions();renderFiles();if(!$('results').hidden)renderResults();}}updateEngineStatus()}
let offlineState = 'pending';
function updateEngineStatus(){
  $('engineStatus').textContent=engineOnline?tr('المحرك المتقدم متصل','Advanced engine connected'):tr('أدوات الجهاز متاحة','On-device tools available');
  $('offlineStatus').textContent=offlineState==='ready'?tr('✓ جاهز بدون إنترنت','✓ Ready offline')
    :offlineState==='pending'?tr('جارٍ تجهيز العمل بدون إنترنت…','Preparing offline mode…')
    :tr('لم يكتمل التجهيز دون إنترنت. أعد فتح التطبيق عند الاتصال.','Offline setup incomplete. Reopen while online.');
  document.querySelector('.status-dot').style.background=engineOnline?'#15a57f':'#b98b2e';
}
async function checkEngine(){
  const probe=new AbortController(), timeout=setTimeout(()=>probe.abort(),6000);
  try{
    if(!navigator.onLine) engineOnline=false;
    else {
      const r=await fetch('/api/health',{cache:'no-store',signal:probe.signal});
      engineOnline=r.ok&&(await r.json()).ok;
    }
  }catch{engineOnline=false}finally{clearTimeout(timeout)}
  updateEngineStatus();
  if(current)updateHeading();
}
function renderHome(){const cats=$('categories');cats.replaceChildren();for(const [id,a,e] of categories)cats.append(btn(tr(a,e),()=>{cat=id;renderHome()},'chip'+(cat===id?' active':'')));const query=$('search').value.trim().toLowerCase();let list=tools.filter(t=>(cat==='all'||cat==='popular'||(cat==='favorite'?prefs.favorites.includes(t.id):t.cat===cat))&&(!query||`${t.ar} ${t.en} ${t.da} ${t.de}`.toLowerCase().includes(query)));if(cat==='popular')list.sort((a,b)=>(prefs.counts[b.id]||0)-(prefs.counts[a.id]||0));$('toolGrid').replaceChildren();for(const t of list){const card=el('article','tool-card');card.tabIndex=0;card.setAttribute('role','button');card.setAttribute('aria-label',toolName(t));card.onclick=()=>openTool(t.id);card.onkeydown=e=>{if(e.target===card&&['Enter',' '].includes(e.key)){e.preventDefault();openTool(t.id)}};let top=el('div','card-top'),fav=prefs.favorites.includes(t.id);top.append(el('span','tool-icon',t.icon),btn(fav?'★':'☆',e=>{e.stopPropagation();prefs.favorites=fav?prefs.favorites.filter(x=>x!==t.id):[...prefs.favorites,t.id];savePrefs();renderHome()},'fav'+(fav?' on':''),tr('المفضلة','Favorite')));card.append(top,el('h3','',toolName(t)),el('p','',tr(t.da,t.de)),el('div','tool-mode',t.mode==='browser'?tr('● على الجهاز','● On device'):tr('◌ محرك المعالجة','◌ Processing engine')));$('toolGrid').append(card)}if(!list.length)$('toolGrid').append(el('p','muted',tr('لا توجد أدوات مطابقة.','No matching tools.')))}
function clearFiles(){
  for(const f of files)if(f.url)URL.revokeObjectURL(f.url);
  files=[];insertAt=null;$('files').replaceChildren();
}
function discardResults(){
  cleanupJob();results=[];lastReport={};
  $('resultList').replaceChildren();$('resultReport').replaceChildren();
  $('results').hidden=true;
}
function openTool(id,keep=false){if(busy){showError(tr('ألغِ العملية أولًا.','Cancel the current operation first.'));return}const t=tools.find(t=>t.id===id);if(!t)return;current=t;if(!keep)clearFiles();discardResults();options={};for(const f of t.fields)options[f.id]=prefs.options[id]?.[f.id]??f.def;if(t.localPDF)options.engineMode='browser';if(t.mode==='server'||t.localPDF)options.password='';$('pdfMode').hidden=!t.localPDF;$('consent').checked=false;setHidden('home',true);setHidden('workspace',false);setHidden('calculator',id!=='calculator');setHidden('fileWorkspace',id==='calculator');setHidden('results',true);setHidden('progress',true);showError('');updateHeading();if(id==='calculator')renderCalculator();else{renderOptions();renderFiles();renderSort();renderChain();syncMode();}if(location.hash!==`#${id}`)history.replaceState(null,'',`#${id}`);window.scrollTo(0,0)}
function goHome(){if(busy)return;discardResults();clearFiles();current=null;setHidden('workspace',true);setHidden('home',false);history.replaceState(null,'','#home');renderHome();window.scrollTo(0,0)}
function updateHeading(){if(!current)return;$('workIcon').textContent=current.icon;$('workTitle').textContent=toolName(current);$('workDesc').textContent=tr(current.da,current.de);$('modeNotice').textContent=isBrowser()?tr('المعالجة داخل المتصفح، دون رفع الملفات.','Processing in your browser; no file upload.'):localHost?tr('المعالجة على محرك يعمل على هذا الجهاز. لا تُرسل الملفات إلى خدمات خارجية.','Processing on an engine running on this device. No external services.'):tr('تستخدم هذه الأداة محرك الخادم. لن تُرفع الملفات إلا بعد موافقتك؛ استخدم نسخة localhost للمستندات الحساسة.','This tool uses the server engine. Files are uploaded only with your consent; use localhost for sensitive documents.');if(current.localPDF&&isBrowser()){
    $('modeNotice').textContent=tr('ملفات PDF فقط • لا يتم رفع أي ملف.','PDF only • no upload.');
    if(current.id==='merge')$('modeNotice').textContent+=' '+tr('للترقيم ودمج الصور وملفات Office اختر المحرك المتقدم.','Choose advanced for numbering, images and Office files.');
    if(offlineState==='ready')$('modeNotice').textContent+=' '+tr('✓ جاهز بدون إنترنت','✓ Ready offline');
    if(offlineState==='failed')$('modeNotice').textContent+=' '+tr('لم يكتمل التخزين للعمل دون إنترنت.','Offline setup incomplete.');
  }
  if(!navigator.onLine&&!isBrowser())$('modeNotice').textContent+=' '+tr('تحقق من الاتصال قبل الرفع.','Check connectivity before uploading.');$('consentText').textContent=localHost?tr('أوافق على تمرير الملفات لمحرك الجهاز المحلي.','I consent to processing on the local engine.'):tr('أوافق صراحةً على رفع الملفات المحددة إلى خادم هذه النسخة لمعالجتها مؤقتًا.','I explicitly consent to uploading these files to this instance for temporary processing.');}
function syncMode(){
  const local=isBrowser(), accept=local&&current.localPDF?'.pdf':current.accept;
  $('acceptLabel').dir='ltr';
  $('fileInput').accept=accept==='*/*'?'':accept;
  $('acceptLabel').textContent=accept;
  $('camera').hidden=!accept.includes('image/');
  $('inspect').hidden=local&&!current.localPDF;
  $('consentBox').hidden=local;
  $('consent').checked=false;
  updateHeading();
}
function fieldNode(f){let wrap=el('div','field');wrap.dataset.field=f.id;let inp;if(f.type==='check'){let l=el('label','check');inp=el('input');inp.type='checkbox';inp.id='opt-'+f.id;inp.checked=!!options[f.id];l.append(inp,el('span','',tr(f.ar,f.en)));wrap.append(l)}else{let label=el('label','',tr(f.ar,f.en));label.htmlFor='opt-'+f.id;wrap.append(label);if(f.type==='select'){inp=el('select');for(const [v,a,e] of f.opts){let o=el('option','',tr(a,e));o.value=v;inp.append(o)}inp.value=String(options[f.id])}else{inp=el('input');inp.type=f.type;inp.value=options[f.id]??'';if(f.type==='number')Object.assign(inp,f.opts)}inp.id='opt-'+f.id;wrap.append(inp);if(f.help)wrap.append(el('small','',tr(...f.help)))}inp.oninput=()=>{options[f.id]=f.type==='check'?inp.checked:f.type==='number'?Number(inp.value):inp.value;if(f.id==='engineMode'){
    if(current.localPDF)options.password='';
    showError('');syncMode();renderOptions();renderSummary();return;
  }updateConditional();renderSummary();renderNumberPreview()};return wrap}
function renderOptions(){
  const holder=$('options');
  holder.replaceChildren();
  let fs=current.fields.slice();
  if(current.localPDF){
    $('pdfMode').replaceChildren(fieldNode(fs.shift()));
    if(isBrowser()&&current.id==='merge'){
      fs=fs.filter(f=>['outputName','multiple','customMultiple','manualBlank','blankPaper','report','paper','orientation','width','height'].includes(f.id));
    }
  }else $('pdfMode').replaceChildren();
  if(!isBrowser()&&current.accept.includes('.pdf'))fs.push({id:'password',ar:'كلمة المرور الحالية (عند الحاجة)',en:'Current password (if needed)',type:'password',def:''});
  for(const f of fs)holder.append(fieldNode(f));
  updateConditional();renderNumberPreview();
}
function updateConditional(){const fields=$('options').querySelectorAll('[data-field]');let merge=['merge','workflow'].includes(current.id);const nums=['start','format','arabicDigits','font','fontSize','color','position','align','edge','fileName'];for(let node of fields){let id=node.dataset.field;node.hidden=(id==='customMultiple'&&options.multiple!=='custom')||(['width','height'].includes(id)&&options.paper!=='custom')||(merge&&nums.includes(id)&&options.numbering==='none')||(current.id==='compress'&&['dpi','quality'].includes(id)&&options.level!=='custom')||(current.id==='merge'&&['paper','orientation','width','height'].includes(id)&&options.blankPaper!=='selected')||(current.id==='workflow'&&['cols','rows','gap','direction','signature'].includes(id)&&options.layout==='none')||(current.id==='workflow'&&['cols','rows'].includes(id)&&options.layout==='booklet')||(current.id==='workflow'&&id==='signature'&&options.layout!=='booklet')}}
function renderNumberPreview(){const show=current&&!isBrowser()&&(['number','edit','watermark'].includes(current.id)||(['merge','workflow'].includes(current.id)&&options.numbering!=='none'));setHidden('numberPreview',!show);if(!show)return;let p=$('numberPreview');p.replaceChildren(el('small','',tr('معاينة تقريبية','Approximate preview')));let v=options.start??1,text=options.text||String(v);if(options.format==='fraction')text=`${v}/13`;if(options.format==='phrase')text=tr(`صفحة ${v} من 13`,`Page ${v} of 13`);if(options.arabicDigits)text=text.replace(/\d/g,x=>'٠١٢٣٤٥٦٧٨٩'[+x]);if(options.fileName)text=`${files[0]?.file.name||'document.pdf'} · ${text}`;let s=el('span','',text);s.style.color=options.color||'#222';s.style.textAlign=options.align||'center';s.style.fontSize=`${Math.min(28,Number(options.fontSize||11))}px`;s.style[options.position==='top'?'top':'bottom']='6px';p.append(s)}
function addFiles(newFiles){if(busy)return;
  if(current.localPDF&&isBrowser()&&Array.from(newFiles).some(f=>!pdfFile(f))){
    showError(tr('اختر ملفات PDF فقط أو انتقل للمحرك المتقدم أولًا.','Choose PDFs only or switch to advanced mode first.'));insertAt=null;return;
  }
  $('consent').checked=false;showError('');
const added=Array.from(newFiles).map(file=>({id:uid(),file,range:'',blankAfter:'',pages:null,thumb:null,url:imageFile(file)?URL.createObjectURL(file):null,state:'',error:''}));if(insertAt!==null){files.splice(insertAt,0,...added);insertAt=null}else files.push(...added);renderFiles();renderNumberPreview()}
function move(i,to){if(busy||to<0||to>=files.length||i===to)return;files.splice(to,0,files.splice(i,1)[0]);renderFiles()}
function rangeCount(spec,n){return n?pageRange(spec,n):null}
function renderSummary(){if(!current)return;const show=['merge','workflow'].includes(current.id)&&files.length>0;setHidden('mergeSummary',!show);if(!show)return;let m=Number(options.multiple==='custom'?options.customMultiple:options.multiple)||0,manual=Number(options.manualBlank)||0,total=0,blanks=0,known=0;for(let f of files){let n=rangeCount(f.range,f.pages),b=n===null?null:blankCount(f.blankAfter,n);if(n!==null&&b!==null){known++;total+=n;let extra=b+manual+pad(n+b+manual,m);blanks+=extra;f.pad=extra}else f.pad=null;let node=f.padNode;if(node)node.textContent=f.pad===null?'':tr(` · +${f.pad} فارغة`,` · +${f.pad} blanks`)}$('mergeSummary').textContent=known===files.length?tr(`${files.length} ملفات · ${total} صفحة أصلية · ${blanks} فارغة · الناتج ${total+blanks} صفحة`,`${files.length} files · ${total} original pages · ${blanks} blanks · ${total+blanks} output pages`):tr(`تم فحص ${known} من ${files.length}؛ افحص الصفحات لعرض عدد الفراغات قبل الدمج.`,`Inspected ${known} of ${files.length}; inspect pages to preview padding.`)}
function renderFiles(){const holder=$('files');holder.replaceChildren();setHidden('emptyFiles',files.length>0);$('fileStats').textContent=tr(`${files.length} ملف · ${fmt(files.reduce((n,f)=>n+f.file.size,0))}`,`${files.length} files · ${fmt(files.reduce((n,f)=>n+f.file.size,0))}`);const merge=['merge','workflow'].includes(current?.id);for(let i=0;i<files.length;i++){let f=files[i],row=el('div','file-item');row.draggable=!busy;row.dataset.id=f.id;row.ondragstart=e=>{dragId=f.id;e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',f.id);row.classList.add('dragging')};row.ondragend=()=>{dragId=null;row.classList.remove('dragging')};row.ondragover=e=>{if(dragId)e.preventDefault()};row.ondrop=e=>{if(dragId){e.preventDefault();e.stopPropagation();move(files.findIndex(x=>x.id===dragId),i);dragId=null}};let thumb=el('button','thumb',pdfFile(f.file)?'PDF':(f.file.name.split('.').pop()||'FILE').toUpperCase());thumb.type='button';if(f.thumb||f.url){let im=el('img');im.src=f.thumb||f.url;im.alt='';thumb.replaceChildren(im)}thumb.onclick=()=>showPreview(f.file,f.file.name);let inf=el('div');inf.append(el('div','file-name',`${i+1}. ${f.file.name}`));let meta=el('div','file-meta',`${fmt(f.file.size)}${f.pages!==null?tr(` · ${f.pages} صفحة`,` · ${f.pages} pages`):''}`);let pd=el('span');f.padNode=pd;meta.append(pd);inf.append(meta);if(f.state){const st=el('div','file-meta state-'+f.state,({waiting:tr('انتظار','Waiting'),running:tr('معالجة','Processing'),done:tr('تم','Done'),error:tr('فشل','Failed'),cancelled:tr('ألغي','Cancelled')})[f.state]||f.state);if(f.error)st.title=f.error,st.textContent+=': '+f.error;inf.append(st)}let actions=el('div','file-tools');const a=[btn('↑',()=>move(i,i-1),'icon-btn',tr('أعلى','Move up')),btn('↓',()=>move(i,i+1),'icon-btn',tr('أسفل','Move down')),btn('＋',()=>{insertAt=i+1;$('fileInput').click()},'icon-btn',tr('إدراج بعد الملف','Insert after')),btn('⧉',()=>{files.splice(i+1,0,{...f,id:uid(),url:f.url?URL.createObjectURL(f.file):null});renderFiles()},'icon-btn',tr('تكرار','Duplicate')),btn('×',()=>{if(f.url)URL.revokeObjectURL(f.url);files.splice(i,1);renderFiles()},'icon-btn',tr('حذف','Remove'))];a.forEach(b=>b.disabled=busy);a[0].disabled=busy||i===0;a[1].disabled=busy||i===files.length-1;actions.append(...a);row.append(thumb,inf,actions);if(merge){let sub=el('div','file-inputs');for(const [key,a,e,ph] of [['range','الصفحات','Pages','all / 1-4,7'],['blankAfter','فراغات بعد الموضع','Blanks after position','1:2,3:1']]){let l=el('label','',tr(a,e)),inp=el('input');inp.value=f[key];inp.placeholder=ph;inp.disabled=busy;inp.oninput=()=>{f[key]=inp.value;renderSummary()};l.append(inp);sub.append(l)}row.append(sub)}holder.append(row)}renderSummary()}
function renderSort(){let s=$('sort');s.replaceChildren();for(const [v,a,e] of [['','ترتيب الملفات','Sort files'],['name','الاسم (رقمي طبيعي)','Name (natural)'],['size','الحجم','Size'],['pages','عدد الصفحات','Page count'],['date','تاريخ التعديل','Date modified']]){let o=el('option','',tr(a,e));o.value=v;s.append(o)}}
function sortFiles(){if(busy)return;let k=$('sort').value;if(k==='name')files.sort((a,b)=>a.file.name.localeCompare(b.file.name,lang,{numeric:true,sensitivity:'base'}));else if(k==='size')files.sort((a,b)=>a.file.size-b.file.size);else if(k==='pages')files.sort((a,b)=>(a.pages??Infinity)-(b.pages??Infinity));else if(k==='date')files.sort((a,b)=>a.file.lastModified-b.file.lastModified);renderFiles()}
function showError(msg){$('error').textContent=msg;$('error').hidden=!msg}
function consent(){if(isBrowser())return true;if(!$('consent').checked){showError(tr('فعّل الموافقة الصريحة على المعالجة أولًا.','Explicit processing consent is required.'));return false}return true}
async function jsonResponse(r){let d;try{d=await r.json()}catch{throw new Error(`HTTP ${r.status}`)}if(!r.ok)throw new Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail));return d}
function browserPDF(tool, o) {
  return new Promise((resolve, reject) => {
    const local = worker = new Worker('/pdf-worker.js', {type:'module'});
    local._reject=reject;
    local.onerror=()=>reject(new Error(tr('لم يتم تحميل محرك PDF المحلي. افتح التطبيق مرة بالإنترنت لاستكمال التجهيز. لم تُرفع ملفاتك.','Local PDF engine unavailable. Reopen online to finish setup. No uploads.')));
    local.onmessage=({data:d})=>{
      const f=files[d.index];
      if(d.type==='progress'){
        progress(d.percent,f.file.name);
        f.state='running';
      }else if(d.type==='file'){
        f.state=d.error?'error':tool==='inspect'?'':'done';
        f.error=d.error;
        if(d.pages)f.pages=d.pages;
      }else if(d.type==='done')resolve(d);
      else reject(new Error(d.error));
    };
    local.postMessage({tool, options:o, inputs:files.map(({file,range,blankAfter})=>({file,range,blankAfter}))});
  }).finally(()=>{worker?.terminate();worker=null});
}
function finishLocal(r){
  if(r.errors.length)showError(r.errors.join('\n'));
  progress(100,r.errors.length?tr('انتهت العملية مع أخطاء','Finished with errors'):tr('اكتمل','Complete'));
}
function failure(e) {
  const cancelled=localCancelled||e.name==='AbortError';
  const message=cancelled?tr('تم إلغاء العملية.','Operation cancelled.'):e.message;
  showError(message);
  progress($('progressBar').value,cancelled?tr('ألغي','Cancelled'):tr('لم تكتمل العملية','Operation incomplete'));
  for(const f of files)if(['waiting','running'].includes(f.state))f.state=cancelled?'cancelled':'';
}
async function inspectFiles(){
  if(busy||!files.length||!consent())return;
  showError('');localCancelled=false;setBusy(true);
  controller=new AbortController();
  try{
    if(isBrowser()){
      finishLocal(await browserPDF('inspect',getOptions()));
      return;
    }
    for(const [i,f] of files.entries()){
      if(!pdfFile(f.file)||f.thumb)continue;
      progress(Math.floor(i*100/files.length),f.file.name);
      try{
        const fd=new FormData();
        fd.append('file',f.file);
        fd.append('password',options.password||'');
        const d=await jsonResponse(await fetch('/api/inspect',{method:'POST',headers:{'X-PDF-Consent':'yes'},body:fd,signal:controller.signal}));
        f.pages=d.pages;f.thumb=d.thumb;f.error='';f.state='';
      }catch(e){
        if(e.name==='AbortError')throw e;
        if(e instanceof TypeError)throw new Error(tr('انقطع الاتصال أثناء الفحص. أعد الفحص عند رجوع الشبكة.','Inspection interrupted. Retry when online.'));
        f.state='error';f.error=e.message;
      }
    }
    progress(100,tr('اكتمل الفحص','Inspection finished'));
  }catch(e){failure(e)}finally{controller=null;setBusy(false)}
}

function showPreview(blob,name){if(previewURL)URL.revokeObjectURL(previewURL);previewURL=URL.createObjectURL(blob);$('previewTitle').textContent=name;let p=$('previewBody');p.replaceChildren();if(blob.type.startsWith('image/')||/\.(png|jpe?g|webp|bmp)$/i.test(name)){let im=el('img');im.src=previewURL;im.alt=name;p.append(im)}else if(blob.type==='application/pdf'||/\.pdf$/i.test(name)){let ob=el('object');ob.data=previewURL;ob.type='application/pdf';let a=el('a','secondary',tr('فتح PDF','Open PDF'));a.href=previewURL;a.target='_blank';ob.append(a);p.append(ob)}else if(/\.(txt|json)$/i.test(name)){blob.text().then(txt=>{let pre=el('pre','',txt);pre.style.whiteSpace='pre-wrap';pre.style.padding='16px';pre.style.width='100%';p.append(pre)})}else{let a=el('a','secondary',tr('تنزيل الملف','Download file'));a.href=previewURL;a.download=name;p.append(a)}$('preview').showModal()}
function saveBlob(blob,name){let url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000)}
function setBusy(v){busy=v;$('consent').disabled=v;$('pdfMode').querySelectorAll('select').forEach(x=>x.disabled=v);$('run').disabled=v;$('cancel').hidden=!v;$('fileInput').disabled=v;$('clear').disabled=v;$('sort').disabled=v;$('inspect').disabled=v;$('camera').disabled=v;$('options').querySelectorAll('input,select').forEach(x=>x.disabled=v);renderFiles()}
function progress(p,text){setHidden('progress',false);$('progressBar').value=p;$('progressValue').textContent=p+'%';$('progressText').textContent=text}
function cleanName(s){return String(s).replace(/[\\/:*?"<>|\x00-\x1f]/g,'_').trim().slice(0,140)||'document'}
function getOptions(){let o={...options,lang};if('range' in o)o.range=normalize(o.range);if(o.multiple==='custom')o.multiple=Number(o.customMultiple);else if('multiple'in o)o.multiple=Number(o.multiple);return o}
function uniqueResults(arr){const seen=new Set();return arr.map(r=>{let name=cleanName(r.name),base=name.replace(/\.[^.]*$/,''),ext=name.slice(base.length),i=2;while(seen.has(name))name=base+'-'+i+++ext;seen.add(name);return {...r,name}})}
function cleanupJob(){if(job){const key=job;job=null;fetch(`/api/jobs/${key}`,{method:'DELETE'}).catch(()=>{})}}
async function run(){
  if(busy||!files.length){showError(tr('اختر الملفات أولًا.','Select files first.'));return}
  if(!consent())return;
  for(const inp of $('options').querySelectorAll('input:not([type=checkbox])')){
    if(!inp.disabled&&!inp.closest('[data-field]').hidden&&!inp.checkValidity()){inp.reportValidity();return}
  }
  showError('');discardResults();localCancelled=false;
  files.forEach(f=>{f.state='waiting';f.error=''});
  setBusy(true);
  progress(0,tr('بدء المعالجة','Starting'));
  const o=getOptions(), safe={...options};
  for(const field of ['password','newPassword','text','outputName'])delete safe[field];
  if(current.localPDF)delete safe.engineMode;
  prefs.options[current.id]=safe;
  prefs.counts[current.id]=(prefs.counts[current.id]||0)+1;
  savePrefs();
  try{
    if(!isBrowser()){
      controller=new AbortController();
      await runAdvanced(o,controller.signal);
      return;
    }
    if(current.localPDF){
      const r=await browserPDF(current.id,o);
      results=uniqueResults(r.outputs);
      finishLocal(r);renderResults(r.report);
      return;
    }
    if(current.id==='rename'){
      const prefix=cleanName(o.prefix||'file');
      results=files.map((f,i)=>{
        f.state='done';
        const ext=f.file.name.includes('.')?'.'+f.file.name.split('.').pop():'';
        return {name:prefix+'-'+String(i+1).padStart(3,'0')+ext,blob:f.file};
      });
    }else{
      const r=await browserImages(o);
      results=uniqueResults(r.outputs);
      if(r.errors.length)showError(r.errors.map(e=>e.file+': '+e.error).join('\n'));
      for(const f of files){
        const err=r.errors.find(e=>e.file===f.file.name);
        f.state=err?'error':'done';f.error=err?.error||'';
      }
    }
    progress(100,tr('اكتمل','Complete'));renderResults({files:[]});
  }catch(e){failure(e)}finally{controller=null;worker=null;setBusy(false)}
}

// Keep the job ID and input selection intact while the connection recovers.
function resumeWhenReady(signal){
  return new Promise((resolve,reject)=>{
    const retry=$('retry');
    retry.textContent=tr('متابعة العملية بدون إعادة الرفع','Resume without uploading again');
    retry.hidden=false;
    function resume(){
      retry.hidden=true;retry.onclick=null;
      window.removeEventListener('online',resume);
      signal.removeEventListener('abort',resume);
      if(signal.aborted)reject(new DOMException('Aborted','AbortError'));
      else resolve();
    }
    retry.onclick=resume;
    window.addEventListener('online',resume,{once:true});
    signal.addEventListener('abort',resume,{once:true});
    if(signal.aborted)resume();
  });
}
async function runAdvanced(o,signal){
  const fd=new FormData();
  fd.append('tool',current.id);
  fd.append('options',JSON.stringify(o));
  fd.append('metadata',JSON.stringify(files.map(f=>({range:normalize(f.range),blankAfter:normalize(f.blankAfter)}))));
  for(const f of files)fd.append('files',f.file,f.file.name);
  while(!navigator.onLine){
    progress(0,tr('في انتظار الاتصال لبدء الرفع. يمكنك الإلغاء.','Waiting for connection to upload. You can cancel.'));
    await pause(5000,signal);
  }
  job=await upload(fd,signal);
  const retry=i=>progress($('progressBar').value,tr('إعادة الاتصال بنفس العملية • محاولة ','Reconnecting to this job • attempt ')+i+'/5');
  let last='';
  for(;;){
    let s;
    try{
      s=await readJob('/api/jobs/'+job,{signal,retry,tr});
    }catch(e){
      if(!e.retryable)throw e;
      progress($('progressBar').value,e.message);
      await resumeWhenReady(signal);
      continue;
    }
    const states=JSON.stringify(s.files);
    if(last!==states){
      s.files.forEach((f,i)=>{if(files[i]){files[i].state=f.state;files[i].error=f.error}});
      renderFiles();last=states;
    }
    if(s.status==='done'){
      results=s.outputs.map(x=>({...x,url:'/api/jobs/'+job+'/files/'+x.id}));
      renderResults(s.result);
      progress(100,tr('اكتمل','Complete'));return;
    }
    if(s.status==='cancelled')throw new DOMException('Aborted','AbortError');
    if(s.status==='error')throw new Error(s.error||tr('فشلت المعالجة','Processing failed'));
    progress(s.percent,s.status==='queued'?tr('في قائمة الانتظار','Queued'):tr('جارٍ المعالجة','Processing'));
    await pause(450,signal);
  }
}
function upload(fd,signal){
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();
    xhr.open('POST','/api/jobs');
    xhr.setRequestHeader('X-PDF-Consent','yes');
    const abort=()=>xhr.abort();
    signal.addEventListener('abort',abort,{once:true});
    // Allow slow, progressing uploads. Time out only after two minutes of inactivity.
    let timer;
    function activity(){clearTimeout(timer);timer=setTimeout(abort,120000)}
    const interrupted=()=>reject(new Error(tr(
      'انقطع الاتصال أثناء الرفع أو انتظار الرد. احتفظنا بالملفات. اضغط تنفيذ للمحاولة مجددًا، فقد تكون المحاولة السابقة وصلت للخادم.',
      'Upload or response interrupted. Your selection is intact. Run again to retry. The server may have received the previous attempt.')));
    xhr.onloadend=()=>{clearTimeout(timer);signal.removeEventListener('abort',abort)};
    xhr.upload.onprogress=e=>{
      activity();
      if(e.lengthComputable)progress(Math.round(100*e.loaded/e.total),tr('نقل الملفات إلى المحرك','Transferring files to engine'));
    };
    xhr.upload.onload=()=>{activity();progress(0,tr('انتظار تأكيد الخادم','Waiting for server confirmation'))};
    xhr.onload=()=>{
      let d;
      try{d=JSON.parse(xhr.responseText)}catch{}
      if(xhr.status>=200&&xhr.status<300&&d?.id){resolve(d.id);return}
      if(xhr.status===413){reject(new Error(tr('حجم الرفع أكبر من حد الاستضافة. جرّب المعالجة على جهازك.','Upload too large for host. Try on-device mode.')));return}
      if([408,502,503,504].includes(xhr.status)){interrupted();return}
      reject(new Error(d?.detail||'HTTP '+xhr.status));
    };
    xhr.onerror=interrupted;
    xhr.onabort=()=>signal.aborted?reject(new DOMException('Aborted','AbortError')):interrupted();
    activity();xhr.send(fd);
  });
}

function browserImages(o){let inputs=files.map(f=>f.file);if(typeof Worker==='undefined'||typeof OffscreenCanvas==='undefined')return makeImages(inputs,o,(i,n,name)=>progress(Math.round(i/n*100),name),()=>{if(localCancelled)throw new DOMException('Aborted','AbortError')});return new Promise((resolve,reject)=>{worker=new Worker('/image-worker.js',{type:'module'});worker._reject=reject;worker.onmessage=e=>{let d=e.data;if(d.type==='progress'){progress(Math.round(d.i/d.n*100),d.name);let f=files[d.i-1];f.state=d.error?'error':'done';f.error=d.error||'';renderFiles()}else{worker.terminate();d.type==='done'?resolve(d):reject(new Error(d.error))}};worker.onerror=e=>{worker.terminate();reject(new Error(e.message||'Image worker failed'))};worker.postMessage({files:inputs,options:o})})}
function cancelRun(){
  localCancelled=true;
  controller?.abort();
  if(worker){worker.terminate();worker._reject?.(new DOMException('Aborted','AbortError'))}
  if(job)fetch(`/api/jobs/${job}/cancel`,{method:'POST'}).catch(()=>{});
  progress($('progressBar').value,tr('تم طلب الإلغاء','Cancellation requested'));
}
async function resultBlob(r){if(r.blob)return r.blob;return readJob(r.url,{binary:true,tr})}
let lastReport={};function reportText(report){let lines=[];if(report.page_count){lines.push(tr(`إجمالي الناتج: ${report.page_count} صفحة`,`Output: ${report.page_count} pages`));for(let f of report.files||[])lines.push(`${f.name}: ${f.start}–${f.end} · ${tr('أصلية','original')} ${f.original_count} · ${tr('فارغة','blank')} ${f.blank_count}`)}else for(let f of report.files||[report]){if(f.error)lines.push(`${f.file||''}: ${f.error}`);else if(f.before!==undefined){let reduction=f.before?((f.before-f.after)/f.before*100).toFixed(1):0;let msg=`${f.file||''} ${fmt(f.before)} → ${fmt(f.after)} (${reduction}%)`;if(f.met!==null&&f.met!==undefined)msg+=' · '+(f.met?tr('✓ تحقق الهدف','✓ Target verified'):tr('لم يتحقق الهدف','Target not reached'));if(f.rasterized)msg+=' · '+tr('تحويل إلى صور؛ راجع الجودة والنص','Rasterized; review quality and text');if(f.unchanged)msg+=' · '+tr('دون تغيير','Unchanged');lines.push(msg)}else if(f.colored)lines.push(tr(`ملونة: ${f.colored.join(', ')} | أبيض وأسود: ${f.monochrome.join(', ')}`,`Color: ${f.colored.join(', ')} | Monochrome: ${f.monochrome.join(', ')}`));else if(f.note||f.matches||f.tables||f.repaired_on_open!==undefined)lines.push(`${f.file||''}: ${f.note||JSON.stringify(f)}`)}return lines.join('\n')}
function renderChain(){let select=$('chainSelect');select.replaceChildren();for(let t of tools.filter(x=>x.id!=='calculator')){let o=el('option','',toolName(t));o.value=t.id;select.append(o)}}
function renderResults(report){if(report!==undefined)lastReport=report;if(!results.length){setHidden('results',true);return}setHidden('results',false);let rr=$('resultReport');rr.replaceChildren();let txt=reportText(lastReport);if(txt)rr.append(el('div','report',txt));let holder=$('resultList');holder.replaceChildren();for(let r of results){let row=el('div','result-row'),name=el('div');name.append(el('strong','',r.name),el('small','',fmt(r.blob?.size??r.bytes??0)));row.append(name,btn(tr('معاينة','Preview'),async()=>{try{showPreview(await resultBlob(r),r.name)}catch(e){showError(e.message)}},'quiet'),btn(tr('تنزيل','Download'),async()=>{try{saveBlob(await resultBlob(r),r.name)}catch(e){showError(e.message)}},'secondary'));if(/\.pdf$/i.test(r.name))row.append(btn(tr('طباعة / فتح','Print / open'),async()=>{try{let b=await resultBlob(r),url=URL.createObjectURL(b);window.open(url,'_blank');setTimeout(()=>URL.revokeObjectURL(url),120000)}catch(e){showError(e.message)}},'quiet'));if(navigator.canShare)row.append(btn(tr('مشاركة','Share'),async()=>{try{let b=await resultBlob(r),f=new File([b],r.name,{type:b.type});if(navigator.canShare({files:[f]}))await navigator.share({files:[f]});else saveBlob(b,r.name)}catch(e){if(e.name!=='AbortError')showError(e.message)}},'quiet'));holder.append(row)}renderChain()}
async function zipResults(){try{if(job&&results.every(r=>r.url)){saveBlob(await readJob(`/api/jobs/${job}/zip`,{binary:true,tr}),'pdf-studio-results.zip');return}let z=new JSZip();for(let r of uniqueResults(results))z.file(r.name,await resultBlob(r));saveBlob(await z.generateAsync({type:'blob'}),'pdf-studio-results.zip')}catch(e){showError(e.message)}}
async function chainResults(){if(!results.length||busy)return;try{let next=$('chainSelect').value,target=tools.find(x=>x.id===next),matches=results.filter(r=>target.accept==='*/*'||(target.accept.includes('.pdf')&&/\.pdf$/i.test(r.name))||(target.accept.includes('image/')&&/\.(jpg|jpeg|png|webp|bmp|tiff?|heic|heif)$/i.test(r.name))||target.accept.split(',').some(x=>x.startsWith('.')&&r.name.toLowerCase().endsWith(x)));if(!matches.length)throw new Error(tr('لا توجد نتائج تناسب هذه الأداة.','No compatible results for this tool.'));if(target.localPDF&&matches.some(r=>!r.name.toLowerCase().endsWith('.pdf'))){
    throw new Error(tr('الدمج المحلي يقبل PDF فقط. نزّل الملفات واختر المحرك المتقدم لدمج الصيغ الأخرى.','Local merge only accepts PDF. Download and use advanced mode for other formats.'));
  }
  let nextFiles=[];for(let r of matches){let b=await resultBlob(r);nextFiles.push(new File([b],r.name,{type:b.type}))}openTool(next);addFiles(nextFiles)}catch(e){showError(e.message)}}
function renderCalculator(){let cfg={pages:20,copies:1,nup:1,duplex:true,colorPages:'',colorCount:0,padding:0,basis:'side',colorPrice:3,bwPrice:1,binding:0,cover:0,extra:0,discount:0,currency:'EGP',...prefs.calc};let host=$('calculator');host.replaceChildren();let grid=el('div','calc-grid'),left=el('section','panel calc-inputs'),right=el('section','panel calc-summary');left.append(el('h2','',tr('بيانات الطباعة','Print inputs')));let fgrid=el('div','calc-fields');left.append(fgrid);let defs=[['pages','صفحات المستند','Document pages','number',0],['copies','عدد النسخ','Copies','number',1],['nup','الصفحات في الوجه','Pages per side','number',1],['duplex','وجه وظهر','Duplex','check'],['padding','صفحات فارغة إضافية','Extra blank pages','number',0],['colorPages','أرقام الصفحات الملونة (مثل 1,4,5-8)','Color page indices (e.g. 1,4,5-8)','text'],['colorCount','عدد الصفحات الملونة (إن لم تحدد الأرقام)','Color page count (if indices unknown)','number',0],['basis','طريقة التسعير','Pricing basis','select'],['colorPrice','سعر الملون','Color rate','number',0],['bwPrice','سعر الأبيض والأسود','Monochrome rate','number',0],['binding','التجليد لكل نسخة','Binding per copy','number',0],['cover','التغليف لكل نسخة','Cover per copy','number',0],['extra','تكلفة إضافية للإجمالي','Extra total cost','number',0],['discount','الخصم %','Discount %','number',0],['currency','العملة','Currency','text']];for(const [k,a,e,type,min] of defs){let f=el('div','field'),l=el('label','',tr(a,e));let inp=type==='select'?el('select'):el('input');if(type==='select'){for(let [v,aa,ee] of [['side','لكل وجه','Per side'],['sheet','لكل ورقة','Per sheet']]){let op=el('option','',tr(aa,ee));op.value=v;inp.append(op)}}else inp.type=type==='check'?'checkbox':type;if(type==='check'){inp.checked=cfg[k];l.className='check';l.prepend(inp);f.append(l)}else{inp.value=cfg[k];if(type==='number'){inp.min=min;inp.step=['colorPrice','bwPrice','binding','cover','extra','discount'].includes(k)?'.01':'1'}l.htmlFor='calc-'+k;inp.id='calc-'+k;f.append(l,inp)}inp.oninput=()=>{cfg[k]=type==='check'?inp.checked:type==='number'?Math.max(0,Number(inp.value)||0):inp.value;prefs.calc={...cfg};savePrefs();calculate()};fgrid.append(f)}function calculate(){right.replaceChildren(el('h2','',tr('عرض سعر الطباعة','Print quote')));let pages=Math.max(0,Math.floor(cfg.pages)),padded=pages+Math.max(0,Math.floor(cfg.padding)),copies=Math.max(1,Math.floor(cfg.copies)),nup=Math.max(1,Math.floor(cfg.nup)),sides=Math.ceil(padded/nup),sheets=cfg.duplex?Math.ceil(sides/2):sides;let colorSides=new Set(),colorSheets=new Set(),warning='';if(cfg.colorPages.trim()){let invalid=false;for(let part of cfg.colorPages.split(',')){let m=part.trim().match(/^(\d+)(?:-(\d+))?$/);if(!m){invalid=true;continue}let a=+m[1],b=+(m[2]||m[1]);if(a<1||b<a||b>pages){invalid=true;continue}for(let k=a;k<=b;k++){let s=Math.floor((k-1)/nup);colorSides.add(s);colorSheets.add(cfg.duplex?Math.floor(s/2):s)}}if(invalid)warning=tr('بعض نطاقات الألوان غير صالحة.','Some color ranges are invalid.')}else{let count=Math.min(pages,Math.max(0,Math.floor(cfg.colorCount)));let cs=Math.min(sides,count),sh=Math.min(sheets,cs);for(let i=0;i<cs;i++)colorSides.add(i);for(let i=0;i<sh;i++)colorSheets.add(i);if(count&&nup>1||count&&cfg.duplex&&cfg.basis==='sheet')warning=tr('تقدير محافظ للألوان؛ أدخل أرقام الصفحات للحصول على حساب تخطيط دقيق.','Conservative color estimate; enter page indices for exact layout-based counts.')}let units=cfg.basis==='sheet'?sheets:sides,cu=cfg.basis==='sheet'?colorSheets.size:colorSides.size,mono=units-cu,per=cu*cfg.colorPrice+mono*cfg.bwPrice+cfg.binding+cfg.cover,total=(per*copies+cfg.extra)*(1-Math.min(100,cfg.discount)/100);const money=n=>`${n.toFixed(2)} ${cfg.currency||'EGP'}`;for(let [a,e,v] of [['الصفحات الأصلية','Original pages',pages],['الصفحات مع الفراغات','Pages including blanks',padded],['الأوجه لكل نسخة','Sides per copy',sides],['الأوراق لكل نسخة','Sheets per copy',sheets],['الأوجه الملونة','Color sides',colorSides.size],['الأوجه أبيض وأسود','Monochrome sides',sides-colorSides.size],['إجمالي الأوراق','Total sheets',sheets*copies],['تكلفة النسخة قبل الخصم','Per-copy cost before discount',money(per)]]){let l=el('div','calc-line');l.append(el('span','',tr(a,e)),el('strong','',String(v)));right.append(l)}right.append(el('div','calc-amount',money(total)));if(warning)right.append(el('p','muted',warning));right.append(btn(tr('طباعة عرض السعر','Print quote'),()=>window.print(),'primary wide calc-print'))}grid.append(left,right);host.append(grid);calculate()}
$('search').oninput=renderHome;$('startMerge').onclick=()=>openTool('merge');$('startPrint').onclick=()=>openTool('calculator');$('back').onclick=goHome;document.querySelector('.brand').onclick=e=>{e.preventDefault();goHome()};$('lang').onclick=()=>{if(busy)return;lang=lang==='ar'?'en':'ar';prefs.lang=lang;savePrefs();setLanguage()};$('theme').onclick=()=>{prefs.theme=prefs.theme==='dark'?'light':'dark';document.body.classList.toggle('dark',prefs.theme==='dark');savePrefs()};document.body.classList.toggle('dark',prefs.theme==='dark');$('fileInput').onchange=e=>{addFiles(e.target.files);e.target.value=''};$('dropzone').ondragover=e=>{e.preventDefault();if(!busy)$('dropzone').classList.add('drag')};$('dropzone').ondragleave=()=>$('dropzone').classList.remove('drag');$('dropzone').ondrop=e=>{e.preventDefault();$('dropzone').classList.remove('drag');addFiles(e.dataTransfer.files)};$('camera').onclick=()=>{let i=el('input');i.type='file';i.accept='image/*';i.setAttribute('capture','environment');i.onchange=()=>addFiles(i.files);i.click()};$('sort').onchange=sortFiles;$('clear').onclick=()=>{if(!busy){clearFiles();renderFiles()}};$('inspect').onclick=inspectFiles;$('run').onclick=run;$('cancel').onclick=cancelRun;$('zip').onclick=zipResults;$('chain').onclick=chainResults;$('clearResults').onclick=discardResults;$('closePreview').onclick=()=>$('preview').close();$('preview').onclose=()=>{if(previewURL)URL.revokeObjectURL(previewURL);previewURL=null;$('previewBody').replaceChildren()};$('settings').onclick=()=>$('settingsDialog').showModal();$('closeSettings').onclick=()=>$('settingsDialog').close();$('exportSettings').onclick=()=>saveBlob(new Blob([JSON.stringify(prefs,null,2)],{type:'application/json'}),'pdf-studio-settings.json');$('importSettings').onchange=async e=>{try{let p=JSON.parse(await e.target.files[0].text());if(!p||typeof p!=='object'||!Array.isArray(p.favorites)||!p.options||typeof p.options!=='object')throw new Error('Invalid settings');prefs={...prefs,...p};for(let o of Object.values(prefs.options)){delete o.password;delete o.newPassword;delete o.text;delete o.outputName}savePrefs();location.reload()}catch(err){alert(err.message)}};$('resetSettings').onclick=()=>{if(confirm(tr('مسح التفضيلات المحلية؟','Clear local preferences?'))){localStorage.removeItem(KEY);location.reload()}};
window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installPrompt=e});$('install').onclick=async()=>{if(installPrompt){await installPrompt.prompt();installPrompt=null}else alert(tr('على Android أو الكمبيوتر: افتح قائمة المتصفح واختر تثبيت التطبيق أو إضافة إلى الشاشة الرئيسية. على iPhone/iPad: Safari ← مشاركة ← إضافة إلى الشاشة الرئيسية. يتطلب التثبيت HTTPS أو localhost.','On Android/desktop: browser menu → Install app or Add to Home screen. On iPhone/iPad: Safari → Share → Add to Home Screen. HTTPS or localhost required.'))};function offlineStatus(state){
  offlineState=state;updateEngineStatus();if(current)updateHeading();
}
if('serviceWorker'in navigator){
  navigator.serviceWorker.register('/sw.js').then(reg=>{
    navigator.serviceWorker.ready.then(()=>offlineStatus('ready'));
    const watch=w=>w?.addEventListener('statechange',()=>{
      if(w.state==='redundant'&&!reg.active)offlineStatus('failed');
    });
    watch(reg.installing);
    if(reg.waiting&&!busy&&!files.length)reg.waiting.postMessage({type:'SKIP_WAITING'});
reg.addEventListener('updatefound',()=>{let w=reg.installing;watch(w);w?.addEventListener('statechange',()=>{if(w.state==='installed'&&navigator.serviceWorker.controller&&!busy&&!files.length){w.postMessage({type:'SKIP_WAITING'})}})})}).catch(()=>offlineStatus('failed'));let refreshing=false,hadController=!!navigator.serviceWorker.controller;navigator.serviceWorker.addEventListener('controllerchange',()=>{if(hadController&&!refreshing&&!busy&&!files.length&&!results.length){refreshing=true;location.reload()}})}else offlineStatus('failed');
window.addEventListener('online',()=>{if(!current?.localPDF||!isBrowser())checkEngine()});
window.addEventListener('offline',checkEngine);
setLanguage();
let hash=location.hash.slice(1);
if(tools.some(t=>t.id===hash))openTool(hash);
if(!current?.localPDF)checkEngine();
