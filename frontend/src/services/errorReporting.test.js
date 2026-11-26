/**
 * Benign browser notifications must not be reported as crashes.
 *
 * "ResizeObserver loop completed with undelivered notifications" is a browser
 * notification, not a fault: the observer could not deliver every callback
 * inside one animation frame and delivers the rest on the next one. Nothing
 * breaks and the founder sees nothing -- but the browser raises it through
 * window.onerror, so the catch-all listener in main.jsx forwarded every one as
 * a crash. 308 events over 23 days, our noisiest issue, zero faults behind it.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

vi.mock('./api', () => ({ getAccessToken: () => null }));

const RESIZE = 'ResizeObserver loop completed with undelivered notifications.';

describe('reportError', () => {
  let fetchMock;
  let reportError;

  // The throttle keeps its `lastSentAt` in module scope, so a fresh copy of
  // the module per test is what stops one test's report from throttling the
  // next one's and making a filtering bug look like a passing test.
  beforeEach(async () => {
    vi.resetModules();
    fetchMock = vi.fn(() => Promise.resolve({ ok: true }));
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('crypto', { randomUUID: () => 'test-uuid' });
    // vitest runs these in node, not a browser, and the reporter reads both
    // when it builds a payload. Only the tests that actually send reach this.
    vi.stubGlobal('window', { location: { href: 'https://app.example.test/app/x' } });
    vi.stubGlobal('navigator', { userAgent: 'test-agent' });
    ({ reportError } = await import('./errorReporting'));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('does not report a ResizeObserver loop notification', () => {
    reportError(new Error(RESIZE), { source: 'window_error' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('does not report the older Chrome wording of the same condition', () => {
    reportError(new Error('ResizeObserver loop limit exceeded'), { source: 'window_error' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('ignores it when handed a bare string, not an Error', () => {
    // window.onerror hands us event.message when event.error is absent, which
    // is exactly how these arrive -- they carry no Error and no stack.
    reportError(RESIZE, { source: 'window_error' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('still reports a real error', () => {
    reportError(new Error('Cannot read properties of undefined'), { source: 'window_error' });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('does not let a benign message spend the throttle a real error needs', () => {
    // The ordering guard. If the ignore check ran AFTER the throttle, this
    // ResizeObserver event would set lastSentAt and swallow the genuine crash
    // that follows it -- turning noise filtering into lost error reports.
    reportError(RESIZE, { source: 'window_error' });
    reportError(new Error('Genuine crash'), { source: 'window_error' });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.message).toBe('Genuine crash');
  });

  it('keeps throttling repeated real errors', () => {
    reportError(new Error('Crash A'), { source: 'window_error' });
    reportError(new Error('Crash B'), { source: 'window_error' });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
