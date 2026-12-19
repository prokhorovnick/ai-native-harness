export const sleep = (ms) => new Promise((r) => setTimeout(r, Math.max(0, ms)));

export function clamp(n, lo, hi) {
  const x = Number(n);
  if (!Number.isFinite(x)) return lo;
  return Math.min(hi, Math.max(lo, x));
}

export function truncateBytes(value, maxBytes = 65536) {
  const b = Buffer.from(String(value ?? ''), 'utf8');
  if (b.length <= maxBytes) return b.toString('utf8');
  return b.subarray(0, maxBytes).toString('utf8') + '\n...[truncated]';
}

export function makeDeadline(ms) {
  const end = Date.now() + Math.max(1, ms);
  return {
    end,
    remaining() { return Math.max(0, end - Date.now()); },
    expired() { return Date.now() >= end; },
    timeoutFor(maxMs) { return Math.max(1, Math.min(maxMs, this.remaining())); },
  };
}

export function withTimeout(promise, ms, label = 'operation') {
  return new Promise((resolve, reject) => {
    let done = false;
    const timer = setTimeout(() => {
      if (done) return;
      done = true;
      reject(new Error(`${label} timed out after ${Math.round(ms / 1000)}s`));
    }, Math.max(1, ms));
    Promise.resolve(promise).then(
      (v) => { if (!done) { done = true; clearTimeout(timer); resolve(v); } },
      (e) => { if (!done) { done = true; clearTimeout(timer); reject(e); } },
    );
  });
}
