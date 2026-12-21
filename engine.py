"""PDF Studio Pro processing engine. SPDX-License-Identifier: AGPL-3.0-or-later."""
import os, io, re, json, math, time, shutil, subprocess, tempfile, zipfile, html, unicodedata
from pathlib import Path
from concurrent.futures import CancelledError
import pymupdf as pdf
from PIL import Image, ImageOps, ImageEnhance, ImageFilter, ImageSequence

SIZES={'A3':(841.89,1190.55),'A4':(595.28,841.89),'A5':(419.53,595.28),'Letter':(612,792)}
IMAGE_EXT={'.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff','.heic','.heif'}
OFFICE_EXT={'.doc','.docx','.ppt','.pptx','.xls','.xlsx','.odt','.ods','.odp'}
MANIFEST='pdf-studio-pro-boundaries.json'

def name(s):
    s=Path(str(s).replace('\\','/')).name
    return re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]','_',s).strip(' .')[:140] or 'document'
def stem(s): return name(Path(name(s)).stem)
def num(v, default, low=0, high=100000):
    try: x=float(v)
    except (TypeError,ValueError): x=float(default)
    if not math.isfinite(x) or not low<=x<=high: raise ValueError(f'Invalid number: {v} (expected {low}–{high})')
    return x
def integer(v, default, low=0, high=1000000):
    x=num(v,default,low,high)
    if x!=int(x): raise ValueError('Expected a whole number')
    return int(x)
def padding(n,m): return (m-n%m)%m if m else 0

def pages(spec,n):
    if not spec or str(spec).strip() in ('all','*'): return list(range(n))
    result=[]
    for part in str(spec).split(','):
        p=part.strip()
        if not re.fullmatch(r'\d+(?:\s*-\s*\d+)?',p): raise ValueError(f'Invalid page range: {p}')
        vals=[int(x.strip()) for x in p.split('-')]; a,b=vals[0],vals[-1]
        if min(a,b)<1 or max(a,b)>n: raise ValueError(f'Page outside 1–{n}: {p}')
        result.extend(i-1 for i in range(a,b+(1 if b>=a else -1),1 if b>=a else -1))
    if not result: raise ValueError('No pages selected')
    return result

def size(o, default='A4'):
    k=o.get('paper',default)
    if k=='custom': w,h=num(o.get('width'),210,10,3000)*72/25.4,num(o.get('height'),297,10,3000)*72/25.4
    else: w,h=SIZES.get(k,SIZES[default])
    if o.get('orientation')=='landscape': w,h=max(w,h),min(w,h)
    elif o.get('orientation')=='portrait': w,h=min(w,h),max(w,h)
    return w,h

def opened(path,password=''):
    d=pdf.open(path)
    if not d.is_pdf: d.close(); raise ValueError('Not a PDF')
    if d.needs_pass and not d.authenticate(str(password)): d.close(); raise ValueError('PDF requires the correct password')
    if not d.page_count: d.close(); raise ValueError('PDF contains no pages')
    return d

def save(d,path,**kw):
    if not len(d): raise ValueError('Output would contain no pages')
    opts=dict(garbage=4,deflate=True,use_objstms=1); opts.update(kw)
    d.save(str(path),**opts)

def subprocess_run(args,ctx,timeout=600):
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        p=subprocess.Popen(args,stdout=out,stderr=err,start_new_session=(os.name=='posix'))
        start=time.monotonic()
        try:
            while p.poll() is None:
                ctx.check()
                if time.monotonic()-start>timeout: raise TimeoutError('External engine timed out')
                time.sleep(.1)
            out.seek(0); err.seek(0); a,b=out.read(),err.read()
            if p.returncode: raise RuntimeError(b.decode(errors='replace')[-1000:] or a.decode(errors='replace')[-1000:] or f'Engine exited {p.returncode}')
            return a
        finally:
            if p.poll() is None:
                p.kill(); p.wait()

def image_frames(path):
    if Path(path).suffix.lower() in {'.heic','.heif'}:
        try:
            from pillow_heif import register_heif_opener
            register_heif_opener()
        except ImportError: raise ValueError('HEIC requires optional pillow-heif')
    with Image.open(path) as im:
        for frame in ImageSequence.Iterator(im):
            f=ImageOps.exif_transpose(frame.copy())
            if 'A' in f.getbands() or 'transparency' in f.info:
                rgba=f.convert('RGBA'); bg=Image.new('RGB',rgba.size,'white'); bg.paste(rgba,mask=rgba.getchannel('A')); f=bg
            yield f.convert('RGB')

def jpg(im,q=85):
    b=io.BytesIO(); im.convert('RGB').save(b,format='JPEG',quality=int(q),optimize=True); return b.getvalue()
def render(p,dpi=120):
    pix=p.get_pixmap(dpi=int(dpi),colorspace=pdf.csRGB,alpha=False); return Image.frombytes('RGB',(pix.width,pix.height),pix.samples)

def scan(im,o):
    import cv2, numpy as np
    a=np.array(im.convert('RGB')); h,w=a.shape[:2]
    if o.get('autoCrop'):
        scale=min(1,1000/max(h,w)); small=cv2.resize(a,None,fx=scale,fy=scale) if scale<1 else a
        g=cv2.cvtColor(small,cv2.COLOR_RGB2GRAY); edges=cv2.Canny(cv2.GaussianBlur(g,(5,5),0),50,150)
        contours,_=cv2.findContours(edges,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(contours,key=cv2.contourArea,reverse=True)[:12]:
            approx=cv2.approxPolyDP(c,.02*cv2.arcLength(c,True),True)
            if len(approx)!=4 or cv2.contourArea(approx)<.25*small.shape[0]*small.shape[1]: continue
            pts=approx.reshape(4,2).astype('float32')/scale; sums=pts.sum(1); diffs=np.diff(pts,axis=1).ravel()
            tl,tr,br,bl=pts[sums.argmin()],pts[diffs.argmin()],pts[sums.argmax()],pts[diffs.argmax()]
            if len({tuple(p) for p in (tl,tr,br,bl)})!=4: continue
            W=int(max(np.linalg.norm(br-bl),np.linalg.norm(tr-tl))); H=int(max(np.linalg.norm(tr-br),np.linalg.norm(tl-bl)))
            if W>10 and H>10:
                a=cv2.warpPerspective(a,cv2.getPerspectiveTransform(np.float32([tl,tr,br,bl]),np.float32([[0,0],[W-1,0],[W-1,H-1],[0,H-1]])),(W,H),borderValue=(255,255,255)); break
    angle=num(o.get('angle'),0,-45,45)
    if angle: a=np.array(Image.fromarray(a).rotate(angle,expand=True,fillcolor='white',resample=Image.Resampling.BICUBIC))
    mode=o.get('scanMode','color'); g=cv2.cvtColor(a,cv2.COLOR_RGB2GRAY)
    if o.get('shadows'):
        bg=cv2.GaussianBlur(g,(0,0),max(8,min(g.shape)/35)); factor=255/np.maximum(bg.astype('float32'),30)
        a=np.clip(a.astype('float32')*factor[:,:,None],0,255).astype('uint8'); g=cv2.cvtColor(a,cv2.COLOR_RGB2GRAY)
    if mode=='bw': a=cv2.adaptiveThreshold(g,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,31,13)
    elif mode=='gray': a=g
    elif mode=='ink': a=np.clip((g.astype('float32')-165)*1.5+165,0,255).astype('uint8')
    result=Image.fromarray(a).convert('RGB')
    if o.get('contrast'): result=ImageEnhance.Contrast(result).enhance(num(o['contrast'],1,.5,2))
    return result

def image_to_doc(paths,o,ctx,scanner=False):
    d=pdf.open(); margin=num(o.get('margin'),12,0,200); quality=integer(o.get('quality'),85,10,100); grid=integer(o.get('perPage'),1,1,16); cols=math.ceil(math.sqrt(grid)); rows=math.ceil(grid/cols); i=0
    for path in paths:
        for im in image_frames(path):
            ctx.check(); im=scan(im,o) if scanner else im
            rot=integer(o.get('rotation'),0,-360,360)
            if rot: im=im.rotate(-rot,expand=True,fillcolor='white')
            if o.get('paper')=='original' and grid==1: w,h=im.width*72/96,im.height*72/96
            else: w,h=size(o)
            if i%grid==0: p=d.new_page(width=w,height=h)
            else: p=d[-1]; w,h=p.rect.width,p.rect.height
            cw,ch=(w-2*margin)/cols,(h-2*margin)/rows
            if min(cw,ch)<=0: raise ValueError('Margin is too large')
            j=i%grid; c=j%cols; r=j//cols
            if o.get('direction')=='rtl': c=cols-1-c
            rect=pdf.Rect(margin+c*cw,margin+r*ch,margin+(c+1)*cw,margin+(r+1)*ch)
            p.insert_image(rect,stream=jpg(im,quality),keep_proportion=True); i+=1
    return d

def convert_office(path,ctx):
    with tempfile.TemporaryDirectory() as td:
        target=Path(td); profile=(target/'profile').as_uri(); out=target/'out'; out.mkdir()
        subprocess_run(['soffice',f'-env:UserInstallation={profile}','--headless','--convert-to','pdf','--outdir',str(out),str(path)],ctx,900)
        files=list(out.glob('*.pdf'))
        if not files: raise RuntimeError('LibreOffice did not create a PDF')
        return pdf.open(stream=files[0].read_bytes(),filetype='pdf')

def as_pdf(path,o,ctx):
    ext=Path(path).suffix.lower()
    if ext=='.pdf': return opened(path,o.get('password',''))
    if ext in IMAGE_EXT: return image_to_doc([path],o,ctx)
    if ext in OFFICE_EXT: return convert_office(path,ctx)
    raise ValueError(f'Unsupported file type: {ext}')

def overlay(p, text, o):
    fs=num(o.get('fontSize'),11,4,200); margin=num(o.get('edge'),12,0,200); color=str(o.get('color','#222222'))
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',color): raise ValueError('Invalid text color')
    align=o.get('align','center'); align=align if align in ('left','right','center') else 'center'; h=fs*2.2
    # Work in unrotated page coordinates, then counter-rotate for visual orientation.
    r=p.rect; x0,x1=margin,r.width-margin; y=margin if o.get('position')=='top' else r.height-margin-h
    rect=pdf.Rect(x0,max(0,y),x1,min(r.height,y+h))*p.derotation_matrix
    rect.normalize()
    if rect.is_empty: raise ValueError('Numbering margins exceed page size')
    family={'sans':'sans-serif','serif':'serif','mono':'monospace'}.get(o.get('font'),'sans-serif')
    css=f'body {{margin:0;font-family:{family};font-size:{fs}pt;color:{color};text-align:{align};}}'
    p.insert_htmlbox(rect,f'<div>{html.escape(str(text))}</div>',css=css,rotate=p.rotation,scale_low=0)

def page_label(i,total,o,filename=''):
    start=integer(o.get('start'),1,0,1000000); v=start+i; fmt=o.get('format','number')
    label=str(v) if fmt=='number' else f'{v}/{total}' if fmt=='fraction' else (f'صفحة {v} من {total}' if o.get('lang','ar')=='ar' else f'Page {v} of {total}')
    if o.get('arabicDigits'): label=label.translate(str.maketrans('0123456789','٠١٢٣٤٥٦٧٨٩'))
    if o.get('fileName'): label=f'{filename} · {label}'
    return label

def copy_page(out,src,i): out.insert_pdf(src,from_page=i,to_page=i)

def merge(inputs,o,ctx):
    docs=[]; out=pdf.open(); manifest=[]; toc=[]; global_i=0; d=None
    try:
        for k,rec in enumerate(inputs):
            ctx.check()
            with as_pdf(rec['path'],o,ctx) as src:
                ids=pages(rec.get('range'),len(src)); p=Path(rec['path'])
                if p.suffix.lower()!='.pdf':
                    p=ctx.work/f'merge-source-{k}.pdf'; save(src,p)
                docs.append((rec,p,ids))
        total=sum(len(ids) for _,_,ids in docs); multi=integer(o.get('multiple'),0,0,100000); manual=integer(o.get('manualBlank'),0,0,100000); numbering=o.get('numbering','none')
        for k,(rec,path,ids) in enumerate(docs):
            d=opened(path,o.get('password','')); start=len(out); blanks=[]; originals=[]; after={}
            for item in str(rec.get('blankAfter','')).split(','):
                if not item.strip(): continue
                match=re.fullmatch(r'\s*(\d+)\s*(?::\s*(\d+))?\s*',item)
                if not match: raise ValueError('Blank positions use e.g. 1:2,3:1')
                pos,count=int(match[1]),int(match[2] or 1)
                if not 0<=pos<=len(ids) or not 1<=count<=100000: raise ValueError('Invalid blank position')
                after[pos]=after.get(pos,0)+count
            def blank(ref):
                ctx.check(); w,h=size(o) if o.get('blankPaper')=='selected' else (ref.rect.width,ref.rect.height)
                out.new_page(width=w,height=h); blanks.append(len(out))
            for _ in range(after.get(0,0)): blank(d[ids[0]])
            for i,src_i in enumerate(ids):
                ctx.check(); copy_page(out,d,src_i); originals.append(len(out))
                if numbering!='none': overlay(out[-1],page_label(i if numbering=='independent' else global_i,len(ids) if numbering=='independent' else total,o,rec['name']),o)
                global_i+=1
                for _ in range(after.get(i+1,0)): blank(d[src_i])
            extra=manual+padding(len(ids)+sum(after.values())+manual,multi)
            for _ in range(extra): blank(d[ids[-1]])
            manifest.append({'name':rec['name'],'start':start+1,'end':len(out),'original_count':len(ids),'blank_count':len(blanks),'blank_pages':blanks,'original_pages':originals,'source_pages':[v+1 for v in ids]})
            toc.append([1,rec['name'],start+1]); d.close(); d=None; ctx.progress(k+1,len(docs),rec['name'])
        out.set_toc(toc); data={'version':1,'page_count':len(out),'files':manifest}
        out.embfile_add(MANIFEST,json.dumps(data,ensure_ascii=False).encode(),filename=MANIFEST,desc='PDF Studio Pro original file boundaries')
        path=ctx.output(name(o.get('outputName') or 'merged')+'.pdf' if not str(o.get('outputName','')).lower().endswith('.pdf') else name(o['outputName'])); save(out,path)
        if o.get('report'): ctx.output('boundaries.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
        return data
    finally:
        out.close()
        if d is not None: d.close()

def split_original(d,o,ctx):
    if MANIFEST not in d.embfile_names(): raise ValueError('No PDF Studio Pro boundaries manifest found')
    m=json.loads(d.embfile_get(MANIFEST)); records=m.get('files',[])
    if m.get('version')!=1 or m.get('page_count')!=len(d) or not records: raise ValueError('Manifest does not match PDF')
    cursor=1
    for i,r in enumerate(records):
        a,b=int(r['start']),int(r['end']); originals=[int(x) for x in r['original_pages']]; blanks=[int(x) for x in r['blank_pages']]
        if a!=cursor or b<a or b>len(d) or sorted(originals+blanks)!=list(range(a,b+1)) or len(originals)!=r['original_count'] or len(blanks)!=r['blank_count']: raise ValueError('Invalid or modified manifest')
        cursor=b+1
    if cursor!=len(d)+1: raise ValueError('Manifest does not cover all pages')
    for i,r in enumerate(records):
        ctx.check(); ids=r['original_pages'] if o.get('removePadding',True) else list(range(r['start'],r['end']+1)); out=pdf.open()
        try:
            for p in ids: copy_page(out,d,p-1)
            save(out,ctx.output(stem(r['name'])+'.pdf'))
        finally: out.close()
        ctx.progress(i+1,len(records),r['name'])
    return {'files':len(records),'note':'Reconstructed pages; not original bytes'}

def nup(d,o,ctx,booklet=False):
    w,h=size(o); margin=num(o.get('margin'),10,0,200); gap=num(o.get('gap'),4,0,100); direction=o.get('direction','rtl')
    out=pdf.open(); n=len(d)
    if booklet:
        cols,rows=2,1; groups=[]; sig=integer(o.get('signature'),0,0,100000)
        if sig and sig%4: raise ValueError('Signature size must be a multiple of 4')
        for base in range(0,n,sig or max(n,1)):
            ids=list(range(base,min(n,base+(sig or n)))); ids += [None]*padding(len(ids),4)
            for i in range(len(ids)//4):
                pairs=[[ids[-1-2*i],ids[2*i]],[ids[2*i+1],ids[-2-2*i]]]
                for p in pairs: groups.append(p[::-1] if direction=='rtl' else p)
    else:
        cols=integer(o.get('cols'),2,1,16); rows=integer(o.get('rows'),2,1,16); count=cols*rows; groups=[list(range(a,min(a+count,n))) for a in range(0,n,count)]
    cw=(w-2*margin-(cols-1)*gap)/cols; ch=(h-2*margin-(rows-1)*gap)/rows
    if min(cw,ch)<=0: raise ValueError('Margins and gaps exceed paper size')
    for j,g in enumerate(groups):
        ctx.check(); p=out.new_page(width=w,height=h)
        for i,idx in enumerate(g):
            if idx is None: continue
            if booklet: c,r=i,0
            elif o.get('order')=='vertical': c,r=i//rows,i%rows
            else: c,r=i%cols,i//cols
            if not booklet and direction=='rtl': c=cols-1-c
            x,y=margin+c*(cw+gap),margin+r*(ch+gap); rect=pdf.Rect(x,y,x+cw,y+ch)
            if d[idx].get_contents(): p.show_pdf_page(rect,d,idx,keep_proportion=True)
            if o.get('border'): p.draw_rect(rect,color=(.5,.5,.5),width=.4)
        ctx.progress(j+1,len(groups),'Layout')
    return out

def raster_doc(d,dpi,q,ctx,mode=None):
    out=pdf.open()
    for i,p in enumerate(d):
        ctx.check(); im=render(p,dpi)
        if mode: im=scan(im,{'scanMode':mode})
        new=out.new_page(width=p.rect.width,height=p.rect.height); new.insert_image(new.rect,stream=jpg(im,q)); ctx.progress(i+1,len(d),'Raster processing')
    return out

def compress(path,d,o,ctx,target=None):
    initial=Path(path).stat().st_size
    if target and initial<target: return Path(path).read_bytes(),{'before':initial,'after':initial,'target':target,'met':True,'unchanged':True}
    candidates=[(180,85),(150,72),(120,60),(96,45),(72,30),(50,20)] if target else [({'light':180,'medium':130,'strong':85}.get(o.get('level'),integer(o.get('dpi'),130,36,600)),{'light':85,'medium':65,'strong':40}.get(o.get('level'),integer(o.get('quality'),65,5,100)))]; best=None; raster=False
    # Lossless structure cleanup, then progressively stronger image recompression. Reopen source for every attempt.
    clean=d.tobytes(garbage=4,deflate=True,use_objstms=1); best=clean if len(clean)<initial else Path(path).read_bytes()
    if target and len(best)<target: return best,{'before':initial,'after':len(best),'target':target,'met':True,'rasterized':False}
    for i,(dpi,q) in enumerate(candidates):
        ctx.check(); x=pdf.open(stream=d.tobytes(),filetype='pdf')
        try:
            x.rewrite_images(dpi_threshold=dpi+1,dpi_target=dpi,quality=q); data=x.tobytes(garbage=4,deflate=True,use_objstms=1)
        finally: x.close()
        if len(data)<len(best): best=data
        ctx.progress(i+1,len(candidates),'Image compression')
        if target and len(data)<target: break
    if target and len(best)>=target and o.get('allowRaster'):
        for dpi,q in [(120,65),(96,55),(72,40),(55,30),(40,20)]:
            ctx.check(); x=raster_doc(d,dpi,q,ctx)
            try: data=x.tobytes(garbage=4,deflate=True,use_objstms=1)
            finally: x.close()
            if len(data)<len(best): best=data; raster=True
            if len(data)<target: break
    return best,{'before':initial,'after':len(best),'target':target,'met':len(best)<target if target else None,'rasterized':raster}

def color_pages(d,o,ctx):
    import numpy as np
    ratio=num(o.get('sensitivity'),.001,0,1); threshold=integer(o.get('colorThreshold'),18,1,255); c=[]
    for i,p in enumerate(d):
        ctx.check(); a=np.asarray(render(p,60),dtype=np.int16); fraction=float(((a.max(2)-a.min(2))>threshold).mean()); c.append(fraction>=ratio and fraction>0); ctx.progress(i+1,len(d),'Color detection')
    return c

def ocr(d,o,ctx):
    lang=o.get('ocrLang','ara+eng'); lang=lang if lang in ('ara','eng','ara+eng') else 'ara+eng'; out=pdf.open(); texts=[]
    for i,p in enumerate(d):
        ctx.check(); pix=p.get_pixmap(dpi=integer(o.get('dpi'),200,72,400),colorspace=pdf.csRGB,alpha=False)
        data=pix.pdfocr_tobytes(language=lang,tessdata=os.environ.get('TESSDATA_PREFIX','/usr/share/tesseract-ocr/5/tessdata')); x=pdf.open(stream=data,filetype='pdf'); out.insert_pdf(x); texts.append(x[0].get_text()); x.close(); ctx.progress(i+1,len(d),'OCR')
    return out,'\n\n'.join(texts)

def write_docx(d,path,o,ctx):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    doc=Document()
    for i,p in enumerate(d):
        ctx.check(); text=p.get_text(sort=True)
        for line in text.splitlines():
            if not line.strip(): continue
            para=doc.add_paragraph(); run=para.add_run(line)
            if re.search(r'[\u0600-\u06ff]',line):
                bidi=OxmlElement('w:bidi'); para._p.get_or_add_pPr().append(bidi); rtl=OxmlElement('w:rtl'); run._r.get_or_add_rPr().append(rtl)
        if not text.strip(): doc.add_paragraph('[No extractable text — OCR required]')
        if i<len(d)-1: doc.add_page_break()
        ctx.progress(i+1,len(d),'Editable text')
    doc.save(path)

def write_pptx(d,path,o,ctx):
    from pptx import Presentation
    from pptx.util import Pt
    prs=Presentation(); w,h=d[0].rect.width,d[0].rect.height; prs.slide_width=Pt(w); prs.slide_height=Pt(h)
    for i,p in enumerate(d):
        ctx.check(); slide=prs.slides.add_slide(prs.slide_layouts[6]); scale=min(w/p.rect.width,h/p.rect.height); dx=(w-p.rect.width*scale)/2; dy=(h-p.rect.height*scale)/2
        if o.get('pptMode')=='editable':
            for block in p.get_text('dict')['blocks']:
                if block.get('type')!=0: continue
                x0,y0,x1,y1=block['bbox']; tb=slide.shapes.add_textbox(Pt(dx+x0*scale),Pt(dy+y0*scale),Pt(max(1,(x1-x0)*scale+6)),Pt(max(1,(y1-y0)*scale+6))); tf=tb.text_frame; tf.word_wrap=False
                tf.margin_left=tf.margin_right=tf.margin_top=tf.margin_bottom=0
                for j,line in enumerate(block['lines']):
                    para=tf.paragraphs[0] if j==0 else tf.add_paragraph()
                    for s in line['spans']:
                        r=para.add_run(); r.text=s['text']; r.font.size=Pt(max(1,s['size']*scale))
        else: slide.shapes.add_picture(io.BytesIO(jpg(render(p,150),90)),Pt(dx),Pt(dy),Pt(p.rect.width*scale),Pt(p.rect.height*scale))
        ctx.progress(i+1,len(d),'Slides')
    prs.save(path)

def run_one(tool,rec,o,ctx):
    path=Path(rec['path']); base=stem(rec['name']); ext=path.suffix.lower()
    if tool=='office-pdf':
        with as_pdf(path,o,ctx) as d: save(d,ctx.output(base+'.pdf'))
        return {}
    if tool=='scanner' and o.get('scanOutput') in ('jpg','png'):
        fmt=o['scanOutput']; quality=integer(o.get('quality'),85,10,100)
        for i,im in enumerate(image_frames(path)):
            ctx.check(); image=scan(im,o); dst=ctx.output(f'{base}-{i+1}.{fmt}'); image.save(dst,format='JPEG' if fmt=='jpg' else 'PNG',quality=quality)
        return {}
    if tool in ('image-pdf','scanner','government'):
        with image_to_doc([path],o,ctx,scanner=tool!='image-pdf') as d: save(d,ctx.output(base+'.pdf'))
        return {}
    if tool=='rename': shutil.copyfile(path,ctx.output(name(o.get('prefix','file'))+f'-{ctx.index+1:03d}'+ext)); return {}
    with opened(path,o.get('password','')) as d:
        n=len(d); selected=pages(o.get('range'),n); dest=base+'-'+tool+'.pdf'; report={}
        if tool in ('compress','under1mb','target'):
            target=950000 if tool=='under1mb' else integer(o.get('targetKB'),500,1,1000000)*1000 if tool=='target' else None
            if tool=='under1mb' and path.stat().st_size<1000000:
                data=path.read_bytes(); report={'before':len(data),'after':len(data),'target':1000000,'met':True,'unchanged':True,'safety_target_met':len(data)<950000}; ctx.output(dest).write_bytes(data); return report
            data,report=compress(path,d,o,ctx,target)
            if tool=='under1mb':
                report['met']=len(data)<1000000; report['safety_target_met']=len(data)<950000; report['target']=1000000
                if path.stat().st_size<1000000: data=path.read_bytes(); report.update(after=len(data),met=True,unchanged=True,rasterized=False,safety_target_met=len(data)<950000)
            ctx.output(dest).write_bytes(data); return report
        if tool=='restore': return split_original(d,o,ctx)
        if tool=='split':
            count=integer(o.get('chunk'),1,1,1000000)
            for j in range(0,n,count):
                ctx.check(); x=pdf.open(); x.insert_pdf(d,from_page=j,to_page=min(j+count,n)-1); save(x,ctx.output(f'{base}-{j+1}-{min(j+count,n)}.pdf')); x.close()
            return {}
        if tool in ('extract','delete','reverse','odd','even','reorder','duplicate','rotate','blank','book-split','normalize','nup','booklet','number','watermark','crop','redact','protect','unlock','metadata','repair','ink','color','ocr','pdf-images','extract-images','text','docx','pptx','excel','inspect','edit','workflow'):
            pass
        else: raise ValueError('Unknown tool')
        if tool in ('extract','delete','reverse','odd','even','reorder','duplicate','blank'):
            ids=selected if tool in ('extract','reorder') else [i for i in range(n) if i not in set(selected)] if tool=='delete' else list(reversed(range(n))) if tool=='reverse' else list(range(0 if tool=='odd' else 1,n,2)) if tool in ('odd','even') else list(range(n)); out=pdf.open(); selected_set=set(selected)
            for i in ids:
                ctx.check(); copy_page(out,d,i)
                if tool=='duplicate' and i in selected_set: copy_page(out,d,i)
                if tool=='blank' and i in selected_set:
                    for _ in range(integer(o.get('blankCount'),1,1,100000)): out.new_page(width=d[i].rect.width,height=d[i].rect.height)
        elif tool in ('nup','booklet'): out=nup(d,o,ctx,tool=='booklet')
        elif tool in ('normalize','book-split'):
            out=pdf.open()
            for i,p in enumerate(d):
                ctx.check(); rect=p.rect
                if tool=='book-split':
                    center=rect.x0+rect.width*num(o.get('splitPercent'),50,5,95)/100; clips=[pdf.Rect(rect.x0,rect.y0,center,rect.y1),pdf.Rect(center,rect.y0,rect.x1,rect.y1)]
                    if o.get('direction','rtl')=='rtl': clips.reverse()
                else: clips=[rect]
                for clip in clips:
                    w,h=(clip.width,clip.height) if tool=='book-split' else size(o); new=out.new_page(width=w,height=h); margin=num(o.get('margin'),0,0,100)
                    if p.get_contents(): new.show_pdf_page(pdf.Rect(margin,margin,w-margin,h-margin),d,i,clip=clip,keep_proportion=True)
                ctx.progress(i+1,n,'Layout')
        elif tool=='ink': out=raster_doc(d,integer(o.get('dpi'),150,72,400),integer(o.get('quality'),85,10,100),ctx,o.get('scanMode','gray'))
        elif tool=='ocr':
            out,text=ocr(d,o,ctx); ctx.output(base+'.txt').write_text(text,encoding='utf8')
        elif tool=='color':
            colors=color_pages(d,o,ctx); report={'colored':[i+1 for i,v in enumerate(colors) if v],'monochrome':[i+1 for i,v in enumerate(colors) if not v]}; ctx.output(base+'-colors.json').write_text(json.dumps(report),encoding='utf8')
            for key,wanted in [('colored',True),('monochrome',False)]:
                ids=[i for i,v in enumerate(colors) if v==wanted]
                if ids:
                    with pdf.open() as x:
                        for i in ids: copy_page(x,d,i)
                        save(x,ctx.output(base+'-'+key+'.pdf'))
            return report
        elif tool=='pdf-images':
            fmt='png' if o.get('imageFormat')=='png' else 'jpeg'; dpi=integer(o.get('dpi'),150,36,600)
            for i in selected:
                ctx.check(); pix=d[i].get_pixmap(dpi=dpi,alpha=False); ctx.output(f'{base}-{i+1:04d}.'+('png' if fmt=='png' else 'jpg')).write_bytes(pix.tobytes(fmt)); ctx.progress(selected.index(i)+1,len(selected),'Rendering')
            return {}
        elif tool=='extract-images':
            seen=set()
            for i in selected:
                for item in d[i].get_images(full=True):
                    ctx.check(); xref=item[0]
                    if xref in seen: continue
                    seen.add(xref); data=d.extract_image(xref); ctx.output(f'{base}-image-{len(seen):04d}.{data["ext"]}').write_bytes(data['image'])
            if not seen: raise ValueError('No embedded raster images found')
            return {}
        elif tool=='text': ctx.output(base+'.txt').write_text('\n\n'.join(d[i].get_text(sort=True) for i in selected),encoding='utf8'); return {}
        elif tool=='docx': write_docx(d,ctx.output(base+'.docx'),o,ctx); return {'note':'Editable extracted text; layout is approximate; use OCR first for scans'}
        elif tool=='pptx': write_pptx(d,ctx.output(base+'.pptx'),o,ctx); return {'note':'Editable text only' if o.get('pptMode')=='editable' else 'Page images, not editable'}
        elif tool=='excel':
            from openpyxl import Workbook
            wb=Workbook(); wb.remove(wb.active); tables=0
            for i in selected:
                ctx.check()
                for j,t in enumerate(d[i].find_tables().tables):
                    ws=wb.create_sheet(f'P{i+1}-T{j+1}'); tables+=1
                    for row in t.extract():
                        ws.append([str(v) if v is not None else '' for v in row]);
                        for cell in ws[ws.max_row]: cell.data_type='s'
            if not tables: raise ValueError('No extractable tables detected')
            wb.save(ctx.output(base+'.xlsx')); return {'tables':tables}
        elif tool=='inspect':
            report={'pages':n,'bytes':path.stat().st_size,'repaired_on_open':d.is_repaired,'metadata':d.metadata,'sizes':[[round(p.rect.width,2),round(p.rect.height,2)] for p in d]}; ctx.output(base+'-info.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8'); return report
        else:
            out=d
            if tool=='protect':
                pw=str(o.get('newPassword',''))
                if not pw or len(pw.encode())>40: raise ValueError('Password required (maximum 40 UTF-8 bytes)')
                save(d,ctx.output(dest),encryption=pdf.PDF_ENCRYPT_AES_256,owner_pw=pw,user_pw=pw); return {}
            if tool=='unlock': save(d,ctx.output(dest),encryption=pdf.PDF_ENCRYPT_NONE); return {}
            if tool=='metadata': d.set_metadata({}); d.del_xml_metadata(); report={'note':'Document metadata cleared; attachments and page content are not sanitized'}
            if tool=='repair': report={'repaired_on_open':d.is_repaired}
            if tool=='workflow': raise ValueError('Use the merge workflow')
            for j,i in enumerate(selected):
                ctx.check(); p=d[i]
                if tool=='rotate':
                    angle=integer(o.get('rotation'),90,-360,360)
                    if angle%90: raise ValueError('PDF rotation must be a multiple of 90')
                    p.set_rotation((p.rotation+angle)%360)
                elif tool=='number': overlay(p,page_label(j,len(selected),o,rec['name']),o)
                elif tool in ('watermark','edit'):
                    text=str(o.get('text','')).strip()
                    if not text: raise ValueError('Text is required')
                    overlay(p,text,o)
                elif tool=='crop':
                    m=num(o.get('margin'),10,0,1000); r=p.cropbox; r=pdf.Rect(r.x0+m,r.y0+m,r.x1-m,r.y1-m)
                    if r.is_empty: raise ValueError('Crop exceeds page size')
                    p.set_cropbox(r)
                elif tool=='redact':
                    # Search term redaction removes matching text and intersecting content, not a visual overlay.
                    term=str(o.get('text','')).strip()
                    if not term: raise ValueError('Search text is required')
                    matches=p.search_for(term)
                    for r in matches: p.add_redact_annot(r,fill=(0,0,0))
                    if matches: p.apply_redactions(images=2,graphics=2,text=0)
                    report['matches']=report.get('matches',0)+len(matches)
                ctx.progress(j+1,len(selected),rec['name'])
            if tool=='redact' and not report.get('matches'): raise ValueError('No matching text found; no redaction applied')
        try: save(out,ctx.output(dest)); return report
        finally:
            if out is not d: out.close()

def process(tool,inputs,o,ctx):
    if not inputs: raise ValueError('Select at least one file')
    if tool in ('merge','workflow'):
        if tool=='workflow':
            # Fixed, transparent print recipe: crop/normalize each source before numbering, padding and merge.
            converted=[]
            for i,rec in enumerate(inputs):
                ctx.check()
                with as_pdf(rec['path'],o,ctx) as d:
                    x=pdf.open(); w,h=size(o); margin=num(o.get('margin'),8,0,100); crop=num(o.get('cropMargin'),0,0,100)
                    for j in pages(rec.get('range'),len(d)):
                        ctx.check(); p=d[j]; r=p.rect+ (crop,crop,-crop,-crop); p2=x.new_page(width=w,height=h)
                        if r.is_empty: raise ValueError('Crop is too large')
                        if p.get_contents(): p2.show_pdf_page(pdf.Rect(margin,margin,w-margin,h-margin),d,j,clip=r)
                    dst=ctx.work/f'normalized-{i}.pdf'; save(x,dst); x.close(); converted.append({**rec,'path':dst,'range':''})
            info=merge(converted,o,ctx)
            if o.get('layout') in ('nup','booklet'):
                original=ctx.outputs[0]; final=ctx.output('print-ready.pdf')
                with opened(original) as d, nup(d,o,ctx,o['layout']=='booklet') as x: save(x,final)
            return info
        return merge(inputs,o,ctx)
    if tool in ('image-pdf','scanner','government') and not o.get('separate') and not (tool=='scanner' and o.get('scanOutput') in ('jpg','png')):
        with image_to_doc([x['path'] for x in inputs],o,ctx,scanner=tool!='image-pdf') as d:
            dest=ctx.output('images.pdf'); save(d,dest)
            if tool=='government' and o.get('targetKB'):
                target=integer(o['targetKB'],500,1,1000000)*1000; data,report=compress(dest,d,o,ctx,target); dest.write_bytes(data); return report
        return {}
    reports=[]
    for i,rec in enumerate(inputs):
        ctx.check(); ctx.index=i; ctx.file_state(i,'running'); old=len(ctx.outputs)
        try:
            report=run_one(tool,rec,o,ctx); reports.append({'file':rec['name'],**report}); ctx.file_state(i,'done')
        except CancelledError: raise
        except Exception as e:
            for p in ctx.outputs[old:]: p.unlink(missing_ok=True)
            del ctx.outputs[old:]; ctx.file_state(i,'error',str(e)); reports.append({'file':rec['name'],'error':str(e)})
        ctx.progress(1,1,rec['name'])
    if not ctx.outputs: raise ValueError('No output created; see individual file errors')
    return {'files':reports}
