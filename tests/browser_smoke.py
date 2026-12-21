"""Optional Chromium integration test: run server.py before running this script."""
import tempfile, json, os, sys
from pathlib import Path
import pymupdf as pdf
from PIL import Image
from playwright.sync_api import sync_playwright
BASE=os.environ.get('TEST_BASE','http://127.0.0.1:8765')
with tempfile.TemporaryDirectory() as td, sync_playwright() as pw:
    root=Path(td); files=[]
    for n in (3,5,7):
        d=pdf.open()
        for i in range(n): d.new_page().insert_text((40,70),f'Sample {n} page {i+1}')
        f=root/f'lecture {n}.pdf';d.save(f);d.close();files.append(str(f))
    im=root/'sample.png';Image.new('RGB',(400,600),(185,215,230)).save(im)
    browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM','/usr/bin/chromium'),headless=True,args=['--no-sandbox']); context=browser.new_context(viewport={'width':1280,'height':900},accept_downloads=True); page=context.new_page(); errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(BASE); page.wait_for_selector('.tool-card'); assert page.locator('.tool-card').count()>=40;page.wait_for_function("document.querySelector('#engineStatus').textContent.includes('متصل')")
    if os.environ.get('SCREENSHOTS'): page.screenshot(path=os.environ['SCREENSHOTS']+'/pdfstudio-home.png',full_page=False)
    page.click('#startMerge');page.set_input_files('#fileInput',files);page.select_option('#opt-multiple','4');page.select_option('#opt-numbering','independent');page.select_option('#opt-format','fraction');page.check('#consent');page.click('#inspect');page.wait_for_function("document.querySelector('#mergeSummary').textContent.includes('20')",timeout=30000); assert '5 فارغة' in page.locator('#mergeSummary').inner_text()
    if os.environ.get('SCREENSHOTS'): page.screenshot(path=os.environ['SCREENSHOTS']+'/pdfstudio-merge.png',full_page=False)
    page.click('#run');page.wait_for_selector('#results:not([hidden])',timeout=30000); assert '20' in page.locator('#resultReport').inner_text()
    with page.expect_download() as dl: page.locator('#resultList button').filter(has_text='تنزيل').first.click()
    dest=root/'merged.pdf';dl.value.save_as(dest); assert len(pdf.open(dest))==20; assert '1/3' in pdf.open(dest)[0].get_text(); print('PASS browser merge, inspect, padding, independent numbering, download')
    page.select_option('#chainSelect','restore');page.click('#chain');page.wait_for_function("location.hash==='#restore'");page.check('#consent');page.click('#run');page.wait_for_function("document.querySelectorAll('#resultList .result-row').length===3 && !document.querySelector('#results').hidden",timeout=30000);print('PASS chain to restore groups')
    page.click('#back');page.click('#lang');assert page.locator('html').get_attribute('dir')=='ltr';page.locator('.tool-card').filter(has_text='Images to PDF').click();page.set_input_files('#fileInput',str(im));page.click('#run');page.wait_for_selector('#results:not([hidden])',timeout=30000)
    with page.expect_download() as dl:page.locator('#resultList button').filter(has_text='Download').first.click()
    dest=root/'browser.pdf';dl.value.save_as(dest);assert len(pdf.open(dest))==1; print('PASS browser-local image conversion')
    page.click('#back');page.click('#startPrint');page.fill('#calc-pages','7');page.fill('#calc-nup','2');page.fill('#calc-colorPages','1,2,5');assert '2' in page.locator('.calc-summary').inner_text();print('PASS calculator');
    page.evaluate('navigator.serviceWorker.ready');context.set_offline(True);page.reload();page.wait_for_selector('.calc-summary');assert 'Print quote' in page.locator('.calc-summary').inner_text();print('PASS offline PWA shell and calculator');context.set_offline(False)
    page.click('#back');page.locator('.tool-card').filter(has_text='Images to PDF').click();page.set_input_files('#fileInput',str(im));context.set_offline(True);page.click('#run');page.wait_for_selector('#results:not([hidden])',timeout=30000);print('PASS offline image conversion');assert not errors, errors
    if os.environ.get('SCREENSHOTS'):
        context.set_offline(False); mobile=browser.new_page(viewport={'width':390,'height':844},device_scale_factor=1,is_mobile=True,has_touch=True);mobile.goto(BASE);mobile.wait_for_selector('.tool-card');mobile.screenshot(path=os.environ['SCREENSHOTS']+'/pdfstudio-mobile.png')
    browser.close()
