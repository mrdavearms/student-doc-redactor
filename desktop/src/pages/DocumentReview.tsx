import { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight } from 'lucide-react';
import { useStore } from '../store';
import { Alert, Button, PageHeader } from '../components/ui';
import FailedDocumentsNotice from '../components/FailedDocumentsNotice';
import { AddMissedItem } from '../components/review/AddMissedItem';
import { DocumentNav } from '../components/review/DocumentNav';
import { ReviewItems } from '../components/review/ReviewItems';
import { groupMatches, pagesPhrase, removedItems, stillRemoved } from '../lib/reviewGroups';
import { checkState } from '../lib/reviewStatus';
import type { DocumentPII } from '../types';

function UncheckedWarning({ doc }: { doc: DocumentPII }) {
  const state = checkState(doc);
  if (state === 'complete') return null;
  const pages = doc.unread_pages ?? [];
  const phrase = pagesPhrase(pages);
  const advice = 'Open the document, read what the app could not, and use “Add something the app missed” below for any name or detail you find.';
  if (state === 'unconfirmed') {
    return (
      <Alert tone="warning" title="The app could not confirm that every page was read">
        <p>Something may have been missed. {advice}</p>
      </Alert>
    );
  }
  return (
    <Alert
      tone="warning"
      title={phrase
        ? `${phrase[0].toUpperCase()}${phrase.slice(1)} could not be read in full`
        : 'Some of this document could not be read'}
    >
      <p>
        {phrase
          ? `The app could not read all of the text on ${pages.length === 1 ? 'this page' : 'these pages'}, so names there may be missing from the list. `
          : 'Names in the parts it could not read may be missing from the list. '}
        {advice}
      </p>
    </Alert>
  );
}

function NothingFound({ doc, isPaste }: { doc: DocumentPII; isPaste: boolean }) {
  const thing = isPaste ? 'your text' : 'this document';
  return (
    <Alert
      tone="info"
      title={checkState(doc) === 'complete'
        ? `Nothing was found in ${thing}`
        : 'Nothing was found in the parts the app could read'}
    >
      <p>
        That does not prove there is nothing personal in it. A name spelled differently from
        the one you entered would not be found. Read it through, and add anything you see below.
      </p>
    </Alert>
  );
}

export default function DocumentReview() {
  const {
    detectionResults, currentDocIndex, userSelections, inputMode, workflowMode, reviewedDocs,
    setCurrentDocIndex, markDocReviewed, navigateTo,
  } = useStore();
  const [adding, setAdding] = useState(false);

  // The layout returns to the top on a new screen; a new document is the same screen.
  useEffect(() => {
    const main = document.getElementById('main-content');
    if (main) main.scrollTop = 0;
  }, [currentDocIndex]);

  const doc = detectionResults?.documents[currentDocIndex];
  const matches = doc?.matches;
  const groups = useMemo(() => groupMatches(matches ?? []), [matches]);

  const docPath = doc?.path ?? '';
  const still = useMemo(
    () => stillRemoved(groups, docPath, userSelections), [groups, docPath, userSelections]);

  const isPaste = inputMode === 'paste';
  const isDeidentify = workflowMode === 'deidentify';
  const back = () => navigateTo(isPaste ? 'folder_selection' : 'conversion_status');

  if (!detectionResults || !doc) {
    return (
      <div>
        <PageHeader title="Review what was found" lead="There are no documents to review." />
        <FailedDocumentsNotice failed={detectionResults?.failed_documents ?? []} />
        <Button variant="secondary" className="mt-4" onClick={back}>
          <ArrowLeft size={16} aria-hidden="true" /> Back
        </Button>
      </div>
    );
  }

  const { documents } = detectionResults;
  const isLast = currentDocIndex === documents.length - 1;
  // De-identify puts "Who's who?" before the summary. Every way out of this
  // screen must go through it.
  const nextScreen = isDeidentify ? 'people_review' : 'final_confirmation';
  const nextName = isDeidentify ? 'who’s who' : 'summary';

  const { items: going, notTicked, partly } = removedItems(groups, doc.path, userSelections, still);
  const summary = groups.length === 0
    ? `No items found in ${isPaste ? 'your text' : 'this document'}`
    : `${going.length} of ${groups.length} ${groups.length === 1 ? 'item' : 'items'} will be ${
      isDeidentify ? 'replaced with labels in' : 'removed from'} ${isPaste ? 'your text' : 'this document'}${
      notTicked ? `, including ${notTicked} that ${notTicked === 1 ? 'is' : 'are'} not ticked` : ''}${
      partly ? `. Part of ${partly} other ${partly === 1 ? 'item' : 'items'} will be too` : ''}`;

  const goNext = () => {
    markDocReviewed(doc.path);
    if (isLast) navigateTo(nextScreen);
    else setCurrentDocIndex(currentDocIndex + 1);
  };

  return (
    <div>
      {/* Keyed by document so the heading takes focus and is read out again. */}
      <PageHeader
        key={doc.path}
        title={isPaste ? 'Review what was found' : (
          <>
            Review what was found
            <span className="mt-1 block break-words font-sans text-base font-semibold text-muted">
              <span className="sr-only">: </span>
              {doc.filename}
              {documents.length > 1 && `, document ${currentDocIndex + 1} of ${documents.length}`}
            </span>
          </>
        )}
      />

      {/* Tabbing must not leave a control hidden behind the bar at the bottom. */}
      <div className="space-y-5 [&_button]:scroll-mb-28 [&_input]:scroll-mb-28 [&_select]:scroll-mb-28">
        <FailedDocumentsNotice failed={detectionResults.failed_documents ?? []} />

        {documents.length > 1 && (
          <DocumentNav
            documents={documents}
            current={currentDocIndex}
            reviewed={reviewedDocs}
            disabled={adding}
            onSelect={setCurrentDocIndex}
            skip={isLast ? undefined : { label: `Skip to ${nextName}`, onClick: () => navigateTo(nextScreen) }}
          />
        )}

        <UncheckedWarning doc={doc} />

        {/* Keyed by document: a search or a half-typed item belongs to one document. */}
        {groups.length === 0
          ? <NothingFound doc={doc} isPaste={isPaste} />
          : <ReviewItems key={doc.path} doc={doc} groups={groups} still={still} />}

        <AddMissedItem key={`add:${doc.path}`} doc={doc} documents={documents} onBusyChange={setAdding} />

        <Button variant="quiet" onClick={back} disabled={adding}>
          <ArrowLeft size={16} aria-hidden="true" /> {isPaste ? 'Back to your text' : 'Back to the document list'}
        </Button>
      </div>

      <div className="sticky bottom-0 z-10 -mx-4 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-t-card border border-line bg-surface px-4 py-3">
        <p data-testid="review-summary" className="min-w-0 flex-1 basis-56 text-sm font-semibold text-ink">{summary}</p>
        <div className="flex gap-2">
          {currentDocIndex > 0 && (
            <Button variant="secondary" disabled={adding} onClick={() => setCurrentDocIndex(currentDocIndex - 1)}>
              <ArrowLeft size={16} aria-hidden="true" /> Previous
            </Button>
          )}
          <Button disabled={adding} onClick={goNext}>
            {isLast ? `Continue to ${nextName}` : 'Next document'} <ArrowRight size={16} aria-hidden="true" />
          </Button>
        </div>
      </div>
    </div>
  );
}
