"""Local-first HTTP host for PDF Studio Pro. SPDX-License-Identifier: AGPL-3.0-or-later."""
import os, json, time, uuid, shutil, tempfile, threading, asyncio, zipfile, mimetypes, base64
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, CancelledError
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, UploadFile, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import engine

ROOT=Path(__file__).resolve().parent; STATIC=ROOT/'static'; jobs={}; jobs_lock=threading.RLock(); engine_lock=threading.RLock(); ttl=int(os.environ.get('JOB_TTL_SECONDS','3600')); pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='pdf-engine')
TOOLS={'merge','workflow','restore','compress','under1mb','target','image-pdf','scanner','government','office-pdf','split','extract','delete','reverse','odd','even','reorder','duplicate','rotate','blank','book-split','normalize','nup','booklet','number','watermark','crop','redact','protect','unlock','metadata','repair','ink','color','ocr','pdf-images','extract-images','text','docx','pptx','excel','inspect','edit','rename'}
class Job:
    def __init__(self,files,root):
        self.id=uuid.uuid4().hex+uuid.uuid4().hex; self.root=root; self.work=root/'work'; self.work.mkdir(); self.out=root/'outputs'; self.out.mkdir(); self.inputs=files; self.outputs=[]; self.status='queued'; self.percent=0; self.detail=''; self.result={}; self.error=''; self.cancel=threading.Event(); self.index=0; self.updated=time.time(); self.states=[{'name':x['name'],'state':'waiting','error':''} for x in files]; self.lock=threading.RLock(); self.batch=True
    def check(self):
        if self.cancel.is_set(): raise CancelledError()
    def output(self,filename):
        p=self.out/engine.name(filename); i=2
        while p.exists() or p in self.outputs: p=self.out/(engine.stem(filename)+f'-{i}'+Path(filename).suffix); i+=1
        self.outputs.append(p); return p
    def file_state(self,i,state,error=''):
        with self.lock: self.states[i].update(state=state,error=error); self.updated=time.time()
    def progress(self,i,n,detail=''):
        with self.lock:
            fraction=min(1,max(0,i/max(1,n)))
            if self.batch and len(self.inputs)>1: fraction=(self.index+fraction)/len(self.inputs)
            self.percent=max(self.percent,min(99,round(100*fraction))); self.detail=detail; self.updated=time.time()
    def snapshot(self):
        with self.lock:
            self.updated=time.time()
            return {'id':self.id,'status':self.status,'percent':self.percent,'detail':self.detail,'error':self.error,'result':self.result,'files':[x.copy() for x in self.states],'outputs':[{'id':i,'name':p.name,'bytes':p.stat().st_size,'type':mimetypes.guess_type(p.name)[0] or 'application/octet-stream'} for i,p in enumerate(self.outputs) if p.exists()] if self.status=='done' else []}

def execute(job,tool,o):
    try:
        with engine_lock:
            job.check(); job.status='running'; job.batch=tool not in ('merge','workflow','restore') and not (tool in ('image-pdf','scanner','government') and not o.get('separate') and not (tool=='scanner' and o.get('scanOutput') in ('jpg','png')))
            job.result=engine.process(tool,job.inputs,o,job); job.check()
            with job.lock:
                for f in job.states:
                    if f['state'] in ('waiting','running'): f['state']='done'
                job.status='done'; job.percent=100
    except CancelledError:
        job.status='cancelled'
        for f in job.states:
            if f['state'] in ('waiting','running'): f['state']='cancelled'
    except Exception as exc:
        job.error=str(exc); job.status='error'
        for f in job.states:
            if f['state'] in ('waiting','running'): f.update(state='error',error=str(exc))
    finally:
        # Keep results temporarily only. Always remove input files / intermediate documents.
        shutil.rmtree(job.root/'inputs',ignore_errors=True); shutil.rmtree(job.work,ignore_errors=True)
        if job.status!='done': shutil.rmtree(job.out,ignore_errors=True)
        job.updated=time.time()

async def cleanup():
    while True:
        await asyncio.sleep(60)
        with jobs_lock:
            for key,j in list(jobs.items()):
                if j.status in ('done','error','cancelled') and time.time()-j.updated>ttl:
                    jobs.pop(key,None); shutil.rmtree(j.root,ignore_errors=True)
@asynccontextmanager
async def lifespan(app):
    task=asyncio.create_task(cleanup()); yield; task.cancel()
    with jobs_lock:
        for j in jobs.values(): j.cancel.set()
    pool.shutdown(wait=True,cancel_futures=False)
    for j in jobs.values(): shutil.rmtree(j.root,ignore_errors=True)
app=FastAPI(title='PDF Studio Pro',docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
@app.middleware('http')
async def safety(request,call_next):
    from urllib.parse import urlparse
    if request.url.path.startswith('/api/') and request.method not in ('GET','HEAD'):
        origin=request.headers.get('origin'); host=request.headers.get('host','')
        if origin and urlparse(origin).netloc.lower()!=host.lower(): return JSONResponse({'detail':'Cross-origin requests are not allowed'},status_code=403)
        if request.headers.get('sec-fetch-site')=='cross-site': return JSONResponse({'detail':'Cross-site requests are not allowed'},status_code=403)
    r=await call_next(request); r.headers['X-Content-Type-Options']='nosniff'; r.headers['Referrer-Policy']='no-referrer'; r.headers['X-Frame-Options']='SAMEORIGIN'
    r.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; worker-src 'self' blob:; object-src 'self' blob:; frame-src 'self' blob:; base-uri 'self'; form-action 'self'; frame-ancestors 'self'"
    if request.url.path.startswith('/api/'): r.headers['Cache-Control']='no-store'
    if request.url.path in ('/','/sw.js','/manifest.webmanifest'): r.headers['Cache-Control']='no-cache'
    return r

def get_job(key):
    with jobs_lock: j=jobs.get(key)
    if not j: raise HTTPException(404,'Job expired or not found')
    return j
@app.get('/api/health')
def health():
    return {'ok':True,'version':'0.1.0','office':bool(shutil.which('soffice')),'ocr':bool(shutil.which('tesseract')),'mode':'server-assisted','tools':sorted(TOOLS)}
@app.post('/api/jobs')
async def create(request:Request):
    if request.headers.get('x-pdf-consent')!='yes': raise HTTPException(403,'Explicit processing consent required')
    root=Path(tempfile.mkdtemp(prefix='pdfstudio-')); idir=root/'inputs'; idir.mkdir()
    try:
        async with request.form(max_files=float('inf'),max_fields=20,max_part_size=16*1024*1024) as form:
            tool=str(form.get('tool','')); o=json.loads(str(form.get('options','{}'))); metadata=json.loads(str(form.get('metadata','[]'))); uploads=form.getlist('files')
            if tool not in TOOLS or not isinstance(o,dict) or not uploads or len(metadata)!=len(uploads): raise ValueError('Invalid tool or file list')
            files=[]
            for i,(up,meta) in enumerate(zip(uploads,metadata)):
                if not hasattr(up,'read'): raise ValueError('Invalid upload')
                filename=engine.name(up.filename or 'document'); path=idir/(str(i)+Path(filename).suffix.lower()); size=0
                with path.open('wb') as f:
                    while chunk:=await up.read(1024*1024): f.write(chunk); size+=len(chunk)
                files.append({'path':path,'name':filename,'bytes':size,'range':str(meta.get('range','')),'blankAfter':str(meta.get('blankAfter',''))})
        job=Job(files,root)
        with jobs_lock: jobs[job.id]=job
        pool.submit(execute,job,tool,o); return {'id':job.id}
    except Exception as e:
        shutil.rmtree(root,ignore_errors=True); raise HTTPException(400,str(e))
@app.get('/api/jobs/{key}')
def status(key:str): return get_job(key).snapshot()
@app.post('/api/jobs/{key}/cancel')
def cancel(key:str):
    j=get_job(key); j.cancel.set(); return {'ok':True,'status':j.status}
@app.delete('/api/jobs/{key}')
def delete(key:str):
    j=get_job(key)
    if j.status not in ('done','error','cancelled'): j.cancel.set(); return JSONResponse({'detail':'Cancellation requested; delete when finished'},status_code=409)
    with jobs_lock: jobs.pop(key,None)
    shutil.rmtree(j.root,ignore_errors=True); return {'ok':True}
@app.get('/api/jobs/{key}/files/{index}')
def download(key:str,index:int):
    j=get_job(key)
    if j.status!='done' or index<0 or index>=len(j.outputs): raise HTTPException(404,'Output not available')
    p=j.outputs[index]; j.updated=time.time(); return FileResponse(p,filename=p.name,media_type=mimetypes.guess_type(p.name)[0] or 'application/octet-stream')
@app.get('/api/jobs/{key}/zip')
def download_zip(key:str):
    j=get_job(key)
    if j.status!='done': raise HTTPException(409,'Job not complete')
    z=j.root/'results.zip'
    with j.lock:
        if not z.exists():
            with zipfile.ZipFile(z,'w',compression=zipfile.ZIP_DEFLATED,allowZip64=True) as out:
                for p in j.outputs: out.write(p,p.name)
        j.updated=time.time()
    return FileResponse(z,filename='pdf-studio-results.zip',media_type='application/zip')
@app.post('/api/inspect')
async def inspect(request:Request):
    if request.headers.get('x-pdf-consent')!='yes': raise HTTPException(403,'Explicit processing consent required')
    async with request.form(max_files=1,max_fields=2) as form:
        up=form.get('file'); password=str(form.get('password',''))
        if not hasattr(up,'read'): raise HTTPException(400,'File missing')
        data=await up.read()
    def work():
        import pymupdf as pdf
        with engine_lock, pdf.open(stream=data,filetype='pdf') as d:
            if d.needs_pass and not d.authenticate(password): raise ValueError('Correct password required')
            if not len(d): raise ValueError('Empty PDF')
            p=d[0]; s=min(1,150/max(p.rect.width,p.rect.height)); pix=p.get_pixmap(matrix=pdf.Matrix(s,s),alpha=False)
            return {'pages':len(d),'width':p.rect.width,'height':p.rect.height,'thumb':'data:image/png;base64,'+base64.b64encode(pix.tobytes('png')).decode()}
    try: return await asyncio.to_thread(work)
    except Exception as e: raise HTTPException(400,str(e))
@app.get('/source.zip')
def source():
    import io
    from fastapi.responses import Response
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for path in [*(ROOT/x for x in ('engine.py','server.py','requirements.txt','Dockerfile','.dockerignore','LICENSE','JSZIP-LICENSE.md','README.md','FEATURES.md','run.sh','run-windows.bat')), *STATIC.rglob('*'), *(ROOT/'tests').glob('*.py')]:
            if path.is_file(): z.write(path,'pdf-studio-pro/'+str(path.relative_to(ROOT)))
    return Response(b.getvalue(),media_type='application/zip',headers={'Content-Disposition':'attachment; filename=pdf-studio-pro-source.zip'})
app.mount('/',StaticFiles(directory=STATIC,html=True),name='static')
if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host=os.environ.get('HOST','127.0.0.1'),port=int(os.environ.get('PORT','8765')),access_log=False)
