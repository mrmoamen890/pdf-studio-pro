import io, json, time, unittest, zipfile
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
import pymupdf as pdf
from server import app

def doc(n):
    with pdf.open() as d:
        for i in range(n): d.new_page().insert_text((40,50),f'Page {i+1}')
        return d.tobytes()

class APITest(unittest.TestCase):
    def test_upload_consent_merge_download_zip_and_delete(self):
        # One process-lifetime TestClient context (server pool shuts down on exit).
        with TestClient(app) as c:
            files=[('files',(f'lecture {n}.pdf',doc(n),'application/pdf')) for n in (3,5,7)]
            data={'tool':'merge','options':json.dumps({'multiple':4,'numbering':'independent','format':'fraction'}),'metadata':json.dumps([{}]*3)}
            self.assertEqual(c.post('/api/jobs',data=data,files=files).status_code,403)
            self.assertEqual(c.post('/api/jobs',data=data,files=files,headers={'X-PDF-Consent':'yes','Origin':'https://untrusted.example'}).status_code,403)
            r=c.post('/api/inspect',files={'file':('test.pdf',doc(3),'application/pdf')},headers={'X-PDF-Consent':'yes'});self.assertEqual(r.json()['pages'],3)
            r=c.post('/api/jobs',data=data,files=files,headers={'X-PDF-Consent':'yes'});self.assertEqual(r.status_code,200,r.text); key=r.json()['id']
            for _ in range(200):
                j=c.get(f'/api/jobs/{key}').json()
                if j['status'] in ('done','error','cancelled'):break
                time.sleep(.02)
            self.assertEqual(j['status'],'done',j);self.assertEqual(j['result']['page_count'],20);self.assertEqual(j['percent'],100)
            with pdf.open(stream=c.get(f'/api/jobs/{key}/files/0').content,filetype='pdf') as d:self.assertEqual(len(d),20);self.assertIn('1/3',d[0].get_text())
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(c.get(f'/api/jobs/{key}/zip').content)))
            self.assertEqual(c.delete(f'/api/jobs/{key}').status_code,200);self.assertEqual(c.get(f'/api/jobs/{key}').status_code,404)
            for path in ('/','/app.js','/manifest.webmanifest','/sw.js','/icon-192.png','/source.zip'):self.assertEqual(c.get(path).status_code,200)
if __name__=='__main__': unittest.main(verbosity=2)
