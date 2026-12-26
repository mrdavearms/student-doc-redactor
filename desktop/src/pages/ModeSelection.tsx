import { ArrowLeft, ArrowRight, Bot, ShieldCheck } from 'lucide-react';
import { useStore } from '../store';
import { detectionIsCurrent } from '../lib/runSource';
import { Alert, Button, PageHeader, RedactionBar, cn } from '../components/ui';
import type { WorkflowMode } from '../types';

const OPTIONS: {
  mode: WorkflowMode;
  title: string;
  blurb: string;
  detail: string;
  after: React.ReactNode;
  icon: React.ReactNode;
}[] = [
  {
    mode: 'redact',
    title: 'Redact documents',
    blurb: 'Black out personal information.',
    detail:
      'You get PDFs to share or keep on file. Names, contact details and other personal information are covered with solid black boxes and removed from the file underneath.',
    after: (
      <>
        <RedactionBar className="w-20" />
        <span className="sr-only">(blacked out)</span> is in Year 3.
      </>
    ),
    icon: <ShieldCheck size={24} aria-hidden="true" />,
  },
  {
    mode: 'deidentify',
    title: 'De-identify for AI',
    blurb: 'Replace personal information with labels.',
    detail:
      'You get plain text to paste into an AI tool. Each person becomes a label, and a private key file is saved with your originals so you can turn the labels back into names.',
    after: '[Student] is in Year 3.',
    icon: <Bot size={24} aria-hidden="true" />,
  },
];

export default function ModeSelection() {
  const workflowMode = useStore((s) => s.workflowMode);
  const setWorkflowMode = useStore((s) => s.setWorkflowMode);
  const navigateTo = useStore((s) => s.navigateTo);
  // Reached via the sidebar's "change" link mid-wizard? Offer a way back, so
  // peeking at the other option isn't a one-way trip through the whole flow.
  // Only while the findings still belong to the source and names chosen now:
  // this skips the search, so a corrected name would never be looked for.
  const canGoBack = useStore(detectionIsCurrent);

  const choose = (mode: WorkflowMode) => {
    setWorkflowMode(mode);
    navigateTo('folder_selection');
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="What would you like to do?"
        lead="Both choices work on the same documents and find the same personal information. They differ only in what you get at the end."
      />

      <div className="grid gap-4 min-[860px]:grid-cols-2">
        {OPTIONS.map((option) => (
          <button
            key={option.mode}
            type="button"
            onClick={() => choose(option.mode)}
            aria-labelledby={`${option.mode}-title`}
            aria-describedby={`${option.mode}-about`}
            className={cn(
              'btn-press group flex flex-col gap-3 rounded-card border bg-surface p-5 text-left hover:border-accent',
              canGoBack && workflowMode === option.mode ? 'border-accent' : 'border-control-line',
            )}
          >
            <span className="flex items-center gap-2.5">
              <span className="text-accent">{option.icon}</span>
              <span id={`${option.mode}-title`} className="font-serif text-lg font-semibold text-ink">
                {option.title}
              </span>
            </span>

            <span id={`${option.mode}-about`} className="flex flex-1 flex-col gap-3">
              {canGoBack && workflowMode === option.mode && (
                <span className="text-sm text-muted">Your current choice</span>
              )}
              <span className="text-sm font-semibold text-ink">{option.blurb}</span>
              <span className="flex-1 text-sm text-muted">{option.detail}</span>
              {/* Two lines on purpose: on one line it wraps mid-sentence at
                  any width short of full screen. */}
              <span className="block rounded-control bg-paper px-3 py-2 font-mono text-xs text-muted">
                <span className="block">Billy Bob is in Year 3.</span>
                <span className="block text-ink">
                  <span aria-hidden="true">→ </span>
                  <span className="sr-only">becomes </span>
                  {option.after}
                </span>
              </span>
            </span>

            <span className="flex items-center gap-1.5 text-sm font-semibold text-accent">
              Choose this
              <ArrowRight
                size={16}
                aria-hidden="true"
                className="transition-transform group-hover:translate-x-0.5"
              />
            </span>
          </button>
        ))}
      </div>

      <Alert tone="info">
        Either way, everything happens on this computer. Nothing is uploaded, and
        your original files are never changed.
      </Alert>

      <Button variant="quiet" onClick={() => navigateTo('restore_names')}>
        Put names back into an AI answer
      </Button>

      {canGoBack && (
        <Button variant="quiet" onClick={() => navigateTo('document_review')}>
          <ArrowLeft size={16} aria-hidden="true" /> Never mind, go back
        </Button>
      )}
    </div>
  );
}
