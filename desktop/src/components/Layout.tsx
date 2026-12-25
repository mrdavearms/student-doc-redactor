import { useEffect, useLayoutEffect, useRef } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import Sidebar from './Sidebar';
import { Button, LiveRegion, Progress } from './ui';
import { useStore } from '../store';
import type { UpdateState } from '../hooks/useUpdater';

const pageVariants = {
  initial: { opacity: 0, y: 8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -8 },
};

interface LayoutProps {
  children: React.ReactNode;
  updateState: UpdateState;
  onCheckForUpdates: () => void;
}

export default function Layout({ children, updateState, onCheckForUpdates }: LayoutProps) {
  const currentScreen = useStore((s) => s.currentScreen);
  const loading = useStore((s) => s.loading);
  const loadingMessage = useStore((s) => s.loadingMessage);
  const mainRef = useRef<HTMLElement>(null);

  // A new screen starts at the top, not wherever the last one was left.
  useLayoutEffect(() => {
    if (mainRef.current) mainRef.current.scrollTop = 0;
  }, [currentScreen]);

  const navigateTo = useStore((s) => s.navigateTo);
  const setLoading = useStore((s) => s.setLoading);
  const coverRef = useRef<HTMLDivElement>(null);
  // Preparing and scanning stop when their screen closes, so they can be left.
  // Anything else covered here has to finish.
  const canCancel = currentScreen === 'conversion_status' || currentScreen === 'text_scan';

  // The page goes inert under the cover, which would drop keyboard focus.
  // Hold it on the cover, then give it back if the same control is still there.
  useEffect(() => {
    if (!loading) return;
    const before = document.activeElement;
    coverRef.current?.focus({ preventScroll: true });
    return () => {
      if (before instanceof HTMLElement && before !== document.body && before.isConnected) {
        requestAnimationFrame(() => {
          const lost = !document.activeElement || document.activeElement === document.body
            || !document.activeElement.isConnected;
          if (lost && before.isConnected) before.focus({ preventScroll: true });
        });
      }
    };
  }, [loading]);

  // Moved by hand, not by the link's hash: the page stays at the same URL.
  const skipToMain = (e: React.MouseEvent) => {
    e.preventDefault();
    mainRef.current?.focus();
  };

  return (
    <div className="flex h-full">
      <a
        href="#main-content"
        onClick={skipToMain}
        className="no-drag sr-only rounded-control focus:not-sr-only focus:fixed focus:left-[17rem] focus:top-3 focus:z-[70] focus:border focus:border-control-line focus:bg-surface focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-accent"
      >
        Skip to main content
      </a>

      <Sidebar updateState={updateState} onCheckForUpdates={onCheckForUpdates} />

      <main
        id="main-content"
        ref={mainRef}
        tabIndex={-1}
        className="relative flex-1 overflow-y-auto focus:outline-none"
      >
        {/* Loading overlay */}
        <AnimatePresence>
          {loading && (
            // Fixed to the window, not to the page: a long page scrolls, and a
            // cover that scrolled with it left the buttons below it bare.
            <motion.div
              ref={coverRef}
              tabIndex={-1}
              data-testid="busy-cover"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-y-0 left-64 right-0 z-50 flex items-center justify-center bg-paper/90 focus:outline-none"
            >
              <div className="w-full max-w-xs px-6 text-center">
                <Progress label={loadingMessage || 'Working'} />
                {canCancel && (
                  <Button variant="secondary" size="sm" className="mt-4" onClick={() => {
                    navigateTo('folder_selection');
                    setLoading(false);
                  }}>
                    Cancel and go back
                  </Button>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Page content with animated transitions. Nothing in it can be
            reached, by mouse, keyboard or screen reader, while covered. */}
        <div inert={loading} aria-hidden={loading || undefined}>
        <AnimatePresence mode="wait">
          <motion.div
            key={currentScreen}
            variants={pageVariants}
            initial="initial"
            animate="animate"
            exit="exit"
            transition={{ duration: 0.18, ease: 'easeOut' }}
            className="mx-auto max-w-4xl p-8"
          >
            {children}
          </motion.div>
        </AnimatePresence>
        </div>

        <LiveRegion message={loading ? loadingMessage : ''} />
      </main>
    </div>
  );
}
