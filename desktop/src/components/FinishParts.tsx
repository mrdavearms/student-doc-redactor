/** Pieces the three completion screens share. */
import { useId, useState, type ReactNode } from 'react';
import { ChevronDown, ChevronUp, FileText, FolderOpen, Lock, RotateCcw } from 'lucide-react';
import { useOpenFolder } from '../lib/finishOpenFolder';
import type { Verdict } from '../lib/finishVerdict';
import { Alert, Button, Card } from './ui';
import HelpTip from './HelpTip';

export function VerdictLine({ verdict }: { verdict: Verdict }) {
  return (
    <Alert tone={verdict.tone} title={verdict.title} data-testid="verdict" className="text-base">
      {verdict.detail && <p className="break-words">{verdict.detail}</p>}
    </Alert>
  );
}

export interface ShareItem {
  id: string;
  /** `private` is the neutral lock notice for the name key. */
  level: 'danger' | 'warning' | 'private' | 'info';
  title: string;
  children?: ReactNode;
}

const ORDER = { danger: 0, warning: 1, private: 2, info: 3 } as const;

/** One list, most serious first. */
export function BeforeYouShare({ items }: { items: ShareItem[] }) {
  const headingId = useId();
  if (items.length === 0) return null;
  const sorted = [...items].sort((a, b) => ORDER[a.level] - ORDER[b.level]);
  return (
    <section aria-labelledby={headingId}>
      <h2 id={headingId} className="mb-2 text-lg font-semibold text-ink">Before you share</h2>
      <ul className="space-y-2">
        {sorted.map((item) => (
          <li key={item.id} data-level={item.level}>
            {item.level === 'private' ? (
              <div className="flex gap-3 rounded-card border border-control-line bg-surface px-4 py-3 text-sm text-ink">
                <Lock size={20} aria-hidden="true" className="mt-0.5 shrink-0" />
                <div className="min-w-0 flex-1">
                  <p className="font-semibold">{item.title}</p>
                  {item.children}
                </div>
              </div>
            ) : (
              <Alert tone={item.level} title={item.title} role="group">
                <div className="break-words">{item.children}</div>
              </Alert>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function OutputActions({ folder, label, restartLabel, onRestart }: {
  folder: string; label: string; restartLabel: string; onRestart: () => void;
}) {
  const { open, problem } = useOpenFolder();
  return (
    <Card as="section" aria-label={label}>
      <p className="text-sm font-semibold text-ink">{label}</p>
      <p className="mt-1 break-all font-mono text-sm text-muted">{folder}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button onClick={() => open(folder)}>
          <FolderOpen size={16} aria-hidden="true" /> Open folder
        </Button>
        <Button variant="secondary" onClick={onRestart}>
          <RotateCcw size={16} aria-hidden="true" /> {restartLabel}
        </Button>
      </div>
      {problem && <Alert tone="danger" className="mt-3">{problem}</Alert>}
    </Card>
  );
}

export function LogPanel({ title, help, content }: { title: string; help: string; content: string }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  return (
    <Card as="section" className="p-0">
      <div className="flex items-center gap-2 pr-3">
        <h2 className="flex-1">
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            aria-controls={open ? panelId : undefined}
            className="flex w-full items-center gap-2 rounded-card px-5 py-3 text-left text-base font-semibold text-ink hover:bg-paper"
          >
            <FileText size={16} aria-hidden="true" className="text-muted" />
            <span className="flex-1">{title}</span>
            {open ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
          </button>
        </h2>
        <HelpTip text={help} />
      </div>
      {open && (
        <pre
          id={panelId}
          tabIndex={0}
          aria-label={title}
          className="mx-5 mb-4 max-h-64 overflow-auto whitespace-pre-wrap rounded-control bg-paper p-4 font-mono text-xs text-ink"
        >
          {content}
        </pre>
      )}
    </Card>
  );
}
