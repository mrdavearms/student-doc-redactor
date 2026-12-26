import { useState } from 'react';
import { Copy, Save, RotateCcw, KeyRound, Lock } from 'lucide-react';
import { useStore } from '../store';
import { api } from '../api';
import { useStillHere } from '../hooks/useStillHere';
import { friendlyError } from '../lib/errorMessage';
import { basename } from '../lib/paths';
import { peekSensitive, hasSensitive } from '../lib/pasteResult';
import { pasteVerdict } from '../lib/finishVerdict';
import { BeforeYouShare, VerdictLine, type ShareItem } from '../components/FinishParts';
import { Alert, Button, Card, LiveRegion, PageHeader } from '../components/ui';

/**
 * Completion screen for the paste pathway. There is no output folder and no
 * originals on disk, so unlike Completion/DeidentifyCompletion the cleaned
 * result lives here rather than in a folder the user is pointed at.
 *
 * De-identify mode shows both the safe text AND the re-identifying key on the
 * same screen — the one place they ever coexist. A careless select-all-copy
 * would put the key on the clipboard alongside the very text about to be
 * pasted into an AI tool, so the two live in SEPARATE boxes with SEPARATE
 * Copy buttons, and the key sits behind a collapsed <details>.
 */
export default function PasteCompletion() {
  const {
    pasteOutput, workflowMode, clearPastedText, navigateTo, setError,
  } = useStore();
  const stillHere = useStillHere();
  const [copied, setCopied] = useState(false);
  const [keyCopied, setKeyCopied] = useState(false);
  const [cleaning, setCleaning] = useState(false);
  // Only known after a PDF save actually runs (backend/main.py's response),
  // so it can't live in pasteOutput -- it's about the saved FILE, not the
  // text shown on screen.
  const [unsupportedChars, setUnsupportedChars] = useState<string[]>([]);
  const [savedAs, setSavedAs] = useState('');
  // Snapshot taken once at mount, deliberately NOT re-read from the store on
  // every render. "Clean another" clears pasteOutput and navigates away, but
  // Layout's AnimatePresence keeps this component mounted for its ~1s exit
  // animation — without this snapshot it re-renders mid-fade with
  // pasteOutput already null and flashes "Processing not complete." at
  // someone who just succeeded. The store itself is still cleared
  // immediately (nothing here delays that); this copy lives only in this
  // about-to-unmount component and is garbage collected with it, the same
  // precedent CLAUDE.md rule 24 sets for other sensitive on-screen state.
  const [display] = useState(() => pasteOutput);
  // Snapshotted alongside `display`, for the same reason: how many items the
  // user ticked on review, so the "fewer replacements than selected is
  // normal" note below can be scoped to when that's actually true instead of
  // always showing. Reused from the same detectionResults/userSelections
  // FinalConfirmation already used to compute this run's selected count —
  // no new store field needed.
  const [selectedCount] = useState(() => {
    const { detectionResults, userSelections } = useStore.getState();
    if (!detectionResults) return 0;
    let count = 0;
    for (const doc of detectionResults.documents) {
      doc.matches.forEach((_, idx) => {
        if (userSelections[`${doc.path}_${idx}`]) count++;
      });
    }
    return count;
  });

  // Only the COUNT of possible names, and whether the answer is still to hand:
  // the names themselves stay in the module-level holder. Snapshotted so the
  // verdict does not change while the screen fades out.
  const [nameCount] = useState(() =>
    hasSensitive() ? pasteOutput?.possibleNameCount ?? null : null);

  const isDeidentify = workflowMode === 'deidentify';
  // Real names — read from the module-level holder, never the store
  // (CLAUDE.md rule 24's precedent). Read without consuming: React may
  // render this component twice under StrictMode.
  const { key_entries, ambiguity_notes, leftover_name_warnings, leftovers } = peekSensitive();

  if (!display) {
    return <PageHeader title="Not finished" lead="Processing not complete." />;
  }

  const { text, replacements, leftoverCount, checkByEye } = display;
  const verdict = pasteVerdict({ leftovers: leftoverCount, possibleNames: nameCount, replacements, checkByEye });
  // Something may still show, or the app could not tell.
  const unverified = leftoverCount !== 0 || nameCount !== 0 || checkByEye;

  const copyMain = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch (e) {
      setError(friendlyError(e));
    }
  };

  const copyKey = async () => {
    try {
      const lines = [
        ...key_entries.map((k) => `${k.label} = ${k.real_name}`),
        ...ambiguity_notes,
      ];
      await navigator.clipboard.writeText(lines.join('\n'));
      setKeyCopied(true);
      setTimeout(() => setKeyCopied(false), 2000);
    } catch (e) {
      setError(friendlyError(e));
    }
  };

  const handleSave = async () => {
    const kind = isDeidentify ? 'txt' : 'pdf';
    const suggested = `${isDeidentify ? 'cleaned-text' : 'redacted-text'}${unverified ? '.UNVERIFIED' : ''}.${kind}`;
    const path = await window.electronAPI?.saveFileAs?.(suggested, kind);
    if (!path) return;                       // user cancelled — stay put
    setSavedAs('');
    try {
      const result = await api.saveText(text, path, kind);
      setSavedAs(path);
      setUnsupportedChars(result.unsupported_characters ?? []);
    } catch (e) {
      if (stillHere()) setError(friendlyError(e));
    }
  };

  const handleCleanAnother = async () => {
    setCleaning(true);
    clearPastedText(); // the result, the findings and the name key go with it
    try {
      await api.discardText();
    } catch {
      // Best-effort — the backend overwrites this cache entry on the next run.
    } finally {
      setCleaning(false);
    }
    if (stillHere()) navigateTo('folder_selection');
  };

  const items: ShareItem[] = [];
  if (leftoverCount !== null && leftoverCount > 0) {
    items.push({
      id: 'leftovers',
      level: 'danger',
      title: 'Some items may still be visible',
      children: (
        <>
          <p>
            These could not be confirmed as fully removed. Read the text below before sharing it.
            The Save button below suggests an UNVERIFIED file name as a reminder.
          </p>
          <ul>{leftovers.map((l, i) => <li key={i}>{l}</li>)}</ul>
        </>
      ),
    });
  }
  if (leftover_name_warnings.length > 0) {
    items.push({
      id: 'names',
      level: 'warning',
      title: 'These still look like names. Check before you share',
      children: <p>{leftover_name_warnings.map((n) => `"${n}"`).join(', ')}</p>,
    });
  }
  if (checkByEye) {
    items.push({
      id: 'spelt-out',
      level: 'warning',
      title: 'A name may be spelt out letter by letter',
      children: (
        <p>
          The app found spaced-out letters, or a name split over two lines, that may be a name you
          selected. It could not tell, so it left them alone. Look for them in the text below.
        </p>
      ),
    });
  }
  if (replacements === 0) {
    items.push({
      id: 'nothing-removed',
      level: 'warning',
      title: 'Nothing was removed',
      children: <p>The text is as you entered it. Read it before sharing.</p>,
    });
  }

  const keyText = [
    ...key_entries.map((k) => `${k.label} = ${k.real_name}`),
    ...(ambiguity_notes.length ? ['', ...ambiguity_notes] : []),
  ].join('\n');

  const boxClass = 'w-full resize-y rounded-control border border-control-line bg-paper p-4 font-mono text-xs text-ink';

  return (
    <div className="space-y-5">
      <PageHeader
        title={isDeidentify ? 'Your de-identified text' : 'Your blacked-out text'}
        lead={replacements === null
          ? 'The app could not count what was removed. Read the text below.'
          : `${replacements} spot${replacements === 1 ? '' : 's'} ${isDeidentify ? 'replaced with a label' : 'blacked out'} in your text.${replacements < selectedCount ? ' A lower number than what you selected is normal: some selected items shared the same text.' : ''}`}
      />

      <VerdictLine verdict={verdict} />
      <BeforeYouShare items={items} />

      {/* The cleaned text — its own box, its own Copy button. Never share a
          scroll area with the name key below. */}
      <section aria-labelledby="safe-text-h">
        <h2 id="safe-text-h" className="mb-2 text-lg font-semibold text-ink">
          {isDeidentify ? 'De-identified text' : 'Blacked-out text'}
        </h2>
        <textarea readOnly value={text} rows={12} aria-labelledby="safe-text-h" className={boxClass} />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button onClick={copyMain}>
            <Copy size={16} aria-hidden="true" /> {copied ? 'Copied' : 'Copy text'}
          </Button>
          <Button variant="secondary" onClick={handleSave}>
            <Save size={16} aria-hidden="true" /> {isDeidentify ? 'Save as .txt' : 'Save as PDF'}
          </Button>
          {savedAs && <p className="text-sm break-words text-ink">Saved as {basename(savedAs)}</p>}
        </div>
      </section>

      {unsupportedChars.length > 0 && (
        <Alert tone="warning" title="Some characters couldn't be shown in the saved PDF">
          The PDF&apos;s text style can&apos;t display these characters, so they appear as a question
          mark (?) instead: {unsupportedChars.map((c) => `"${c}"`).join(', ')}. This can
          happen with emoji or characters from some non-English scripts. Copying the text
          above instead keeps everything exactly as written.
        </Alert>
      )}

      {isDeidentify && (key_entries.length > 0 || ambiguity_notes.length > 0) && (
        <Card as="section" className="p-0">
          <details>
            <summary className="flex cursor-pointer list-none items-center gap-2 rounded-card px-5 py-3 text-base font-semibold text-ink hover:bg-paper">
              <KeyRound size={16} aria-hidden="true" />
              <span className="flex-1">Name key: keep this private</span>
              <span className="text-sm font-normal text-muted">Show or hide</span>
            </summary>
            <div className="space-y-3 px-5 pb-4">
              <p className="flex gap-2 rounded-control border border-control-line px-3 py-2 text-sm text-ink">
                <Lock size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
                <span>
                  This turns the labels above back into real names. Never paste it into an
                  AI tool, and never share it alongside the text above.
                </span>
              </p>
              <textarea
                readOnly
                aria-label="Name key"
                rows={Math.min(12, Math.max(4, key_entries.length + ambiguity_notes.length))}
                value={keyText}
                className={boxClass}
              />
              <Button variant="secondary" size="sm" onClick={copyKey}>
                <Copy size={14} aria-hidden="true" /> {keyCopied ? 'Copied' : 'Copy key'}
              </Button>
            </div>
          </details>
        </Card>
      )}

      <div className="pt-1">
        <Button variant="secondary" onClick={handleCleanAnother} disabled={cleaning}>
          <RotateCcw size={16} aria-hidden="true" /> Clean another
        </Button>
        {isDeidentify && (
          <Button variant="quiet" className="ml-2" onClick={() => navigateTo('restore_names')}>
            Got an answer back from the AI? Put the names back
          </Button>
        )}
      </div>

      <LiveRegion message={copied ? 'Text copied.' : keyCopied ? 'Name key copied.' : savedAs ? 'Text saved.' : ''} />
    </div>
  );
}
