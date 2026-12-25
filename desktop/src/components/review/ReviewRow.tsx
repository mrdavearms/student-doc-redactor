import { memo, useId, useRef, useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { Badge, Button, Checkbox } from '../ui';
import { splitContext } from '../../lib/context';
import { detectedLines, exactCaseExample, onLines, pagesPhrase, type GroupState, type ReviewGroup, type ReviewPlace } from '../../lib/reviewGroups';

interface ReviewRowProps {
  group: ReviewGroup;
  state: GroupState;
  isDeidentify: boolean;
  /** Pasted text has no pages. */
  isPaste: boolean;
  leftOut: boolean;
  /** Unticked, but removed because of other rows: all of it, or only part. */
  stillRemoved?: boolean;
  /** Those rows, ready to read: “Mei” and “Li”. */
  removedBy: string;
  removedByCount: number;
  onToggle: (group: ReviewGroup, selected: boolean) => void;
  onUntickOthers: (group: ReviewGroup) => void;
}

function Snippet({ place }: { place: ReviewPlace }) {
  return (
    <span className="break-words text-ink">
      {splitContext(place.context, place.text).map((seg, i) => (seg.matched
        ? <mark key={i} className="rounded-sm bg-highlight px-0.5 text-ink">{seg.text}</mark>
        : <span key={i}>{seg.text}</span>))}
    </span>
  );
}

function whereItIs(place: ReviewPlace, isPaste: boolean): string {
  if (place.manual) return 'Added by you: ';
  return isPaste ? `Line ${place.line}: ` : `Page ${place.page}, line ${place.line}: `;
}

// Memoised: ticking one row in a list of thousands must not redraw the rest.
export const ReviewRow = memo(function ReviewRow({
  group, state, isDeidentify, isPaste, leftOut, stillRemoved, removedBy, removedByCount, onToggle, onUntickOthers,
}: ReviewRowProps) {
  const [open, setOpen] = useState(false);
  const placesId = useId();
  const box = useRef<HTMLInputElement>(null);

  const detected = detectedLines(group);
  const count = detected.length;
  const where = count === 0
    ? 'everywhere it appears'
    : `${onLines(count)}${isPaste ? '' : `, ${pagesPhrase(group.pages)}`}`;

  return (
    // content-visibility lets the browser skip rows that are off screen, so a
    // list of thousands stays quick with every row still in the page.
    <li className="px-4 py-3 [contain-intrinsic-size:auto_6rem] [content-visibility:auto]">
      <Checkbox
        checked={state === 'all'}
        ref={(el) => { box.current = el; if (el) el.indeterminate = state === 'mixed'; }}
        onChange={() => onToggle(group, state !== 'all')}
        label={(
          <>
            <span className="break-words text-base font-semibold">{group.text}</span>
            {' '}
            <span className="ml-1 text-muted">{where}</span>
          </>
        )}
        description={(
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
            <span>{group.categories.join('; ')}</span>
            {group.alsoWritten.length > 0 && <span>Also written {group.alsoWritten.join(', ')}</span>}
            {group.confidence !== 'high' && (
              <Badge tone="warning">{group.confidence === 'medium' ? 'likely, worth checking' : 'less sure, please check'}</Badge>
            )}
            {isDeidentify && leftOut && <Badge>left out by default, tick to remove</Badge>}
            {group.commonWord && (group.manual
              ? <span>Removed only where it has a capital letter</span>
              : <Badge tone="info">common word, matched only when capitalised</Badge>)}
            {exactCaseExample(group.text) && (group.manual
              ? <span>Matched exactly as typed: {exactCaseExample(group.text)}</span>
              : <Badge tone="info">two letters, matched exactly as written</Badge>)}
            {state === 'mixed' && (
              <span className="basis-full font-semibold text-warning">
                Ticked in some places only. It will still be removed everywhere unless you untick it.
              </span>
            )}
            {removedByCount > 0 && (
              <span className="basis-full font-semibold text-warning">
                {stillRemoved ? 'Still' : 'Part of this is still'} {isDeidentify ? 'replaced' : 'removed'}, because{' '}
                {removedBy} {removedByCount === 1 ? 'is' : 'are'} ticked.
              </span>
            )}
          </span>
        )}
      />
      {removedByCount > 0 && (
        <Button
          variant="secondary"
          size="sm"
          className="ml-9 mt-1.5"
          onClick={() => { box.current?.focus(); onUntickOthers(group); }}
        >
          Untick {removedByCount === 1 ? 'that' : 'those'} too <span className="sr-only">({removedBy})</span>
        </Button>
      )}
      {count > 0 && (
        <div className="ml-9 mt-1.5 text-sm">
          {!open && (
            <p>
              <span className="text-muted">{whereItIs(detected[0], isPaste)}</span>
              <Snippet place={detected[0]} />
            </p>
          )}
          {count > 1 && (
            <>
              <Button
                variant="quiet"
                size="sm"
                className="-ml-3"
                aria-expanded={open}
                aria-controls={open ? placesId : undefined}
                onClick={() => setOpen((v) => !v)}
              >
                {open ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronRight size={16} aria-hidden="true" />}
                <span>
                  {open ? 'Hide lines' : `Show all ${count} lines`}{' '}
                  <span className="sr-only">for {group.text}</span>
                </span>
              </Button>
              {open && (
                <ul id={placesId} className="mt-1 space-y-1.5 border-l-2 border-line pl-3">
                  {detected.map((place, i) => (
                    <li key={i}>
                      <span className="text-muted">{whereItIs(place, isPaste)}</span>
                      <Snippet place={place} />
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      )}
    </li>
  );
});
