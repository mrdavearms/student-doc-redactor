import { useRef } from 'react';
import { useStore } from '../store';
import { friendlyError } from '../lib/errorMessage';
import { detectionIsCurrent, detectionKey, sourceKey, splitNames } from '../lib/runSource';
import { allDocumentsFailed, failedDocumentsMessage } from '../lib/failedDocuments';
import type { DetectionResults } from '../types';

export interface DetectionSource {
  /** Distinguishes what is being scanned; folded into the fingerprint. */
  fingerprint: Record<string, unknown>;
  /** Performs the detect call. */
  run: (names: {
    student_name: string;
    parent_names: string[];
    family_names: string[];
    organisation_names: string[];
  }, signal: AbortSignal) => Promise<DetectionResults>;
  /** Loading-overlay text. */
  message: string;
}

/**
 * What actually happened when runDetection was called, so a caller can render
 * something true instead of assuming a call that returned meant a scan ran.
 * 'ran'/'reused' both end in a navigateTo() away from the calling screen;
 * 'declined'/'failed' leave the caller exactly where it was, with nothing
 * having changed; 'aborted' means the request was cancelled (Back, unmount,
 * or superseded) and the caller is likely already gone.
 */
export type DetectionOutcome = 'ran' | 'reused' | 'declined' | 'failed' | 'aborted';

/**
 * Fingerprint-aware PII detection, extracted verbatim from
 * ConversionStatus.handleContinue so a future pasted-text pathway can reuse
 * it.
 *
 * The fingerprint is what makes it safe to skip re-detection: matching
 * inputs mean the backend cache still holds the same run, so review
 * decisions and manually added items survive (CLAUDE.md rule 41).
 * ConversionStatus keeps its own auto-advance logic and its own
 * AbortController for the conversion (folder/file processing) request —
 * that trap is local to it (rule 38) and this hook does not touch it.
 */
export function useDetection() {
  const abortRef = useRef<AbortController | null>(null);
  const {
    setDetectionResults, setDetectionParamsKey, keepDetectionForCurrentFiles,
    setLoading, setError, navigateTo,
  } = useStore();

  // Cancels the in-flight detection request, if any, and clears the loading
  // flag it set. runDetection's own `finally` deliberately never clears
  // loading for an aborted request (see below) — an aborted request can't
  // tell whether it was superseded by a newer one that is still legitimately
  // showing the overlay (React StrictMode's dev-only double-invoke) or
  // whether this was a genuine cancel with nothing to follow it. This
  // function IS always the genuine-cancel case (a Back button or an
  // unmount), so it is the one place that can safely clear loading.
  //
  // Guarded to only clear loading when there was actually something of
  // ours in flight to cancel: `loading` is a single global flag shared by
  // unrelated callers elsewhere in the app (e.g. PreviewSection), so calling
  // this with no controller (detection never started) or an
  // already-aborted one (already cancelled once) must not blindly turn off
  // a loading state that may by now belong to something else entirely.
  const abortDetection = () => {
    const ctrl = abortRef.current;
    if (!ctrl || ctrl.signal.aborted) return;
    ctrl.abort();
    setLoading(false);
    // Aborting only abandons the response — the backend endpoint is
    // synchronous and runs to completion, so we no longer know whose results
    // the cache holds. Drop the fingerprint so the next run re-detects rather
    // than reusing results the cache may no longer back (CLAUDE.md rule 41).
    setDetectionParamsKey('');
  };

  const runDetection = async (source: DetectionSource): Promise<DetectionOutcome> => {
    // One request at a time, whatever was pressed twice.
    if (abortRef.current && !abortRef.current.signal.aborted) return 'aborted';

    const before = useStore.getState();
    const {
      studentName, detectionResults, detectionParamsKey, userSelections, currentScreen,
    } = before;
    const parentList = splitNames(before.parentNames);
    const familyList = splitNames(before.familyNames);
    const orgList = splitNames(before.organisationNames);
    const madeFor = detectionKey(before);

    const paramsKey = JSON.stringify({
      ...source.fingerprint,
      // Two folders can convert to the same file paths, so the paths alone
      // do not say which documents these are.
      source: sourceKey(before),
      student: studentName.trim(),
      parents: parentList,
      family: familyList,
      orgs: orgList,
    });

    // Same inputs as the last successful run — reuse the existing results so
    // review decisions and manually added items survive. Safe because the
    // fingerprint is only set by a run that actually published, and is cleared
    // on abort and on any doubt about the cache, so a match means the backend
    // still holds this run.
    const sameInputs = Boolean(detectionResults && detectionParamsKey && paramsKey === detectionParamsKey);
    const reuse = (): DetectionOutcome => {
      const totalMatches = detectionResults!.documents.reduce(
        (sum, d) => sum + d.matches.length, 0);
      navigateTo(totalMatches === 0 ? 'no_pii_found' : 'document_review');
      return 'reused';
    };
    if (sameInputs && detectionIsCurrent(before)) return reuse();

    // Inputs changed — re-detection will reset review work. Warn if any exists.
    if (detectionResults) {
      const hasReviewWork =
        Object.values(userSelections).some((v) => v === false) ||
        detectionResults.documents.some((d) =>
          d.matches.some((m) => m.source === 'manual'));
      if (hasReviewWork && sameInputs) {
        // Same file names and same student, but the files were prepared again.
        // Their content may differ, and only the user can say.
        const readAgain = confirm(
          'Have any of these documents changed since you reviewed them? ' +
          'Press OK to read them again. This will reset your review choices and remove any items you added by hand. ' +
          'Press Cancel only if nothing has changed, to keep your review.'
        );
        if (!readAgain) {
          keepDetectionForCurrentFiles();
          return reuse();
        }
      } else if (hasReviewWork) {
        const proceed = confirm(
          'Your details have changed, so the app needs to look for personal information again. ' +
          'This will reset your review choices and remove any items you added by hand. Continue?'
        );
        if (!proceed) return 'declined';
      }
    }

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    // From here the engine may replace what it holds, even if this answer is
    // never used. Items are sent by position, so the old list must not be run.
    useStore.setState({ detectionMadeFor: '', detectionParamsKey: '' });
    setLoading(true, source.message);
    // The page is only aborted once it has faded out, so an answer can still
    // arrive after the user has left. It must also match what was asked for.
    const stillWanted = () => {
      const now = useStore.getState();
      return !ctrl.signal.aborted && now.currentScreen === currentScreen && detectionKey(now) === madeFor;
    };
    try {
      const detection = await source.run({
        student_name: studentName,
        parent_names: parentList,
        family_names: familyList,
        organisation_names: orgList,
      }, ctrl.signal);

      // If the user navigated away (Back) mid-request, do not force-navigate.
      if (!stillWanted()) return 'aborted';

      // Nothing was scanned at all. Going on to "nothing to redact" would
      // call an unread folder clean; stay here and say which files failed.
      if (allDocumentsFailed(detection)) {
        setError(failedDocumentsMessage(detection.failed_documents));
        return 'failed';
      }

      setDetectionResults(detection, madeFor);
      setDetectionParamsKey(paramsKey);
      const totalMatches = detection.documents.reduce((sum, d) => sum + d.matches.length, 0);
      if (totalMatches === 0) {
        navigateTo('no_pii_found');
      } else {
        navigateTo('document_review');
      }
      return 'ran';
    } catch (e) {
      if ((e as { name?: string })?.name !== 'AbortError' && stillWanted()) {
        setError(friendlyError(e));
        return 'failed';
      }
      return 'aborted';
    } finally {
      // Deliberately skip clearing loading when THIS request was the one
      // aborted: abortDetection() (above) already cleared it for a genuine
      // cancel, and if this request was instead superseded by a newer one
      // (StrictMode's double-invoke), the newer request's own loading state
      // is still live and must not be stomped on here.
      if (!ctrl.signal.aborted) {
        setLoading(false);
        // Finished: nothing is left to cancel. Without this, leaving the screen
        // "cancelled" the completed run and threw its fingerprint away.
        if (abortRef.current === ctrl) abortRef.current = null;
      }
    }
  };

  return { runDetection, abortDetection };
}
