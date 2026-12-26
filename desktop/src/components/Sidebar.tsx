import { motion } from 'framer-motion';
import { ArrowLeft, Check, FolderOpen, RefreshCw, Search, ShieldCheck, FileCheck2, ExternalLink, Info, BookOpen, Bot, UserRound } from 'lucide-react';
import { useState, useEffect } from 'react';
import { useStore } from '../store';
import { screensFor, type Screen } from '../types';
import AboutModal from './AboutModal';
import Walkthrough from './Walkthrough';
import { RedactionBar } from './ui';
import { WALKTHROUGH_STORAGE_KEY } from '../lib/walkthrough';
import type { UpdateState } from '../hooks/useUpdater';

// On macOS the window uses titleBarStyle 'hiddenInset': there is no native
// title bar, so the logo block is the only thing the user can drag the window
// by, and it has to clear the traffic lights drawn over its top-left corner.
// Windows keeps its native title bar, so it needs neither.
const IS_MAC = window.electronAPI?.platform === 'darwin';

const ICONS: Record<Screen, React.ReactNode> = {
  setup: <RefreshCw size={18} />,
  mode_selection: <ShieldCheck size={18} />,
  folder_selection: <FolderOpen size={18} />,
  conversion_status: <RefreshCw size={18} />,
  text_scan: <Search size={18} />,
  document_review: <Search size={18} />,
  people_review: <UserRound size={18} />,
  no_pii_found: <Search size={18} />,
  final_confirmation: <ShieldCheck size={18} />,
  completion: <FileCheck2 size={18} />,
  restore_names: <UserRound size={18} />,
};

const FOOTER_LINK =
  'flex min-h-6 items-center gap-1.5 rounded-control text-xs text-navy-muted hover:text-white hover:underline';

interface SidebarProps {
  updateState: UpdateState;
  onCheckForUpdates: () => void;
}

export default function Sidebar({ updateState, onCheckForUpdates }: SidebarProps) {
  const currentScreen = useStore((s) => s.currentScreen);
  const workflowMode = useStore((s) => s.workflowMode);
  const inputMode = useStore((s) => s.inputMode);
  const navigateTo = useStore((s) => s.navigateTo);
  const isProcessing = useStore((s) => s.isProcessing);
  const effectiveScreen: Screen = currentScreen === 'no_pii_found' ? 'document_review' : currentScreen;
  // De-identify has an extra step, and paste swaps in a scan step, so the
  // ladder is built per pathway + input.
  const steps = screensFor(workflowMode, inputMode);
  // -1 for screens outside the ladder (setup, mode_selection) — every step then
  // reads as "future", which is correct: none of them has been done yet.
  const currentIdx = steps.findIndex((s) => s.key === effectiveScreen);
  const isDeidentify = workflowMode === 'deidentify';
  // The chosen pathway is easy to forget once you're three steps in, and the
  // two produce very different files — so keep it visible and changeable.
  const showModeBadge = !['mode_selection', 'setup', 'restore_names'].includes(currentScreen);
  const [aboutOpen, setAboutOpen] = useState(false);
  // First-run check: show walkthrough on initial mount only (Sidebar never remounts)
  const [walkthroughOpen, setWalkthroughOpen] = useState(
    () => !localStorage.getItem(WALKTHROUGH_STORAGE_KEY),
  );
  const [appVersion, setAppVersion] = useState('');

  useEffect(() => {
    window.electronAPI?.getAppVersion().then(setAppVersion).catch(() => {});
  }, []);

  return (
    <aside className="on-navy flex h-full w-64 shrink-0 flex-col bg-navy text-white">
      {/* Logo / Title */}
      <div className={`shrink-0 border-b border-white/15 px-6 pb-3 ${IS_MAC ? 'pt-10 drag-region' : 'pt-6'}`}>
        <p className="font-serif text-lg font-bold">Redaction Tool</p>
        {/* A line of text, blacked out. */}
        <div className="my-1 flex gap-1" aria-hidden="true">
          <RedactionBar className="h-2 w-14" />
          <RedactionBar className="h-2 w-6" />
          <RedactionBar className="h-2 w-10" />
        </div>
        <p className="text-xs text-navy-muted">Protect student privacy</p>
      </div>

      {/* Chosen pathway */}
      {showModeBadge && (
        <div className="shrink-0 px-4 pt-2">
          <div className="flex items-center gap-2 rounded-control border border-white/20 px-3 py-1.5">
            <span className="text-navy-muted" aria-hidden="true">
              {isDeidentify ? <Bot size={14} /> : <ShieldCheck size={14} />}
            </span>
            <span className="flex-1 text-xs leading-tight text-white">
              {isDeidentify ? 'De-identify for AI' : 'Redact documents'}
            </span>
            {!isProcessing && (
              <button
                type="button"
                onClick={() => navigateTo('mode_selection')}
                className="min-h-6 min-w-6 rounded-control px-1 text-xs text-navy-muted underline hover:text-white"
              >
                change
              </button>
            )}
          </div>
        </div>
      )}

      {/* Putting names back is not part of a run, so the steps mean nothing. */}
      {currentScreen === 'restore_names' ? (
        <nav aria-label="Where you are" className="min-h-0 flex-1 overflow-y-auto px-4 pb-1 pt-2">
          <ul>
            <li
              aria-current="page"
              className="flex items-center gap-3 rounded-control bg-white/12 px-3 py-2 text-sm font-semibold text-white"
            >
              <span aria-hidden="true">{ICONS.restore_names}</span>
              Put names back
            </li>
          </ul>
          <button
            type="button"
            onClick={() => navigateTo('mode_selection')}
            className={`${FOOTER_LINK} mt-2 px-3`}
          >
            <ArrowLeft size={12} aria-hidden="true" />
            Back to start
          </button>
        </nav>
      ) : (
      /* Steps. The only part of the sidebar that scrolls: on a short window
          (minHeight is 600, and a 1366x768 laptop at 125% gives ~614) the
          footer must stay reachable, so the ladder gives way instead. */
      <nav aria-label="Progress" className="min-h-0 flex-1 overflow-y-auto px-4 pb-1 pt-2">
        <ol className="space-y-0.5">
          {steps.map((screen, idx) => {
            const isActive = screen.key === effectiveScreen;
            const isCompleted = idx < currentIdx;

            return (
              <li key={screen.key} className="relative" aria-current={isActive ? 'step' : undefined}>
                {/* Active highlight */}
                {isActive && (
                  <motion.div
                    layoutId="activeStep"
                    className="absolute inset-0 rounded-control bg-white/12"
                    transition={{ type: 'spring', stiffness: 350, damping: 30 }}
                  />
                )}

                <div
                  className={`relative flex items-center gap-3 px-3 py-2 ${
                    isActive ? 'font-semibold text-white' : isCompleted ? 'text-white' : 'text-navy-muted'
                  }`}
                >
                  {/* Step indicator */}
                  <div
                    className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold ${
                      isActive
                        ? 'border-white bg-white text-navy'
                        : isCompleted
                          ? 'border-navy-muted text-white'
                          : 'border-white/25 text-navy-muted'
                    }`}
                  >
                    {isCompleted ? <Check size={14} strokeWidth={3} aria-hidden="true" /> : screen.step}
                  </div>

                  {/* Label + icon */}
                  <span className="flex-1 text-sm">
                    {screen.label}
                    {isCompleted && <span className="sr-only"> (done)</span>}
                  </span>
                  <span className={isActive ? 'text-white' : 'text-navy-muted'} aria-hidden="true">
                    {ICONS[screen.key]}
                  </span>
                </div>

                {/* Connector line. `relative` is load-bearing: the active
                    highlight above is `absolute inset-0` over the whole <li>,
                    so an unpositioned connector gets painted over and the
                    active step's line disappears. */}
                {idx < steps.length - 1 && (
                  <div className="relative my-0 ml-[26px] h-2 w-px" aria-hidden="true">
                    <div className={`h-full w-full ${isCompleted ? 'bg-navy-muted' : 'bg-white/20'}`} />
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      </nav>
      )}

      {/* Footer */}
      <div className="shrink-0 space-y-0.5 border-t border-white/15 px-6 py-2">
        <div className="flex items-center justify-between">
          <p className="text-xs text-navy-muted">{appVersion ? `Version ${appVersion}` : 'Version not known'}</p>
          <button type="button" onClick={() => setAboutOpen(true)} className={FOOTER_LINK}>
            <Info size={12} aria-hidden="true" />
            About
          </button>
        </div>
        <button type="button" onClick={() => setWalkthroughOpen(true)} className={FOOTER_LINK}>
          <BookOpen size={12} aria-hidden="true" />
          Quick Guide
        </button>
        <button
          type="button"
          onClick={() => window.electronAPI?.openExternal('https://github.com/mrdavearms/student-doc-redactor')}
          className={FOOTER_LINK}
        >
          <ExternalLink size={12} aria-hidden="true" />
          Report issues on GitHub
        </button>
      </div>

      <AboutModal
        open={aboutOpen}
        onClose={() => setAboutOpen(false)}
        onShowWalkthrough={() => {
          setAboutOpen(false);
          setWalkthroughOpen(true);
        }}
        updateState={updateState}
        onCheckForUpdates={onCheckForUpdates}
      />
      {walkthroughOpen && (
        <Walkthrough forceOpen onClose={() => setWalkthroughOpen(false)} />
      )}
    </aside>
  );
}
