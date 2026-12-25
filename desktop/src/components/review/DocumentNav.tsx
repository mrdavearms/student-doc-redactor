import { Check } from 'lucide-react';
import { Badge, Button, Card, cn } from '../ui';
import { groupMatches } from '../../lib/reviewGroups';
import { checkBadge } from '../../lib/reviewStatus';
import type { DocumentPII } from '../../types';

interface DocumentNavProps {
  documents: DocumentPII[];
  current: number;
  reviewed: string[];
  disabled: boolean;
  onSelect: (index: number) => void;
  /** Leaves the review from here. Absent on the last document. */
  skip?: { label: string; onClick: () => void };
}

/** Every document in the run with its status, including those with no items. */
export function DocumentNav({ documents, current, reviewed, disabled, onSelect, skip }: DocumentNavProps) {
  const done = documents.filter((d) => reviewed.includes(d.path)).length;
  return (
    <Card className="p-4">
      <nav aria-labelledby="documents-heading">
        <h2 id="documents-heading" className="text-base font-semibold text-ink">
          Documents <span className="font-normal text-muted">({done} of {documents.length} reviewed)</span>
        </h2>
        <ol className="mt-2 max-h-56 space-y-1 overflow-y-auto p-1">
          {documents.map((doc, i) => {
            const items = groupMatches(doc.matches).length;
            const warning = checkBadge(doc);
            return (
              <li key={doc.path}>
                <button
                  type="button"
                  disabled={disabled}
                  aria-current={i === current ? 'true' : undefined}
                  onClick={() => onSelect(i)}
                  className={cn(
                    'flex w-full flex-wrap items-center gap-x-3 gap-y-1 rounded-control border px-3 py-2 text-left text-sm text-ink',
                    i === current ? 'border-accent bg-primary-50 font-semibold' : 'border-transparent hover:bg-paper',
                  )}
                >
                  <span className="min-w-0 flex-1 basis-48 break-words">{doc.filename}</span>
                  <span className="flex flex-wrap items-center gap-1.5">
                    <Badge>{items === 0 ? 'Nothing found' : `${items} ${items === 1 ? 'item' : 'items'}`}</Badge>
                    {warning && <Badge tone="warning">{warning}</Badge>}
                    {reviewed.includes(doc.path) && (
                      <Badge tone="info" icon={<Check size={12} />}>Reviewed</Badge>
                    )}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>
      {skip && (
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line pt-3">
          <Button variant="secondary" size="sm" disabled={disabled} onClick={skip.onClick}>{skip.label}</Button>
          <p className="min-w-0 flex-1 basis-60 text-sm text-muted">
            The current ticks are kept as they are, including in documents you have not opened.
          </p>
        </div>
      )}
    </Card>
  );
}
