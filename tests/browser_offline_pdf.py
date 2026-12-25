"""Run against server.py on localhost. All fixture documents are generated in a temporary folder."""
import io
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path

import pymupdf as pdf
from playwright.sync_api import expect, sync_playwright

BASE = os.getenv('TEST_BASE', 'http://127.0.0.1:8765')


def sample(path, count, encrypted=False):
    with pdf.open() as doc:
        for i in range(1, count+1):
            p = doc.new_page(width=300, height=500)
            p.insert_text((30, 50), f'{path.stem}{i}')
            if i == 2:
                p.set_rotation(90)
        if encrypted:
            doc.save(path, encryption=pdf.PDF_ENCRYPT_AES_256, user_pw='test', owner_pw='owner')
        else:
            doc.save(path)
    return str(path)


def texts(data):
    with pdf.open(stream=data, filetype='pdf') as doc:
        return [p.get_text().strip() for p in doc]


with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
    tmp = Path(temp)
    a, b = sample(tmp/'A.pdf', 5), sample(tmp/'B.pdf', 2)
    locked = sample(tmp/'locked.pdf', 1, True)
    broken = tmp/'bad.pdf'
    broken.write_bytes(b'invalid')
    browser = pw.chromium.launch(executable_path=os.getenv('CHROMIUM', '/usr/bin/chromium'),
                                 args=['--no-sandbox', '--disable-gpu'])
    print('Chromium', browser.version)
    ctx = browser.new_context(accept_downloads=True, viewport={'width':390, 'height':844}, is_mobile=True)
    page = ctx.new_page()
    errors, api = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    ctx.on('request', lambda r: api.append((r.method, r.url)) if '/api/' in r.url else None)
    page.set_default_timeout(10000)

    def tool(name, paths):
        page.goto(BASE+'/?case='+name+'#'+name)
        expect(page.locator('#opt-engineMode')).to_have_value('browser')
        expect(page.locator('#consentBox')).to_be_hidden()
        page.set_input_files('#fileInput', paths)

    def run(fail=False):
        page.click('#run')
        expect(page.locator('#run')).to_be_enabled(timeout=40000)
        if not fail:
            assert not page.is_visible('#error'), page.inner_text('#error')
            expect(page.locator('#results')).to_be_visible()
        else:
            expect(page.locator('#error')).to_be_visible()
            expect(page.locator('#results')).to_be_hidden()

    def download(selector='#resultList .secondary'):
        with page.expect_download() as d:
            page.locator(selector).first.click()
        return d.value.path().read_bytes()

    page.goto(BASE+'/#merge')
    page.evaluate('navigator.serviceWorker.ready')
    expect(page.locator('#modeNotice')).to_contain_text('جاهز')
    ctx.set_offline(True)
    page.reload()
    tool('merge', [a,b])
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.locator('.file-inputs input').nth(0).fill('٣-٢،١')
    page.locator('.file-inputs input').nth(1).fill('٢:١')
    page.select_option('#opt-multiple','4')
    page.check('#opt-report')
    page.click('#inspect')
    expect(page.locator('#mergeSummary')).to_contain_text('8')
    run()
    merged = download()
    assert texts(merged) == ['A3','A2','','A1','B1','B2','','']
    with pdf.open(stream=merged, filetype='pdf') as doc:
        assert doc[2].rect == doc[1].rect
        report = json.loads(doc.embfile_get('pdf-studio-pro-boundaries.json'))
        assert report['page_count'] == 8 and report['files'][0]['blank_pages'] == [3]
    print('PASS offline mobile reload, inspect, merge, Arabic reverse range, rotated padding, boundaries')

    tool('split',a)
    page.fill('#opt-chunk','2')
    run()
    with zipfile.ZipFile(io.BytesIO(download('#zip'))) as z:
        assert [texts(z.read(n)) for n in z.namelist()] == [['A1','A2'],['A3','A4'],['A5']]
    print('PASS split and local ZIP, including last incomplete group')

    tool('extract',[a,b])
    page.fill('#opt-range','٢،١،٢')
    run()
    assert texts(download()) == ['A2','A1','A2']
    assert page.locator('.result-row').count() == 2
    page.select_option('#chainSelect','delete')
    page.click('#chain')
    expect(page.locator('.file-item')).to_have_count(2)
    page.fill('#opt-range','1,3')
    run()
    assert texts(download()) == ['A1']
    page.fill('#opt-range','all')
    run(fail=True)
    expect(page.locator('#error')).to_contain_text('كل الصفحات')
    print('PASS batch extraction, repeated pages, chain, delete and delete-all guard')

    tool('rotate',a)
    page.fill('#opt-range','2,4')
    page.select_option('#opt-rotation','270')
    run()
    with pdf.open(stream=download(),filetype='pdf') as doc:
        assert [p.rotation for p in doc] == [0,0,0,270,0]
    page.fill('#opt-range','0,12')
    run(fail=True)
    print('PASS relative rotation and invalid page range')

    tool('merge',[a,locked])
    run(fail=True)
    expect(page.locator('#error')).to_contain_text('مشفّر')
    page.click('#clear')
    page.set_input_files('#fileInput',[a, str(broken)])
    run(fail=True)
    page.click('#clear')
    batch = [sample(tmp/f'B{i:03d}.pdf', 2) for i in range(100)]
    page.set_input_files('#fileInput',batch)
    page.select_option('#opt-multiple','0')
    page.uncheck('#opt-report')
    start = time.perf_counter()
    run()
    elapsed = time.perf_counter()-start
    assert texts(download()) == [f'B{i:03d}{j}' for i in range(100) for j in (1,2)]
    print(f'PASS encrypted and invalid PDF, no partial merge. 100 small two-page inputs to 200 pages in {elapsed:.2f}s')
    page.evaluate("document.querySelector('#run').click();document.querySelector('#cancel').click()")
    expect(page.locator('#run')).to_be_enabled()
    expect(page.locator('#results')).to_be_hidden()
    expect(page.locator('#error')).to_contain_text('إلغاء')
    assert not api, api
    cached = page.evaluate('''async()=>Promise.all((await caches.keys()).map(async k=>
        (await (await caches.open(k)).keys()).map(r=>new URL(r.url).pathname)))''')
    assert len(cached)==1 and '/vendor/pdf-lib.min.js' in cached[0]
    assert not any(path.startswith('/api/') or path.endswith('.pdf') for path in cached[0])
    print('PASS cancel, zero API requests across local cases. Static cache:',len(cached[0]),'entries')
    ctx.set_offline(False)
    page.click('#clear')
    page.set_input_files('#fileInput',[a,b])
    run()
    assert not api, api
    print('PASS online on-device merge without API calls')
    page.click('#lang')
    expect(page.locator('html')).to_have_attribute('dir','ltr')
    page.select_option('#opt-engineMode','server')
    page.click('#run')
    expect(page.locator('#error')).to_contain_text('consent')
    assert not api
    page.check('#consent')
    page.select_option('#opt-engineMode','browser')
    page.select_option('#opt-engineMode','server')
    expect(page.locator('#consent')).not_to_be_checked()
    print('PASS no automatic consent, mode switch and English layout')

    # Submit only these generated fixtures. Check the original engine accepts the local attachment.
    path = tmp/'local.pdf'
    path.write_bytes(merged)
    page.goto(BASE+'/?case=restore#restore')
    page.set_input_files('#fileInput',str(path))
    page.check('#consent')
    run()
    assert texts(download()) == ['A3','A2','A1']
    assert page.locator('.result-row').count()==2
    print('PASS restore of local merge using original Python engine')

    page.route('**/api/health',lambda r:r.abort())
    page.goto(BASE+'/?case=failed-health')
    expect(page.locator('#engineStatus')).to_contain_text('On-device tools available')
    page.locator('.tool-card[aria-label="Extract pages"]').click()
    page.set_input_files('#fileInput',a)
    page.select_option('#opt-engineMode','server')
    page.fill('#opt-range','1')
    page.check('#consent')
    attempts, downloads, posts = [], [], []

    def network(route):
        req=route.request
        if req.method=='POST':
            posts.append(req.url)
        if req.method=='GET':
            if '/files/' in req.url:
                downloads.append(req.url)
                if len(downloads)==1:
                    return route.abort('connectionreset')
            else:
                attempts.append(req.url)
                if len(attempts)==1:
                    return route.fulfill(status=503,body='unavailable')
                if len(attempts)==2:
                    return route.abort('connectionreset')
        return route.continue_()

    page.route('**/api/jobs**',network)
    run()
    assert texts(download()) == ['A1']
    assert len(attempts)>=3 and len(set(attempts))==1 and len(posts)==1 and len(downloads)==2
    print('PASS failed health check, 503 then reset on polling, interrupted download, single upload')
    page.unroute('**/api/jobs**',network)
    failed=[]
    def interrupt(route):
        if route.request.method=='POST':
            failed.append(route.request.url)
            return route.abort('connectionreset')
        route.continue_()
    page.route('**/api/jobs**',interrupt)
    run(fail=True)
    assert len(failed)==1
    expect(page.locator('.file-item')).to_have_count(1)
    page.unroute('**/api/jobs**',interrupt)
    run()
    print('PASS failed upload kept selection, no automatic resend, manual retry successful')
    # A longer outage exhausts the retry budget. Keep this operation cancellable
    # and use the existing job ID if the user clicks Resume.
    seen, uploads = [], []
    def outage(route):
        req = route.request
        if req.method == 'POST':
            uploads.append(req.url)
        if req.method == 'GET':
            seen.append(req.url)
            if len(seen) <= 6:
                return route.fulfill(status=503, body='busy')
        route.continue_()
    page.route('**/api/jobs**', outage)
    page.click('#run')
    expect(page.locator('#retry')).to_be_visible(timeout=45000)
    page.click('#retry')
    expect(page.locator('#results')).to_be_visible()
    assert len(set(seen)) == 1 and len(seen) >= 7 and len(uploads) == 1
    print('PASS resume after 6 successive status failures without duplicate upload')
    page.unroute('**/api/jobs**', outage)
    ctx.set_offline(True)
    page.click('#run')
    expect(page.locator('#progressText')).to_contain_text('Waiting for connection')
    page.click('#cancel')
    expect(page.locator('#error')).to_contain_text('cancelled')
    page.click('#run')
    expect(page.locator('#progressText')).to_contain_text('Waiting for connection')
    ctx.set_offline(False)
    expect(page.locator('#results')).to_be_visible()
    assert texts(download()) == ['A1']
    print('PASS cancel before upload and wait for connectivity before sending')
    cdp = ctx.new_cdp_session(page)
    cdp.send('Network.enable')
    cdp.send('Network.emulateNetworkConditions', dict(
        offline=False, latency=650, downloadThroughput=65536, uploadThroughput=32768))
    run()
    assert texts(download()) == ['A1']
    print('PASS simulated slow network, 650ms latency and 32 KiB/s upload')
    assert not errors, errors
    browser.close()
