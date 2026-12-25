import { useLayoutEffect, useRef } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import Sidebar from './Sidebar';
import { LiveRegion, Progress } from './ui';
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
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="absolute inset-0 z-50 flex items-center justify-center bg-paper/90"
            >
              <div className="w-full max-w-xs px-6 text-center">
                <Progress label={loadingMessage || 'Working'} />
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Page content with animated transitions */}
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

        <LiveRegion message={loading ? loadingMessage : ''} />
      </main>
    </div>
  );
}
