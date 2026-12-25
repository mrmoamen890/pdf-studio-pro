// SPDX-License-Identifier: AGPL-3.0-or-later
import './vendor/pdf-lib.min.js';
import {pad, paper} from './local-image.js';
import {pageRange, blankCount} from './pdf-ranges.js';

const {PDFDocument, degrees, EncryptedPDFError, ParseSpeeds} = self.PDFLib;
let arabic;
const tr = (ar, en) => arabic ? ar : en;
function check(ok, ar, en) {
  if (!ok) throw new Error(tr(ar, en));
}

async function openPDF(file) {
  check(/\.pdf$/i.test(file.name) || file.type === 'application/pdf',
    'اختر ملف PDF أو استخدم المحرك المتقدم للصيغ الأخرى.', 'Select a PDF or use the advanced engine for other formats.');
  try {
    const doc = await PDFDocument.load(await file.arrayBuffer(), {
      updateMetadata: false, parseSpeed: ParseSpeeds.Fastest
    });
    if (doc.getPageCount()) return doc;
  } catch (err) {
    if (err instanceof EncryptedPDFError || err.message === new EncryptedPDFError().message) {
      throw new Error(tr('ملف مشفّر. استخدم المحرك المتقدم بكلمة المرور.', 'Encrypted PDF. Use the advanced engine with the password.'));
    }
  }
  throw new Error(tr('تعذرت قراءة الملف. تأكد أنه PDF صالح وغير فارغ.', 'Cannot read this PDF. Check that it is valid and nonempty.'));
}

function selection(spec, n) {
  const ids = [];
  check(pageRange(spec, n, ids), 'اختر صفحات من 1 إلى ' + n + '، مثل 1-3,5.', 'Invalid range. Select pages within 1–' + n + '.');
  return ids;
}

async function output(doc, stem) {
  // Work runs off the UI thread. Avoid a timer for every group of PDF objects.
  const bytes = await doc.save({objectsPerTick: Infinity, addDefaultPage: false});
  return {name: stem.slice(0, 136) + '.pdf', blob: new Blob([bytes], {type: 'application/pdf'})};
}

async function copy(src, ids) {
  const out = await PDFDocument.create();
  for (const page of await out.copyPages(src, ids)) out.addPage(page);
  return out;
}

async function appendGroup(out, src, input, o) {
  const ids = selection(input.range, src.getPageCount());
  const after = new Map();
  const blanks = blankCount(input.blankAfter, ids.length, after);
  check(blanks !== null, 'راجع مواضع الفراغات، مثل 1:2,3:1.', 'Invalid blank positions. Example 1:2,3:1.');
  check([o.manualBlank, o.multiple].every(v => Number.isInteger(v) && v >= 0 && v <= 100000),
    'راجع عدد الصفحات الفارغة.', 'Check the blank page count.');
  const group = {name: input.file.name, start: out.getPageCount()+1, original_count: ids.length,
    blank_pages: [], original_pages: [], source_pages: ids.map(i => i+1)};
  const pages = await out.copyPages(src, ids);
  function insert(count, adjacent) {
    if (!count) return;
    const {width, height} = adjacent.getCropBox();
    const size = o.blankPaper === 'selected' ? paper(o)
      : adjacent.getRotation().angle % 180 ? [height, width] : [width, height];
    for (let i=0; i<count; i++) {
      out.addPage(size);
      group.blank_pages.push(out.getPageCount());
    }
  }
  insert(after.get(0), pages[0]);
  pages.forEach((page, i) => {
    out.addPage(page);
    group.original_pages.push(out.getPageCount());
    insert(after.get(i+1), page);
  });
  insert(o.manualBlank + pad(ids.length + blanks + o.manualBlank, o.multiple), pages[pages.length-1]);
  group.end = out.getPageCount();
  group.blank_count = group.blank_pages.length;
  return group;
}

async function processFile(tool, doc, name, o, tick) {
  const n = doc.getPageCount();
  const base = name.replace(/\.pdf$/i, '').slice(0, 105);
  if (tool === 'split') {
    check(Number.isInteger(o.chunk) && o.chunk > 0, 'أدخل عدد صفحات صحيحًا موجبًا.', 'Use a positive whole page count.');
    const results = [], all = doc.getPageIndices();
    for (let i=0; i<n; i+=o.chunk) {
      const end = Math.min(n, i+o.chunk);
      results.push(await output(await copy(doc, all.slice(i,end)), base+'-'+(i+1)+'-'+end));
      tick(end/n);
    }
    return results;
  }
  const ids = selection(o.range, n);
  const selected = new Set(ids);
  if (tool === 'rotate') {
    const angle = Number(o.rotation);
    check([90,180,270].includes(angle), 'زاوية غير صالحة.', 'Invalid angle.');
    for (const i of selected) {
      const p = doc.getPage(i);
      p.setRotation(degrees((p.getRotation().angle + angle) % 360));
    }
    return [await output(doc, base+'-rotate')];
  }
  check(['extract','delete'].includes(tool), 'أداة غير مدعومة.', 'Unsupported tool.');
  // Rebuild from retained pages instead of leaving deleted pages in the page tree.
  const keep = tool === 'extract' ? ids : doc.getPageIndices().filter(i => !selected.has(i));
  check(keep.length, 'لا يمكن حذف كل الصفحات. اترك صفحة واحدة على الأقل.', 'Keep at least one page.');
  return [await output(await copy(doc, keep), base+'-'+tool)];
}

async function run({tool, inputs, options: o}) {
  arabic = o.lang === 'ar';
  const merged = tool === 'merge' ? await PDFDocument.create() : null;
  const outputs = [], report = {files: []}, errors = [];
  let last = -1;
  for (const [index,input] of inputs.entries()) {
    const tick = fraction => {
      const percent = Math.floor(95*(index+fraction)/inputs.length);
      if (percent !== last) {
        last = percent;
        self.postMessage({type:'progress', percent, index});
      }
    };
    tick(0);
    let pages, error = '';
    try {
      const doc = await openPDF(input.file);
      pages = doc.getPageCount();
      if (merged) report.files.push(await appendGroup(merged, doc, input, o));
      else if (tool !== 'inspect') {
        for (const item of await processFile(tool, doc, input.file.name, o, tick)) outputs.push(item);
      }
    } catch (e) {
      error = e.message;
      errors.push(input.file.name + ' — ' + error);
    }
    self.postMessage({type:'file', index, pages, error});
    if (error && merged) throw new Error(errors[0]); // Never deliver an incomplete merge.
  }
  if (merged) {
    report.version = 1;
    report.page_count = merged.getPageCount();
    const json = JSON.stringify(report);
    await merged.attach(new TextEncoder().encode(json), 'pdf-studio-pro-boundaries.json', {mimeType:'application/json'});
    const stem = String(o.outputName || '').trim().replace(/\.pdf$/i,'') || 'merged';
    outputs.push(await output(merged, stem));
    if (o.report) outputs.push({name:'boundaries.json', blob:new Blob([json], {type:'application/json'})});
  }
  self.postMessage({type:'done', outputs, errors, report});
}

self.onmessage = e => run(e.data).catch(err => self.postMessage({type:'error', error:err.message}));
