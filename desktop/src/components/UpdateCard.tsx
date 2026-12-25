import { motion } from 'framer-motion';
import { Download, CheckCircle, AlertTriangle, RefreshCw } from 'lucide-react';
import { useStore } from '../store';
import type { UpdateState } from '../hooks/useUpdater';
import { Button, Progress } from './ui';

interface UpdateCardProps {
  updateState: UpdateState;
  onRestart: () => void;
  onDismiss: () => void;
  onDownloadLatest: () => void;
}

/**
 * The prominent update panel on the home screen.
 *
 * The thin banner was easy to scroll past, so people stayed several versions
 * behind without realising. This is deliberately large and sits above the
 * pathway choice — the first thing on the first screen.
 *
 * Only ACTIONABLE states appear here. "You're up to date" is left to the
 * banner: making that loud would train people to ignore this spot.
 */
export default function UpdateCard({
  updateState,
  onRestart,
  onDismiss,
  onDownloadLatest,
}: UpdateCardProps) {
  // Restarting mid-run would abort the redaction and can leave the backend
  // holding its port as the new copy starts (see CLAUDE.md rule 55).
  const isProcessing = useStore((s) => s.isProcessing);

  const { status } = updateState;
  if (status !== 'available' && status !== 'downloading' && status !== 'ready' && status !== 'error') {
    return null;
  }

  // Green is kept for verified results, so an update uses neutral and amber only.
  const isError = status === 'error';
  const tone = isError ? 'border-warning bg-warning-tint' : 'border-accent bg-surface';
  const iconTone = isError ? 'text-warning' : 'text-accent';

  const version = 'version' in updateState && updateState.version ? updateState.version : null;

  const heading =
    status === 'ready'
      ? `Version ${version ?? ''} is ready to install`.replace('  ', ' ')
      : status === 'downloading'
      ? `Getting version ${version ?? ''} ready…`.replace('  ', ' ')
      : status === 'available'
      ? `A new version${version ? ` (${version})` : ''} is available`
      : 'Update couldn’t be installed';

  const detail =
    status === 'ready'
      ? 'The update is downloaded. Restarting takes a few seconds and reopens the app for you.'
      : status === 'downloading'
      ? 'You can keep working — we’ll let you know the moment it’s ready to install.'
      : status === 'available'
      ? 'Keeping up to date means the latest detection improvements and fixes.'
      : updateState.message;

  return (
    <motion.div
      initial={{ opacity: 0, y: -10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25 }}
      className={`mb-6 rounded-card border-2 px-6 py-5 ${tone}`}
    >
      <div className="flex items-start gap-4">
        <div className={`mt-0.5 shrink-0 ${iconTone}`} aria-hidden="true">
          {status === 'ready' && <CheckCircle size={24} />}
          {status === 'downloading' && <RefreshCw size={24} className="animate-spin" />}
          {status === 'available' && <Download size={24} />}
          {status === 'error' && <AlertTriangle size={24} />}
        </div>

        <div className="min-w-0 flex-1">
          <div role="status">
            <h2 className="font-serif text-lg font-semibold text-ink">{heading}</h2>
            <p className="mt-1 text-sm text-ink">{detail}</p>
          </div>

          {status === 'downloading' && (
            <div className="mt-3">
              <Progress label="Downloading the update" value={updateState.percent} hideLabel />
              <p className="mt-1.5 text-xs text-muted">{updateState.percent}% complete</p>
            </div>
          )}

          <div className="mt-4 flex flex-wrap items-center gap-3">
            {status === 'ready' && (
              <>
                <Button onClick={onRestart} disabled={isProcessing}>
                  Restart &amp; install now
                </Button>
                <Button variant="quiet" onClick={onDismiss}>
                  Not now
                </Button>
                {isProcessing && (
                  <span className="text-xs text-muted">
                    Finish the documents you’re working on first.
                  </span>
                )}
              </>
            )}

            {(status === 'available' || status === 'error') && (
              <>
                <Button onClick={onDownloadLatest}>Download the update</Button>
                <Button variant="quiet" onClick={onDismiss}>
                  Not now
                </Button>
              </>
            )}
          </div>
        </div>
      </div>
    </motion.div>
  );
}
