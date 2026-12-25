// SPDX-License-Identifier: AGPL-3.0-or-later
const stopped = () => new DOMException('Aborted','AbortError');

export function pause(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(stopped());
    function finish() {
      clearTimeout(timer);
      window.removeEventListener('online', finish);
      signal?.removeEventListener('abort', finish);
      if (signal?.aborted) reject(stopped());
      else resolve();
    }
    const timer = setTimeout(finish, ms);
    signal?.addEventListener('abort', finish, {once:true});
    window.addEventListener('online', finish, {once:true});
  });
}

// Only replay safe GET requests. A lost upload acknowledgement may still mean
// the server created a job. Never resend that document without a new action.
export async function readJob(url, {signal, retry, binary=false, tr}) {
  for (let attempt=0; ; attempt++) {
    if (signal?.aborted) throw stopped();
    const request = new AbortController();
    const abort = () => request.abort();
    signal?.addEventListener('abort', abort, {once:true});
    const timer = setTimeout(abort, binary ? 120000 : 20000);
    let response;
    try {
      response = await fetch(url, {cache:'no-store', signal:request.signal});
      if (response.ok) {
        if (binary) {
          clearTimeout(timer);
          return await response.blob();
        }
        return await response.json();
      }
      if (![408,425,429,500,502,503,504].includes(response.status)) {
        const msg = response.status === 404
          ? tr('انتهت صلاحية العملية أو لم تعد موجودة.', 'Job expired or unavailable.')
          : 'HTTP ' + response.status;
        throw new Error(msg);
      }
      response.body?.cancel().catch(()=>{});
    } catch (err) {
      if (signal?.aborted) throw stopped();
      if (!(err instanceof TypeError || err.name === 'AbortError' || err instanceof SyntaxError)) throw err;
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', abort);
    }
    if (attempt >= 5) {
      const err = new Error(tr('الاتصال غير مستقر. أعد المحاولة عند عودة الشبكة.', 'Connection interrupted. Retry when online.'));
      err.retryable = true;
      throw err;
    }
    retry?.(attempt+1);
    const wait = Number(response?.headers.get('Retry-After'))*1000;
    await pause(Math.max(700*2**attempt, Math.min(60000, wait || 0)), signal);
  }
}
