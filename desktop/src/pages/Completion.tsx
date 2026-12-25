import { useMemo } from 'react';
import { useStore } from '../store';
import { friendlyDocumentError, verificationCouldNotRun } from '../lib/errorMessage';
import HelpTip from '../components/HelpTip';
import DocumentCard from '../components/DocumentCard';
import PreviewSection from '../components/PreviewSection';
import FailedDocumentsNotice from '../components/FailedDocumentsNotice';
import { BeforeYouShare, LogPanel, OutputActions, VerdictLine, type ShareItem } from '../components/FinishParts';
import { PageHeader } from '../components/ui';
import { showFolderHoldsOriginals } from '../lib/redactFolderWarning';
import { ocrWarningLine } from '../lib/ocrWarningLine';
import { selectedCountsByPath, type DocumentSummaryMeta } from '../lib/documentSummary';
import { finishVerdict, pagesText } from '../lib/finishVerdict';
import { hasStaleOutput, isUnchecked, unreadMessages, verdictDocument } from '../lib/finishDocuments';
import { documentsNotChecked, filesNeverOpened } from '../lib/finishNotChecked';

export default function Completion() {
  const { redactionResults, detectionResults, conversionResults, userSelections, reset } = useStore();

  // Per-document category counts from detection results, keyed by path
  // (a filename repeats across a folder — see lib/documentSummary.ts).
  const docMeta = useMemo(() => {
    if (!redactionResults || !detectionResults) return new Map<string, DocumentSummaryMeta>();
    return selectedCountsByPath(detectionResults, userSelections);
  }, [redactionResults, detectionResults, userSelections]);

  // Build preview document list
  const previewDocs = useMemo(() => {
    if (!redactionResults) return [];
    return redactionResults.document_results
      .filter((d) => d.success && d.output_path)
      .map((d) => ({
        originalPath: d.source_path,
        redactedPath: d.output_path!,
        filename: d.document_name,
      }));
  }, [redactionResults]);

  if (!redactionResults) {
    return <PageHeader title="Not finished" lead="Processing not complete." />;
  }

  const r = redactionResults;
  // Documents that errored outright. Verification failures are reported in
  // their own item — excluded here so one document never fills two of them.
  const erroredDocs = r.document_results.filter(
    (d) => !d.success && d.verification_failures.length === 0
  );
  // A selected name that is also an everyday word is only matched when not
  // all lowercase, so a scan that read it in lowercase kept it (case_rules).
  const selectedCommonWord = !!detectionResults?.documents.some((d) =>
    d.matches.some((m, i) => m.common_word && userSelections[`${d.path}_${i}`])
  );
  const holdsOriginals = showFolderHoldsOriginals(r.output_folder_holds_originals);
  const listKnown = conversionResults !== null && detectionResults !== null;
  const neverOpened = filesNeverOpened(conversionResults, detectionResults);

  const verdict = finishVerdict({
    documents: r.document_results.map(verdictDocument),
    expectedCount: r.total_documents,
    cleanCount: r.successfully_redacted,
    cancelled: r.cancelled,
    notLookedAt: listKnown ? neverOpened.length : null,
    verificationFailureCount: r.verification_failures.length,
    outputHoldsOriginals: holdsOriginals,
  });

  const items: ShareItem[] = [];

  if (r.verification_failures.length > 0) {
    items.push({
      id: 'verification',
      level: 'danger',
      title: `${r.verification_failures.length} check${r.verification_failures.length === 1 ? '' : 's'} did not pass`,
      children: (
        <>
          {/* "Found text still visible" and "the checker could not run" need
              different wording: the second says nothing about the file. */}
          {r.verification_failures.some((f) => !verificationCouldNotRun(f.message)) && (
            <p>The original text may still be present in these files. Review the log and check manually.</p>
          )}
          {r.verification_failures.some((f) => verificationCouldNotRun(f.message)) && (
            <p>
              The text checker could not run on this computer, so some files could not be
              confirmed clean. Open them and check by eye.
            </p>
          )}
          <p>
            A file that did not pass is set aside with UNVERIFIED in its name, so it
            is not mistaken for a finished one.
          </p>
          <ul className="mt-1">
            {r.verification_failures.map((f, i) => (
              <li key={i}>{f.filename}: {friendlyDocumentError(f.message)}</li>
            ))}
          </ul>
        </>
      ),
    });
  }

  if (erroredDocs.length > 0) {
    items.push({
      id: 'errored',
      level: 'danger',
      title: `${erroredDocs.length} document${erroredDocs.length === 1 ? '' : 's'} could not be blacked out`,
      children: (
        <>
          <p>No blacked-out copy was made. Your originals are unchanged: do not share them.</p>
          <ul className="mt-1">
            {erroredDocs.map((d, i) => (
              <li key={i}>{d.document_name}: {friendlyDocumentError(d.error_message)}</li>
            ))}
          </ul>
        </>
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
          <span className="font-semibold">Your output folder also holds your original documents</span>
          {' '}and <span className="font-semibold">redaction_log.txt</span>, which lists every name
          that was removed. Don&apos;t share the folder itself — send the individual PDFs.
        </p>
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

  if (r.ocr_warnings.length > 0) {
    items.push({
      id: 'scanned',
      level: 'warning',
      title: 'Read the scanned pages',
      children: (
        <>
          <p>These pages are pictures of text. The app read them as best it could.</p>
          <ul>
            {r.ocr_warnings.map((w, i) => <li key={i}>{ocrWarningLine(w.filename, w.count)}</li>)}
          </ul>
          {selectedCommonWord && (
            <p className="mt-1">
              A name that is also an everyday word is only removed where the scan shows it
              with a capital letter. Check the scanned pages for one the scan read in lowercase.
            </p>
          )}
        </>
      ),
    });
  }

  const untouched = r.document_results.filter((d) => d.success && d.items_redacted === 0);
  if (untouched.length > 0) {
    items.push({
      id: 'nothing-removed',
      level: 'warning',
      title: 'Nothing was removed from some documents',
      children: <p>{untouched.map((d) => d.document_name).join(', ')}: read before sharing.</p>,
    });
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Blacking out finished"
        lead={`${r.total_documents} document${r.total_documents === 1 ? '' : 's'} processed. Read the result below before you share anything.`}
      />
      <VerdictLine verdict={verdict} />
      <BeforeYouShare items={items} />
      <FailedDocumentsNotice files={[...documentsNotChecked(r.document_results), ...neverOpened]} />
      <OutputActions
        folder={r.redacted_folder}
        label="Blacked-out documents"
        restartLabel="Start again"
        onRestart={reset}
      />

      {r.document_results.length > 0 && (
        <section aria-labelledby="summary-h" className="space-y-2">
          <div className="flex items-center gap-2">
            <h2 id="summary-h" className="text-lg font-semibold text-ink">Each document</h2>
            <HelpTip text="The tool re-checks each blacked-out document to confirm the text was removed. Open a document here to see how many items were taken out." />
          </div>
          {r.document_results.map((d) => {
            const meta = docMeta.get(d.source_path) || { counts: {}, hasMedium: false };
            return (
              <DocumentCard
                key={d.source_path}
                result={d}
                categoryCounts={meta.counts}
                hasMediumConfidence={meta.hasMedium}
              />
            );
          })}
        </section>
      )}

      <PreviewSection documents={previewDocs} />

      <LogPanel
        title="Redaction log"
        help="A detailed record of every item that was blacked out, which document it came from, and how it was found. It contains the names, so keep it private."
        content={r.log_content}
      />
    </div>
  );
}
