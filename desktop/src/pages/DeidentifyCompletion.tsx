import { useState } from 'react';
import { Copy, Eye, EyeOff } from 'lucide-react';
import { useStore } from '../store';
import { api } from '../api';
import { friendlyError } from '../lib/errorMessage';
import { basename } from '../lib/paths';
import {
  earlierOutput, earlierWarning, hasStaleOutput, isConfirmedChecked, isUnchecked, runVerdict, scanMessages, staleWarning,
} from '../lib/finishDocuments';
import { useStillHere } from '../hooks/useStillHere';
import { tidyRun } from '../lib/finishReply';
import { documentsNotChecked, filesNeverOpened, leftOutCount } from '../lib/finishNotChecked';
import FailedDocumentsNotice from '../components/FailedDocumentsNotice';
import { BeforeYouShare, LogPanel, OutputActions, VerdictLine } from '../components/FinishParts';
import { DeleteFlagged } from '../components/FinishNotices';
import { deidentifyShareItems } from '../components/finishShareItems';
import { Badge, Button, Card, LiveRegion, PageHeader } from '../components/ui';
import type { DeidentifyDocumentResult } from '../types';

export default function DeidentifyCompletion() {
  const { reset, setError, navigateTo } = useStore();
  const stillHere = useStillHere();
  // Taken once, when the screen opens: see Completion.
  const [{ deidentifyResults, detectionResults, conversionResults }] = useState(() => {
    const s = useStore.getState();
    return { ...s, deidentifyResults: s.deidentifyResults && tidyRun(s.deidentifyResults) };
  });
  // Output text lives in COMPONENT state only (rule 24's principle): it is
  // de-identified, but the store should not accumulate document bodies.
  const [previews, setPreviews] = useState<Record<string, string>>({});
  const [openPreview, setOpenPreview] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState<string | null>(null);

  if (!deidentifyResults) {
    return <PageHeader title="Not finished" lead="Processing not complete." />;
  }

  const r = deidentifyResults;
  const quarantined = r.document_results
    .map((d) => d.quarantine_path)
    .filter((p): p is string => Boolean(p));
  const neverOpened = filesNeverOpened(conversionResults, detectionResults);
  const verdict = runVerdict(r, { notLookedAt: leftOutCount(conversionResults, detectionResults) });
  const items = deidentifyShareItems(r, {
    neverOpened: neverOpened.length,
    needsReview: verdict.tone !== 'success',
    afterVerification: <DeleteFlagged folder={r.output_folder} paths={quarantined} />,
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
      if (stillHere()) setError(friendlyError(e));
    }
  };

  const rowName = (d: DeidentifyDocumentResult) =>
    d.output_path ? basename(d.output_path)
      : d.quarantine_path ? basename(d.quarantine_path)
      : d.document_name;

  const badge = (d: DeidentifyDocumentResult) => {
    if (hasStaleOutput(d)) return <Badge tone="danger">Older file present</Badge>;
    if (!d.success) return <Badge tone="danger">Needs review</Badge>;
    if (earlierOutput(d) && !isUnchecked(d)) return <Badge tone="warning">Similar file present</Badge>;
    const clean = isConfirmedChecked(d) && scanMessages(d).length === 0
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
      <Button variant="quiet" onClick={() => navigateTo('restore_names')}>
        Got an answer back from the AI? Put the names back
      </Button>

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
                          if (open) await fetchText(d.output_path!).catch((e) => { if (stillHere()) setError(friendlyError(e)); });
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
                {hasStaleOutput(d) && (
                  <p className="text-sm font-semibold text-danger">{staleWarning(d)}</p>
                )}
                {d.success && earlierOutput(d) && (
                  <p className="text-sm text-warning">{earlierWarning(d)}</p>
                )}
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
        help="A record of what was replaced and where. It lists the labels, not the names you entered. A file name in it can still hold a classmate's name, so read it before you share it."
        content={r.log_content}
      />
      <LiveRegion message={copied ? 'Text copied.' : ''} />
    </div>
  );
}
