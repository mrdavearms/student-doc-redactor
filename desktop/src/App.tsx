import { useEffect, useState } from 'react';
import Layout from './components/Layout';
import { Alert, Button, Progress } from './components/ui';
import UpdateBanner from './components/UpdateBanner';
import UpdateCard from './components/UpdateCard';
import { useStore } from './store';
import { useUpdater } from './hooks/useUpdater';
import { api, BackendUnreachableError } from './api';
import { buildFaultReportUrl } from './lib/faultReport';
import Setup from './pages/Setup';
import ModeSelection from './pages/ModeSelection';
import FolderSelection from './pages/FolderSelection';
import ConversionStatus from './pages/ConversionStatus';
import TextScan from './pages/TextScan';
import DocumentReview from './pages/DocumentReview';
import FinalConfirmation from './pages/FinalConfirmation';
import Completion from './pages/Completion';
import DeidentifyCompletion from './pages/DeidentifyCompletion';
import PasteCompletion from './pages/PasteCompletion';
import NoPiiFound from './pages/NoPiiFound';
import PeopleReview from './pages/PeopleReview';
import RestoreNames from './pages/RestoreNames';

function App() {
  const currentScreen = useStore((s) => s.currentScreen);
  const navigateTo = useStore((s) => s.navigateTo);
  const error = useStore((s) => s.error);
  const setError = useStore((s) => s.setError);
  const { updateState, checkForUpdates, restartAndInstall, downloadLatest, dismiss } = useUpdater();
  const [depsChecked, setDepsChecked] = useState(false);
  const backendReachable = useStore((s) => s.backendReachable);
  const setBackendReachable = useStore((s) => s.setBackendReachable);
  const workflowMode = useStore((s) => s.workflowMode);
  const inputMode = useStore((s) => s.inputMode);
  const [appVersion, setAppVersion] = useState('');

  useEffect(() => {
    window.electronAPI?.getAppVersion?.().then(setAppVersion).catch(() => {});
  }, []);

  const reportFault = (friendlyMessage: string) => {
    window.electronAPI?.openExternal(buildFaultReportUrl({
      appVersion,
      screen: currentScreen,
      workflowMode,
      friendlyMessage,
    }));
  };

  // On mount: check dependencies and redirect to setup if LibreOffice is missing
  useEffect(() => {
    api.checkDependencies()
      .then((deps) => {
        if (!deps.libreoffice_ok
            && (currentScreen === 'mode_selection' || currentScreen === 'folder_selection')) {
          navigateTo('setup');
        }
      })
      .catch((err) => {
        if (err instanceof BackendUnreachableError) {
          setBackendReachable(false);
        } else {
          console.warn('Dep check failed:', err.message);
        }
      })
      .finally(() => setDepsChecked(true));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Poll /api/health every 5s while the backend is unreachable; clear flag on recovery.
  useEffect(() => {
    if (backendReachable) return;
    const interval = setInterval(async () => {
      try {
        await api.health();
        setBackendReachable(true);
      } catch {
        // Still down; keep polling
      }
    }, 5000);
    return () => clearInterval(interval);
  }, [backendReachable, setBackendReachable]);

  const renderScreen = () => {
    switch (currentScreen) {
      case 'setup':              return <Setup />;
      case 'mode_selection':     return <ModeSelection />;
      case 'folder_selection':   return <FolderSelection />;
      case 'conversion_status':  return <ConversionStatus />;
      case 'text_scan':          return <TextScan />;
      case 'document_review':    return <DocumentReview />;
      case 'no_pii_found':       return <NoPiiFound />;
      case 'people_review':      return <PeopleReview />;
      case 'final_confirmation': return <FinalConfirmation />;
      case 'restore_names':      return <RestoreNames />;
      case 'completion':
        if (inputMode === 'paste') return <PasteCompletion />;
        return workflowMode === 'deidentify' ? <DeidentifyCompletion /> : <Completion />;
    }
  };

  // Until the dependency check answers we don't know whether to show the
  // landing screen or Setup, so the screen slot holds a placeholder. The
  // check can take several seconds on first launch (the language model loads
  // behind it), and a blank window for that long reads as a crash.
  const startingUp = (
    <div className="mx-auto max-w-xs py-24 text-center">
      <Progress label="Starting up…" />
      <p className="mt-3 text-sm text-muted">The first start can take a little while.</p>
    </div>
  );

  return (
    <Layout updateState={updateState} onCheckForUpdates={checkForUpdates}>
      {/* On the landing screen the update gets a full card, so it can't be
          scrolled past; everywhere else it's the banner. Never both — two
          notices for one update reads as two updates. */}
      {currentScreen === 'mode_selection' ? (
        <UpdateCard
          updateState={updateState}
          onRestart={restartAndInstall}
          onDismiss={dismiss}
          onDownloadLatest={downloadLatest}
        />
      ) : (
        <UpdateBanner
          updateState={updateState}
          onRestart={restartAndInstall}
          onDismiss={dismiss}
          onDownloadLatest={downloadLatest}
        />
      )}

      {!backendReachable && (
        <Alert tone="warning" className="mb-4" title="The redaction engine isn't responding">
          <p>Please wait a moment, or restart the app if this keeps happening.</p>
          <Button
            variant="quiet"
            size="sm"
            className="-ml-3"
            onClick={() => reportFault("The redaction engine isn't responding.")}
          >
            Report this problem
          </Button>
        </Alert>
      )}

      {/* Global error message */}
      {error && (
        <Alert tone="danger" className="mb-4">
          <p>{error}</p>
          <div className="-ml-3 flex gap-2">
            <Button variant="quiet" size="sm" onClick={() => reportFault(error)}>
              Report this problem
            </Button>
            <Button variant="quiet" size="sm" onClick={() => setError(null)}>
              Dismiss
            </Button>
          </div>
        </Alert>
      )}
      {depsChecked ? renderScreen() : startingUp}
    </Layout>
  );
}

export default App;
