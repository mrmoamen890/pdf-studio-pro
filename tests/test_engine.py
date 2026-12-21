import sys, tempfile, unittest, json, io, random, shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pymupdf as pdf
from PIL import Image
import engine
class Ctx:
    def __init__(self,root): self.work=root; self.outputs=[]; self.index=0; self.states={}
    def output(self,n):
        p=self.work/n; i=1
        while p in self.outputs: i+=1; p=self.work/f'{i}-{n}'
        self.outputs.append(p); return p
    def check(self): pass
    def progress(self,*x): pass
    def file_state(self,i,s,e=''): self.states[i]=(s,e)
class Tests(unittest.TestCase):
    def setUp(self): self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
    def tearDown(self): self.temp.cleanup()
    def make(self,n,fn='source.pdf',color=False):
        p=self.root/fn; d=pdf.open()
        for i in range(n):
            page=d.new_page(width=400,height=600); page.insert_text((50,70),f'Source page {i+1}',fontsize=20)
            if color and i%2==0: page.draw_rect(pdf.Rect(30,100,150,220),fill=(1,0,0),color=None)
        d.save(p); d.close(); return p
    def rec(self,p,**kw): return {'path':p,'name':p.name,**kw}
    def runtool(self,t,paths,o):
        out=Path(tempfile.mkdtemp(dir=self.root)); ctx=Ctx(out); report=engine.process(t,[self.rec(p) for p in paths],o,ctx); return ctx,report
    def test_padding_and_numbering_restore(self):
        a,b,c=[self.make(n,f'a{n}.pdf') for n in (3,5,7)]; ctx,r=self.runtool('merge',[a,b,c],{'multiple':4,'numbering':'independent','format':'fraction','report':True})
        self.assertEqual([x['blank_count'] for x in r['files']],[1,3,1]); self.assertEqual(r['page_count'],20)
        with pdf.open(ctx.outputs[0]) as d:
            self.assertEqual(len(d),20); self.assertEqual(len(d.get_toc()),3); self.assertIn(engine.MANIFEST,d.embfile_names())
            for rec in r['files']:
                for j,k in enumerate(rec['original_pages']): self.assertIn(f'{j+1}/{rec["original_count"]}',d[k-1].get_text())
                for k in rec['blank_pages']: self.assertEqual(d[k-1].get_text(),''); self.assertEqual(d[k-1].get_contents(),[])
        rctx,_=self.runtool('restore',[ctx.outputs[0]],{'removePadding':True}); self.assertEqual([len(pdf.open(x)) for x in rctx.outputs],[3,5,7])
    def test_100_files(self):
        a=self.make(1); ctx=Ctx(Path(tempfile.mkdtemp(dir=self.root))); r=engine.process('merge',[self.rec(a,name=f'a{i}.pdf') for i in range(101)],{'multiple':2},ctx); self.assertEqual(r['page_count'],202); self.assertEqual(len(r['files']),101)
    def test_ranges_and_manual_blanks(self):
        a=self.make(5); ctx=Ctx(Path(tempfile.mkdtemp(dir=self.root))); r=engine.process('merge',[self.rec(a,range='5,2-1',blankAfter='0:1,2:2')],{'multiple':4,'manualBlank':1},ctx); self.assertEqual(r['page_count'],8); self.assertEqual(r['files'][0]['blank_pages'],[1,4,5,7,8]); self.assertEqual(r['files'][0]['source_pages'],[5,2,1])
    def test_arabic_and_rotation_number(self):
        a=self.make(2); d=pdf.open(a); d[1].set_rotation(90); p=self.root/'rot.pdf';d.save(p);d.close();ctx,_=self.runtool('number',[p],{'arabicDigits':True,'format':'phrase','lang':'ar'}); self.assertEqual(len(pdf.open(ctx.outputs[0])),2)
    def test_target_actual_and_unchanged(self):
        a=self.make(3); ctx,r=self.runtool('under1mb',[a],{}); self.assertEqual(a.read_bytes(),ctx.outputs[0].read_bytes()); self.assertTrue(r['files'][0]['met'])
        rng=random.Random(0); im=Image.frombytes('RGB',(1000,1000),rng.randbytes(3000000)); b=io.BytesIO(); im.save(b,format='PNG'); d=pdf.open(); p=d.new_page();p.insert_image(p.rect,stream=b.getvalue());p.insert_text((40,40),'Retain text',fontsize=12); src=self.root/'big.pdf';d.save(src);d.close();ctx,r=self.runtool('under1mb',[src],{});out=ctx.outputs[0]; self.assertEqual(r['files'][0]['met'],out.stat().st_size<1000000); self.assertTrue(r['files'][0]['met']); self.assertIn('Retain text',pdf.open(out)[0].get_text())
    def test_print_layout_and_color(self):
        a=self.make(7,color=True); ctx,_=self.runtool('nup',[a],{'cols':2,'rows':2}); self.assertEqual(len(pdf.open(ctx.outputs[0])),2);ctx,_=self.runtool('booklet',[a],{'orientation':'landscape'});self.assertEqual(len(pdf.open(ctx.outputs[0])),4);ctx,r=self.runtool('color',[a],{});self.assertEqual(r['files'][0]['colored'],[1,3,5,7])
    def test_security_redact(self):
        a=self.make(1);ctx,r=self.runtool('redact',[a],{'text':'Source page'});self.assertNotIn('Source page',pdf.open(ctx.outputs[0])[0].get_text());ctx,_=self.runtool('protect',[a],{'newPassword':'secret123'});d=pdf.open(ctx.outputs[0]);self.assertTrue(d.needs_pass);self.assertTrue(d.authenticate('secret123'));d.close();ctx2,_=self.runtool('unlock',[ctx.outputs[0]],{'password':'secret123'});self.assertFalse(pdf.open(ctx2.outputs[0]).needs_pass)
    def test_batch_failure_continues(self):
        a=self.root/'bad.pdf';a.write_text('invalid');b=self.make(2);ctx,r=self.runtool('reverse',[a,b],{});self.assertEqual(ctx.states[0][0],'error');self.assertEqual(ctx.states[1][0],'done');self.assertEqual(len(ctx.outputs),1)
    def test_scanner_and_images(self):
        a=self.root/'photo.png';Image.new('RGB',(600,800),'white').save(a);ctx,_=self.runtool('scanner',[a],{'scanMode':'bw','autoCrop':True});self.assertEqual(len(pdf.open(ctx.outputs[0])),1)
    def test_conversion(self):
        from docx import Document
        from pptx import Presentation
        a=self.make(2);ctx,_=self.runtool('docx',[a],{});self.assertIn('Source page 1','\n'.join(p.text for p in Document(ctx.outputs[0]).paragraphs));ctx,_=self.runtool('pptx',[a],{'pptMode':'editable'});self.assertEqual(len(Presentation(ctx.outputs[0]).slides),2)
    def test_ocr(self):
        if not shutil.which('tesseract'): self.skipTest('Tesseract unavailable')
        a=self.make(1);ctx,r=self.runtool('ocr',[a],{'ocrLang':'eng','dpi':150});texts=[x.read_text() for x in ctx.outputs if x.suffix=='.txt'];self.assertTrue(texts and 'Source' in texts[0]);self.assertTrue(any(x.suffix=='.pdf' for x in ctx.outputs))
    def test_office_to_pdf(self):
        if not shutil.which('soffice'): self.skipTest('LibreOffice unavailable')
        from docx import Document
        d=Document();d.add_paragraph('Office conversion sample');path=self.root/'sample.docx';d.save(path)
        ctx,_=self.runtool('office-pdf',[path],{});self.assertIn('Office conversion sample',pdf.open(ctx.outputs[0])[0].get_text())
    def test_target_not_met_is_truthful(self):
        a=self.make(20);ctx,r=self.runtool('target',[a],{'targetKB':1});out=ctx.outputs[0];self.assertFalse(r['files'][0]['met']);self.assertGreaterEqual(out.stat().st_size,1000);self.assertEqual(len(pdf.open(out)),20)
    def test_workflow(self):
        a=self.make(3);b=self.make(5,'b.pdf');ctx,r=self.runtool('workflow',[a,b],{'multiple':4,'numbering':'independent','layout':'nup','cols':2,'rows':2});self.assertEqual(r['page_count'],12);self.assertEqual(len(pdf.open(ctx.outputs[-1])),3)
if __name__=='__main__': unittest.main(verbosity=2)
