import { useEffect, useState } from 'react';
import { api } from '../api';
import type { RunProgress } from '../types';
import { LiveRegion, PageHeader, Progress } from './ui';

interface RedactionProgressProps {
  isDeidentify?: boolean;
  totalDocuments: number;
}

const POLL_MS = 1000;

const PHASE_WORDS: Record<RunProgress['phase'], string> = {
  idle: 'Waiting for the run to start…',
  starting: 'Getting ready…',
  redacting: 'Blacking out…',
  deidentifying: 'Replacing names…',
  checking: 'Checking nothing was missed…',
};

/**
 * Shows what the engine reports about the run and nothing else: no timer-based
 * percentages, and an indeterminate bar whenever the amount done is not known.
 */
export default function RedactionProgress({ totalDocuments, isDeidentify = false }: RedactionProgressProps) {
  const [report, setReport] = useState<RunProgress | null>(null);
  const [unreadable, setUnreadable] = useState(false);

  useEffect(() => {
    let stopped = false;
    let seenRunning = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await api.getRunProgress();
        if (stopped) return;
        setUnreadable(false);
        // Finished: keep the last real figures on screen and stop asking.
        if (seenRunning && !next.running) return;
        if (next.running) {
          seenRunning = true;
          setReport(next);
        }
      } catch {
        if (stopped) return;
        setUnreadable(true);
      }
      timer = setTimeout(poll, POLL_MS);
    };
    poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);

  const count = report?.document_count || totalDocuments;
  const index = report?.document_index ?? 0;
  const documentLine = index > 0 ? `Document ${index} of ${count}` : `${count} document${count === 1 ? '' : 's'} to do`;
  const phase = PHASE_WORDS[report?.phase ?? 'starting'];
  const { page, page_count: pageCount } = report ?? {};
  const pageKnown = Boolean(page && pageCount);

  return (
    <div className="w-full max-w-md">
      <PageHeader
        title={isDeidentify ? 'Replacing names' : 'Blacking out'}
        lead="Please keep the app open until this finishes."
      />
      <div className="space-y-4">
        <p className="text-base font-semibold text-ink">{phase}</p>
        <Progress
          label={documentLine}
          // Documents finished, not the one being worked on.
          value={index > 1 ? index - 1 : undefined}
          max={count}
        />
        {pageKnown && (
          <Progress label={`Page ${page} of ${pageCount}`} value={page as number} max={pageCount as number} />
        )}
        {unreadable && (
          <p className="text-sm text-warning">The app can't read the progress at the moment.</p>
        )}
      </div>
      <LiveRegion message={`${documentLine}. ${phase}`} />
    </div>
  );
}
