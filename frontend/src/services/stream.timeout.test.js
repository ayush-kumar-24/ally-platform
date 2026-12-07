/**
 * A chat reply that stops arriving must become an error, not a spinner.
 *
 * WHY THIS MATTERS ENOUGH TO TEST. Every ordinary call goes through axios and
 * gets TIMEOUT_MS. The streaming path is raw fetch and had no timeout of any
 * kind -- only the caller's own cancel. If the backend stopped sending
 * mid-reply (a container swapped under the load balancer, a network blip), the
 * read never resolved: the founder watched a spinner indefinitely, no error was
 * shown, and nothing was reported. The backend sends no SSE heartbeat, so
 * nothing else would have noticed either.
 *
 * Both directions of error are visible, which is why the "does NOT" half below
 * matters as much as the stall itself:
 *
 *   missed     -> the bug above: an infinite spinner on a dead stream.
 *   overeager  -> far worse. The gap between `message_received` and the first
 *                 `token` is the whole LLM round trip (up to two providers x 2
 *                 retries x a 30s timeout, ~130s at worst). A bound under that
 *                 would cut off replies that were about to arrive, turning a
 *                 slow answer into a failed one.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('axios', () => {
  const instance = {
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn(),
  };
  return { default: { create: () => instance, post: vi.fn(), get: vi.fn() } };
});

const STALL_MS = 180_000;
const FIRST_BYTE_MS = 30_000;

let api;

/**
 * A fetch whose response body is driven by the test, one chunk at a time.
 *
 * Wired to the AbortSignal that `stream()` passes in, because that is the part
 * that matters: a real ReadableStream REJECTS a pending read() when the fetch
 * is aborted, and the stall path depends entirely on that. A fake that merely
 * never resolves would hang the test while the production code was correct.
 */
function mountFetch({ failFetch = false } = {}) {
  let release = null;
  let rejectRead = null;
  const queue = [];

  const abortPending = () => {
    const reject = rejectRead;
    release = null;
    rejectRead = null;
    reject?.(Object.assign(new Error('aborted'), { name: 'AbortError' }));
  };

  vi.stubGlobal('fetch', vi.fn(async (_url, init) => {
    init.signal.addEventListener('abort', abortPending);
    if (failFetch) {
      // Headers never arrive: the request hangs until something aborts it.
      return new Promise((_resolve, reject) => {
        init.signal.addEventListener('abort', () =>
          reject(Object.assign(new Error('aborted'), { name: 'AbortError' })));
      });
    }
    return {
      ok: true,
      status: 200,
      body: {
        getReader: () => ({
          read: () => new Promise((resolve, reject) => {
            if (queue.length) { resolve(queue.shift()); return; }
            release = resolve;
            rejectRead = reject;
          }),
          releaseLock: () => {},
        }),
      },
    };
  }));

  const deliver = (item) => {
    if (release) {
      const resolve = release;
      release = null;
      rejectRead = null;
      resolve(item);
    } else {
      queue.push(item);
    }
  };

  return {
    send: (text) => deliver({ done: false, value: new TextEncoder().encode(text) }),
    finish: () => deliver({ done: true }),
  };
}

const frame = (event, data) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

beforeEach(async () => {
  vi.stubGlobal('localStorage', {
    getItem: () => 'a-token', setItem: () => {}, removeItem: () => {},
  });
  vi.useFakeTimers();
  vi.resetModules();
  api = await import('./api');
});

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe('a stream that stops sending', () => {
  it('rejects with an error the founder can see', async () => {
    mountFetch();

    const settled = vi.fn();
    const promise = api.stream('/chat/stream', {}, { onEvent: () => {} })
      .then(() => settled('resolved'), (e) => settled(e));

    await vi.advanceTimersByTimeAsync(STALL_MS - 1000);
    expect(settled).not.toHaveBeenCalled();          // still waiting, correctly

    await vi.advanceTimersByTimeAsync(2000);
    await promise;
    expect(settled).toHaveBeenCalledTimes(1);
    const err = settled.mock.calls[0][0];
    expect(err).toBeInstanceOf(api.ApiError);
    expect(err.message).toMatch(/stopped coming through/i);
  });

  it('keeps the frames it already delivered', async () => {
    // A stall must not retract a partial answer the founder can already read.
    const { send } = mountFetch();

    const events = [];
    const promise = api.stream('/chat/stream', {}, {
      onEvent: (e, d) => events.push([e, d]),
    }).catch(() => {});

    send(frame('start', { index: 0 }));
    send(frame('token', { content: 'Hello' }));
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(STALL_MS + 1000);
    await promise;

    expect(events).toEqual([['start', { index: 0 }], ['token', { content: 'Hello' }]]);
  });
});

describe('what it must NOT cut off', () => {
  it('does not interrupt a reply that keeps arriving, however long in total', async () => {
    // THE OVEREAGER CASE. The bound is "no data for STALL_MS", not a ceiling on
    // the whole reply: it is re-armed on every read. A long answer that keeps
    // streaming must survive well past the limit in total elapsed time.
    const { send, finish } = mountFetch();

    const events = [];
    const promise = api.stream('/chat/stream', {}, {
      onEvent: (e) => events.push(e),
    });

    for (let i = 0; i < 5; i += 1) {
      send(frame('token', { content: `chunk ${i}` }));
      await vi.advanceTimersByTimeAsync(STALL_MS - 5000);   // 875s in total
    }
    finish();
    await vi.advanceTimersByTimeAsync(0);
    await expect(promise).resolves.toBeUndefined();
    expect(events).toHaveLength(5);
  });

  it('survives the long wait before the first token', async () => {
    // The real shape of a working request: `start` immediately, then the whole
    // LLM round trip with nothing on the wire, then the answer.
    const { send, finish } = mountFetch();

    const events = [];
    const promise = api.stream('/chat/stream', {}, {
      onEvent: (e) => events.push(e),
    });

    send(frame('start', { index: 0 }));
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(130_000);        // the measured worst case
    send(frame('token', { content: 'hi' }));
    await vi.advanceTimersByTimeAsync(0);
    finish();
    await vi.advanceTimersByTimeAsync(0);

    await expect(promise).resolves.toBeUndefined();
    expect(events).toEqual(['start', 'token']);
  });

  it('treats a user cancel as a cancel, not a failure', async () => {
    // A stall and a caller abort both surface as AbortError. If they were not
    // told apart, pressing stop would show "the reply stopped coming through".
    mountFetch();

    const controller = new AbortController();
    const promise = api.stream('/chat/stream', {}, {
      onEvent: () => {}, signal: controller.signal,
    });
    await vi.advanceTimersByTimeAsync(0);
    controller.abort();
    await vi.advanceTimersByTimeAsync(0);

    await expect(promise).resolves.toBeUndefined();
  });
});

describe('a server that never answers at all', () => {
  it('rejects rather than hanging, on a tighter bound than a stall', async () => {
    // /chat/stream yields `start` BEFORE the LLM call, so on any working
    // request headers arrive at once. A silent socket here means nothing is
    // coming, and waiting the full stall budget for that would be pointless.
    mountFetch({ failFetch: true });

    const settled = vi.fn();
    const promise = api.stream('/chat/stream', {}, { onEvent: () => {} })
      .then(() => settled('resolved'), (e) => settled(e));

    await vi.advanceTimersByTimeAsync(FIRST_BYTE_MS - 1000);
    expect(settled).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(2000);
    await promise;
    expect(settled.mock.calls[0][0]).toBeInstanceOf(api.ApiError);
  });
});
