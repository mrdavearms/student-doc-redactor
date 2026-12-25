import { useState, useRef, useEffect, useCallback } from 'react';
import { ArrowLeft, ShieldCheck, Bot, Search } from 'lucide-react';
import { useStore } from '../store';
import { api, RunInProgressError } from '../api';
import { friendlyError } from '../lib/errorMessage';
import { basename, dirname, isSamePath, joinPath, stem } from '../lib/paths';
import { suggestRedactedFilename, suggestDeidentifiedFilename } from '../lib/filename';
import { countsInPlainWords, groupMatches, removedItems } from '../lib/reviewGroups';
import { checkState } from '../lib/reviewStatus';
import { detectionIsCurrent, detectionKey, splitNames } from '../lib/runSource';
import { readCleanText } from '../lib/finishPaste';
import { holdSensitive } from '../lib/pasteResult';
import HelpTip from '../components/HelpTip';
import RedactionProgress from '../components/RedactionProgress';
import CancelledRun, { type CancelOutcome } from '../components/CancelledRun';
import { filesNeverOpened, leftOutCount } from '../lib/finishNotChecked';
import { Alert, Button, Card, Dialog, PageHeader, cn } from '../components/ui';
import { whileRunInProgress } from '../lib/finishRun';
import { pagesText } from '../lib/finishVerdict';

export default function FinalConfirmation() {
  const {
    detectionResults, userSelections, folderPath, studentName,
    parentNames, familyNames, organisationNames, redactHeaderFooter,
    inputMode, filePath, pastedText, workflowMode,
    personRoles, personCustomLabels, ignoredPeople, peopleAutoSkippedKey,
    navigateTo, setRedactionResults, setDeidentifyResults, setError,
    lastOutputPath, setLastOutputPath, setIsProcessing, setLoading, setPasteOutput,
    conversionResults, loading, isProcessing,
  } = useStore();

  const isDeidentify = workflowMode === 'deidentify';
  const outputSubfolder = isDeidentify ? 'deidentified' : 'redacted';
  // Three input modes, not two — see CLAUDE.md rule about FinalConfirmation's
  // branching. isFileMode/isPaste are checked explicitly wherever the choice
  // matters, rather than inferring "folder" from "!isFileMode".
  const isPaste = inputMode === 'paste';

  const [outputMode, setOutputMode] = useState<'default' | 'custom'>('default');
  const [customPath, setCustomPath] = useState('');
  // Single-document mode: the full path chosen in the Save As dialog, or null
  // while the default (a 'redacted' subfolder, backend-generated name) applies.
  const [savePath, setSavePath] = useState<string | null>(null);
  const [redacting, setRedacting] = useState(false);
  const cancelRequestedRef = useRef(false);
  const [cancelPending, setCancelPending] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const [cancelOutcome, setCancelOutcome] = useState<CancelOutcome | null>(null);
  const [askingCancel, setAskingCancel] = useState(false);
  // Another run holds the engine: said here, beside the button that was pressed.
  const [busy, setBusy] = useState('');

  // Which run the screen is waiting for. Leaving moves it on, so an answer
  // that comes later is dropped, names and all.
  const currentRun = useRef(0);
  const coverIsOurs = useRef(false);
  useEffect(() => () => {
    currentRun.current++;
    if (coverIsOurs.current) {
      coverIsOurs.current = false;
      setLoading(false);
    }
  }, [setLoading]);

  // Clear any stale errors when this screen mounts
  useEffect(() => {
    setError(null);
  }, [setError]);

  const handleBrowseOutput = useCallback(async () => {
    const selected = await window.electronAPI?.selectFolder();
    if (selected) {
      setCustomPath(selected);
      setOutputMode('custom');
    }
  }, []);

  const isFileMode = inputMode === 'file';

  const handleSaveAs = useCallback(async () => {
    const names = [
      studentName,
      ...parentNames.split(','),
      ...familyNames.split(','),
      ...organisationNames.split(','),
    ].map((n) => n.trim()).filter(Boolean);
    const suggestedName = isDeidentify
      ? suggestDeidentifiedFilename(stem(filePath), names)
      : suggestRedactedFilename(stem(filePath), names);
    const selected = await window.electronAPI?.saveFileAs?.(
      joinPath(folderPath, suggestedName),
      isDeidentify ? 'txt' : 'pdf',
    );
    if (!selected) return;
    // The dialog opens in the source document's own folder, so the original is
    // right there to be picked. Writing over it would destroy the only
    // unredacted copy, so refuse here rather than let the run fail.
    if (isSamePath(selected, filePath)) {
      setError(
        "That's the original document. Choose a different name or folder so " +
        'your unredacted copy is kept.'
      );
      return;
    }
    setSavePath(selected);
  }, [filePath, folderPath, studentName, parentNames, familyNames,
      organisationNames, isDeidentify, setError]);

  if (!detectionResults) return null;

  // A word count is the paste-appropriate stand-in for the document-count
  // tile below — "1 document" is meaningless for a single pasted slab.
  const pastedWordCount = pastedText.trim() ? pastedText.trim().split(/\s+/).length : 0;

  // Count selected items by category
  const categoryCounts: Record<string, number> = {};
  let totalSelected = 0;

  for (const doc of detectionResults.documents) {
    doc.matches.forEach((_, idx) => {
      const key = `${doc.path}_${idx}`;
      if (userSelections[key]) {
        totalSelected++;
      }
    });
    // Counted in rows, as on the review screen: detection reports a text once
    // per line, so a count of matches is neither items nor places.
    for (const item of removedItems(groupMatches(doc.matches), doc.path, userSelections).items) {
      const [category] = item.categories;
      categoryCounts[category] = (categoryCounts[category] || 0) + 1;
    }
  }

  // Derive the default output path for display
  const defaultOutputDisplay = joinPath(folderPath, outputSubfolder);

  // A custom folder was chosen in folder mode but no path picked yet. Folder
  // mode only — paste has no output-folder UI at all (see isPaste below), so
  // this must not fall through to it via a bare `!isFileMode`.
  const outputIncomplete = !isFileMode && !isPaste && outputMode === 'custom' && !customPath;

  // De-identify can legitimately run with nothing selected: the user came from
  // the "nothing found" screen and still wants the plain-text conversion.
  // Redaction with nothing selected would just copy the file, so stays blocked.
  const nothingSelected = totalSelected === 0;
  const canProceed = (isDeidentify || !nothingSelected) && !outputIncomplete;

  // Back is three-way. Nothing detected at all -> the "nothing found" screen,
  // never an empty review list. Otherwise de-identify came via "Who's who?"
  // and should return there, not skip back over it.
  const totalMatches = detectionResults.documents.reduce(
    (sum, d) => sum + d.matches.length, 0,
  );
  // If the people screen auto-skipped (nobody to classify), going Back to it
  // would land on an empty screen — go to the review instead.
  const peopleSkipped =
    peopleAutoSkippedKey === `people:${folderPath}:${studentName}`;
  const backTarget = totalMatches === 0
    ? 'no_pii_found'
    : isDeidentify && !peopleSkipped ? 'people_review' : 'document_review';

  const handleRedact = async () => {
    const now = useStore.getState();
    // The store, not a prop: two presses can land before the screen redraws.
    if (now.isProcessing || now.loading) return;
    // Last check before anything is written: these findings must have been made
    // for exactly this source and these names.
    if (!detectionIsCurrent(now)) {
      now.setDetectionParamsKey('');
      navigateTo('folder_selection');
      setError(
        'The documents or names have changed since the app last searched, so nothing was saved. ' +
        'Check the details below, then press Start Processing to search again.'
      );
      return;
    }
    const mine = ++currentRun.current;
    const madeFor = detectionKey(now);
    // Only use an answer if the user is still here waiting for it. The screen
    // can close, or be fading out, with the request still going.
    const wanted = () => {
      const s = useStore.getState();
      return mine === currentRun.current && s.currentScreen === now.currentScreen
        && detectionKey(s) === madeFor;
    };
    setBusy('');
    setAskingCancel(false);
    // Paste has no documents, no cancel endpoint, and no output folder — it
    // takes its own short-lived path entirely separate from the
    // redacting/isProcessing/cancel scaffolding the document pathways need.
    if (isPaste) {
      // The Sidebar's pathway-change link is outside the loading cover (which
      // only covers <main>), so isProcessing hides it for the whole request.
      setIsProcessing(true);
      coverIsOurs.current = true;
      setLoading(true, isDeidentify ? 'De-identifying your text…' : 'Blacking out your text…');
      try {
        const result = await whileRunInProgress(() => api.cleanText({
          mode: workflowMode,
          student_name: studentName,
          selected_keys: Object.entries(userSelections)
            .filter(([, on]) => on).map(([k]) => k),
          parent_names: splitNames(parentNames),
          family_names: splitNames(familyNames),
          organisation_names: splitNames(organisationNames),
          person_roles: personRoles,
          person_custom_labels: personCustomLabels,
          ignored_people: ignoredPeople,
        }));
        if (!wanted()) return;
        const { names, output } = readCleanText(result);
        holdSensitive(names);
        setPasteOutput(output);
        navigateTo('completion');
      } catch (e) {
        if (!wanted()) return;
        if (e instanceof RunInProgressError) setBusy(friendlyError(e));
        else setError(friendlyError(e));
      } finally {
        if (coverIsOurs.current && mine === currentRun.current) {
          coverIsOurs.current = false;
          setLoading(false);
        }
        setIsProcessing(false);
      }
      return;
    }

    setRedacting(true);
    setIsProcessing(true);
    cancelRequestedRef.current = false;
    setCancelPending(false);
    // Single-document mode uses the Save As choice (folder + filename);
    // folder mode uses the radio buttons (folder only).
    const chosenFolder = isFileMode
      ? (savePath ? dirname(savePath) : null)
      : (outputMode === 'custom' && customPath ? customPath : null);
    const chosenFilename = isFileMode && savePath ? basename(savePath) : null;
    const resolvedOutputPath = chosenFolder ?? joinPath(folderPath, outputSubfolder);
    setLastOutputPath(resolvedOutputPath);
    try {
      const selectedKeys: string[] = [];
      for (const doc of detectionResults.documents) {
        doc.matches.forEach((_, idx) => {
          const key = `${doc.path}_${idx}`;
          if (userSelections[key]) selectedKeys.push(key);
        });
      }

      const common = {
        folder_path: folderPath,
        student_name: studentName,
        parent_names: splitNames(parentNames),
        family_names: splitNames(familyNames),
        organisation_names: splitNames(organisationNames),
        redact_header_footer: redactHeaderFooter,
        documents: detectionResults.documents.map((d) => d.path),
        selected_keys: selectedKeys,
        folder_action: null,
        custom_output_path: chosenFolder,
        custom_output_filename: chosenFilename,
      };

      if (isDeidentify) {
        const results = await whileRunInProgress(() => api.deidentify({
          ...common,
          person_roles: personRoles,
          person_custom_labels: personCustomLabels,
          ignored_people: ignoredPeople,
        }));
        if (!wanted()) return;
        if (results.cancelled) {
          setCancelOutcome({
            kind: 'results',
            results,
            // The engine works in the order it was given and stops between
            // documents, so what has no result was never started.
            notStarted: detectionResults.documents
              .slice(results.document_results.length).map((d) => d.filename),
          });
          setDeidentifyResults(results);
          setCancelled(true);
          return;
        }
        setDeidentifyResults(results);
        navigateTo('completion');
        return;
      }

      const results = await whileRunInProgress(() => api.redact({
        ...common,
        detected_pii: Object.fromEntries(
          detectionResults.documents.map((d) => [d.path, d.matches])
        ),
      }));

      if (!wanted()) return;
      // Trust the backend's authoritative signal, NOT whether Cancel was
      // clicked: if the run finished before the flag was seen (or the cancel
      // POST failed), results.cancelled is false and every document completed —
      // those are valid, complete redactions, so fall through to completion
      // rather than mislabelling them as partial output the user should delete.
      if (results.cancelled) {
        // The backend stopped between documents, so its results ARE the
        // accurate record of what was written — no directory guessing needed.
        const done = new Set(results.document_results.map((d) => d.source_path));
        setCancelOutcome({
          kind: 'results',
          results,
          notStarted: detectionResults.documents
            .filter((d) => !done.has(d.path)).map((d) => d.filename),
        });
        setRedactionResults(results);
        setCancelled(true);
        return;
      }

      setRedactionResults(results);
      navigateTo('completion');
    } catch (e) {
      if (!wanted()) return;
      if (cancelRequestedRef.current) {
        // Cancel was requested but the request itself failed — fall back to
        // listing whatever redaction outputs exist on disk.
        try {
          const list = await api.cleanupList(resolvedOutputPath);
          setCancelOutcome({ kind: 'error', files: list.files });
        } catch {
          // Not the same as "nothing was written".
          setCancelOutcome({ kind: 'error', files: null });
        }
        setCancelled(true);
      } else {
        if (/no cached detection data/i.test(e instanceof Error ? e.message : '')) {
          // Server-side cache is gone — force a fresh detection run next time
          // (see Task 6; without this the wizard can loop forever).
          useStore.getState().setDetectionParamsKey('');
        }
        if (e instanceof RunInProgressError) setBusy(friendlyError(e));
        else setError(friendlyError(e));
      }
    } finally {
      setRedacting(false);
      setAskingCancel(false);
      setIsProcessing(false);
    }
  };

  if (cancelled) {
    return (
      <CancelledRun
        outcome={cancelOutcome}
        outputFolder={lastOutputPath}
        deidentify={isDeidentify}
        selectedCommonWord={detectionResults.documents.some((d) =>
          d.matches.some((m, i) => m.common_word && userSelections[`${d.path}_${i}`]))}
        neverOpened={filesNeverOpened(conversionResults, detectionResults)}
        leftOut={leftOutCount(conversionResults, detectionResults)}
        onDone={() => {
          setCancelled(false);
          setCancelOutcome(null);
          navigateTo('document_review');
        }}
      />
    );
  }

  if (redacting) {
    return (
      <div className="flex min-h-[60vh] flex-col items-center justify-center">
        <RedactionProgress totalDocuments={detectionResults.documents.length} isDeidentify={isDeidentify} />
        <div className="mt-8 w-full max-w-md">
          <Button variant="secondary" disabled={cancelPending} onClick={() => setAskingCancel(true)}>
            {cancelPending ? 'Stopping after current document…' : 'Cancel'}
          </Button>
          <p className="mt-2 text-sm text-muted">
            Cancel stops the run after the document being worked on. Documents
            already finished stay in the output folder.
          </p>
        </div>
        <Dialog
          open={askingCancel}
          onClose={() => setAskingCancel(false)}
          title="Stop after the current document?"
          footer={
            <div className="flex justify-end gap-2">
              <Button variant="secondary" data-autofocus onClick={() => setAskingCancel(false)}>
                Keep going
              </Button>
              <Button
                variant="danger"
                onClick={async () => {
                  setAskingCancel(false);
                  cancelRequestedRef.current = true;
                  setCancelPending(true);
                  try {
                    await api.cancelRedaction();
                  } catch {
                    // The backend may have already finished — the in-flight
                    // response resolves normally and is handled there.
                  }
                }}
              >
                Stop the run
              </Button>
            </div>
          }
        >
          <p className="text-sm">
            The document being worked on is finished first. Documents already
            {isDeidentify ? ' de-identified' : ' blacked out'} stay in the output folder.
          </p>
        </Dialog>
      </div>
    );
  }

  const documentCount = detectionResults.documents.length;
  const chosenPath = isFileMode
    ? savePath ?? defaultOutputDisplay
    : outputMode === 'custom' ? customPath : defaultOutputDisplay;
  const unread = detectionResults.documents.filter((d) => checkState(d) !== 'complete');
  const notScanned = detectionResults.failed_documents?.length ?? 0;

  const radio = (value: 'default' | 'custom') => cn(
    'flex cursor-pointer items-start gap-3 rounded-control border p-3.5',
    outputMode === value ? 'border-accent bg-primary-50' : 'border-line hover:bg-paper',
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title="Check, then save"
        lead={isPaste
          ? (isDeidentify
              ? 'Review your selections before replacing names in your text.'
              : 'Review your selections before blacking out your text.')
          : isDeidentify
          ? 'Review your selections before creating the text files with names replaced.'
          : 'Review your selections before creating blacked-out copies.'}
      />

      <Card as="section" aria-labelledby="will-h">
        <h2 id="will-h" className="mb-3 text-lg font-semibold text-ink">What will happen</h2>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 text-sm">
          <dt className="text-muted">{isPaste ? 'Words' : 'Documents'}</dt>
          <dd className="font-semibold text-ink">{isPaste ? pastedWordCount : documentCount}</dd>
          <dt className="text-muted">{isDeidentify ? 'Items to replace' : 'Items to black out'}</dt>
          <dd className="font-semibold text-ink">{totalSelected}</dd>
          <dt className="text-muted">Saved to</dt>
          <dd className="break-all font-mono text-ink">
            {isPaste ? (
              <span className="font-sans">Nothing is saved until you choose to on the next screen.</span>
            ) : chosenPath || <span className="font-sans">No folder chosen yet</span>}
          </dd>
          {isDeidentify && !isPaste && (
            <>
              <dt className="text-muted">Name key saved to</dt>
              <dd className="text-ink">
                <span className="break-all font-mono">{folderPath}</span>
                <span className="block text-muted">
                  With your originals, never in the output folder. Its name starts DO-NOT-UPLOAD.
                </span>
              </dd>
            </>
          )}
          {!isPaste && (
            <>
              <dt className="text-muted">Your originals</dt>
              <dd className="text-ink">Are not changed.</dd>
            </>
          )}
        </dl>
      </Card>

      {(unread.length > 0 || notScanned > 0) && (
        <Alert tone="warning" title="Not everything could be read">
          {unread.map((d) => (
            <p key={d.path} className="break-words">
              {d.filename}: {checkState(d) === 'unconfirmed'
                ? 'the app could not confirm that every page was read.'
                : d.unread_pages?.length
                ? `${pagesText(d.unread_pages)} could not be read.`
                : 'not fully checked.'}
            </p>
          ))}
          {notScanned > 0 && (
            <p>
              {notScanned} document{notScanned === 1 ? '' : 's'} could not be scanned
              and will not be in the output.
            </p>
          )}
        </Alert>
      )}

      <Card as="section" aria-labelledby="cat-h">
        <h2 id="cat-h" className="mb-3 text-lg font-semibold text-ink">
          {isDeidentify ? 'What will be replaced' : 'What will be blacked out'}
        </h2>
        {Object.keys(categoryCounts).length > 0 ? (
          <ul className="space-y-1 text-sm">
            {countsInPlainWords(categoryCounts)
              .map(([category, count]) => (
                <li key={category} className="flex justify-between gap-3">
                  <span className="text-ink">{category}</span>
                  <span className="font-semibold text-ink">{count} {count === 1 ? 'item' : 'items'}</span>
                </li>
              ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">No items are selected.</p>
        )}
      </Card>

      {/* A paste has no output folder and nothing is written until the user
          chooses to save it on the completion screen. */}
      {!isPaste && (
        <Card as="section" aria-labelledby="out-h">
          <div className="mb-3 flex items-center gap-2">
            <h2 id="out-h" className="text-lg font-semibold text-ink">
              {isDeidentify
                ? (isFileMode ? 'Save the text file as' : 'Save the text files to')
                : (isFileMode ? 'Save the blacked-out copy as' : 'Save the blacked-out copies to')}
            </h2>
            <HelpTip
              text={isDeidentify
                ? "De-identified text files are saved separately — your original files are never modified. By default they go in a 'deidentified' folder inside your source folder."
                : "Redacted copies are saved separately — your original files are never modified. By default they go in a 'redacted' folder inside your source folder."}
            />
          </div>

          {isFileMode ? (
            <div className="space-y-3">
              <p className="text-sm text-muted">
                {savePath
                  ? 'Saving to your chosen location (shown above).'
                  : `A "${outputSubfolder}" folder inside the document's own folder. The file name has the student's details taken out automatically.`}
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="secondary" onClick={handleSaveAs}>
                  <Search size={16} aria-hidden="true" />
                  {savePath ? 'Change location or name' : 'Choose where to save…'}
                </Button>
                {savePath && (
                  <Button variant="quiet" onClick={() => setSavePath(null)}>Use the default instead</Button>
                )}
              </div>
            </div>
          ) : (
            <fieldset className="space-y-2.5">
              <legend className="sr-only">Where to save</legend>
              <label className={radio('default')}>
                <input
                  type="radio" name="outputMode" checked={outputMode === 'default'}
                  onChange={() => setOutputMode('default')} className="mt-0.5 h-5 w-5 accent-accent"
                />
                <span className="min-w-0 flex-1 text-sm">
                  <span className="block font-semibold text-ink">Inside the source folder</span>
                  <span className="block text-muted">
                    A "{outputSubfolder}" folder is created beside your original files.
                  </span>
                </span>
              </label>
              <label className={radio('custom')}>
                <input
                  type="radio" name="outputMode" checked={outputMode === 'custom'}
                  onChange={() => setOutputMode('custom')} className="mt-0.5 h-5 w-5 accent-accent"
                />
                <span className="min-w-0 flex-1 text-sm">
                  <span className="block font-semibold text-ink">Choose a different location</span>
                  <span className="block text-muted">Any folder on your computer.</span>
                </span>
              </label>
              {outputMode === 'custom' && (
                <Button variant="secondary" onClick={handleBrowseOutput}>
                  <Search size={16} aria-hidden="true" /> Browse for a folder
                </Button>
              )}
            </fieldset>
          )}
        </Card>
      )}

      {isDeidentify && nothingSelected && (
        <Alert tone="warning" title="Nothing is selected, so nothing will be replaced">
          You will get the document&apos;s text exactly as it is. Read it before
          sharing it or pasting it into an AI tool.
        </Alert>
      )}
      {!isDeidentify && nothingSelected && (
        <Alert tone="warning">Nothing is selected, so there is nothing to black out.</Alert>
      )}

      {isDeidentify && (
        <Alert tone="info">
          {isPaste
            ? 'A name key is also shown on the next screen, so you can turn the labels back into names later. Keep it private and never paste it into an AI tool.'
            : 'A private key file is also saved with your originals, so you can turn the labels back into names later. Never upload it.'}
        </Alert>
      )}

      {busy && <Alert tone="warning">{busy}</Alert>}

      <div className="flex justify-between pt-1">
        <Button variant="secondary" onClick={() => navigateTo(backTarget)} disabled={loading}>
          <ArrowLeft size={16} aria-hidden="true" /> Back
        </Button>
        <Button onClick={handleRedact} disabled={!canProceed || loading || isProcessing}>
          {isDeidentify ? <Bot size={16} aria-hidden="true" /> : <ShieldCheck size={16} aria-hidden="true" />}
          {isPaste
            ? (isDeidentify ? 'Replace names in my text' : 'Black out my text')
            : isDeidentify ? 'Replace names and save' : 'Black out and save'}
        </Button>
      </div>
    </div>
  );
}
