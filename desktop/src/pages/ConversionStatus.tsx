import { useEffect, useState, useRef } from 'react';
import { ArrowLeft, ArrowRight, Check, TriangleAlert } from 'lucide-react';
import { useStore } from '../store';
import { basename } from '../lib/paths';
import { api, RunInProgressError } from '../api';
import { friendlyError } from '../lib/errorMessage';
import { useDetection } from '../hooks/useDetection';
import { useStillHere } from '../hooks/useStillHere';
import { preparationProblem } from '../lib/conversionReason';
import { conversionIsCurrent, sourcePath } from '../lib/runSource';
import { dependencyRows } from '../lib/firstDependencies';
import { namedSkipCount, skippedGroups } from '../lib/firstScreensContract';
import TechnicalDetail from '../components/TechnicalDetail';
import { Alert, Badge, Button, Card, PageHeader, Progress, type BadgeTone } from '../components/ui';
import type { DependencyStatus } from '../types';

export default function ConversionStatus() {
  const {
    inputMode, setConversionResults,
    autoAdvancedKey, setAutoAdvancedKey,
    navigateTo, setLoading, setError, loading,
  } = useStore();
  // Results made from another file or folder are treated as not there.
  const results = useStore((s) => (conversionIsCurrent(s) ? s.conversionResults : null));
  const sourceKey = useStore(sourcePath);
  const stillHere = useStillHere();
  const { runDetection, abortDetection } = useDetection();

  const [deps, setDeps] = useState<DependencyStatus | null>(null);
  const [processing, setProcessing] = useState(false);
  // What failed on this screen. The shared error message can be dismissed.
  const [problem, setProblem] = useState<'check' | 'prepare' | 'busy' | null>(null);
  const [attempt, setAttempt] = useState(0);
  const abortRef = useRef<AbortController | null>(null);

  const isFileMode = inputMode === 'file';

  // Check dependencies on mount
  useEffect(() => {
    let live = true;
    api.checkDependencies().then((d) => { if (live) setDeps(d); }).catch((e) => {
      if (!live) return;
      setProblem('check');
      setError(friendlyError(e));
    });
    return () => { live = false; };
  }, [setError]);

  // Leaving this screen (the sidebar's "change pathway" link stays live
  // during detection) must cancel the detection, or its late result would
  // still be written to the store and navigate the user away from wherever
  // they went — same contract as TextScan.
  useEffect(() => {
    return abortDetection;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Process the folder (or the single document) on mount, if not already done
  useEffect(() => {
    // Reprocess when the input changed since these results were produced.
    // While this screen fades out, the next one may change the path. That is
    // not a reason to start preparing it here.
    if (!deps || results || !stillHere()) return;
    setProcessing(true);
    setProblem(null);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const work = isFileMode
      ? api.processFile(sourceKey, { signal: ctrl.signal })
      : api.processFolder(sourceKey, { signal: ctrl.signal });
    // An answer after leaving, or for an earlier choice, is not wanted. This
    // screen stays mounted while it fades, so check where the user is as well.
    const wanted = () => !ctrl.signal.aborted && stillHere()
      && sourcePath(useStore.getState()) === sourceKey;
    work
      .then((r) => {
        if (!wanted()) return;
        setProcessing(false);
        setConversionResults(r, sourceKey);
      })
      .catch((e) => {
        if (e.name === 'AbortError' || !wanted()) return;
        setProcessing(false);
        if (e instanceof RunInProgressError) {
          setProblem('busy');
          return;
        }
        setProblem('prepare');
        setError(friendlyError(e));
      });
    return () => ctrl.abort();
  }, [deps, isFileMode, sourceKey, results, attempt, stillHere, setConversionResults, setError]);

  const handleContinue = async () => {
    if (!results) return;
    const allPdfs = [...results.pdf_files, ...results.converted_files];
    await runDetection({
      fingerprint: { pdfs: allPdfs },
      message: 'Reading your documents and looking for personal information…',
      run: async (names, signal) => {
        try {
          return await api.detectPII({ pdf_paths: allPdfs, ...names }, { signal });
        } catch (e) {
          // The engine no longer knows these documents (it restarted since
          // they were prepared): drop the stale results so the effect above
          // prepares them again.
          if (/has not been prepared/i.test(String((e as Error)?.message))) {
            setConversionResults(null);
          }
          throw e;
        }
      },
    });
  };

  // Single-document mode: nothing to review on this screen when the one file
  // came through cleanly, so go straight to PII detection. Keyed on the file so
  // pressing Back from the review screen doesn't bounce the user forward again.
  const continueRef = useRef(handleContinue);
  useEffect(() => {
    continueRef.current = handleContinue;
  });

  useEffect(() => {
    if (!isFileMode || processing || !results) return;
    if (results.processable_count !== 1 || results.flagged_count > 0) return;
    if (!sourceKey || autoAdvancedKey === sourceKey) return;
    setAutoAdvancedKey(sourceKey);
    continueRef.current();
  }, [isFileMode, processing, results, sourceKey, autoAdvancedKey, setAutoAdvancedKey]);

  // Only the two things this screen depends on; the name finder is Setup's job.
  const rows = deps ? dependencyRows(deps).filter((r) => r.id !== 'names') : [];
  const skipped = skippedGroups(results);
  const skippedCount = namedSkipCount(skipped);

  return (
    <div className="space-y-5">
      <PageHeader
        title={isFileMode ? 'Preparing your document' : 'Preparing your documents'}
        lead={isFileMode
          ? 'Getting the document you chose ready to be checked.'
          : 'Word documents are turned into PDFs so they can be checked.'}
      />

      {!deps ? (
        problem !== 'check' && <Progress label="Checking what is installed…" />
      ) : (
        <ul aria-label="On this computer" className="space-y-1">
          {rows.map((row) => (
            <li key={row.id} className="flex gap-2 text-sm">
              {row.ready
                ? <Check size={18} aria-hidden="true" className="mt-0.5 shrink-0 text-accent" />
                : <TriangleAlert size={18} aria-hidden="true" className="mt-0.5 shrink-0 text-warning" />}
              <span className="text-muted">
                <span className="font-semibold text-ink">{row.label}: {row.ready ? 'ready' : 'missing'}.</span>{' '}
                {row.detail}
              </span>
            </li>
          ))}
        </ul>
      )}

      {deps && !deps.can_convert_word && (
        <Alert tone="warning" title="LibreOffice is needed to open Word documents">
          <p>If your folder only has PDF files, you can continue without it.</p>
          <p>
            To install it, visit{' '}
            <button
              type="button"
              onClick={() => window.electronAPI?.openExternal?.('https://www.libreoffice.org/download/download-libreoffice/')}
              className="min-h-6 text-accent underline hover:text-accent-strong"
            >
              libreoffice.org/download
            </button>
            , download the installer and run it. No need to restart this app.
          </p>
        </Alert>
      )}

      {processing && (
        <div className="flex items-end justify-between gap-4">
          <Progress label={isFileMode ? 'Preparing your document…' : 'Preparing your documents…'} />
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              if (confirm('Cancel document processing? You can restart from the previous step.')) {
                abortRef.current?.abort();
                setProcessing(false);
                navigateTo('folder_selection');
              }
            }}
          >
            Cancel
          </Button>
        </div>
      )}

      {problem === 'busy' && !processing && !results && (
        <Alert tone="warning">
          <p>{friendlyError(new RunInProgressError())}</p>
          <Button variant="secondary" size="sm" className="mt-2" onClick={() => setAttempt((a) => a + 1)}>
            Try again
          </Button>
        </Alert>
      )}

      {problem && problem !== 'busy' && !processing && !results && (
        <Alert tone="danger">
          {problem === 'check'
            ? 'The app could not check what is installed, so nothing has been prepared. Go back and try again.'
            : 'Your documents could not be prepared. Go back and try again.'}
        </Alert>
      )}

      {results && (
        <section aria-label="Results" className="space-y-3">
          <dl className="grid grid-cols-4 gap-3">
            <Metric label="Files found" value={results.total_files} />
            <Metric label="Ready to check" value={results.processable_count} />
            <Metric label="Converted from Word" value={results.converted_files.length} />
            <Metric label="Need attention" value={results.flagged_count} warn={results.flagged_count > 0} />
          </dl>

          {results.failed_conversions.length > 0 && (
            <FileList title="Could not be prepared" count={results.failed_conversions.length} tone="danger" badge="Not checked" open>
              <p className="mb-2 text-sm text-muted">
                These files will not be checked or changed. Do not share them until you have checked them yourself.
              </p>
              <ul className="space-y-1">
                {results.failed_conversions.map((f) => {
                  const { plain, technical } = preparationProblem(f.reason);
                  return (
                    <li key={f.path} className="text-sm text-muted">
                      <FileName path={f.path} />: {plain}
                      <TechnicalDetail text={technical} />
                    </li>
                  );
                })}
              </ul>
            </FileList>
          )}

          {results.password_protected.length > 0 && (
            <FileList title="Password protected" count={results.password_protected.length} tone="warning" badge="Not checked" open>
              <p className="mb-2 text-sm text-muted">
                These files will be skipped. Remove the password, then start again to include them.
              </p>
              <Names items={results.password_protected} />
            </FileList>
          )}

          {skippedCount > 0 && (
            <FileList title="Files not looked at" count={skippedCount} tone="warning" badge="Not checked" open>
              {skipped.unsupported.length > 0 && (
                <SkipGroup heading="Not a PDF or Word document" names={skipped.unsupported} />
              )}
              {skipped.subfolders.length > 0 && (
                <SkipGroup heading="Folders inside your folder (their files were not opened)" names={skipped.subfolders} />
              )}
              {skipped.other.length > 0 && <SkipGroup heading="Other" names={skipped.other} />}
            </FileList>
          )}

          {skipped.hiddenCount > 0 && (
            <p className="text-sm text-muted">
              {skipped.hiddenCount} hidden or temporary system file{skipped.hiddenCount === 1 ? ' was' : 's were'} also
              left alone.
            </p>
          )}

          {results.pdf_files.length > 0 && (
            <FileList title="PDFs" count={results.pdf_files.length}>
              <Names items={results.pdf_files} />
            </FileList>
          )}
          {results.converted_files.length > 0 && (
            <FileList title="Converted from Word" count={results.converted_files.length}>
              <Names items={results.converted_files} />
            </FileList>
          )}
        </section>
      )}

      {results && results.processable_count === 0 && (
        <Alert tone="danger">
          {isFileMode
            ? 'That document could not be prepared. Check the details above, or go back and choose another file.'
            : 'There are no files that can be checked. Look in your folder, then go back and try again.'}
        </Alert>
      )}

      <div className="flex justify-between">
        <Button
          variant="secondary"
          onClick={() => { abortRef.current?.abort(); abortDetection(); setLoading(false); navigateTo('folder_selection'); }}
        >
          <ArrowLeft size={16} aria-hidden="true" /> Back
        </Button>

        {results && results.processable_count > 0 && (
          <Button onClick={handleContinue} disabled={loading || processing}>
            Find personal information <ArrowRight size={16} aria-hidden="true" />
          </Button>
        )}
      </div>
    </div>
  );
}

/* ── Helpers ──────────────────────────────────────────────────────────── */

function Metric({ label, value, warn }: { label: string; value: number; warn?: boolean }) {
  return (
    <div className={`flex flex-col-reverse justify-end rounded-card border px-3 py-2 ${
      warn ? 'border-warning bg-warning-tint' : 'border-line bg-surface'
    }`}>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="m-0 font-serif text-lg font-semibold text-ink">{value}</dd>
    </div>
  );
}

function FileList({ title, count, tone, badge, open, children }: {
  title: string; count: number; tone?: BadgeTone; badge?: string; open?: boolean; children: React.ReactNode;
}) {
  return (
    <Card className="p-0">
      <details open={open}>
        <summary className="flex min-h-10 cursor-pointer items-center gap-2 rounded-card px-4 py-2 text-sm font-semibold text-ink">
          <span>{title} ({count})</span>
          {badge && <Badge tone={tone}>{badge}</Badge>}
        </summary>
        <div className="max-h-56 overflow-y-auto px-4 pb-3" tabIndex={0} role="group" aria-label={title}>
          {children}
        </div>
      </details>
    </Card>
  );
}

function FileName({ path }: { path: string }) {
  return <span className="break-all font-mono text-ink">{basename(path)}</span>;
}

function Names({ items }: { items: string[] }) {
  return (
    <ul className="space-y-0.5">
      {items.map((p) => <li key={p} className="text-sm"><FileName path={p} /></li>)}
    </ul>
  );
}

function SkipGroup({ heading, names }: { heading: string; names: string[] }) {
  return (
    <div className="mb-2">
      <p className="text-sm font-semibold text-muted">{heading}</p>
      <Names items={names} />
    </div>
  );
}
