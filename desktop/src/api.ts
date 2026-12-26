/**
 * API client — talks to the FastAPI backend on localhost.
 */

const BASE = 'http://127.0.0.1:8765';

export class BackendUnreachableError extends Error {
  constructor() {
    super('Backend not reachable');
    this.name = 'BackendUnreachableError';
  }
}

/** Another redact or de-identify run is still going (409 from the engine). */
export class RunInProgressError extends Error {
  constructor() {
    super('run_in_progress');
    this.name = 'RunInProgressError';
  }
}

const DEFAULT_TIMEOUT_MS = 60_000;

// Work that can legitimately take minutes, and so must not share the default.
//
// OCR and redaction are the obvious ones. Word conversion is the surprising
// one: a fresh soffice process is spawned PER FILE (~5s cold, ~0.6s warm on a
// fast SSD; several seconds each on Windows once Defender inspects every
// launch), so a folder of a dozen Word documents ran past 60 seconds. The
// abort is indistinguishable from a dead backend, so friendlyError told the
// user "The redaction engine isn't responding. Please restart the app." while
// the backend was healthy and still converting — and restarting lost the work.
const LONG_TIMEOUT_MS = 30 * 60_000;

// A redact or de-identify run has no time limit. Giving up on one never
// stopped it: the engine kept working while the app said it was not
// responding, and the results were lost. If the engine dies the connection
// drops and the request fails at once; Cancel and getRunProgress() cover a
// slow one.
const NO_TIMEOUT = null;

// The API token is fetched once over IPC and cached for the session.
// Outside Electron (vitest, browser dev without the shell) it resolves to ''
// and no header is sent — the backend then has auth disabled too.
let tokenPromise: Promise<string> | null = null;

function getApiToken(): Promise<string> {
  if (!tokenPromise) {
    const getter = typeof window === 'undefined' ? undefined : window.electronAPI?.getApiToken;
    tokenPromise = getter ? getter().catch(() => '') : Promise.resolve('');
  }
  return tokenPromise;
}

/** Test-only: drop the cached token so each test can stub its own. */
export function __resetApiTokenCache() {
  tokenPromise = null;
}

async function request<T>(
  path: string,
  options?: RequestInit,
  timeoutMs: number | null = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  const timeoutController = new AbortController();
  const timeoutId = timeoutMs === null
    ? undefined
    : setTimeout(() => timeoutController.abort(), timeoutMs);
  const signal = options?.signal
    ? AbortSignal.any([options.signal, timeoutController.signal])
    : timeoutController.signal;

  let res: Response;
  try {
    const token = await getApiToken();
    res = await fetch(`${BASE}${path}`, {
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { 'X-Api-Token': token } : {}),
      },
      ...options,
      signal,
    });
  } catch (e) {
    // Only a genuine external cancel (the caller's own signal, NOT our internal
    // timeout) stays an AbortError so callers can suppress the error toast. If
    // our timeout fired — even alongside an external abort in the same tick — it
    // means the backend is unreachable.
    if (options?.signal?.aborted && !timeoutController.signal.aborted) throw e;
    throw new BackendUnreachableError();
  } finally {
    clearTimeout(timeoutId);
  }

  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    if (res.status === 409 && body.detail === 'run_in_progress') throw new RunInProgressError();
    // FastAPI's own validation errors (422) carry `detail` as a list; as an
    // Error message that stringified to "[object Object]".
    const detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return res.json();
}

// Reachability only, and deliberately NOT through request(): that attaches the
// API token, and /api/health is unauthenticated. The token must never go to a
// listener that has not proved it is our backend (CLAUDE.md rule 55). Same
// timeout and BackendUnreachableError distinction as request() (rule 28).
async function health(): Promise<{ status: string; version: string }> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(`${BASE}/api/health`, { signal: controller.signal });
  } catch {
    throw new BackendUnreachableError();
  } finally {
    clearTimeout(timeoutId);
  }
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export const api = {
  health,

  // The first call loads the language model (several seconds on a school
  // laptop with antivirus inspecting every file), so it must not be on the
  // short timeout — that reported "engine isn't responding" while the
  // backend was fine and still loading.
  checkDependencies: () =>
    request<import('./types').DependencyStatus>('/api/dependencies/check', undefined, LONG_TIMEOUT_MS),

  validateFolder: (folder_path: string) =>
    request<{ exists: boolean; is_directory: boolean; path: string }>(
      '/api/folder/validate',
      { method: 'POST', body: JSON.stringify({ folder_path }) },
    ),

  processFolder: (folder_path: string, options?: RequestInit) =>
    request<import('./types').ConversionResults>('/api/folder/process', {
      method: 'POST',
      body: JSON.stringify({ folder_path }),
      ...options,
    }, LONG_TIMEOUT_MS),

  validateFile: (file_path: string) =>
    request<{ exists: boolean; is_file: boolean; supported: boolean; path: string }>(
      '/api/file/validate',
      { method: 'POST', body: JSON.stringify({ file_path }) },
    ),

  processFile: (file_path: string, options?: RequestInit) =>
    request<import('./types').ConversionResults>('/api/file/process', {
      method: 'POST',
      body: JSON.stringify({ file_path }),
      ...options,
    }, LONG_TIMEOUT_MS),

  detectPII: (params: {
    pdf_paths: string[];
    student_name: string;
    parent_names: string[];
    family_names: string[];
    organisation_names: string[];
  }, options?: RequestInit) =>
    request<import('./types').DetectionResults>('/api/pii/detect', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }, LONG_TIMEOUT_MS),

  detectText: (params: {
    text: string;
    student_name: string;
    parent_names: string[];
    family_names: string[];
    organisation_names: string[];
  }, options?: RequestInit) =>
    request<import('./types').DetectionResults>('/api/text/detect', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }, LONG_TIMEOUT_MS),

  textPeople: (params: Record<string, unknown>, options?: RequestInit) =>
    request<import('./types').PeopleResponse>('/api/text/people', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }),

  textLabels: (params: Record<string, unknown>, options?: RequestInit) =>
    request<import('./types').LabelPreviewResponse>('/api/text/labels', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }),

  cleanText: (params: Record<string, unknown>, options?: RequestInit) =>
    request<import('./types').CleanTextResult>('/api/text/clean', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }, LONG_TIMEOUT_MS),

  saveText: (text: string, path: string, kind: 'pdf' | 'txt') =>
    request<{ path: string; unsupported_characters: string[] }>('/api/text/save', {
      method: 'POST',
      body: JSON.stringify({ text, path, kind }),
    }),

  discardText: () =>
    request<{ discarded: boolean }>('/api/text/discard', { method: 'POST' }),

  /** `pending`: a run is still reading the data, and the engine drops it as
   *  soon as that run ends. No need to ask again. */
  discardDetection: () =>
    request<{ discarded: number; pending?: boolean }>('/api/detection/discard', { method: 'POST' }),

  redact: (params: {
    folder_path: string;
    student_name: string;
    parent_names: string[];
    family_names: string[];
    organisation_names: string[];
    redact_header_footer: boolean;
    documents: string[];
    /** Not read by the engine, which keeps its own copy. Leave it out. */
    detected_pii?: Record<string, unknown[]>;
    selected_keys: string[];
    folder_action: string | null;
    custom_output_path?: string | null;
    custom_output_filename?: string | null;
  }, options?: RequestInit) =>
    request<import('./types').RedactionResults>('/api/redact', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }, NO_TIMEOUT),

  deidentify: (params: {
    folder_path: string;
    student_name: string;
    parent_names: string[];
    family_names: string[];
    organisation_names: string[];
    redact_header_footer: boolean;
    documents: string[];
    selected_keys: string[];
    folder_action: string | null;
    custom_output_path?: string | null;
    custom_output_filename?: string | null;
    person_roles?: Record<string, string>;
    person_custom_labels?: Record<string, string>;
    ignored_people?: string[];
  }, options?: RequestInit) =>
    request<import('./types').DeidentifyResults>('/api/deidentify', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }, NO_TIMEOUT),

  deidentifyPeople: (params: Record<string, unknown>, options?: RequestInit) =>
    request<import('./types').PeopleResponse>('/api/deidentify/people', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }),

  deidentifyLabels: (params: Record<string, unknown>, options?: RequestInit) =>
    request<import('./types').LabelPreviewResponse>('/api/deidentify/labels', {
      method: 'POST',
      body: JSON.stringify(params),
      ...options,
    }),

  /** For the current run. Poll it while redact() or deidentify() is pending. */
  getRunProgress: (options?: RequestInit) =>
    request<import('./types').RunProgress>('/api/run/progress', options),

  cancelRedaction: () =>
    request<{ status: string }>('/api/redact/cancel', { method: 'POST' }),

  addManualPII: (params: {
    doc_path: string;
    text: string;
    page_num: number;
    category?: string;
    /** Typed in for another document and added to this one as well. */
    added_everywhere?: boolean;
  }) =>
    request<{ match: import('./types').PIIMatch; index: number }>('/api/pii/manual', {
      method: 'POST',
      body: JSON.stringify(params),
    }),

  previewPage: (pdf_path: string, page_num: number) =>
    request<import('./types').PreviewResponse>('/api/preview', {
      method: 'POST',
      body: JSON.stringify({ pdf_path, page_num }),
    }),

  openFolder: (folder_path: string) =>
    request<{ status: string }>('/api/folder/open', {
      method: 'POST',
      body: JSON.stringify({ folder_path }),
    }),

  readOutput: (output_folder: string, file_path: string) =>
    request<{ content: string }>('/api/output/read', {
      method: 'POST',
      body: JSON.stringify({ output_folder, file_path }),
    }),

  cleanupList: (output_path: string) =>
    request<{ files: string[] }>('/api/cleanup/list', {
      method: 'POST',
      body: JSON.stringify({ output_path }),
    }),

  cleanup: (output_folder: string, file_paths: string[]) =>
    request<{ deleted: string[]; failed: { path: string; reason: string }[] }>('/api/cleanup', {
      method: 'POST',
      body: JSON.stringify({ output_folder, file_paths }),
    }),
};
