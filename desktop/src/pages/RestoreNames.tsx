import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Copy, Lock, RotateCcw, Save } from 'lucide-react';
import { useStore } from '../store';
import { hasSensitive, peekSensitive } from '../lib/pasteResult';
import {
  keyFromEntries, parseKeyFile, restoreNames, type KeyResult, type LooseMention, type NameKey, type RestoreResult,
} from '../lib/restoreNames';
import { Alert, Button, Card, Field, LiveRegion, PageHeader, TextArea, TextInput } from '../components/ui';

/** A name key is a few kilobytes. Anything this big is the wrong file. */
const MAX_KEY_BYTES = 1_000_000;
const SAVE_NAME = 'DO-NOT-UPLOAD-answer-with-names.txt';

const KEY_PROBLEMS = {
  empty: 'That file is empty, or nothing was pasted.',
  not_a_key: 'That does not look like a name key. Choose the file that starts with DO-NOT-UPLOAD-name-key.',
  no_names: 'That name key holds no names, so there is nothing to put back.',
};

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "4", "4 and 5", "4, 5, 9 and 3 more" */
function lineList(lines: number[]): string {
  const shown = lines.slice(0, 20).map(String);
  if (lines.length > shown.length) shown.push(`${lines.length - shown.length} more`);
  return shown.length === 1 ? shown[0] : `${shown.slice(0, -1).join(', ')} and ${shown[shown.length - 1]}`;
}

function summaryOf(result: RestoreResult): string {
  const total = result.replaced.reduce((sum, r) => sum + r.count, 0);
  if (total === 0) return 'No labels were turned back into names.';
  return total === 1 ? '1 label turned back into a name.' : `${total} labels turned back into names.`;
}

/** A long answer can hold thousands; the rest are counted, never dropped quietly. */
const MOST_SHOWN = 100;

function Mentions({ label, mentions }: { label: string; mentions: LooseMention[] }) {
  const rest = mentions.length - MOST_SHOWN;
  return (
    <ul className="mt-1 max-h-48 space-y-1 overflow-auto" tabIndex={0} aria-label={label}>
      {mentions.slice(0, MOST_SHOWN).map((m) => (
        <li key={m.label} className="break-words">
          <span className="font-mono">{m.label}</span>, {plural(m.count, 'time')}:{' '}
          {m.excerpts.map((x) => `“${x}”`).join(' ')}
        </li>
      ))}
      {rest > 0 && <li>And {rest} more like these. Search the answer for “[” to find them.</li>}
    </ul>
  );
}

/**
 * Turns an AI tool's answer back into real names.
 *
 * The key, the answer and the result all hold REAL NAMES, so they live in this
 * component's state and nowhere else (rules 24 and 63): not the store, not
 * browser storage, not a log. Leaving the page drops them. Nothing here talks
 * to the engine.
 */
export default function RestoreNames() {
  const navigateTo = useStore((s) => s.navigateTo);
  // Came from a finished de-identify run (files or pasted text)? Go back to it.
  // Only the result the finish screen would show counts: a leftover from the
  // other kind of input led to "Processing not complete."
  const hasResults = useStore((s) => (s.inputMode === 'paste'
    ? s.pasteOutput !== null
    : s.workflowMode === 'deidentify' && s.deidentifyResults !== null));

  const [nameKey, setNameKey] = useState<{ key: NameKey; conflicts: string[]; skippedLines: number[] } | null>(null);
  const [keyText, setKeyText] = useState('');
  const [keyError, setKeyError] = useState('');
  const [namesShown, setNamesShown] = useState(false);
  const [answer, setAnswer] = useState('');
  const [answerError, setAnswerError] = useState('');
  const [result, setResult] = useState<RestoreResult | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState('');
  // Remounts the file input, so choosing the same file again still counts.
  const [round, setRound] = useState(0);
  const resultHeading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (result) resultHeading.current?.focus();
  }, [result]);

  const heldEntries = hasSensitive() ? peekSensitive().key_entries : [];

  const clearResult = () => {
    setResult(null);
    setCopied(false);
    setCopyError('');
  };

  // Loading or dropping a key swaps the controls in step 1, which would leave
  // focus on nothing. Someone already typing elsewhere is left alone.
  const [keyMessage, setKeyMessage] = useState('');
  const keyCard = useRef<HTMLDivElement>(null);
  const otherKey = useRef<HTMLButtonElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const refocus = useRef(false);
  const keepFocusInKeyCard = () => {
    const active = document.activeElement;
    refocus.current = !active || active === document.body || Boolean(keyCard.current?.contains(active));
  };
  useEffect(() => {
    if (refocus.current) (nameKey ? otherKey : fileInput).current?.focus();
    refocus.current = false;
  }, [nameKey]);

  // The read in progress, if any. Whatever sets or drops the key ends it, so a
  // slow file can never replace a later choice or undo "Start again".
  const reading = useRef<FileReader | null>(null);
  const stopReading = () => {
    const reader = reading.current;
    reading.current = null;
    reader?.abort();
  };
  useEffect(() => stopReading, []);

  const applyKey = (parsed: KeyResult) => {
    stopReading();
    clearResult();
    setNamesShown(false);
    if (parsed.ok) {
      const unread = parsed.skippedLines.length;
      keepFocusInKeyCard();
      setKeyMessage(`Key added, with ${plural(parsed.key.size, 'name')}.${
        unread > 0 ? ` ${plural(unread, 'line')} could not be read.` : ''}`);
      setNameKey({ key: parsed.key, conflicts: parsed.conflicts, skippedLines: parsed.skippedLines });
      setKeyError('');
      setKeyText('');
    } else {
      setKeyMessage('');
      setNameKey(null);
      setKeyError(KEY_PROBLEMS[parsed.reason]);
    }
  };

  const chooseFile = (file: File | undefined) => {
    if (!file) return;
    stopReading();
    const fail = (message: string) => {
      setKeyMessage('');
      setNameKey(null);
      clearResult();
      setKeyError(message);
    };
    if (file.size > MAX_KEY_BYTES) return fail('That file is too big to be a name key.');
    const reader = new FileReader();
    reading.current = reader;
    reader.onload = () => {
      if (reading.current !== reader) return;
      reading.current = null;
      applyKey(parseKeyFile(String(reader.result)));
    };
    reader.onerror = () => {
      if (reading.current !== reader) return;
      reading.current = null;
      fail('That file could not be read. Try choosing it again, or paste its text below.');
    };
    reader.readAsText(file);
  };

  const dropKey = () => {
    stopReading();
    keepFocusInKeyCard();
    setKeyMessage(nameKey ? 'Key removed.' : '');
    setNameKey(null);
    setKeyError('');
    setNamesShown(false);
    setRound((n) => n + 1);
    clearResult();
  };

  const startAgain = () => {
    dropKey();
    setKeyText('');
    setAnswer('');
    setAnswerError('');
  };

  const putBack = () => {
    if (!nameKey) setKeyError('Add the name key first (step 1).');
    if (!answer.trim()) setAnswerError('Paste the AI’s answer first.');
    if (!nameKey || !answer.trim()) return;
    setCopied(false);
    setResult(restoreNames(answer, nameKey.key));
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(result!.text);
      setCopied(true);
      setCopyError('');
    } catch {
      setCopyError('Copying did not work. Select the text in the box and copy it yourself.');
    }
  };

  // A download made here in the window: no request to the engine, and nothing
  // is written unless the user picks a place in the save box.
  const save = () => {
    const url = URL.createObjectURL(new Blob([result!.text], { type: 'text/plain;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = SAVE_NAME;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  };

  const summary = result ? summaryOf(result) : '';
  const toCheck = result && result.checkThese.length + result.looseMentions.length + result.unknownLabels.length > 0;
  const count = nameKey?.key.size ?? 0;
  const skipped = nameKey?.skippedLines ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Put names back"
        lead="An AI tool’s answer is full of labels such as [Student]. Add the name key and the answer, and the labels become real names again. It all happens on this computer."
      />

      <Card as="section" ref={keyCard} aria-labelledby="key-h" className="space-y-4">
        <h2 id="key-h" className="text-lg font-semibold text-ink">1. The name key</h2>

        {nameKey ? (
          <>
            <p className="flex items-center gap-2 text-sm text-ink">
              <Lock size={16} aria-hidden="true" className="shrink-0" />
              <span>
                Name key loaded: it holds {plural(count, 'name')}
                {skipped.length > 0 && `, but ${plural(skipped.length, 'line')} could not be read`}.
              </span>
            </p>
            {skipped.length > 0 && (
              <Alert tone="warning" title={`${plural(skipped.length, 'line')} in this key could not be read`}>
                {skipped.length === 1 ? 'Line' : 'Lines'} {lineList(skipped)}. A name may be missing, or cut
                short on the line above. Open the key file and check it, or use the original key.
              </Alert>
            )}
            {nameKey.conflicts.length > 0 && (
              <Alert tone="warning" title="Some labels will be left as they are">
                The key gives more than one name for {nameKey.conflicts.join(', ')}.
              </Alert>
            )}
            <details onToggle={(e) => setNamesShown(e.currentTarget.open)}>
              <summary className="min-h-6 cursor-pointer rounded-control text-sm font-semibold text-accent">
                Show the names
              </summary>
              {namesShown && (
                <ul className="mt-2 max-h-48 space-y-1 overflow-auto text-sm text-ink" tabIndex={0} aria-label="Names in the key">
                  {[...nameKey.key].map(([label, name]) => (
                    <li key={label} className="break-words">
                      <span className="font-mono">{label}</span> is {name}
                    </li>
                  ))}
                </ul>
              )}
            </details>
            <Button ref={otherKey} variant="secondary" size="sm" onClick={dropKey}>Use a different key</Button>
          </>
        ) : (
          <>
            {heldEntries.length > 0 && (
              <Button onClick={() => applyKey(keyFromEntries(heldEntries))}>
                Use the key from the text you just cleaned
              </Button>
            )}
            <Field
              key={round}
              label="Choose the name key file"
              help="It was saved beside your original documents. Its name starts with DO-NOT-UPLOAD-name-key."
              error={keyError}
            >
              <TextInput
                ref={fileInput}
                type="file"
                accept=".txt,text/plain"
                className="py-2"
                onChange={(e) => chooseFile(e.target.files?.[0])}
              />
            </Field>
            <Field label="Or paste the name key">
              <TextArea
                rows={3}
                spellCheck={false}
                autoComplete="off"
                className="font-mono"
                value={keyText}
                onChange={(e) => { setKeyText(e.target.value); setKeyError(''); }}
              />
            </Field>
            <Button variant="secondary" size="sm" onClick={() => applyKey(parseKeyFile(keyText))}>
              Use this key
            </Button>
          </>
        )}
      </Card>

      <Card as="section" aria-labelledby="answer-h" className="space-y-3">
        <h2 id="answer-h" className="text-lg font-semibold text-ink">2. The AI’s answer</h2>
        <Field label="The AI’s answer" help="Copy the whole answer from the AI tool and paste it here." error={answerError}>
          <TextArea
            rows={10}
            spellCheck={false}
            autoComplete="off"
            value={answer}
            onChange={(e) => {
              setAnswer(e.target.value);
              setAnswerError('');
              clearResult();
            }}
          />
        </Field>
        <Button onClick={putBack}>Put the names back</Button>
      </Card>

      {result && (
        <Card as="section" aria-labelledby="result-h" className="space-y-4">
          <h2 id="result-h" ref={resultHeading} tabIndex={-1} className="text-lg font-semibold text-ink">
            3. Your answer with the names back
          </h2>
          <p className="text-sm font-semibold text-ink">{summary}</p>

          <Alert tone="danger" role="note" title="This text now holds real names">
            Do not paste it back into an AI tool. Store and share it as carefully as the original documents.
          </Alert>

          {result.unknownLabels.length > 0 && (
            <Alert tone="warning" title="Labels that are not in this key">
              <p>
                These were left as they are. The AI may have made them up, or this answer may belong to a
                different key.
              </p>
              <p className="mt-1 break-words font-mono">{result.unknownLabels.join(', ')}</p>
            </Alert>
          )}

          {result.checkThese.length > 0 && (
            <Alert tone="warning" title="Check these: a label mixed with other words">
              <p>
                The app could not safely tell what should go here, so these were left as they are. Edit your
                copy where a name belongs.
              </p>
              <Mentions label="Labels mixed with other words" mentions={result.checkThese} />
            </Alert>
          )}

          {result.looseMentions.length > 0 && (
            <Alert tone="warning" title="Check these: written without brackets">
              <p>They may be ordinary words, so nothing was changed. Edit your copy if a name belongs there.</p>
              <Mentions label="Labels written without brackets" mentions={result.looseMentions} />
            </Alert>
          )}

          {result.irreversibleLabels.length > 0 && (
            <Alert tone="warning" title="Some labels cannot be turned back">
              <p>
                Each of these stands for more than one thing, such as several phone numbers or a surname two
                people share. Check your original documents.
              </p>
              <p className="mt-1 break-words font-mono">{result.irreversibleLabels.join(', ')}</p>
            </Alert>
          )}

          <TextArea
            readOnly
            aria-labelledby="result-h"
            rows={12}
            spellCheck={false}
            value={result.text}
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={copy}>
              <Copy size={16} aria-hidden="true" /> {copied ? 'Copied' : 'Copy the answer'}
            </Button>
            <Button variant="secondary" onClick={save}>
              <Save size={16} aria-hidden="true" /> Save as a text file
            </Button>
          </div>
          {copyError && <p role="alert" className="text-sm text-danger">{copyError}</p>}

          {result.unusedLabels.length > 0 && (
            <p className="break-words text-sm text-muted">
              In the key but not in this answer: <span className="font-mono">{result.unusedLabels.join(', ')}</span>
            </p>
          )}
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button variant="secondary" onClick={startAgain}>
          <RotateCcw size={16} aria-hidden="true" /> Start again
        </Button>
        <Button variant="quiet" onClick={() => navigateTo(hasResults ? 'completion' : 'mode_selection')}>
          <ArrowLeft size={16} aria-hidden="true" /> {hasResults ? 'Back to your results' : 'Back to the start'}
        </Button>
      </div>

      <LiveRegion
        message={copied ? 'Answer copied.'
          : result ? `${summary}${toCheck ? ' Some labels need checking.' : ''}`
            : keyMessage}
      />
    </div>
  );
}
