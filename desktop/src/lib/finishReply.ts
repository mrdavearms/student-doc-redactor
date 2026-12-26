/**
 * Makes an engine reply safe to read. Every field comes out as the type the
 * screens expect; one that was missing, null or the wrong type marks the
 * result `reply_incomplete`, so it can never be reported as checked.
 */
import type {
  DeidentifyDocumentResult, DeidentifyResults, DocumentResult, RedactionResults,
} from '../types';

export type AnyDocument = DocumentResult | DeidentifyDocumentResult;
export type AnyRun = RedactionResults | DeidentifyResults;
/** Present, and true, only when a field could not be read. */
export type Tidy<T> = T & { reply_incomplete?: boolean };

/** Reads fields one at a time, remembering whether any was unusable. */
function reader(source: unknown) {
  const raw = (typeof source === 'object' && source !== null ? source : {}) as Record<string, unknown>;
  let incomplete = raw.reply_incomplete === true || raw !== source;
  const take = <T>(ok: boolean, value: unknown, fallback: T): T => {
    if (!ok) incomplete = true;
    return ok ? (value as T) : fallback;
  };
  return {
    raw,
    incomplete: () => incomplete,
    text: (k: string, fallback: string) =>
      take(typeof raw[k] === 'string' && raw[k] !== '', raw[k], fallback),
    textOrNull: (k: string) =>
      take<string | null>(raw[k] === null || (typeof raw[k] === 'string' && raw[k] !== ''), raw[k], null),
    flag: (k: string, fallback: boolean) => take(typeof raw[k] === 'boolean', raw[k], fallback),
    count: (k: string) => take(isCount(raw[k]), raw[k], 0),
    list: <T>(k: string, isItem: (v: unknown) => boolean): T[] => {
      const all = Array.isArray(raw[k]) ? (raw[k] as unknown[]) : [];
      const good = all.filter(isItem);
      return take<T[]>(Array.isArray(raw[k]) && good.length === all.length, raw[k], good as T[]);
    },
  };
}

const isCount = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 0;
const isText = (v: unknown): v is string => typeof v === 'string';
const has = (v: unknown, k: string, ok: (x: unknown) => boolean) =>
  typeof v === 'object' && v !== null && ok((v as Record<string, unknown>)[k]);

/** `undefined` for anything but a real answer: the verdict words that itself. */
const flagOrUnknown = (v: unknown) => (typeof v === 'boolean' ? v : undefined);
const pagesOrUnknown = (v: unknown) =>
  (Array.isArray(v) && v.every((p) => isCount(p) && p > 0) ? (v as number[]) : undefined);

export function tidyDocument<T extends AnyDocument>(d: T): Tidy<T> {
  const r = reader(d);
  const success = r.flag('success', false);
  const quarantine = r.raw.quarantine_path;
  const tidy = {
    ...r.raw,
    document_name: r.text('document_name', 'A document'),
    success,
    output_path: success ? r.text('output_path', '') || null : r.textOrNull('output_path'),
    quarantine_path: r.textOrNull('quarantine_path'),
    // Said to be set aside, but not where: still set aside.
    ...(quarantine && !isText(quarantine) ? { quarantine_path: 'UNVERIFIED' } : {}),
    verification_failures: r.list<string>('verification_failures', isText),
    ocr_warnings: r.list<string>('ocr_warnings', isText),
    error_message: isText(r.raw.error_message) ? r.raw.error_message : null,
    not_fully_checked: flagOrUnknown(r.raw.not_fully_checked),
    unread_pages: pagesOrUnknown(r.raw.unread_pages),
    stale_output_exists: flagOrUnknown(r.raw.stale_output_exists),
    stale_output_warning: isText(r.raw.stale_output_warning) ? r.raw.stale_output_warning : null,
    earlier_output_exists: flagOrUnknown(r.raw.earlier_output_exists),
    earlier_output_name: isText(r.raw.earlier_output_name) ? r.raw.earlier_output_name : null,
    earlier_output_names: Array.isArray(r.raw.earlier_output_names)
      ? r.raw.earlier_output_names.filter(isText) : [],
    ...('items_replaced' in r.raw
      ? {
          items_replaced: r.count('items_replaced'),
          image_warnings: r.list<string>('image_warnings', isText),
          leftover_name_warnings: r.list<string>('leftover_name_warnings', isText),
        }
      : {
          items_redacted: r.count('items_redacted'),
          unmatched_selections: r.count('unmatched_selections'),
          name_may_be_in_file_name: r.flag('name_may_be_in_file_name', false),
          output_name_note: isText(r.raw.output_name_note) ? r.raw.output_name_note : null,
          source_path: isText(r.raw.source_path) ? r.raw.source_path : '',
        }),
  };
  return { ...tidy, ...(r.incomplete() ? { reply_incomplete: true } : {}) } as unknown as Tidy<T>;
}

export function tidyRun<T extends AnyRun>(run: T): Tidy<T> {
  const r = reader(run);
  const clean = 'redacted_folder' in r.raw ? 'successfully_redacted' : 'successfully_deidentified';
  const folder = 'redacted_folder' in r.raw ? 'redacted_folder' : 'output_folder';
  const tidy = {
    ...r.raw,
    [folder]: r.text(folder, ''),
    document_results: r.list<AnyDocument>('document_results', (v) => typeof v === 'object' && v !== null)
      .map(tidyDocument),
    total_documents: r.count('total_documents'),
    [clean]: r.count(clean),
    verification_failures: r.list('verification_failures', (v) => has(v, 'message', isText) && has(v, 'filename', isText)),
    ocr_warnings: r.list('ocr_warnings', (v) => has(v, 'filename', isText) && has(v, 'count', isCount)),
    cancelled: r.flag('cancelled', false),
    log_content: isText(r.raw.log_content) ? r.raw.log_content : '',
    log_path: isText(r.raw.log_path) ? r.raw.log_path : null,
    ...('output_folder' in r.raw
      ? { key_file_path: isText(r.raw.key_file_path) ? r.raw.key_file_path : null }
      : {
          log_warning: isText(r.raw.log_warning) ? r.raw.log_warning : null,
          leftover_unverified_files: r.list<string>('leftover_unverified_files', isText),
        }),
  };
  return { ...tidy, ...(r.incomplete() ? { reply_incomplete: true } : {}) } as unknown as Tidy<T>;
}
