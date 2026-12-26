import { useState, type FormEvent } from 'react';
import { Alert, Button, Card, Checkbox, Field, LiveRegion, Progress, TextInput } from '../ui';
import { useStore } from '../../store';
import { api } from '../../api';
import { friendlyError } from '../../lib/errorMessage';
import {
  countInText, detectedLines, exactCaseNote, findCoveringGroup, groupMatches, groupSelectionKeys, onLines,
} from '../../lib/reviewGroups';
import type { DocumentPII } from '../../types';

interface AddResult {
  path: string;
  filename: string;
  ok: boolean;
  message: string;
}

interface AddMissedItemProps {
  doc: DocumentPII;
  documents: DocumentPII[];
  /** Adding changes the list the engine holds, so the screen waits for it. */
  onBusyChange: (busy: boolean) => void;
}

// Pasted text is searched here, so this one is a true count of places.
const places = (n: number) => `${n} ${n === 1 ? 'place' : 'places'}`;

/** Add a text the app missed, to this document or to all of them. */
export function AddMissedItem({ doc, documents, onBusyChange }: AddMissedItemProps) {
  const isPaste = useStore((s) => s.inputMode === 'paste');
  const isDeidentify = useStore((s) => s.workflowMode === 'deidentify');
  const [text, setText] = useState('');
  const [page, setPage] = useState('1');
  const [everywhere, setEverywhere] = useState(false);
  const [textError, setTextError] = useState<string | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [outcome, setOutcome] = useState<{ text: string; results: AddResult[] } | null>(null);

  const others = documents.filter((d) => d.path !== doc.path);
  const removed = isDeidentify ? 'replaced with a label' : 'removed';

  const addTo = async (path: string, typed: string, pageNum: number): Promise<string> => {
    // Read fresh each time: this runs in a loop while the store changes.
    const { detectionResults, detectionMadeFor, addManualMatch, setSelections, pastedText } = useStore.getState();
    const target = detectionResults?.documents.find((d) => d.path === path);
    if (!target) throw new Error('no cached detection data');

    const covering = findCoveringGroup(groupMatches(target.matches), typed);
    if (covering) {
      // Added here only because it was added to every document. Typed for this
      // one, it is an item the teacher says is in it, and the engine must
      // know, or it stays silent when it cannot find it.
      const items = covering.indices.map((i) => ({ index: i, match: target.matches[i] }));
      if (path === doc.path && items.every(({ match: m }) => m.added_everywhere)) {
        const { index, match: m } = items[0];
        const told = await api.addManualPII({ doc_path: path, text: m.text, page_num: pageNum });
        const now = useStore.getState();
        if (now.detectionMadeFor !== detectionMadeFor || told.index !== index) throw new Error('no cached detection data');
        now.confirmManualMatch(path, index);
      }
      setSelections(groupSelectionKeys([covering], path), true);
      const found = detectedLines(covering).length;
      return found > 0
        ? `Already in the list, found ${onLines(found)}. It is ticked, so it will be ${removed}.`
        : `Already added. It is ticked, so it will be ${removed} wherever it appears.`;
    }

    const { match, index } = await api.addManualPII({
      doc_path: path, text: typed, page_num: pageNum, ...(path !== doc.path && { added_everywhere: true }),
    });
    const later = useStore.getState();
    const now = later.detectionResults?.documents.find((d) => d.path === path);
    // The engine finds a ticked item by its position in ITS list. If the two
    // lists have drifted apart, this item would look ticked and not be sent.
    // The same if the answer belongs to a search that has been replaced.
    if (now !== target || later.detectionMadeFor !== detectionMadeFor || now.matches.length !== index) throw new Error('no cached detection data');
    addManualMatch(path, match, index);
    // Another spelling of a listed text joins its row, so the whole row is ticked.
    const joined = groupMatches([...target.matches, match]).find((g) => g.indices.includes(index));
    if (joined && joined.indices.length > 1) setSelections(groupSelectionKeys([joined], path), true);

    const capitals = match.common_word
      ? ' It is also an everyday word, so only places with a capital letter count. To remove it in lowercase too, add it again in lowercase.'
      : '';
    const exact = exactCaseNote(typed);
    const caseNote = exact ? ` ${exact}` : capitals;
    if (isPaste) {
      const found = countInText(pastedText, typed, Boolean(match.common_word));
      return found > 0
        ? `Added. Found in ${places(found)} in your text.${caseNote}`
        : `Added, but not found in your text. Check the spelling.${caseNote}`;
    }
    return `Added. It will be ${removed} everywhere it appears in this document.${caseNote}`;
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (progress) return;
    const typed = text.trim();
    const pageNum = Number(page);
    const badText = [...typed].length < 2 ? 'Enter at least 2 characters.' : null;
    const badPage = !isPaste && !(Number.isInteger(pageNum) && pageNum >= 1)
      ? 'Enter a page number, 1 or higher.' : null;
    setTextError(badText);
    setPageError(badPage);
    if (badText || badPage) return;

    const targets = everywhere ? [doc, ...others] : [doc];
    const startedFor = useStore.getState().detectionMadeFor;
    const results: AddResult[] = [];
    setOutcome(null);
    setProgress({ done: 0, total: targets.length });
    onBusyChange(true);
    for (const target of targets) {
      // Another search has replaced this one: the rest belongs to the old list.
      if (useStore.getState().detectionMadeFor !== startedFor) return;
      try {
        // The page is where it was seen in THIS document; the others may be shorter.
        const message = await addTo(target.path, typed, target.path === doc.path && !isPaste ? pageNum : 1);
        results.push({ path: target.path, filename: target.filename, ok: true, message });
      } catch (err) {
        if (/no cached detection data/i.test((err as Error)?.message ?? '')) {
          // The engine no longer holds this run: force a fresh scan next time
          // or the wizard loops with no way forward (CLAUDE.md rule 41).
          useStore.getState().setDetectionParamsKey('');
        }
        results.push({ path: target.path, filename: target.filename, ok: false, message: friendlyError(err) });
      }
      setProgress({ done: results.length, total: targets.length });
    }
    onBusyChange(false);
    setProgress(null);
    setOutcome({ text: typed, results });
    // Kept after a failure so it can be tried again. Documents that already
    // have it are simply ticked the second time.
    if (results.every((r) => r.ok)) {
      setText('');
      setPage('1');
    }
  };

  const added = outcome?.results.filter((r) => r.ok) ?? [];
  const failed = outcome?.results.filter((r) => !r.ok) ?? [];
  const single = outcome?.results.length === 1;

  return (
    <Card as="section" aria-labelledby="add-heading">
      <h2 id="add-heading" className="text-lg font-semibold text-ink">Add something the app missed</h2>
      <form onSubmit={submit} noValidate className="mt-3 space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field
            label="Text to remove"
            help={(
              <>
                A name, number or anything else, spelled as it is written. Two letters is enough.
                {exactCaseNote(text) && <strong className="block text-ink">{exactCaseNote(text)}</strong>}
              </>
            )}
            error={textError}
            className="min-w-0 flex-1 basis-64"
          >
            <TextInput
              value={text}
              autoComplete="off"
              onChange={(e) => { setText(e.target.value); setTextError(null); }}
            />
          </Field>
          {!isPaste && (
            <Field label="Page you saw it on" error={pageError} className="w-40">
              <TextInput
                inputMode="numeric"
                value={page}
                autoComplete="off"
                onChange={(e) => { setPage(e.target.value); setPageError(null); }}
              />
            </Field>
          )}
          <Button type="submit" variant="secondary" loading={progress !== null}>Add</Button>
        </div>
        {others.length > 0 && (
          <Checkbox
            checked={everywhere}
            onChange={(e) => setEverywhere(e.target.checked)}
            label={`Also look in the other ${others.length === 1 ? 'document' : `${others.length} documents`}`}
          />
        )}
      </form>

      {progress && progress.total > 1 && (
        <Progress
          className="mt-3"
          label={`Adding to document ${Math.min(progress.done + 1, progress.total)} of ${progress.total}`}
          value={progress.done}
          max={progress.total}
        />
      )}

      <div className="mt-3 space-y-3 empty:hidden">
        {failed.length > 0 && (
          <Alert
            tone="danger"
            title={single
              ? `“${outcome?.text}” was not added`
              : `“${outcome?.text}” was not added to ${failed.length} of ${outcome?.results.length} documents`}
          >
            <ul className="mt-1 space-y-1">
              {failed.map((r) => <li key={r.path}>{single ? r.message : `${r.filename}: ${r.message}`}</li>)}
            </ul>
          </Alert>
        )}
        {added.length > 0 && (
          <Alert
            tone="info"
            role="group"
            aria-label="What was added"
            title={`“${outcome?.text}”`}
          >
            {single ? <p>{added[0].message}</p> : (
              <ul className="mt-1 space-y-1">
                {added.map((r) => <li key={r.path}><strong>{r.filename}:</strong> {r.message}</li>)}
              </ul>
            )}
            {!isPaste && added.some((r) => r.message.startsWith('Added')) && (
              <p className="mt-1 text-muted">
                The app cannot say in advance how many places that is, or whether there are any.
                Look for it in the finished copy.
              </p>
            )}
          </Alert>
        )}
      </div>
      <LiveRegion
        message={added.length === 0 ? ''
          : single ? `${outcome?.text}: ${added[0].message}`
            : `${outcome?.text}: done in ${added.length} of ${outcome?.results.length} documents.`}
      />
    </Card>
  );
}
