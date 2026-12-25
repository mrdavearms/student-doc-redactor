import { motion, AnimatePresence } from 'framer-motion';
import { Download, CheckCircle, AlertTriangle } from 'lucide-react';
import { useStore } from '../store';
import type { UpdateState } from '../hooks/useUpdater';
import { Button } from './ui';

interface UpdateBannerProps {
  updateState: UpdateState;
  onRestart: () => void;
  onDismiss: () => void;
  onDownloadLatest: () => void;
}

export default function UpdateBanner({ updateState, onRestart, onDismiss, onDownloadLatest }: UpdateBannerProps) {
  // Restarting mid-run would abort the redaction and can leave the backend
  // holding its port as the new copy starts (see CLAUDE.md rule 55).
  const isProcessing = useStore((s) => s.isProcessing);
  const { status } = updateState;
  const visible =
    status === 'available' ||
    status === 'downloading' ||
    status === 'ready' ||
    status === 'up-to-date' ||
    status === 'error';

  // Green is kept for verified results, so an update uses neutral and amber only.
  const tone =
    status === 'error'
      ? 'border-warning bg-warning-tint'
      : status === 'up-to-date'
        ? 'border-line bg-surface'
        : 'border-accent bg-surface';

  return (
    <AnimatePresence>
      {visible && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.2 }}
          className={`mb-4 flex items-center justify-between gap-4 rounded-card border px-4 py-3 ${tone}`}
        >
          <div className="flex min-w-0 items-center gap-3">
            {(status === 'available' || status === 'downloading') && (
              <Download size={20} aria-hidden="true" className="shrink-0 text-accent" />
            )}
            {(status === 'ready' || status === 'up-to-date') && (
              <CheckCircle size={20} aria-hidden="true" className="shrink-0 text-accent" />
            )}
            {status === 'error' && (
              <AlertTriangle size={20} aria-hidden="true" className="shrink-0 text-warning" />
            )}

            {/* A download's percentage is not announced each time it moves. */}
            <span
              role={status === 'downloading' ? undefined : 'status'}
              className={`text-sm text-ink ${status === 'up-to-date' ? '' : 'font-semibold'}`}
            >
              {updateState.status === 'available' &&
                `A new version${updateState.version ? ` (v${updateState.version})` : ''} is available.`}
              {updateState.status === 'downloading' &&
                `Downloading update${updateState.version ? ` v${updateState.version}` : ''}…${
                  updateState.percent > 0 ? ` ${updateState.percent}%` : ''
                }`}
              {updateState.status === 'ready' &&
                `Update ready${updateState.version ? ` — v${updateState.version}` : ''}. Restart the app to install it.`}
              {updateState.status === 'up-to-date' && "You're up to date."}
              {updateState.status === 'error' && updateState.message}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {status === 'ready' && (
              <Button
                size="sm"
                onClick={onRestart}
                disabled={isProcessing}
                title={isProcessing ? 'Finish the documents you’re working on first.' : undefined}
              >
                Restart &amp; install
              </Button>
            )}
            {(status === 'available' || status === 'error') && (
              <Button size="sm" onClick={onDownloadLatest}>
                Download
              </Button>
            )}
            {(status === 'ready' || status === 'available' || status === 'error') && (
              <Button variant="quiet" size="sm" onClick={onDismiss}>
                {status === 'ready' ? 'Later' : 'Dismiss'}
              </Button>
            )}
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
