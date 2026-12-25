import { useCallback, useDeferredValue, useMemo, useRef, useState } from 'react';
import { Button, Card, Field, LiveRegion, TextInput } from '../ui';
import { SelectInput } from './SelectInput';
import { ReviewRow } from './ReviewRow';
import { useStore } from '../../store';
import {
  KIND_LABELS, filterGroups, groupSelectionKeys, groupState, kindCounts, leftOutByDefault,
  quotedList, stillRemoved, type ReviewGroup, type ReviewKind, type StillRemoved,
} from '../../lib/reviewGroups';
import type { DocumentPII } from '../../types';

/** Follows the row's own text in the spoken message. */
function stillRemovedText(whole: boolean, by: ReviewGroup[], isDeidentify: boolean): string {
  return `is ${whole ? 'still' : 'still partly'} ${isDeidentify ? 'replaced' : 'removed'}, because ${
    quotedList(by.map((g) => g.text))} ${by.length === 1 ? 'is' : 'are'} ticked.`;
}

const rows = (n: number) => `${n} ${n === 1 ? 'row' : 'rows'}`;

/** The tick list for one document: search, filter, bulk actions, rows. */
export function ReviewItems({ doc, groups, still }: {
  doc: DocumentPII;
  groups: ReviewGroup[];
  /** Unticked rows that are removed all the same, by row key. */
  still: Map<string, StillRemoved>;
}) {
  const userSelections = useStore((s) => s.userSelections);
  const setSelections = useStore((s) => s.setSelections);
  const isDeidentify = useStore((s) => s.workflowMode === 'deidentify');
  const isPaste = useStore((s) => s.inputMode === 'paste');

  const [query, setQuery] = useState('');
  const [kind, setKind] = useState<ReviewKind | 'all'>('all');
  const [bulkMessage, setBulkMessage] = useState('');

  const search = useRef<HTMLInputElement>(null);

  const kinds = useMemo(() => kindCounts(groups), [groups]);
  const shown = useMemo(() => filterGroups(groups, query, kind), [groups, query, kind]);
  // Typing stays responsive in a long list; the rows catch up a moment later.
  const listed = useDeferredValue(shown);
  const filtering = query.trim() !== '' || kind !== 'all';

  const toTick = shown.filter((g) => groupState(g, doc.path, userSelections) !== 'all');
  const toUntick = shown.filter((g) => groupState(g, doc.path, userSelections) !== 'none');

  const toggle = useCallback((group: ReviewGroup, selected: boolean) => {
    setSelections(groupSelectionKeys([group], doc.path), selected);
    // Read fresh: the row must be told apart from what was true before the click.
    const left = selected ? undefined
      : stillRemoved(groups, doc.path, useStore.getState().userSelections).get(group.key);
    setBulkMessage(left ? `“${group.text}” ${stillRemovedText(left.whole, left.by, isDeidentify)}` : '');
  }, [doc.path, groups, isDeidentify, setSelections]);

  const untickOthers = useCallback((group: ReviewGroup) => {
    const by = stillRemoved(groups, doc.path, useStore.getState().userSelections).get(group.key)?.by ?? [];
    setSelections(groupSelectionKeys(by, doc.path), false);
    setBulkMessage(`${quotedList(by.map((g) => g.text))} unticked.`);
  }, [doc.path, groups, setSelections]);

  const changeAll = (targets: ReviewGroup[], selected: boolean) => {
    if (targets.length === 0) {
      setBulkMessage(`Nothing changed. Every row shown is already ${selected ? 'ticked' : 'unticked'}.`);
      return;
    }
    setSelections(groupSelectionKeys(targets, doc.path), selected);
    setBulkMessage(`${rows(targets.length)} ${selected ? 'ticked' : 'unticked'}.`);
  };

  const filterMessage = filtering ? `Showing ${shown.length} of ${rows(groups.length)}.` : '';

  return (
    <Card as="section" aria-labelledby="items-heading" className="p-0">
      <div className="space-y-4 border-b border-line p-4">
        <div>
          <h2 id="items-heading" className="text-lg font-semibold text-ink">
            Items found ({groups.length})
          </h2>
          <p className="mt-1 text-sm text-muted">
            {isDeidentify
              ? 'A ticked item is replaced with a label'
              : 'A ticked item is blacked out'}
            {' '}everywhere it appears in {isPaste ? 'your text' : 'this document'}.
            Untick anything that should stay readable.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Search these items">
            <TextInput
              ref={search}
              type="search"
              value={query}
              autoComplete="off"
              onChange={(e) => { setQuery(e.target.value); setBulkMessage(''); }}
            />
          </Field>
          <Field label="Kind of item">
            <SelectInput
              value={kind}
              onChange={(e) => { setKind(e.target.value as ReviewKind | 'all'); setBulkMessage(''); }}
            >
              <option value="all">Everything ({groups.length})</option>
              {kinds.map((k) => (
                <option key={k.kind} value={k.kind}>{KIND_LABELS[k.kind]} ({k.count})</option>
              ))}
            </SelectInput>
          </Field>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={() => changeAll(toTick, true)}>
            Tick all shown ({toTick.length ? `changes ${rows(toTick.length)}` : 'no change'})
          </Button>
          <Button variant="secondary" size="sm" onClick={() => changeAll(toUntick, false)}>
            Untick all shown ({toUntick.length ? `changes ${rows(toUntick.length)}` : 'no change'})
          </Button>
          <p aria-hidden="true" className="text-sm text-muted">{bulkMessage || filterMessage}</p>
        </div>
        <LiveRegion message={bulkMessage || filterMessage} />
      </div>

      {listed.length === 0 ? (
        <div className="p-4 text-sm text-muted">
          <p>No items match. Nothing has been unticked: hidden rows keep their ticks.</p>
          <Button
            variant="secondary"
            size="sm"
            className="mt-2"
            onClick={() => {
              // This button goes with the message, so focus needs a new home.
              search.current?.focus();
              setQuery('');
              setKind('all');
              setBulkMessage(`Showing all ${rows(groups.length)}.`);
            }}
          >
            Show everything
          </Button>
        </div>
      ) : (
        <ul aria-labelledby="items-heading" className="divide-y divide-line">
          {listed.map((group) => (
            <ReviewRow
              key={group.key}
              group={group}
              state={groupState(group, doc.path, userSelections)}
              isDeidentify={isDeidentify}
              isPaste={isPaste}
              leftOut={leftOutByDefault(group, doc.matches, isDeidentify ? 'deidentify' : 'redact')}
              stillRemoved={still.get(group.key)?.whole}
              removedBy={quotedList(still.get(group.key)?.by.map((g) => g.text) ?? [])}
              removedByCount={still.get(group.key)?.by.length ?? 0}
              onToggle={toggle}
              onUntickOthers={untickOthers}
            />
          ))}
        </ul>
      )}
    </Card>
  );
}
