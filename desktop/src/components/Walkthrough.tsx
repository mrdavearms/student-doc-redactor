import { useState, useCallback, useRef } from 'react';
import { ArrowRight, ArrowLeft, FolderOpen, Eye, ShieldCheck } from 'lucide-react';
import { WALKTHROUGH_STORAGE_KEY as STORAGE_KEY } from '../lib/walkthrough';
import { Button, Dialog, LiveRegion, RedactionBar } from './ui';

interface WalkthroughProps {
  forceOpen?: boolean;
  onClose?: () => void;
}

const HOW_IT_WORKS = [
  {
    Icon: FolderOpen,
    label: 'Choose what to work on',
    desc: 'One document, a whole folder of PDF and Word files, or text you paste in. Then enter the student’s name.',
  },
  {
    Icon: Eye,
    label: 'Check what was found',
    desc: 'The tool shows each item it found. You decide what stays and what goes.',
  },
  {
    Icon: ShieldCheck,
    label: 'Get your copy',
    desc: 'Redacted copies, or de-identified text with a private key. Your originals are not changed.',
  },
];

const TIPS = [
  'Enter every name you can: student, parents, siblings, schools and clinics.',
  'Unusual spellings can be missed.',
  'Scanned pages are read automatically, but faint scans and handwriting may be missed.',
  'Always read through the results before you share them.',
];

const EXAMPLE = [
  ['Student', 'John Smith', 'w-20'],
  ['Phone', '0412 345 678', 'w-24'],
  ['School', 'Sunrise Primary', 'w-28'],
] as const;

const PAGES = [
  {
    title: 'Protect student privacy',
    content: (
      <div className="space-y-3 text-sm">
        <p>
          This tool finds personal information in student documents (names, phone numbers,
          addresses, email addresses and more) and removes it. Your original files are never changed.
        </p>
        <p>
          Choose <strong>redact</strong> to black it out, or <strong>de-identify for AI</strong> to
          swap names for labels like [Student], giving you text to paste into an AI tool.
        </p>
        <p>Everything happens on this computer. Your documents are never uploaded.</p>
        <div className="grid grid-cols-2 gap-3 pt-1">
          <div className="rounded-control border border-line bg-paper p-3">
            <p className="mb-1.5 font-semibold">Before</p>
            {EXAMPLE.map(([field, value]) => (
              <p key={field}>
                {field}: <span className="bg-highlight px-1">{value}</span>
              </p>
            ))}
          </div>
          <div className="rounded-control border border-line bg-paper p-3">
            <p className="mb-1.5 font-semibold">After</p>
            {EXAMPLE.map(([field, , width]) => (
              <p key={field}>
                {field}: <RedactionBar className={width} />
                <span className="sr-only">blacked out</span>
              </p>
            ))}
          </div>
        </div>
      </div>
    ),
  },
  {
    title: 'How it works',
    content: (
      <ol className="space-y-4">
        {HOW_IT_WORKS.map(({ Icon, label, desc }) => (
          <li key={label} className="flex gap-3">
            <Icon size={20} aria-hidden="true" className="mt-0.5 shrink-0 text-accent" />
            <div className="text-sm">
              <p className="font-semibold">{label}</p>
              <p className="text-muted">{desc}</p>
            </div>
          </li>
        ))}
      </ol>
    ),
  },
  {
    title: 'Tips for good results',
    content: (
      <div className="text-sm">
        <ul className="list-disc space-y-2 pl-5">
          {TIPS.map((tip) => (
            <li key={tip}>{tip}</li>
          ))}
        </ul>
        <p className="mt-4 rounded-control border border-line bg-paper px-4 py-3">
          The tool checks your documents in two ways. It looks for set patterns, such as phone
          numbers, email addresses and the names you type. A language model on this computer looks
          for other names. No tool catches everything, so your check matters.
        </p>
      </div>
    ),
  },
  {
    title: 'You’re ready',
    content: (
      <p className="text-sm">
        Choose a document, a folder or some text, enter the student’s name, and check what the tool
        finds.
      </p>
    ),
  },
];

const LAST = PAGES.length - 1;

export default function Walkthrough({ forceOpen, onClose }: WalkthroughProps) {
  // Sidebar mounts this component fresh each time it opens, so the opening
  // state is decided once, at mount, instead of in an effect.
  const [visible, setVisible] = useState(
    () => Boolean(forceOpen) || !localStorage.getItem(STORAGE_KEY),
  );
  const [step, setStep] = useState(0);
  const mainButton = useRef<HTMLButtonElement>(null);

  // Back disappears on the first page, which would drop keyboard focus.
  const goBack = () => {
    if (step === 1) mainButton.current?.focus();
    setStep(step - 1);
  };

  // Every way of closing (Skip, Start, the close button, Escape) counts as
  // "I have seen this". "About" can show it again.
  const close = useCallback(() => {
    localStorage.setItem(STORAGE_KEY, 'true');
    setVisible(false);
    onClose?.();
  }, [onClose]);

  const onArrowKeys = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowRight' && step < LAST) setStep(step + 1);
    if (e.key === 'ArrowLeft' && step > 0) setStep(step - 1);
  };

  const footer = (
    <div className="flex items-center justify-between gap-3">
      <div className="flex">
        {PAGES.map((page, i) => (
          <button
            key={page.title}
            type="button"
            onClick={() => setStep(i)}
            aria-label={`Page ${i + 1} of ${PAGES.length}: ${page.title}`}
            aria-current={i === step ? 'page' : undefined}
            className="flex h-6 w-7 items-center justify-center rounded-control"
          >
            {/* The current page is a longer bar, so it differs by shape too. */}
            <span className={`h-2 rounded-full ${i === step ? 'w-5 bg-ink' : 'w-2 bg-control-line'}`} />
          </button>
        ))}
      </div>
      <div className="flex items-center gap-2">
        {step > 0 && (
          <Button variant="quiet" size="sm" onClick={goBack}>
            <ArrowLeft size={14} aria-hidden="true" /> Back
          </Button>
        )}
        {step < LAST && (
          <Button variant="quiet" size="sm" onClick={close}>
            Skip
          </Button>
        )}
        {/* One button for Next and Start, so it keeps keyboard focus. */}
        <Button ref={mainButton} onClick={step < LAST ? () => setStep(step + 1) : close}>
          {step < LAST ? <>Next <ArrowRight size={14} aria-hidden="true" /></> : 'Start'}
        </Button>
      </div>
    </div>
  );

  return (
    <Dialog open={visible} onClose={close} title={PAGES[step].title} footer={footer} size="lg">
      <div className="min-h-[300px]" onKeyDown={onArrowKeys}>
        {PAGES[step].content}
        <LiveRegion message={`Page ${step + 1} of ${PAGES.length}: ${PAGES[step].title}`} />
      </div>
    </Dialog>
  );
}
