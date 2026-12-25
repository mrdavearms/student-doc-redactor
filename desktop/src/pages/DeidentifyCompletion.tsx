import { useState } from 'react';
import { Copy, Eye, EyeOff, FolderOpen, Trash2 } from 'lucide-react';
import { useStore } from '../store';
import { api } from '../api';
import { friendlyError, friendlyDocumentError, verificationCouldNotRun } from '../lib/errorMessage';
import { keyPanelWording } from '../lib/keyPanelWording';
import { basename, dirname } from '../lib/paths';
import { showFolderHoldsOriginals } from '../lib/redactFolderWarning';
import { finishVerdict, pagesText } from '../lib/finishVerdict';
import {
  hasStaleOutput, isConfirmedChecked, isUnchecked, scanMessages, unreadMessages, verdictDocument,
} from '../lib/finishDocuments';
import { documentsNotChecked, filesNeverOpened } from '../lib/finishNotChecked';
import { useOpenFolder } from '../lib/finishOpenFolder';
import FailedDocumentsNotice from '../components/FailedDocumentsNotice';
import {
  BeforeYouShare, LogPanel, OutputActions, VerdictLine, type ShareItem,
} from '../components/FinishParts';
import { Alert, Badge, Button, Card, LiveRegion, PageHeader } from '../components/ui';
import type { DeidentifyDocumentResult } from '../types';

export default function DeidentifyCompletion() {
  const { deidentifyResults, detectionResults, conversionResults, reset, setError } = useStore();
  const [deletingFlagged, setDeletingFlagged] = useState(false);
  const [flaggedDeleted, setFlaggedDeleted] = useState(false);
  const [deleteProblem, setDeleteProblem] = useState('');
  // Output text lives in COMPONENT state only (rule 24's principle): it is
  // de-identified, but the store should not accumulate document bodies.
  const [previews, setPreviews] = useState<Record<string, string>>({});
  const [openPreview, setOpenPreview] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState<string | null>(null);
  const keyFolder = useOpenFolder();

  if (!deidentifyResults) {
    return <PageHeader title="Not finished" lead="Processing not complete." />;
  }

  const r = deidentifyResults;
  const erroredDocs = r.document_results.filter(
    (d) => !d.success && d.verification_failures.length === 0
  );
  const quarantined = r.document_results
    .map((d) => d.quarantine_path)
    .filter((p): p is string => Boolean(p));
  const holdsOriginals = showFolderHoldsOriginals(r.output_folder_holds_originals);
  const listKnown = conversionResults !== null && detectionResults !== null;
  const neverOpened = filesNeverOpened(conversionResults, detectionResults);

  const verdict = finishVerdict({
    documents: r.document_results.map(verdictDocument),
    expectedCount: r.total_documents,
    cleanCount: r.successfully_deidentified,
    cancelled: r.cancelled,
    notLookedAt: listKnown ? neverOpened.length : null,
    verificationFailureCount: r.verification_failures.length,
    outputHoldsOriginals: holdsOriginals,
  });

  const fetchText = async (path: string) => {
    if (previews[path]) return previews[path];
    const res = await api.readOutput(r.output_folder, path);
    setPreviews((prev) => ({ ...prev, [path]: res.content }));
    return res.content;
  };

  const copyText = async (path: string) => {
    try {
      const content = await fetchText(path);
      await navigator.clipboard.writeText(content);
      setCopied(path);
      setTimeout(() => setCopied((c) => (c === path ? null : c)), 2000);
    } catch (e) {
      setError(friendlyError(e));
    }
  };

  const deleteFlagged = async () => {
    setDeletingFlagged(true);
    setDeleteProblem('');
    try {
      const res = await api.cleanup(r.output_folder, quarantined);
      if (res.failed.length) {
        setDeleteProblem(
          `Could not delete: ${res.failed.map((f) => basename(f.path)).join(', ')}. Delete ${res.failed.length === 1 ? 'it' : 'them'} yourself.`);
      } else {
        setFlaggedDeleted(true);
      }
    } catch (e) {
      setDeleteProblem(friendlyError(e));
    } finally {
      setDeletingFlagged(false);
    }
  };

  const items: ShareItem[] = [];

  if (r.verification_failures.length > 0) {
    items.push({
      id: 'verification',
      level: 'danger',
      title: `${r.verification_failures.length} file${r.verification_failures.length === 1 ? ' needs' : 's need'} checking before you share`,
      children: (
        <>
          <p>
            The app re-reads each new file to confirm nothing was missed. These did not pass,
            so they were set aside with UNVERIFIED in the name.
          </p>
          {/* "Found text still visible" and "the checker could not run" need
              different wording: the second says nothing about the file. */}
          {r.verification_failures.some((f) => !verificationCouldNotRun(f.message)) && (
            <p>
              A name may still be readable in these files — often a scanned page that was
              misread. Open them and check before pasting anything into an AI tool.
            </p>
          )}
          {r.verification_failures.some((f) => verificationCouldNotRun(f.message)) && (
            <p>
              The text checker could not run on this computer, so some files could not be
              confirmed clean. Open them and check by eye.
            </p>
          )}
          <ul className="mt-1">
            {r.verification_failures.map((f, i) => (
              <li key={i}>{f.filename}: {friendlyDocumentError(f.message)}</li>
            ))}
          </ul>
          {/* These files hold text that was NOT fully de-identified, sitting in
              the folder the user is about to share. Make removing them one
              click, rather than relying on them reading the warning. */}
          {quarantined.length > 0 && !flaggedDeleted && (
            <Button variant="danger" size="sm" className="mt-2" loading={deletingFlagged} onClick={deleteFlagged}>
              <Trash2 size={14} aria-hidden="true" />
              {`Delete ${quarantined.length === 1 ? 'this file' : 'these files'}`}
            </Button>
          )}
          {flaggedDeleted && <p className="mt-2 font-semibold">The set-aside files were deleted.</p>}
          {deleteProblem && <p className="mt-2 font-semibold">{deleteProblem}</p>}
        </>
      ),
    });
  }

  if (erroredDocs.length > 0) {
    items.push({
      id: 'errored',
      level: 'danger',
      title: `${erroredDocs.length} document${erroredDocs.length === 1 ? '' : 's'} could not be de-identified`,
      children: (
        <ul>
          {erroredDocs.map((d, i) => (
            <li key={i}>{d.document_name}: {friendlyDocumentError(d.error_message)}</li>
          ))}
        </ul>
      ),
    });
  }

  if (holdsOriginals) {
    items.push({
      id: 'holds-originals',
      level: 'danger',
      title: "Don't share this folder",
      children: (
        <p>
          <span className="font-semibold">Your output folder also holds your original documents.</span>
          {' '}Don&apos;t share the folder itself — send the individual text files.
        </p>
      ),
    });
  }

  // The key file — the one thing that must never be uploaded.
  if (r.key_file_path) {
    const wording = keyPanelWording(holdsOriginals, verdict.tone !== 'success');
    items.push({
      id: 'key',
      level: 'private',
      title: 'Keep the name key private',
      children: (
        <>
          <p>
            A file named{' '}
            <span className="break-all font-mono font-semibold">{r.key_file_name ?? basename(r.key_file_path)}</span>
            {' '}was saved with your original documents. It turns the labels back into real names,
            so never upload it or paste it into an AI tool.{' '}
            {wording === 'holds-originals'
              ? 'Your output folder can reach it too.'
              : wording === 'review-first'
              ? 'Do not upload anything listed here as needing review.'
              : 'It is deliberately kept out of the output folder.'}
          </p>
          <p className="mt-1 break-all font-mono text-muted">{r.key_file_path}</p>
          <Button variant="secondary" size="sm" className="mt-2" onClick={() => keyFolder.open(dirname(r.key_file_path!))}>
            <FolderOpen size={14} aria-hidden="true" /> Show where the key is
          </Button>
          {keyFolder.problem && <Alert tone="danger" className="mt-2">{keyFolder.problem}</Alert>}
        </>
      ),
    });
  }

  const unchecked = r.document_results.filter(isUnchecked);
  if (unchecked.length > 0) {
    items.push({
      id: 'unread',
      level: 'warning',
      title: 'Some pages could not be read',
      children: (
        <ul>
          {unchecked.map((d, i) => (
            <li key={i}>
              {d.document_name}: {unreadMessages(d).join(' ')
                || (d.unread_pages?.length
                  ? `${pagesText(d.unread_pages)} could not be read. Check by eye before sharing.`
                  : 'not fully checked. Check by eye before sharing.')}
            </li>
          ))}
        </ul>
      ),
    });
  }

  if (neverOpened.length > 0) {
    items.push({
      id: 'never-opened',
      level: 'warning',
      title: `${neverOpened.length} file${neverOpened.length === 1 ? ' was' : 's were'} not looked at`,
      children: <p>They are listed under &quot;Files not checked&quot; below.</p>,
    });
  }

  const stale = r.document_results.filter(hasStaleOutput);
  if (stale.length > 0) {
    items.push({
      id: 'stale',
      level: 'warning',
      title: 'An older file is still in the folder',
      children: (
        <p>
          {stale.map((d) => d.document_name).join(', ')}: a file with the same name from an earlier
          run is still there. This run did not make or check it, so don&apos;t send it.
        </p>
      ),
    });
  }

  const scanned = r.document_results.filter((d) => scanMessages(d).length > 0);
  if (scanned.length > 0) {
    items.push({
      id: 'scanned',
      level: 'warning',
      title: 'Scanned pages: read them through',
      children: (
        <ul>
          {scanned.flatMap((d, i) =>
            scanMessages(d).map((w, j) => (
              <li key={`${i}-${j}`}>
                {d.document_name}: {w.replace('were read by OCR (scanned)', 'are scans, read from the picture')}
              </li>
            )))}
        </ul>
      ),
    });
  }

  const nameWarnings = r.document_results.filter((d) => (d.leftover_name_warnings?.length ?? 0) > 0);
  if (nameWarnings.length > 0) {
    items.push({
      id: 'names',
      level: 'warning',
      title: 'These may still contain a name',
      children: (
        <>
          <p>Something still looks like a person&apos;s name. Open the file and check before sharing.</p>
          <ul>
            {nameWarnings.map((d, i) => (
              <li key={i}>
                {d.document_name}: still contains {d.leftover_name_warnings.map((n) => `"${n}"`).join(', ')}
              </li>
            ))}
          </ul>
        </>
      ),
    });
  }

  const untouched = r.document_results.filter((d) => d.success && d.items_replaced === 0);
  if (untouched.length > 0) {
    items.push({
      id: 'nothing-replaced',
      level: 'warning',
      title: 'Nothing was replaced in some documents',
      children: <p>{untouched.map((d) => d.document_name).join(', ')}: read before sharing.</p>,
    });
  }

  const withPictures = r.document_results.filter((d) => d.image_warnings.length > 0);
  if (withPictures.length > 0) {
    items.push({
      id: 'pictures',
      level: 'info',
      title: 'Pictures were not included',
      children: (
        <>
          <p>A text file holds only text, so anything inside a picture is not in it.</p>
          <ul>
            {withPictures.flatMap((d, i) =>
              d.image_warnings.map((w, j) => <li key={`${i}-${j}`}>{d.document_name}: {w}</li>))}
          </ul>
        </>
      ),
    });
  }

  const rowName = (d: DeidentifyDocumentResult) =>
    d.output_path ? basename(d.output_path)
      : d.quarantine_path ? basename(d.quarantine_path)
      : d.document_name;

  const badge = (d: DeidentifyDocumentResult) => {
    if (!d.success) return <Badge tone="danger">Needs review</Badge>;
    const clean = isConfirmedChecked(d) && !hasStaleOutput(d) && scanMessages(d).length === 0
      && d.items_replaced > 0 && (d.leftover_name_warnings?.length ?? 0) === 0;
    return clean
      ? <Badge tone="success">{d.items_replaced} replaced, checked</Badge>
      : <Badge tone="warning">{d.items_replaced} replaced, {isUnchecked(d) ? 'not fully checked' : 'look before sharing'}</Badge>;
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Replacing names finished"
        lead={`${r.total_documents} document${r.total_documents === 1 ? '' : 's'} processed. Read the result below before you share anything.`}
      />
      <VerdictLine verdict={verdict} />
      <BeforeYouShare items={items} />
      <FailedDocumentsNotice files={[...documentsNotChecked(r.document_results), ...neverOpened]} />
      <OutputActions
        folder={r.output_folder}
        label="Text files"
        restartLabel="Start again"
        onRestart={reset}
      />

      {r.document_results.length > 0 && (
        <Card as="section" aria-labelledby="summary-h">
          <h2 id="summary-h" className="mb-2 text-lg font-semibold text-ink">Each document</h2>
          <ul className="divide-y divide-line">
            {r.document_results.map((d, i) => (
              // Row and its preview live in ONE item: rendering the previews
              // in a second pass put a document's text below every other row.
              <li key={i} className="space-y-2 py-2">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="min-w-0 flex-1 break-all font-mono text-ink">{rowName(d)}</span>
                  {badge(d)}
                  {d.success && d.output_path && (
                    <span className="flex shrink-0 gap-1">
                      <Button
                        variant="secondary" size="sm"
                        aria-label={`Copy text of ${rowName(d)}`}
                        onClick={() => copyText(d.output_path!)}
                      >
                        <Copy size={14} aria-hidden="true" />
                        {copied === d.output_path ? 'Copied' : 'Copy text'}
                      </Button>
                      <Button
                        variant="secondary" size="sm"
                        aria-label={`${openPreview[d.output_path] ? 'Hide' : 'Show'} text of ${rowName(d)}`}
                        aria-expanded={Boolean(openPreview[d.output_path])}
                        onClick={async () => {
                          const open = !openPreview[d.output_path!];
                          if (open) await fetchText(d.output_path!).catch((e) => setError(friendlyError(e)));
                          setOpenPreview((prev) => ({ ...prev, [d.output_path!]: open }));
                        }}
                      >
                        {openPreview[d.output_path]
                          ? <EyeOff size={14} aria-hidden="true" />
                          : <Eye size={14} aria-hidden="true" />}
                      </Button>
                    </span>
                  )}
                </div>
                {d.output_path && openPreview[d.output_path] && previews[d.output_path] && (
                  <pre
                    tabIndex={0}
                    aria-label={`Text of ${rowName(d)}`}
                    className="max-h-56 overflow-auto whitespace-pre-wrap rounded-control bg-paper p-3 font-mono text-xs text-ink"
                  >
                    {previews[d.output_path]}
                  </pre>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <LogPanel
        title="De-identification log"
        help="A record of what was replaced and where. It lists the labels only — never the real names — so it is safe to keep alongside your documents."
        content={r.log_content}
      />
      <LiveRegion message={copied ? 'Text copied.' : ''} />
    </div>
  );
}
