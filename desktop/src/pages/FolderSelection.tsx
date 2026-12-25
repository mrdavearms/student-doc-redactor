import { useState, useCallback, useEffect, useRef } from 'react';
import { FolderOpen, FileText, ClipboardPaste, ArrowLeft, ArrowRight, Check, Upload } from 'lucide-react';
import { useStore } from '../store';
import { api, BackendUnreachableError } from '../api';
import { Alert, Button, Card, Checkbox, Field, PageHeader, TextArea, TextInput, cn } from '../components/ui';
import { useFileDrop, type DropResult } from '../lib/firstFileDrop';

// Mirrors PASTE_MAX_CHARS in backend/main.py. Cost depends heavily on how
// many names appear, not just length — see that constant's comment for
// measured timings. Ordinary long text is a several-second wait; text that
// repeats the same name very heavily can take over a minute.
const PASTE_MAX = 50_000;
const PASTE_WARN = 20_000;

export default function FolderSelection() {
  const {
    inputMode, filePath, fileValid, folderPath, pastedText, studentName, parentNames, familyNames,
    organisationNames, redactHeaderFooter, folderValid, workflowMode,
    setInputMode, setFilePath, setFileValid, setPastedText,
    setFolderPath, setStudentName, setParentNames, setFamilyNames,
    setOrganisationNames, setRedactHeaderFooter, setFolderValid, navigateTo,
    setConversionResults, setAutoAdvancedKey, backendReachable,
  } = useStore();

  const isDeidentify = workflowMode === 'deidentify';

  const [validating, setValidating] = useState(false);
  const [fileProblem, setFileProblem] = useState<string | null>(null);
  const [dropProblem, setDropProblem] = useState<string | null>(null);
  // The engine did not answer, so this path is neither right nor wrong yet.
  const [unanswered, setUnanswered] = useState(false);
  // The latest path check. A slow answer for an earlier path is ignored.
  const latestCheck = useRef(0);
  useEffect(() => () => { latestCheck.current++; }, []);

  const validateFolder = useCallback(async (path: string) => {
    const mine = ++latestCheck.current;
    setFolderPath(path);
    // The last path's answer says nothing about this one.
    setFolderValid(false);
    setUnanswered(false);
    if (!path.trim()) {
      setValidating(false);
      return;
    }
    setValidating(true);
    try {
      const res = await api.validateFolder(path.trim());
      if (mine !== latestCheck.current) return;
      setFolderValid(res.exists && res.is_directory);
    } catch (e) {
      if (mine !== latestCheck.current) return;
      if (e instanceof BackendUnreachableError) {
        useStore.getState().setBackendReachable(false);
        setUnanswered(true); // not "Folder not found": nobody looked
      }
    } finally {
      if (mine === latestCheck.current) setValidating(false);
    }
  }, [setFolderPath, setFolderValid]);

  const validateFile = useCallback(async (path: string) => {
    const mine = ++latestCheck.current;
    setFilePath(path);
    setFileValid(false);
    setFileProblem(null);
    setUnanswered(false);
    if (!path.trim()) {
      setValidating(false);
      return;
    }
    setValidating(true);
    try {
      const res = await api.validateFile(path.trim());
      if (mine !== latestCheck.current) return;
      const ok = res.exists && res.is_file && res.supported;
      setFileValid(ok);
      if (ok) {
        setFileProblem(null);
      } else if (!res.exists || !res.is_file) {
        setFileProblem('Document not found — check the path');
      } else {
        setFileProblem('That file type is not supported — choose a PDF or Word document');
      }
    } catch (e) {
      if (mine !== latestCheck.current) return;
      if (e instanceof BackendUnreachableError) {
        useStore.getState().setBackendReachable(false);
        setUnanswered(true);
      } else {
        setFileProblem('Document not found — check the path');
      }
    } finally {
      if (mine === latestCheck.current) setValidating(false);
    }
  }, [setFilePath, setFileValid]);

  // Check a path nobody has an answer for: the engine is back, or the user
  // left this screen before the answer came.
  const checkPath = useRef(() => {});
  useEffect(() => {
    checkPath.current = () => {
      if (inputMode === 'folder' && folderPath.trim() && !folderValid) validateFolder(folderPath);
      if (inputMode === 'file' && filePath.trim() && !fileValid) validateFile(filePath);
    };
  });
  useEffect(() => {
    if (backendReachable) checkPath.current();
  }, [backendReachable]);

  const handleBrowse = useCallback(async () => {
    const selected = await window.electronAPI?.selectFolder();
    if (selected && useStore.getState().inputMode === 'folder') {
      validateFolder(selected);
    }
  }, [validateFolder]);

  const handleBrowseFile = useCallback(async () => {
    const selected = await window.electronAPI?.selectFile?.();
    if (selected && useStore.getState().inputMode === 'file') {
      validateFile(selected);
    }
  }, [validateFile]);

  // Switching away from paste drops the slab (the store already clears
  // pastedText in setInputMode) — this pairs that with discarding the
  // backend's copy so the two never disagree about whether it was saved.
  const chooseDocuments = useCallback((mode: 'file' | 'folder') => {
    if (inputMode === 'paste') {
      api.discardText().catch(() => { /* best effort — nothing was saved */ });
    }
    latestCheck.current++; // an answer still on its way was for the other choice
    setValidating(false);
    setUnanswered(false);
    setInputMode(mode);
  }, [inputMode, setInputMode]);

  const handleDrop = (result: DropResult) => {
    setDropProblem(null);
    if (result.kind === 'several') {
      setDropProblem('Drop one folder or one document at a time.');
    } else if (result.kind === 'unreadable') {
      setDropProblem('That item could not be read. Use the Choose button instead.');
    } else if (inputMode === 'paste' && pastedText.trim()) {
      // Switching away from paste throws the typed text away.
      setDropProblem('Your pasted text is still here. To use a file instead, pick One document or A whole folder first.');
    } else if ('path' in result) {
      chooseDocuments(result.kind);
      if (result.kind === 'folder') validateFolder(result.path);
      else validateFile(result.path);
    }
  };
  const drop = useFileDrop(handleDrop);

  const isFileMode = inputMode === 'file';
  const isPasteMode = inputMode === 'paste';
  const tooLong = pastedText.length > PASTE_MAX;
  const inputReady = isPasteMode
    ? pastedText.trim().length > 0 && !tooLong
    : isFileMode ? fileValid : folderValid;
  const canProceed = inputReady && (isPasteMode || !validating) && studentName.trim().length > 0;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canProceed) return;
    if (!isPasteMode) {
      // Always look again: files may have been added, unlocked or edited
      // since the last time.
      setConversionResults(null);
      setAutoAdvancedKey('');
    }
    navigateTo(isPasteMode ? 'text_scan' : 'conversion_status');
  };

  const example = (name: string) => (window.electronAPI?.platform === 'win32'
    ? `C:\\Users\\username\\Documents\\${name}`
    : `/Users/username/Documents/${name}`);

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-5">
      <PageHeader
        title="Choose documents and student details"
        lead={`${isDeidentify ? 'De-identify' : 'Redact'} one document, a whole folder or pasted text, then enter the names to look for.`}
      />

      {drop.dragging && (
        <div
          data-testid="drop-target"
          className="pointer-events-none fixed inset-0 z-50 flex items-center justify-center bg-paper/95 p-8"
        >
          <div className="flex h-full w-full flex-col items-center justify-center gap-3 rounded-card border-4 border-dashed border-accent">
            <Upload size={40} aria-hidden="true" className="text-accent" />
            <p className="font-serif text-lg font-semibold text-ink">Drop to choose it</p>
            <p className="text-sm text-muted">One folder, or one PDF or Word document</p>
          </div>
        </div>
      )}

      <Card as="section" aria-labelledby="what-heading" className="space-y-4">
        <div>
          <h2 id="what-heading" className="text-base font-semibold text-ink">
            What do you want to {isDeidentify ? 'de-identify' : 'redact'}?
          </h2>
          {drop.available && (
            <p className="text-sm text-muted">
              You can also drag a folder or a single document onto this window.
            </p>
          )}
        </div>

        <div role="group" aria-labelledby="what-heading" className="grid grid-cols-3 gap-3">
          <ModeCard
            selected={isFileMode}
            onSelect={() => {
              chooseDocuments('file');
              if (filePath.trim()) validateFile(filePath);
            }}
            icon={<FileText size={20} aria-hidden="true" />}
            title="One document"
            subtitle="A single PDF or Word file"
          />
          <ModeCard
            selected={inputMode === 'folder'}
            onSelect={() => {
              chooseDocuments('folder');
              // Picking a file rewrote folderPath and cleared folderValid, so
              // re-check whatever is in the box rather than showing a stale
              // (or missing) result for a path the user never validated.
              if (folderPath.trim()) validateFolder(folderPath);
            }}
            icon={<FolderOpen size={20} aria-hidden="true" />}
            title="A whole folder"
            subtitle="Every PDF and Word document in it"
          />
          <ModeCard
            selected={isPasteMode}
            onSelect={() => setInputMode('paste')}
            icon={<ClipboardPaste size={20} aria-hidden="true" />}
            title="Paste text"
            subtitle="Copied text. Nothing is saved unless you ask"
          />
        </div>

        {dropProblem && <Alert tone="warning">{dropProblem}</Alert>}

        {isPasteMode ? (
          <div>
            <Field
              label="Paste your text"
              error={tooLong ? 'Too long. Save it as a document and choose One document instead.' : undefined}
            >
              <TextArea
                value={pastedText}
                onChange={(e) => setPastedText(e.target.value)}
                rows={10}
                placeholder="Paste the text you want cleaned up…"
                className="font-mono"
              />
            </Field>
            <p className="mt-1.5 text-xs text-muted">
              {pastedText.length.toLocaleString()} of {PASTE_MAX.toLocaleString()} characters
            </p>
            {!tooLong && pastedText.length > PASTE_WARN && (
              <p className="mt-1 text-sm text-warning">
                Long text. Scanning may take up to a minute, longer if the same
                name comes up a lot.
              </p>
            )}
          </div>
        ) : (
          <div>
            {isFileMode ? (
              <Field
                key="file"
                label="Document"
                help="A PDF or Word file. Choose it, or type its full location."
                error={!validating && !unanswered && filePath && !fileValid ? fileProblem : undefined}
              >
                <div className="flex gap-2">
                  <TextInput
                    value={filePath}
                    onChange={(e) => validateFile(e.target.value)}
                    placeholder={example('Assessment Report.pdf')}
                    className="font-mono"
                  />
                  <Button variant="secondary" className="shrink-0" onClick={handleBrowseFile}>
                    Choose file…
                  </Button>
                </div>
              </Field>
            ) : (
              <Field
                key="folder"
                label="Folder"
                help="The folder that holds the documents. Choose it, or type its full location."
                error={!validating && !unanswered && folderPath && !folderValid ? 'Folder not found — check the path' : undefined}
              >
                <div className="flex gap-2">
                  <TextInput
                    value={folderPath}
                    onChange={(e) => validateFolder(e.target.value)}
                    placeholder={example('Student_Docs')}
                    className="font-mono"
                  />
                  <Button variant="secondary" className="shrink-0" onClick={handleBrowse}>
                    Choose folder…
                  </Button>
                </div>
              </Field>
            )}
            <p role="status" className="mt-1 flex items-center gap-1.5 text-sm text-muted">
              {validating
                ? (isFileMode ? 'Checking document…' : 'Checking folder…')
                : (isFileMode ? filePath && fileValid : folderPath && folderValid) && (
                  <>
                    <Check size={16} aria-hidden="true" />
                    {isFileMode ? 'Document found' : 'Folder found'}
                  </>
                )}
            </p>
          </div>
        )}
      </Card>

      <Card as="section" aria-labelledby="who-heading" className="space-y-4">
        <h2 id="who-heading" className="text-base font-semibold text-ink">Student details</h2>

        <Field
          label="Student full name (required)"
          help="First and last name, as written in the documents. The first name or surname on its own is looked for too."
        >
          <TextInput
            required
            value={studentName}
            onChange={(e) => setStudentName(e.target.value)}
            placeholder="e.g., John Smith"
          />
        </Field>

        <p className="text-sm text-muted">
          The rest is optional. Put a comma between names.
        </p>

        <div className="grid grid-cols-2 gap-4">
          <Field label="Parent or guardian names" help="Often in referrals and consent forms.">
            <TextInput
              value={parentNames}
              onChange={(e) => setParentNames(e.target.value)}
              placeholder="Jane Smith, Robert Smith"
            />
          </Field>
          <Field label="Other family members" help="Such as brothers and sisters.">
            <TextInput
              value={familyNames}
              onChange={(e) => setFamilyNames(e.target.value)}
              placeholder="Emma Smith, Tom Smith"
            />
          </Field>
        </div>

        <Field label="Organisation names" help="Schools, clinics and therapy centres that could identify the student.">
          <TextInput
            value={organisationNames}
            onChange={(e) => setOrganisationNames(e.target.value)}
            placeholder="Sunrise Primary School, City Paediatrics"
          />
        </Field>

        <Checkbox
          checked={redactHeaderFooter}
          onChange={(e) => setRedactHeaderFooter(e.target.checked)}
          label={isDeidentify ? 'Leave out headers and footers' : 'Black out headers and footers'}
          description={isDeidentify
            ? "Leaves the top and bottom of every page out of the text file, such as letterheads and addresses. Scanned pages can't be filtered this way; you'll be told if any were skipped."
            : 'Blanks the top and bottom of every page, such as letterheads and addresses.'}
        />
      </Card>

      {!canProceed && (
        <p id="not-ready" className="text-sm text-muted">
          {isPasteMode
            ? "Please paste some text (under the length limit) and enter the student's name to continue."
            : `Please select a valid ${isFileMode ? 'document' : 'folder'} and enter the student's name to continue.`}
        </p>
      )}

      <div className="flex items-center justify-between">
        <Button variant="secondary" onClick={() => navigateTo('mode_selection')}>
          <ArrowLeft size={16} aria-hidden="true" /> Back
        </Button>
        <Button type="submit" disabled={!canProceed} aria-describedby={canProceed ? undefined : 'not-ready'}>
          Start Processing <ArrowRight size={16} aria-hidden="true" />
        </Button>
      </div>
    </form>
  );
}

/* ── Helpers ──────────────────────────────────────────────────────────── */

function ModeCard({
  selected, onSelect, icon, title, subtitle,
}: {
  selected: boolean;
  onSelect: () => void;
  icon: React.ReactNode;
  title: string;
  subtitle: string;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={cn(
        'btn-press flex flex-col items-start gap-1.5 rounded-control border p-3 text-left',
        // The tick and the heavier border carry "selected" without colour.
        selected ? 'border-accent bg-primary-50 ring-1 ring-accent' : 'border-control-line hover:bg-paper',
      )}
    >
      <span className="flex w-full items-center justify-between text-accent">
        {icon}
        {selected && <Check size={18} aria-hidden="true" />}
      </span>
      <span className="text-sm font-semibold text-ink">{title}</span>
      <span className="text-xs text-muted">{subtitle}</span>
    </button>
  );
}
