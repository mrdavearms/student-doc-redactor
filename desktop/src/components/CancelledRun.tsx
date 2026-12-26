/** After Cancel: exactly what was and was not written. */
import { useState } from 'react';
import { FolderOpen, Trash2 } from 'lucide-react';
import { api } from '../api';
import type {
  DeidentifyDocumentResult, DeidentifyResults, DocumentResult, RedactionResults,
} from '../types';
import { friendlyDocumentError, friendlyError } from '../lib/errorMessage';
import { documentVerdict, isConfirmedChecked, runVerdict } from '../lib/finishDocuments';
import { tidyRun } from '../lib/finishReply';
import { documentsNotChecked, type NotCheckedFile } from '../lib/finishNotChecked';
import FailedDocumentsNotice from './FailedDocumentsNotice';
import { BeforeYouShare, VerdictLine } from './FinishParts';
import { deidentifyShareItems, redactShareItems } from './finishShareItems';
import { basename } from '../lib/paths';
import { useOpenFolder } from '../lib/finishOpenFolder';
import { Alert, Button, Card, PageHeader } from './ui';

export type CancelOutcome =
  | {
      kind: 'results';
      results: RedactionResults | DeidentifyResults;
      /** Documents the run never got to. */
      notStarted: string[];
    }
  /** The request itself failed. `files` is null if the folder could not be checked. */
  | { kind: 'error'; files: string[] | null };

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <Card as="section">
      <h2 className="text-base font-semibold text-ink">{title} ({items.length})</h2>
      <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto text-sm text-ink" tabIndex={0} aria-label={title}>
        {items.map((item, i) => <li key={i} className="break-all">{item}</li>)}
      </ul>
    </Card>
  );
}

export default function CancelledRun({ outcome, outputFolder, deidentify, selectedCommonWord, neverOpened, leftOut, onDone }: {
  outcome: CancelOutcome | null;
  selectedCommonWord: boolean;
  /** Files that never reached the run, and how many: `null` if not known. */
  neverOpened: NotCheckedFile[];
  leftOut: number | null;
  outputFolder: string;
  deidentify: boolean;
  onDone: () => void;
}) {
  const [deleted, setDeleted] = useState<string[]>([]);
  const [deleting, setDeleting] = useState(false);
  const [problem, setProblem] = useState('');
  const folder = useOpenFolder();

  const run = outcome?.kind === 'results' ? tidyRun(outcome.results) : null;
  const documents: (DocumentResult | DeidentifyDocumentResult)[] = run?.document_results ?? [];
  // The same judgement and the same list as the completion screens.
  const verdict = run && documents.length > 0
    ? runVerdict(run, { notLookedAt: leftOut, cancelled: true })
    : null;
  const count = neverOpened.length;
  const all = !run ? [] : 'redacted_folder' in run
    ? redactShareItems(run, { selectedCommonWord, neverOpened: count })
    : deidentifyShareItems(run, { neverOpened: count, needsReview: verdict?.tone !== 'success' });
  // Stopped before the first document: only what an earlier run left matters.
  const items = verdict ? all : all.filter((i) => i.id === 'leftovers');
  const keyPath = run && 'key_file_path' in run ? run.key_file_path : null;
  const logPath = run?.log_path ?? null;
  const flag = (d: DocumentResult | DeidentifyDocumentResult) => {
    if (!isConfirmedChecked(d)) return ': not fully checked';
    const { tone } = documentVerdict(d);
    return tone === 'success' ? '' : tone === 'danger' ? ': do not share' : ': look before sharing';
  };
  const files = outcome?.kind === 'results'
    ? documents.map((d) => d.output_path || d.quarantine_path).filter((p): p is string => Boolean(p))
    : outcome?.files ?? [];
  const remaining = files.filter((f) => !deleted.includes(f));
  const gone = (path: string | null) => (path && deleted.includes(path) ? ' (deleted)' : '');

  const written = documents
    .filter((d) => d.success && d.output_path)
    .map((d) => `${basename(d.output_path!)}${flag(d)}${gone(d.output_path)}`);
  const setAside = documents
    .filter((d) => d.quarantine_path)
    .map((d) => `${basename(d.quarantine_path!)}: did not pass the check, do not share${gone(d.quarantine_path)}`);
  const notWritten = documents
    .filter((d) => !d.output_path && !d.quarantine_path)
    .map((d) => `${d.document_name}: ${friendlyDocumentError(d.error_message)}`);

  const action = deidentify ? 'de-identified' : 'blacked out';
  const lead = outcome === null
    ? 'Checking what was written…'
    : outcome.kind === 'error'
    ? outcome.files === null
      ? 'The run stopped with a problem, and the app could not check what was written. Look in the output folder before you use anything in it.'
      : outcome.files.length === 0
      ? 'The run stopped with a problem. The app found no files written by it.'
      : 'The run stopped with a problem. The files below were written but have not been confirmed, so do not share them.'
    : files.length === 0
    ? `The run was stopped before any ${action} files were written.`
    : `The run was stopped. ${written.length} of ${documents.length + outcome.notStarted.length} documents were written.`;

  const remove = async () => {
    setDeleting(true);
    setProblem('');
    try {
      const res = await api.cleanup(outputFolder, remaining);
      const failedPaths = new Set(res.failed.map((f) => f.path));
      setDeleted((d) => [...d, ...remaining.filter((p) => !failedPaths.has(p))]);
      if (res.failed.length) {
        setProblem(`Could not delete: ${res.failed.map((f) => basename(f.path)).join(', ')}. Delete ${res.failed.length === 1 ? 'it' : 'them'} yourself.`);
      }
    } catch (e) {
      setProblem(friendlyError(e));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Run cancelled" lead={lead} />

      {verdict && <VerdictLine verdict={verdict} />}
      <BeforeYouShare items={items} />
      {run && <FailedDocumentsNotice files={[...documentsNotChecked(documents), ...neverOpened]} />}

      {outcome?.kind === 'error' && (
        <List title="Written, not confirmed" items={files.map((f) => `${basename(f)}${gone(f)}`)} />
      )}
      {outcome?.kind === 'results' && (
        <>
          <List title="Written" items={written} />
          <List title="Set aside because a check failed" items={setAside} />
          <List title="Not written: something went wrong" items={notWritten} />
          <List title="Not written: the run stopped first" items={outcome.notStarted} />
          {(logPath || keyPath) && (
            <Card className="text-sm text-ink">
              {keyPath && (
                <p>
                  A private name key was saved with your originals:{' '}
                  <span className="break-all font-mono">{basename(keyPath)}</span>. Never upload it.
                </p>
              )}
              {logPath && (
                <p>
                  A record of this run was saved with your originals:{' '}
                  <span className="break-all font-mono">{basename(logPath)}</span>.
                </p>
              )}
              <p className="text-muted">Deleting the output files does not remove {keyPath && logPath ? 'these' : 'this'}.</p>
            </Card>
          )}
        </>
      )}

      {files.length > 0 && remaining.length === 0 && (
        <Alert tone="info">The files written by this run were deleted.</Alert>
      )}
      {problem && <Alert tone="danger">{problem}</Alert>}
      {folder.problem && <Alert tone="danger">{folder.problem}</Alert>}

      <div className="flex flex-wrap gap-2 pt-1">
        <Button onClick={() => folder.open(outputFolder)} disabled={remaining.length === 0}>
          <FolderOpen size={16} aria-hidden="true" /> Open folder
        </Button>
        <Button variant="danger" onClick={remove} disabled={remaining.length === 0} loading={deleting}>
          <Trash2 size={16} aria-hidden="true" /> Delete the files from this run
        </Button>
        <Button variant="secondary" className="ml-auto" onClick={onDone}>Back to review</Button>
      </div>
    </div>
  );
}
