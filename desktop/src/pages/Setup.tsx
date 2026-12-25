import { useEffect, useState } from 'react';
import { ArrowRight, Check, Download, RefreshCw, TriangleAlert } from 'lucide-react';
import { useStore } from '../store';
import { api } from '../api';
import { friendlyError } from '../lib/errorMessage';
import { dependencyRows } from '../lib/firstDependencies';
import { Alert, Button, Card, PageHeader, Progress } from '../components/ui';
import type { DependencyStatus } from '../types';

export default function Setup() {
  const navigateTo = useStore((s) => s.navigateTo);
  const [checking, setChecking] = useState(false);
  const [deps, setDeps] = useState<DependencyStatus | null>(null);
  const [asked, setAsked] = useState(false);
  const [autoAdvance, setAutoAdvance] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);

  // Show what is really there as soon as the screen opens. This only reports:
  // moving on by itself is left to "Check again".
  useEffect(() => {
    let live = true;
    api.checkDependencies()
      .then((result) => { if (live) setDeps((d) => d ?? result); })
      .catch((e) => { if (live) setCheckError(friendlyError(e)); });
    return () => { live = false; };
  }, []);

  // Cleared on unmount, so pressing "Get started" first can't be undone later.
  useEffect(() => {
    if (!autoAdvance) return;
    const timer = setTimeout(() => navigateTo('mode_selection'), 2000);
    return () => clearTimeout(timer);
  }, [autoAdvance, navigateTo]);

  const handleCheckAgain = async () => {
    setChecking(true);
    setCheckError(null);
    try {
      const result = await api.checkDependencies();
      setDeps(result);
      setAsked(true);
      // With scans unreadable, stay put so the warning can be read.
      if (result.libreoffice_ok && result.ner_ok !== false && result.tesseract_ok) {
        setAutoAdvance(true);
      }
    } catch (e) {
      setCheckError(friendlyError(e));
    } finally {
      setChecking(false);
    }
  };

  const handleDownload = () => {
    window.electronAPI?.openExternal('https://www.libreoffice.org/download/download-libreoffice/');
  };

  const rows = deps ? dependencyRows(deps) : [];
  const allReady = deps !== null && rows.every((r) => r.ready);
  const canContinue = deps !== null && deps.libreoffice_ok && deps.ner_ok !== false;

  return (
    <div className="space-y-5">
      <PageHeader
        className="mb-0"
        title={allReady ? "You're all set" : 'Almost ready'}
        lead={allReady ? 'Everything the app needs is here.' : 'Here is what is ready and what is missing.'}
      />

      <Card as="section" aria-labelledby="ready-heading">
        <h2 id="ready-heading" className="mb-3 text-base font-semibold text-ink">On this computer</h2>
        {deps ? (
          <ul className="space-y-3">
            {rows.map((row) => (
              <li key={row.id} className="flex gap-3 text-sm">
                {row.ready
                  ? <Check size={20} aria-hidden="true" className="mt-0.5 shrink-0 text-accent" />
                  : <TriangleAlert size={20} aria-hidden="true" className="mt-0.5 shrink-0 text-warning" />}
                <div>
                  <p className="font-semibold text-ink">
                    {row.label}: {row.ready ? 'ready' : 'missing'}
                  </p>
                  <p className="text-muted">{row.detail}</p>
                </div>
              </li>
            ))}
          </ul>
        ) : checkError ? (
          <p className="text-sm text-muted">The check did not finish, so nothing is confirmed.</p>
        ) : (
          <Progress label="Checking what is installed…" />
        )}
      </Card>

      {(deps ? !deps.libreoffice_ok : true) && (
        <Card as="section" aria-labelledby="install-heading" className="space-y-3">
          <h2 id="install-heading" className="text-base font-semibold text-ink">Install LibreOffice</h2>
          <p className="text-sm text-muted">
            LibreOffice is a free program this app uses to open Word documents
            (.doc and .docx). It takes a couple of minutes to install. You only
            need it for Word documents.
          </p>
          <Button variant="secondary" onClick={handleDownload}>
            <Download size={16} aria-hidden="true" /> Download LibreOffice
          </Button>
          <p className="text-sm text-muted">
            After installing, press Check again. There is no need to restart this app.
          </p>
        </Card>
      )}

      {asked && deps && !deps.libreoffice_ok && (
        <Alert tone="warning">
          LibreOffice was not found. Make sure the installation has finished, then check again.
        </Alert>
      )}
      {deps && deps.ner_ok === false && (
        <Alert tone="danger" title="The name finder did not load">
          The app cannot redact safely without it.
          {deps.ner_message && <span className="mt-1 block font-mono text-xs">{deps.ner_message}</span>}
        </Alert>
      )}
      {checkError && <Alert tone="danger">{checkError}</Alert>}

      <div className="flex flex-wrap items-center justify-between gap-3">
        {canContinue && allReady ? (
          <Button onClick={() => navigateTo('mode_selection')}>
            Get started <ArrowRight size={16} aria-hidden="true" />
          </Button>
        ) : (
          <>
            <Button variant="quiet" onClick={() => navigateTo('mode_selection')}>
              {canContinue ? 'Continue without it' : 'Skip for now — I only have PDFs'}
            </Button>
            <Button loading={checking} onClick={handleCheckAgain}>
              {!checking && <RefreshCw size={16} aria-hidden="true" />}
              {checking ? 'Checking…' : 'Check again'}
            </Button>
          </>
        )}
      </div>
    </div>
  );
}
