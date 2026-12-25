import { useMemo, useState } from 'react';
import { useStore } from '../store';
import HelpTip from '../components/HelpTip';
import DocumentCard from '../components/DocumentCard';
import PreviewSection from '../components/PreviewSection';
import FailedDocumentsNotice from '../components/FailedDocumentsNotice';
import { BeforeYouShare, LogPanel, OutputActions, VerdictLine } from '../components/FinishParts';
import { PageHeader } from '../components/ui';
import { redactShareItems } from '../components/finishShareItems';
import { runVerdict } from '../lib/finishDocuments';
import { selectedCountsByPath, type DocumentSummaryMeta } from '../lib/documentSummary';
import { tidyRun } from '../lib/finishReply';
import { documentsNotChecked, filesNeverOpened, leftOutCount } from '../lib/finishNotChecked';

export default function Completion() {
  const reset = useStore((s) => s.reset);
  // Taken once, when the screen opens. "Start again" clears the store while
  // this is still fading out, and reading it live flashed "Not finished".
  const [{ redactionResults, detectionResults, conversionResults, userSelections }] = useState(() => {
    const s = useStore.getState();
    return { ...s, redactionResults: s.redactionResults && tidyRun(s.redactionResults) };
  });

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
  // A selected name that is also an everyday word is only matched when not
  // all lowercase, so a scan that read it in lowercase kept it (case_rules).
  const selectedCommonWord = !!detectionResults?.documents.some((d) =>
    d.matches.some((m, i) => m.common_word && userSelections[`${d.path}_${i}`])
  );
  const neverOpened = filesNeverOpened(conversionResults, detectionResults);
  const verdict = runVerdict(r, { notLookedAt: leftOutCount(conversionResults, detectionResults) });
  const items = redactShareItems(r, { selectedCommonWord, neverOpened: neverOpened.length });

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
