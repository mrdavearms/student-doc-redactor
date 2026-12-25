import { useCallback, useDeferredValue, useMemo, useState } from 'react';
import { Button, Card, Field, LiveRegion, TextInput } from '../ui';
import { SelectInput } from './SelectInput';
import { ReviewRow } from './ReviewRow';
import { useStore } from '../../store';
import {
  KIND_LABELS, filterGroups, groupSelectionKeys, groupState, kindCounts, leftOutByDefault,
  type ReviewGroup, type ReviewKind,
} from '../../lib/reviewGroups';
import type { DocumentPII } from '../../types';

const rows = (n: number) => `${n} ${n === 1 ? 'row' : 'rows'}`;

/** The tick list for one document: search, filter, bulk actions, rows. */
export function ReviewItems({ doc, groups }: { doc: DocumentPII; groups: ReviewGroup[] }) {
  const userSelections = useStore((s) => s.userSelections);
  const setSelections = useStore((s) => s.setSelections);
  const isDeidentify = useStore((s) => s.workflowMode === 'deidentify');
  const isPaste = useStore((s) => s.inputMode === 'paste');

  const [query, setQuery] = useState('');
  const [kind, setKind] = useState<ReviewKind | 'all'>('all');
  const [bulkMessage, setBulkMessage] = useState('');

  const kinds = useMemo(() => kindCounts(groups), [groups]);
  const shown = useMemo(() => filterGroups(groups, query, kind), [groups, query, kind]);
  // Typing stays responsive in a long list; the rows catch up a moment later.
  const listed = useDeferredValue(shown);
  const filtering = query.trim() !== '' || kind !== 'all';

  const toTick = shown.filter((g) => groupState(g, doc.path, userSelections) !== 'all');
  const toUntick = shown.filter((g) => groupState(g, doc.path, userSelections) !== 'none');

  const toggle = useCallback((group: ReviewGroup, selected: boolean) => {
    setBulkMessage('');
    setSelections(groupSelectionKeys([group], doc.path), selected);
  }, [doc.path, setSelections]);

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
            onClick={() => { setQuery(''); setKind('all'); }}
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
              onToggle={toggle}
            />
          ))}
        </ul>
      )}
    </Card>
  );
}
