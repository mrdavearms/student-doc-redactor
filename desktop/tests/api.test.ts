import { describe, it, expect, vi, afterEach } from 'vitest';
import { api, BackendUnreachableError, RunInProgressError, __resetApiTokenCache } from '../src/api';

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  __resetApiTokenCache();
});

describe('request timeout', () => {
  it('rejects with BackendUnreachableError when the backend never responds', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) =>
      new Promise((_resolve, reject) => {
        opts.signal?.addEventListener('abort', () => {
          const err = new Error('aborted');
          err.name = 'AbortError';
          reject(err);
        });
      }),
    );

    const p = api.health();
    const expectation = expect(p).rejects.toBeInstanceOf(BackendUnreachableError);
    await vi.advanceTimersByTimeAsync(60_000);
    await expectation;
  });

  // Word conversion spawns a fresh soffice per file, so a folder of a dozen
  // documents runs well past a minute. Timing out there reported a healthy
  // backend as dead and told the user to restart, losing the run.
  it('gives folder conversion far longer than the default minute', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) =>
      new Promise((_resolve, reject) => {
        opts.signal?.addEventListener('abort', () => {
          const err = new Error('aborted');
          err.name = 'AbortError';
          reject(err);
        });
      }),
    );

    let failure: unknown = null;
    const p = api.processFolder('/some/folder').catch((e) => { failure = e; });

    await vi.advanceTimersByTimeAsync(5 * 60_000);
    expect(failure).toBeNull();

    await vi.advanceTimersByTimeAsync(30 * 60_000);
    await p;
    expect(failure).toBeInstanceOf(BackendUnreachableError);
  });

  it('gives single-document preparation the same long timeout', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) =>
      new Promise((_resolve, reject) => {
        opts.signal?.addEventListener('abort', () => {
          const err = new Error('aborted');
          err.name = 'AbortError';
          reject(err);
        });
      }),
    );

    let failure: unknown = null;
    const p = api.processFile('/some/file.docx').catch((e) => { failure = e; });

    await vi.advanceTimersByTimeAsync(5 * 60_000);
    expect(failure).toBeNull();

    await vi.advanceTimersByTimeAsync(30 * 60_000);
    await p;
    expect(failure).toBeInstanceOf(BackendUnreachableError);
  });

  it('propagates an external AbortError without converting it', async () => {
    const controller = new AbortController();
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) =>
      new Promise((_resolve, reject) => {
        // Mirror real fetch(): check the already-aborted case synchronously,
        // not just future 'abort' events. request() now awaits the API token
        // before calling fetch, so by the time this mock runs, the combined
        // signal may already be aborted rather than about to fire.
        const rejectAborted = () => {
          const err = new Error('aborted');
          err.name = 'AbortError';
          reject(err);
        };
        if (opts.signal?.aborted) {
          rejectAborted();
          return;
        }
        opts.signal?.addEventListener('abort', rejectAborted);
      }),
    );
    const p = api.processFolder('/some/folder', { signal: controller.signal });
    controller.abort();
    await expect(p).rejects.toMatchObject({ name: 'AbortError' });
  });
});

describe('api token header', () => {
  it('sends X-Api-Token when Electron provides one', async () => {
    let captured: Record<string, string> = {};
    vi.stubGlobal('window', { electronAPI: { getApiToken: () => Promise.resolve('tok-123') } });
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) => {
      captured = (opts.headers ?? {}) as Record<string, string>;
      return Promise.resolve(new Response(JSON.stringify({ status: 'ok', version: 'x' })));
    });
    await api.validateFolder('/x');
    expect(captured['X-Api-Token']).toBe('tok-123');
  });

  it('omits the header outside Electron', async () => {
    let captured: Record<string, string> = {};
    vi.stubGlobal('window', {});
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) => {
      captured = (opts.headers ?? {}) as Record<string, string>;
      return Promise.resolve(new Response(JSON.stringify({ status: 'ok', version: 'x' })));
    });
    await api.validateFolder('/x');
    expect(captured['X-Api-Token']).toBeUndefined();
  });

  it('surfaces the 401 detail as a readable Error (the real network path)', async () => {
    vi.stubGlobal('window', {});
    vi.stubGlobal('fetch', () =>
      Promise.resolve(new Response(
        JSON.stringify({ detail: 'Invalid or missing API token' }),
        { status: 401 },
      )),
    );
    await expect(api.validateFolder('/x')).rejects.toThrow('Invalid or missing API token');
  });
});

describe('error bodies', () => {
  it('turns a validation-error list into readable text, not "[object Object]"', async () => {
    vi.stubGlobal('fetch', async () => new Response(
      JSON.stringify({ detail: [{ loc: ['body', 'student_name'], msg: 'field required' }] }),
      { status: 422, headers: { 'Content-Type': 'application/json' } },
    ));
    await expect(api.validateFolder('/x')).rejects.toThrow(/student_name/);
  });
});

describe('health', () => {
  // /api/health is unauthenticated and the renderer only needs reachability.
  // The token must not go to whatever holds the port (CLAUDE.md rule 55).
  it('never sends the API token, even inside Electron', async () => {
    let captured: Record<string, string> = {};
    let called = false;
    vi.stubGlobal('window', { electronAPI: { getApiToken: () => Promise.resolve('tok-123') } });
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) => {
      called = true;
      captured = (opts.headers ?? {}) as Record<string, string>;
      return Promise.resolve(new Response(JSON.stringify({ status: 'ok', version: 'x' })));
    });
    await expect(api.health()).resolves.toMatchObject({ status: 'ok' });
    expect(called).toBe(true);
    expect(Object.keys(captured).map((k) => k.toLowerCase())).not.toContain('x-api-token');
  });

  it('reports a refused connection as BackendUnreachableError', async () => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('Failed to fetch')));
    await expect(api.health()).rejects.toBeInstanceOf(BackendUnreachableError);
  });

  it('rejects a non-200 answer', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(new Response('nope', { status: 503 })));
    await expect(api.health()).rejects.toThrow();
  });
});

describe('one run at a time', () => {
  const params = {
    folder_path: '/x', student_name: 'Joe Bloggs', parent_names: [], family_names: [],
    organisation_names: [], redact_header_footer: false, documents: [], selected_keys: [],
    folder_action: null,
  };
  const answer = (status: number, body: unknown) =>
    vi.stubGlobal('fetch', async () => new Response(JSON.stringify(body), { status }));

  it.each(['redact', 'deidentify'] as const)('%s turns a busy engine into RunInProgressError', async (name) => {
    answer(409, { detail: 'run_in_progress' });
    await expect(api[name](params)).rejects.toBeInstanceOf(RunInProgressError);
  });

  it('leaves the other 409 (a newer scan) as a plain error', async () => {
    answer(409, { detail: 'A newer scan has already started.' });
    const e = await api.redact(params).catch((err) => err);
    expect(e).not.toBeInstanceOf(RunInProgressError);
    expect(e.message).toMatch(/newer scan/);
  });

  // The old 30-minute limit reported a healthy engine as dead and lost the
  // results, while the run itself carried on.
  it.each(['redact', 'deidentify'] as const)('%s never gives up on a long run', async (name) => {
    vi.useFakeTimers();
    let finish: (r: Response) => void = () => {};
    vi.stubGlobal('fetch', (_url: string, opts: RequestInit = {}) =>
      new Promise<Response>((resolve, reject) => {
        finish = resolve;
        opts.signal?.addEventListener('abort', () => reject(new Error('aborted')));
      }),
    );
    let failure: unknown = null;
    const p = api[name](params).catch((e) => { failure = e; });
    await vi.advanceTimersByTimeAsync(3 * 60 * 60_000);
    expect(failure).toBeNull();
    finish(new Response(JSON.stringify({ cancelled: false })));
    await expect(p).resolves.toEqual({ cancelled: false });
  });

  it('reads the progress of a run', async () => {
    const progress = { running: true, phase: 'deidentifying', document_index: 2,
      document_count: 5, page: 3, page_count: 9 };
    let url = '';
    let method: string | undefined;
    vi.stubGlobal('fetch', async (u: string, opts: RequestInit = {}) => {
      url = u;
      method = opts.method;
      return new Response(JSON.stringify(progress));
    });
    await expect(api.getRunProgress()).resolves.toEqual(progress);
    expect(url).toMatch(/\/api\/run\/progress$/);
    expect(method ?? 'GET').toBe('GET');
  });
});
