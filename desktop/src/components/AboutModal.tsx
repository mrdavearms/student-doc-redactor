import { useEffect, useState, type KeyboardEvent } from 'react';
import { ExternalLink, ShieldCheck, FolderOpen, Eye, RefreshCw } from 'lucide-react';
import { resetWalkthrough } from '../lib/walkthrough';
import { RELEASES_URL, type UpdateState } from '../hooks/useUpdater';
import { Badge, Button, Dialog } from './ui';

interface AboutModalProps {
  open: boolean;
  onClose: () => void;
  onShowWalkthrough: () => void;
  updateState: UpdateState;
  onCheckForUpdates: () => void;
}

type Tab = 'about' | 'how-to-use' | 'features' | 'privacy';

const TABS: { key: Tab; label: string }[] = [
  { key: 'about', label: 'About' },
  { key: 'how-to-use', label: 'How to use' },
  { key: 'features', label: 'What it looks for' },
  { key: 'privacy', label: 'Privacy' },
];

export default function AboutModal({ open, onClose, onShowWalkthrough, updateState, onCheckForUpdates }: AboutModalProps) {
  const [activeTab, setActiveTab] = useState<Tab>('about');

  const openLink = (url: string) => {
    window.electronAPI?.openExternal(url);
  };

  const handleShowWalkthrough = () => {
    resetWalkthrough();
    onClose();
    onShowWalkthrough();
  };

  // Arrow keys move between tabs, as screen reader users expect.
  const onTabKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    const at = TABS.findIndex((t) => t.key === activeTab);
    const next = TABS[(at + (e.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length].key;
    setActiveTab(next);
    e.currentTarget.querySelector<HTMLElement>(`#about-tab-${next}`)?.focus();
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Redaction Tool"
      size="lg"
      footer={
        <p className="text-center text-xs text-muted">© 2026 David Armstrong. Built for Australian educators.</p>
      }
    >
      <div role="tablist" aria-label="About this app" onKeyDown={onTabKey} className="mb-5 flex gap-1 border-b border-line">
        {TABS.map((tab) => {
          const selected = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              id={`about-tab-${tab.key}`}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls={selected ? 'about-panel' : undefined}
              tabIndex={selected ? 0 : -1}
              onClick={() => setActiveTab(tab.key)}
              className={`-mb-px min-h-9 border-b-2 px-3 text-sm ${
                selected ? 'border-ink font-semibold text-ink' : 'border-transparent text-muted hover:text-ink'
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      <div id="about-panel" role="tabpanel" aria-labelledby={`about-tab-${activeTab}`} className="min-h-[280px]">
        {activeTab === 'about' && (
          <TabAbout openLink={openLink} updateState={updateState} onCheckForUpdates={onCheckForUpdates} />
        )}
        {activeTab === 'how-to-use' && <TabHowToUse onShowWalkthrough={handleShowWalkthrough} />}
        {activeTab === 'features' && <TabFeatures />}
        {activeTab === 'privacy' && <TabPrivacy />}
      </div>
    </Dialog>
  );
}

/* ── Tab Content ──────────────────────────────────────────────────── */

function TabAbout({ openLink, updateState, onCheckForUpdates }: {
  openLink: (url: string) => void;
  updateState: UpdateState;
  onCheckForUpdates: () => void;
}) {
  const [appVersion, setAppVersion] = useState<string>('');

  useEffect(() => {
    window.electronAPI?.getAppVersion().then(setAppVersion).catch(() => {});
  }, []);

  const checkButtonLabel = () => {
    switch (updateState.status) {
      case 'checking':    return 'Checking…';
      case 'up-to-date':  return 'You\'re up to date ✓';
      case 'available':   return 'Download update';
      case 'downloading': return `Downloading… ${updateState.percent > 0 ? updateState.percent + '%' : ''}`;
      case 'ready':       return 'Update ready: see the banner above';
      case 'error':       return 'Check failed. Try again';
      default:            return 'Check for Updates';
    }
  };

  // When an update is available but can't auto-install (e.g. unsigned macOS),
  // the button opens the download page instead of re-checking.
  const onActionClick =
    updateState.status === 'available'
      ? () => openLink(RELEASES_URL)
      : onCheckForUpdates;

  const checkButtonDisabled =
    updateState.status === 'checking' ||
    updateState.status === 'downloading' ||
    updateState.status === 'ready';

  return (
    <div className="space-y-4 text-sm">
      <p>
        Finds and removes personal information in student assessment documents: names, phone
        numbers, email addresses, street addresses and more. Built for teachers and school
        psychologists who need to share reports while protecting student privacy. Your documents are
        processed on this computer.
      </p>
      <div>
        <p>
          Developed by <span className="font-semibold">David Armstrong</span>
        </p>
        <p className="mt-1">
          Free software under the GNU Affero General Public License, version 3. It comes with no
          warranty. The source code and the licences of the software inside it are on GitHub.
        </p>
        <Button
          variant="quiet"
          size="sm"
          className="-ml-3"
          onClick={() => openLink('https://github.com/mrdavearms/student-doc-redactor')}
        >
          <ExternalLink size={14} aria-hidden="true" /> View on GitHub
        </Button>
      </div>
      <div className="flex items-center justify-between gap-3 rounded-control border border-line bg-paper p-3">
        <p>
          Version <span className="font-semibold">{appVersion || 'not known'}</span>
        </p>
        <Button size="sm" onClick={onActionClick} disabled={checkButtonDisabled}>
          <RefreshCw size={14} aria-hidden="true" className={updateState.status === 'checking' ? 'animate-spin' : ''} />
          {checkButtonLabel()}
        </Button>
      </div>
    </div>
  );
}

function TabHowToUse({ onShowWalkthrough }: { onShowWalkthrough: () => void }) {
  return (
    <div className="space-y-4 text-sm">
      <ol className="space-y-3">
        {[
          { Icon: FolderOpen, text: 'Choose what to work on: one document, a whole folder of PDF and Word files, or text you paste in. Enter the student’s name.' },
          { Icon: Eye, text: 'Add parent, family and organisation names. The more you give, the more the tool can find.' },
          { Icon: ShieldCheck, text: 'Check what was found, untick anything that should stay, then create your redacted or de-identified copy.' },
        ].map(({ Icon, text }) => (
          <li key={text} className="flex gap-3">
            <Icon size={18} aria-hidden="true" className="mt-0.5 shrink-0 text-accent" />
            <p>{text}</p>
          </li>
        ))}
      </ol>
      <div>
        <h3 className="mb-1.5 font-semibold">Tips</h3>
        <ul className="list-disc space-y-1 pl-5">
          <li>Unusual spellings can be missed.</li>
          <li>Faint scans and handwriting may not be read.</li>
          <li>Always read through the results before you share them.</li>
        </ul>
      </div>
      <Button variant="secondary" size="sm" onClick={onShowWalkthrough}>
        Show the Quick Guide again
      </Button>
    </div>
  );
}

function TabFeatures() {
  return (
    <div className="space-y-4 text-sm">
      <ul className="list-disc space-y-1 pl-5">
        {[
          'Finds names, phone numbers, email addresses, street addresses, Medicare and Centrelink numbers, dates of birth, student numbers and more',
          'Blacks the information out, or replaces it with labels like [Student] for use with AI tools',
          'De-identified documents come with a private key file, saved beside your originals, that turns labels back into names',
          'Works on typed and scanned pages, and converts Word documents to PDF (needs LibreOffice)',
          'Can blank page headers and footers, and removes signature images',
          'Takes names out of the new file names',
          'Writes a log of what was done',
          'Your documents are not uploaded anywhere',
        ].map((feature) => (
          <li key={feature}>{feature}</li>
        ))}
      </ul>

      <div>
        <h3 className="mb-1.5 font-semibold">How it looks</h3>
        <p>
          In two ways. It looks for set patterns, such as phone numbers, email addresses, Medicare
          numbers and the names you type. A language model on this computer looks for other names.
          The results are combined into one list for you to check.
        </p>
      </div>

      <div>
        <h3 className="mb-1.5 font-semibold">How sure it is</h3>
        <dl className="space-y-1.5">
          {[
            ['High', 'very likely to be personal information'],
            ['Medium', 'likely, but worth a quick check'],
            ['Low', 'a possible match, so check it'],
          ].map(([level, meaning]) => (
            <div key={level} className="flex items-center gap-2">
              <dt className="w-20">
                <Badge tone={level === 'High' ? 'neutral' : 'warning'}>{level}</Badge>
              </dt>
              <dd>{meaning}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}

function TabPrivacy() {
  return (
    <div className="space-y-4 text-sm">
      <p>
        Your documents are read and changed on this computer. They are not uploaded, and no account
        is needed. The app uses the internet only to look for a new version of itself and download it.
      </p>
      <div>
        <h3 className="mb-1.5 font-semibold">Files that hold real names</h3>
        <p>These are saved beside your originals. Keep them private.</p>
        <ul className="mt-1.5 list-disc space-y-1 pl-5">
          <li><span className="font-mono">redaction_log.txt</span> lists every item that was blacked out.</li>
          <li><span className="font-mono">DO-NOT-UPLOAD-name-key</span> files turn labels back into names.</li>
        </ul>
      </div>
      <div>
        <h3 className="mb-1.5 font-semibold">What the app keeps</h3>
        <ul className="list-disc space-y-1 pl-5">
          <li>Word files are turned into PDFs in a temporary folder. It is cleared when you start again or close the app.</li>
          <li>If the app has a fault, it writes a short note on this computer, with file names and folders taken out.</li>
          <li>&quot;Report this problem&quot; opens an email for you to read first. Nothing is sent unless you send it.</li>
        </ul>
      </div>
      <div>
        <h3 className="mb-1.5 font-semibold">If you share folders online</h3>
        <p>
          If your documents are in a folder that OneDrive or Google Drive copies to the internet, the
          new files and the private files above are copied too. That is done by that service, not this app.
        </p>
      </div>
    </div>
  );
}
