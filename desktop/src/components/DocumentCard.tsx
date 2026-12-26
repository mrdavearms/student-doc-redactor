import { useId, useState } from 'react';
import { CircleCheck, ChevronDown, ChevronUp, CircleHelp, OctagonAlert, TriangleAlert } from 'lucide-react';
import type { DocumentResult } from '../types';
import { basename } from '../lib/paths';
import { friendlyDocumentError } from '../lib/errorMessage';
import {
  earlierOutput, earlierWarning, hasStaleOutput, isConfirmedChecked, isUnchecked, scanMessages, staleWarning, unreadMessages,
} from '../lib/finishDocuments';
import { pagesText } from '../lib/finishVerdict';
import { countsInPlainWords } from '../lib/reviewGroups';
import { Alert, Badge, type BadgeTone } from './ui';

interface DocumentCardProps {
  result: DocumentResult;
  /** Category counts for this document: { "Student name": 3, "Phone": 2 } */
  categoryCounts: Record<string, number>;
  /** Whether any medium-confidence items were included */
  hasMediumConfidence: boolean;
}

interface Status {
  tone: BadgeTone;
  label: string;
  Icon: typeof CircleCheck;
  ink: string;
}

/** The green tick is only for a document with nothing left to look at. */
function statusOf(d: DocumentResult): Status {
  if (!d.success || d.verification_failures.length > 0 || d.quarantine_path) {
    return { tone: 'danger', label: 'Failed', Icon: OctagonAlert, ink: 'text-danger' };
  }
  if (hasStaleOutput(d)) return { tone: 'danger', label: 'Older file present', Icon: OctagonAlert, ink: 'text-danger' };
  if (isUnchecked(d)) return { tone: 'warning', label: 'Not fully checked', Icon: TriangleAlert, ink: 'text-warning' };
  if (!isConfirmedChecked(d)) return { tone: 'warning', label: 'Not confirmed', Icon: CircleHelp, ink: 'text-warning' };
  if (d.name_may_be_in_file_name) return { tone: 'warning', label: 'Check the file name', Icon: TriangleAlert, ink: 'text-warning' };
  if (earlierOutput(d)) return { tone: 'warning', label: 'Similar file present', Icon: TriangleAlert, ink: 'text-warning' };
  if (scanMessages(d).length > 0) return { tone: 'warning', label: 'Read the scanned pages', Icon: TriangleAlert, ink: 'text-warning' };
  if (d.items_redacted === 0) return { tone: 'warning', label: 'Nothing removed', Icon: TriangleAlert, ink: 'text-warning' };
  return { tone: 'success', label: 'Checked', Icon: CircleCheck, ink: 'text-success' };
}

export default function DocumentCard({ result, categoryCounts, hasMediumConfidence }: DocumentCardProps) {
  const [expanded, setExpanded] = useState(false);
  const panelId = useId();

  const inputName = result.document_name;
  const outputName = result.output_path ? basename(result.output_path) : '';
  const renamed = Boolean(outputName) && inputName !== outputName;
  const verificationFailed = result.verification_failures.length > 0;
  const failed = !result.success || verificationFailed;
  const unread = unreadMessages(result);
  const scans = scanMessages(result);
  const status = statusOf(result);
  const categoryEntries = countsInPlainWords(categoryCounts);

  return (
    <div className="rounded-card border border-line bg-surface">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        aria-controls={expanded ? panelId : undefined}
        className="flex w-full items-center gap-3 rounded-card px-4 py-3 text-left hover:bg-paper"
      >
        <status.Icon size={20} aria-hidden="true" className={`shrink-0 ${status.ink}`} />
        <span className="min-w-0 flex-1">
          <span className="block break-all font-mono text-sm text-ink">{inputName}</span>
          {renamed && (
            <span className="block break-all font-mono text-xs text-muted">Saved as {outputName}</span>
          )}
        </span>
        <Badge tone={status.tone}>{status.label}</Badge>
        {expanded
          ? <ChevronUp size={16} aria-hidden="true" className="shrink-0 text-muted" />
          : <ChevronDown size={16} aria-hidden="true" className="shrink-0 text-muted" />}
      </button>

      {/* Always visible: the older file looks like the real result. */}
      {hasStaleOutput(result) && (
        <Alert tone="danger" role="group" className="mx-3 mb-3">
          <p className="break-words">{staleWarning(result)}</p>
        </Alert>
      )}

      {result.success && earlierOutput(result) && (
        <Alert tone="warning" role="group" className="mx-3 mb-3">
          <p className="break-words">{earlierWarning(result)}</p>
        </Alert>
      )}

      {expanded && (
        <div id={panelId} className="space-y-2 border-t border-line px-4 py-3 text-sm text-ink">
          {/* Category and count only, never the text that was removed. */}
          {categoryEntries.length > 0 && <p className="font-medium">Ticked to be blacked out</p>}
          {categoryEntries.length > 0 ? (
            <ul>
              {categoryEntries.map(([cat, count]) => (
                <li key={cat} className="flex justify-between gap-3">
                  <span>{cat}</span>
                  <span className="text-muted">{count} {count === 1 ? 'item' : 'items'}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted">Nothing was ticked in this document.</p>
          )}

          {hasMediumConfidence && (
            <p className="text-muted">Includes some matches the app was less sure about.</p>
          )}

          {verificationFailed && (
            <p className="text-danger">A check did not pass. Look through this document yourself.</p>
          )}
          {!result.success && !verificationFailed && (
            <p className="text-danger">
              {result.error_message
                ? friendlyDocumentError(result.error_message)
                : 'This document was not finished.'}
            </p>
          )}

          {isUnchecked(result) && (
            <p className="text-warning">
              {unread.length > 0
                ? unread.join(' ')
                : result.unread_pages?.length
                ? `${pagesText(result.unread_pages)} could not be read. Check by eye before sharing.`
                : 'This document was not fully checked. Check it by eye before sharing.'}
            </p>
          )}
          {!failed && scans.length > 0 && (
            <p className="text-warning">It has scanned pages. Read them before sharing.</p>
          )}
          {result.output_name_note && <p className="text-muted">{result.output_name_note}</p>}
        </div>
      )}
    </div>
  );
}
