import { useState } from 'react';
import { ArrowLeft, ArrowRight, Copy, RotateCcw } from 'lucide-react';
import { useStore } from '../store';
import { basename } from '../lib/paths';
import { friendlyDocumentError } from '../lib/errorMessage';
import { preparationProblem } from '../lib/conversionReason';
import TechnicalDetail from '../components/TechnicalDetail';
import {
  documentReadStates, namedSkipCount, pagesPhrase, skippedGroups,
} from '../lib/firstScreensContract';
import { Alert, Button, Field, LiveRegion, PageHeader, TextArea } from '../components/ui';

export default function NoPiiFound() {
  const detectionResults = useStore((s) => s.detectionResults);
  const conversionResults = useStore((s) => s.conversionResults);
  const workflowMode = useStore((s) => s.workflowMode);
  const inputMode = useStore((s) => s.inputMode);
  const pastedText = useStore((s) => s.pastedText);
  const navigateTo = useStore((s) => s.navigateTo);
  const [copied, setCopied] = useState(false);

  if (!detectionResults) return null;

  const docCount = detectionResults.documents.length;
  const isDeidentify = workflowMode === 'deidentify';
  const isPaste = inputMode === 'paste';
  const title = isDeidentify ? 'Nothing was found to replace' : 'Nothing to redact';

  const handleBackToNames = () => {
    navigateTo('folder_selection');
  };

  // reset() already lands on mode_selection — navigating on top of it would
  // undo that and silently keep the previous pathway.
  const handleProcessAnother = () => {
    useStore.getState().reset();
  };

  // A document that turns up nothing is fine as-is — the original is still
  // right there. A paste has no original on disk to fall back to, so "nothing
  // found" needs its own way out: the pasted text itself, ready to copy back.
  if (isPaste) {
    const copyText = async () => {
      try {
        await navigator.clipboard.writeText(pastedText);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      } catch {
        // Clipboard failure is non-critical here — the text is still visible below.
      }
    };

    return (
      <div className="space-y-5">
        <PageHeader
          title={title}
          lead="We scanned your pasted text and didn't find any personal information matching the names you gave us. Nothing was removed, so here it is unchanged."
        />

        <Alert tone="warning">
          Finding nothing does not mean there is nothing personal in it. Read it
          before you share it, and check the spelling of the names.
        </Alert>

        <Field label="Your text">
          <TextArea readOnly value={pastedText} rows={10} className="bg-paper font-mono" />
        </Field>

        <div className="flex justify-between">
          <Button variant="secondary" onClick={handleBackToNames}>
            <ArrowLeft size={16} aria-hidden="true" /> Check the names
          </Button>
          <Button onClick={copyText}>
            <Copy size={16} aria-hidden="true" /> {copied ? 'Copied' : 'Copy text'}
          </Button>
        </div>
        <LiveRegion message={copied ? 'Copied' : ''} />
      </div>
    );
  }

  const states = documentReadStates(detectionResults);
  const unread = states.filter((d) => d.status === 'unread');
  // The engine did not say whether it read every page. Not the same as "yes".
  const unknown = states.filter((d) => d.status === 'unknown');
  const failed = detectionResults.failed_documents;
  const skipped = skippedGroups(conversionResults);
  const notPrepared = [
    ...(conversionResults?.failed_conversions ?? []).map((f) => ({ name: basename(f.path), ...preparationProblem(f.reason) })),
    ...(conversionResults?.password_protected ?? []).map((p) => ({ name: basename(p), plain: 'Password protected', technical: undefined })),
  ];
  const leftOut = notPrepared.length + namedSkipCount(skipped);
  // A skipped sub-folder or picture is worth saying, but only a document we
  // tried and failed to read changes the heading.
  const incomplete = unread.length > 0 || failed.length > 0 || notPrepared.length > 0;
  const heading = incomplete
    ? 'Not everything could be checked'
    : unknown.length > 0 ? 'We could not confirm every page was read' : title;
  const counted = `${docCount} document${docCount === 1 ? '' : 's'}`;

  return (
    <div className="space-y-5">
      <PageHeader
        title={heading}
        lead={incomplete
          ? "In what we could read, we didn't find any personal information matching the names you gave us. The items below were not checked, so do not treat them as safe to share."
          : unknown.length > 0
            ? "We didn't find any personal information matching the names you gave us in the text we had. We cannot tell whether that was the whole of every document."
            : `We scanned ${counted} and didn't find any personal information matching the names you gave us.`}
      />

      {unread.length > 0 && (
        <Alert tone="warning" title="Pages that could not be read in full">
          <ul className="my-1 space-y-1">
            {unread.map((d) => (
              <li key={d.path}>
                <span className="break-all font-mono">{d.filename}</span>:{' '}
                {pagesPhrase(d.pages)} could not be read in full
              </li>
            ))}
          </ul>
          <p>
            Open each file and look at those pages yourself before you share it.
            If a scan is faint or crooked, scan it again and start over.
          </p>
        </Alert>
      )}

      {unknown.length > 0 && (
        <Alert tone="warning" title="Could not confirm every page was read">
          <ul className="my-1 max-h-40 space-y-1 overflow-y-auto" tabIndex={0}>
            {unknown.map((d) => (
              <li key={d.path}><span className="break-all font-mono">{d.filename}</span></li>
            ))}
          </ul>
          <p>Open each file and read it yourself before you share it.</p>
        </Alert>
      )}

      {failed.length > 0 && (
        <Alert tone="danger" title={`${failed.length} document${failed.length === 1 ? '' : 's'} could not be scanned`}>
          <p>No output will be made for them. Do not share them until they have been checked.</p>
          <ul className="mt-1 space-y-1">
            {failed.map((f) => (
              <li key={f.path}>
                <span className="break-all font-mono">{f.filename}</span>: {friendlyDocumentError(f.reason)}
              </li>
            ))}
          </ul>
        </Alert>
      )}

      {leftOut > 0 && (
        <Alert tone="warning" title={`${leftOut} item${leftOut === 1 ? ' was' : 's were'} not looked at`}>
          <ul className="my-1 max-h-40 space-y-1 overflow-y-auto" tabIndex={0}>
            {notPrepared.map((f) => (
              <li key={f.name}>
                <span className="break-all font-mono">{f.name}</span>: {f.plain}
                <TechnicalDetail text={f.technical} />
              </li>
            ))}
            {[...skipped.unsupported, ...skipped.other].map((n) => (
              <li key={n}><span className="break-all font-mono">{n}</span>: not a PDF or Word document</li>
            ))}
            {skipped.subfolders.map((n) => (
              <li key={n}><span className="break-all font-mono">{n}</span>: a folder, not opened</li>
            ))}
          </ul>
        </Alert>
      )}

      {/*
        Never imply "clean" here. Finding nothing in a student report usually
        means a misspelt name, not an anonymous document — and a teacher who
        reads "clean" may paste it straight into an AI tool.
      */}
      {isDeidentify ? (
        <>
          <Alert tone="warning">
            That is unusual for a student document, so check the spelling of the
            names on the first step. Finding nothing does <strong>not</strong>{' '}
            mean the document has nothing personal in it.
          </Alert>
          <p className="text-sm text-muted">
            You can still create the text file, but nothing will have been
            replaced, so read it before you share it anywhere.
          </p>
        </>
      ) : (
        <p className="text-sm text-muted">
          If you expected something to be found, check the spelling of the names
          on the first step. Finding nothing does not mean there is nothing
          personal in a document.
        </p>
      )}

      <div className="flex flex-wrap gap-3">
        <Button onClick={handleBackToNames}>
          <ArrowLeft size={16} aria-hidden="true" /> Check the names
        </Button>
        {isDeidentify && (
          <Button variant="secondary" onClick={() => navigateTo('final_confirmation')}>
            Create the text file anyway <ArrowRight size={16} aria-hidden="true" />
          </Button>
        )}
        <Button variant="secondary" onClick={handleProcessAnother}>
          <RotateCcw size={16} aria-hidden="true" /> Start again
        </Button>
      </div>
    </div>
  );
}
