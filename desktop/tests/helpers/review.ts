// Made-up detection results for the review-screen tests.
import type { DocumentPII, PIIMatch } from '../../src/types';

export function match(text: string, over: Partial<PIIMatch> = {}): PIIMatch {
  return {
    text, category: 'Student name', confidence: 0.95, confidence_label: 'high',
    page_num: 1, line_num: 1, context: `Before **${text}** after`, source: 'regex', bbox: null,
    common_word: false, ...over,
  };
}

export function doc(name: string, matches: PIIMatch[], over: Partial<DocumentPII> = {}): DocumentPII {
  return {
    path: `/tmp/${name}`, filename: name, matches, ocr_pages: [],
    unread_pages: [], not_fully_checked: false, ...over,
  };
}

/** The keys a run sends, built exactly as FinalConfirmation and PeopleReview do. */
export function selectedKeys(documents: DocumentPII[], selections: Record<string, boolean>): string[] {
  const keys: string[] = [];
  for (const d of documents) {
    d.matches.forEach((_, idx) => {
      const key = `${d.path}_${idx}`;
      if (selections[key]) keys.push(key);
    });
  }
  return keys;
}
