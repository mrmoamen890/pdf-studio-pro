// SPDX-License-Identifier: AGPL-3.0-or-later
export function normalize(spec) {
  return String(spec ?? '').trim().toLowerCase()
    .replace(/[٠-٩]/g, d => d.charCodeAt(0) - 1632)
    .replace(/[۰-۹]/g, d => d.charCodeAt(0) - 1776)
    .replace(/،/g, ',').replace(/[–—]/g, '-');
}

// The preview only needs the count. Expand the indices only in the worker.
export function pageRange(spec, n, indices) {
  const value = normalize(spec);
  const parts = ['', 'all', '*', 'الكل'].includes(value) ? ['1-' + n] : value.split(',');
  let count = 0;
  for (const part of parts) {
    const m = part.trim().match(/^(\d+)(?:\s*-\s*(\d+))?$/);
    if (!m) return null;
    const a = +m[1], b = +(m[2] ?? m[1]);
    if (Math.min(a,b) < 1 || Math.max(a,b) > n) return null;
    const length = Math.abs(b-a) + 1;
    count += length;
    if (indices) {
      for (let i=0; i<length; i++) indices.push(a - 1 + i * (b<a ? -1 : 1));
    }
  }
  return count;
}

export function blankCount(spec, n, after) {
  const value = normalize(spec);
  if (!value) return 0;
  let sum = 0;
  for (const part of value.split(',')) {
    const m = part.trim().match(/^(\d+)(?:\s*:\s*(\d+))?$/);
    if (!m) return null;
    const pos = +m[1], count = +(m[2] ?? 1);
    if (pos > n || count < 1 || count > 100000) return null;
    sum += count;
    if (after) after.set(pos, (after.get(pos) ?? 0) + count);
  }
  return sum;
}
