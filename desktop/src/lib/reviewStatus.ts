/** What the review screen may truthfully say about each document. */
import type { DocumentPII } from '../types';
import { pagesPhrase } from './reviewGroups';

/**
 *  - 'complete'    every page was read
 *  - 'unread'      some of it could not be read
 *  - 'unconfirmed' the engine did not say. Never treated as complete.
 */
export type CheckState = 'complete' | 'unread' | 'unconfirmed';

export function checkState(doc: Pick<DocumentPII, 'unread_pages' | 'not_fully_checked'>): CheckState {
  if (doc.not_fully_checked === true || (Array.isArray(doc.unread_pages) && doc.unread_pages.length > 0)) return 'unread';
  // Missing, null or the wrong type: the engine did not say.
  if (!Array.isArray(doc.unread_pages) || typeof doc.not_fully_checked !== 'boolean') return 'unconfirmed';
  return 'complete';
}

/** Short status for the document list, or null when every page was read. */
export function checkBadge(doc: DocumentPII): string | null {
  const state = checkState(doc);
  if (state === 'complete') return null;
  if (state === 'unconfirmed') return 'Could not confirm every page was read';
  const pages = doc.unread_pages ?? [];
  if (pages.length === 0) return 'Some of it could not be read';
  const phrase = pagesPhrase(pages);
  return `${phrase[0].toUpperCase()}${phrase.slice(1)} could not be read in full`;
}
