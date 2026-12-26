/** The "Before you share" items, shared by the completion and cancelled screens. */
import type { ReactNode } from 'react';
import type {
  DeidentifyDocumentResult, DeidentifyResults, DocumentResult, RedactionResults,
} from '../types';
import { friendlyDocumentError, verificationCouldNotRun } from '../lib/errorMessage';
import { keyPanelWording } from '../lib/keyPanelWording';
import { basename } from '../lib/paths';
import { showFolderHoldsOriginals } from '../lib/redactFolderWarning';
import { ocrWarningLine } from '../lib/ocrWarningLine';
import { pagesText } from '../lib/finishVerdict';
import {
  earlierOutput, earlierWarning, hasStaleOutput, isUnchecked, scanMessages, staleWarning, unreadMessages,
} from '../lib/finishDocuments';
import { KeyNotice } from './FinishNotices';
import type { ShareItem } from './FinishParts';

function earlierCopiesItem(docs: (DocumentResult | DeidentifyDocumentResult)[]): ShareItem[] {
  const earlier = docs.filter((d) => d.success && earlierOutput(d));
  if (earlier.length === 0) return [];
  return [{
    id: 'earlier',
    level: 'warning',
    title: 'Another file with a similar name is in the folder',
    children: (
      <ul>
        {earlier.map((d, i) => <li key={i}>{d.document_name}: {earlierWarning(d)}</li>)}
      </ul>
    ),
  }];
}

export function redactShareItems(
  r: RedactionResults,
  { selectedCommonWord, neverOpened }: { selectedCommonWord: boolean; neverOpened: number },
): ShareItem[] {
  // Documents that errored outright; failed checks have their own item.
  const erroredDocs = r.document_results.filter(
    (d) => !d.success && d.verification_failures.length === 0
  );
  const holdsOriginals = showFolderHoldsOriginals(r.output_folder_holds_originals);

  const items: ShareItem[] = [];

  const stale = r.document_results.filter(hasStaleOutput);
  if (stale.length > 0) {
    items.push({
      id: 'stale',
      level: 'danger',
      title: 'An older, unchecked file is still in the folder',
      children: (
        <ul>
          {stale.map((d, i) => <li key={i}>{d.document_name}: {staleWarning(d)}</li>)}
        </ul>
      ),
    });
  }

  if (r.verification_failures.length > 0) {
    items.push({
      id: 'verification',
      level: 'danger',
      title: `${r.verification_failures.length} check${r.verification_failures.length === 1 ? '' : 's'} did not pass`,
      children: (
        <>
          {/* "Found text still visible" and "the checker could not run" need
              different wording: the second says nothing about the file. */}
          {r.verification_failures.some((f) => !verificationCouldNotRun(f.message)) && (
            <p>The original text may still be present in these files. Review the log and check manually.</p>
          )}
          {r.verification_failures.some((f) => verificationCouldNotRun(f.message)) && (
            <p>
              The text checker could not run on this computer, so some files could not be
              confirmed clean. Open them and check by eye.
            </p>
          )}
          <p>
            A file that did not pass is set aside with UNVERIFIED in its name, so it
            is not mistaken for a finished one.
          </p>
          <ul className="mt-1">
            {r.verification_failures.map((f, i) => (
              <li key={i}>{f.filename}: {friendlyDocumentError(f.message)}</li>
            ))}
          </ul>
        </>
      ),
    });
  }

  if (erroredDocs.length > 0) {
    items.push({
      id: 'errored',
      level: 'danger',
      title: `${erroredDocs.length} document${erroredDocs.length === 1 ? '' : 's'} could not be blacked out`,
      children: (
        <>
          <p>No blacked-out copy was made. Your originals are unchanged: do not share them.</p>
          <ul className="mt-1">
            {erroredDocs.map((d, i) => (
              <li key={i}>{d.document_name}: {friendlyDocumentError(d.error_message)}</li>
            ))}
          </ul>
        </>
      ),
    });
  }

  if (holdsOriginals) {
    items.push({
      id: 'holds-originals',
      level: 'danger',
      title: "Don't share this folder",
      children: (
        <p>
          <span className="font-semibold">Your output folder also holds your original documents</span>
          {' '}and <span className="font-semibold">redaction_log.txt</span>, which lists every name
          that was removed. Don&apos;t share the folder itself. Send the individual PDFs.
        </p>
      ),
    });
  }

  const named = r.document_results.filter((d) => d.success && d.name_may_be_in_file_name);
  if (named.length > 0) {
    items.push({
      id: 'file-name',
      level: 'warning',
      title: 'A file name may still show a name',
      children: (
        <>
          <p>The inside of the file was checked. Rename the file before you share it.</p>
          <ul>
            {named.map((d, i) => (
              <li key={i} className="break-all">{d.output_path ? basename(d.output_path) : d.document_name}</li>
            ))}
          </ul>
        </>
      ),
    });
  }

  items.push(...earlierCopiesItem(r.document_results));

  const unchecked = r.document_results.filter(isUnchecked);
  if (unchecked.length > 0) {
    items.push({
      id: 'unread',
      level: 'warning',
      title: unchecked.some((d) => (d.unmatched_selections ?? 0) > 0)
        ? 'Some documents were not fully checked' : 'Some pages could not be read',
      children: (
        <ul>
          {unchecked.map((d, i) => (
            <li key={i}>
              {d.document_name}: {unreadMessages(d).join(' ')
                || (d.unread_pages?.length
                  ? `${pagesText(d.unread_pages)} could not be read. Check by eye before sharing.`
                  : 'not fully checked. Check by eye before sharing.')}
            </li>
          ))}
        </ul>
      ),
    });
  }

  if (neverOpened > 0) {
    items.push({
      id: 'never-opened',
      level: 'warning',
      title: `${neverOpened} file${neverOpened === 1 ? ' was' : 's were'} not looked at`,
      children: <p>They are listed under &quot;Files not checked&quot; below.</p>,
    });
  }

  if (r.ocr_warnings.length > 0) {
    items.push({
      id: 'scanned',
      level: 'warning',
      title: 'Look at the scanned pages and pictures',
      children: (
        <>
          <p>The app read the words in them as best it could.</p>
          <ul>
            {r.ocr_warnings.map((w, i) => <li key={i}>{ocrWarningLine(w.filename, w.count,
              r.document_results.find((d) => d.document_name === w.filename)?.ocr_warnings)}</li>)}
          </ul>
          {selectedCommonWord && (
            <p className="mt-1">
              A name that is also an everyday word is only removed where the scan shows it
              with a capital letter. Check the scanned pages for one the scan read in lowercase.
            </p>
          )}
        </>
      ),
    });
  }

  const leftovers = r.leftover_unverified_files ?? [];
  if (leftovers.length > 0) {
    items.push({
      id: 'leftovers',
      level: 'warning',
      title: `An earlier run left ${leftovers.length === 1 ? 'an unfinished file' : 'unfinished files'} in the folder`,
      children: (
        <>
          <p>
            Names may still be readable in {leftovers.length === 1 ? 'it' : 'them'}. Do not
            share {leftovers.length === 1 ? 'it' : 'them'}. The new files are not affected.
          </p>
          <ul>{leftovers.map((name) => <li key={name} className="break-all">{name}</li>)}</ul>
        </>
      ),
    });
  }

  const untouched = r.document_results.filter((d) => d.success && d.items_redacted === 0);
  if (untouched.length > 0) {
    items.push({
      id: 'nothing-removed',
      level: 'warning',
      title: 'Nothing was removed from some documents',
      children: <p>{untouched.map((d) => d.document_name).join(', ')}: read before sharing.</p>,
    });
  }

  if (r.log_warning) {
    items.push({
      id: 'log',
      level: 'info',
      title: 'The log was not saved',
      children: (
        <p>
          The app could not write redaction_log.txt beside your originals. The log is at
          the bottom of this screen only, so copy it now if you need to keep it.
        </p>
      ),
    });
  }

  return items;
}

export function deidentifyShareItems(
  r: DeidentifyResults,
  { neverOpened, needsReview, afterVerification }: {
    neverOpened: number;
    needsReview: boolean;
    afterVerification?: ReactNode;
  },
): ShareItem[] {
  const erroredDocs = r.document_results.filter(
    (d) => !d.success && d.verification_failures.length === 0
  );
  const holdsOriginals = showFolderHoldsOriginals(r.output_folder_holds_originals);

  const items: ShareItem[] = [];

  const stale = r.document_results.filter(hasStaleOutput);
  if (stale.length > 0) {
    items.push({
      id: 'stale',
      level: 'danger',
      title: 'An older, unchecked file is still in the folder',
      children: (
        <ul>
          {stale.map((d, i) => <li key={i}>{d.document_name}: {staleWarning(d)}</li>)}
        </ul>
      ),
    });
  }

  if (r.verification_failures.length > 0) {
    items.push({
      id: 'verification',
      level: 'danger',
      title: `${r.verification_failures.length} file${r.verification_failures.length === 1 ? ' needs' : 's need'} checking before you share`,
      children: (
        <>
          <p>
            The app re-reads each new file to confirm nothing was missed. These did not pass,
            so they were set aside with UNVERIFIED in the name.
          </p>
          {/* "Found text still visible" and "the checker could not run" need
              different wording: the second says nothing about the file. */}
          {r.verification_failures.some((f) => !verificationCouldNotRun(f.message)) && (
            <p>
              A name may still be readable in these files, often a scanned page that was
              misread. Open them and check before pasting anything into an AI tool.
            </p>
          )}
          {r.verification_failures.some((f) => verificationCouldNotRun(f.message)) && (
            <p>
              The text checker could not run on this computer, so some files could not be
              confirmed clean. Open them and check by eye.
            </p>
          )}
          <ul className="mt-1">
            {r.verification_failures.map((f, i) => (
              <li key={i}>{f.filename}: {friendlyDocumentError(f.message)}</li>
            ))}
          </ul>
          {afterVerification}
        </>
      ),
    });
  }

  if (erroredDocs.length > 0) {
    items.push({
      id: 'errored',
      level: 'danger',
      title: `${erroredDocs.length} document${erroredDocs.length === 1 ? '' : 's'} could not be de-identified`,
      children: (
        <ul>
          {erroredDocs.map((d, i) => (
            <li key={i}>{d.document_name}: {friendlyDocumentError(d.error_message)}</li>
          ))}
        </ul>
      ),
    });
  }

  if (holdsOriginals) {
    items.push({
      id: 'holds-originals',
      level: 'danger',
      title: "Don't share this folder",
      children: (
        <p>
          <span className="font-semibold">Your output folder also holds your original documents.</span>
          {' '}Don&apos;t share the folder itself. Send the individual text files.
        </p>
      ),
    });
  }

  // The key file — the one thing that must never be uploaded.
  if (r.key_file_path) {
    items.push({
      id: 'key',
      level: 'private',
      title: 'Keep the name key private',
      children: (
        <KeyNotice
          path={r.key_file_path}
          name={r.key_file_name ?? basename(r.key_file_path)}
          wording={keyPanelWording(holdsOriginals, needsReview)}
        />
      ),
    });
  }

  items.push(...earlierCopiesItem(r.document_results));

  const unchecked = r.document_results.filter(isUnchecked);
  if (unchecked.length > 0) {
    items.push({
      id: 'unread',
      level: 'warning',
      title: 'Some pages could not be read',
      children: (
        <ul>
          {unchecked.map((d, i) => (
            <li key={i}>
              {d.document_name}: {unreadMessages(d).join(' ')
                || (d.unread_pages?.length
                  ? `${pagesText(d.unread_pages)} could not be read. Check by eye before sharing.`
                  : 'not fully checked. Check by eye before sharing.')}
            </li>
          ))}
        </ul>
      ),
    });
  }

  if (neverOpened > 0) {
    items.push({
      id: 'never-opened',
      level: 'warning',
      title: `${neverOpened} file${neverOpened === 1 ? ' was' : 's were'} not looked at`,
      children: <p>They are listed under &quot;Files not checked&quot; below.</p>,
    });
  }

  const scanned = r.document_results.filter((d) => scanMessages(d).length > 0);
  if (scanned.length > 0) {
    items.push({
      id: 'scanned',
      level: 'warning',
      title: 'Look at the scanned pages and pictures',
      children: (
        <ul>
          {scanned.flatMap((d, i) =>
            scanMessages(d).map((w, j) => (
              <li key={`${i}-${j}`}>
                {d.document_name}: {w}
              </li>
            )))}
        </ul>
      ),
    });
  }

  const nameWarnings = r.document_results.filter((d) => (d.leftover_name_warnings?.length ?? 0) > 0);
  if (nameWarnings.length > 0) {
    items.push({
      id: 'names',
      level: 'warning',
      title: 'These may still contain a name',
      children: (
        <>
          <p>Something still looks like a person&apos;s name. Open the file and check before sharing.</p>
          <ul>
            {nameWarnings.map((d, i) => (
              <li key={i}>
                {d.document_name}: still contains {d.leftover_name_warnings.map((n) => `"${n}"`).join(', ')}
              </li>
            ))}
          </ul>
        </>
      ),
    });
  }

  const untouched = r.document_results.filter((d) => d.success && d.items_replaced === 0);
  if (untouched.length > 0) {
    items.push({
      id: 'nothing-replaced',
      level: 'warning',
      title: 'Nothing was replaced in some documents',
      children: <p>{untouched.map((d) => d.document_name).join(', ')}: read before sharing.</p>,
    });
  }

  const withPictures = r.document_results.filter((d) => d.image_warnings.length > 0);
  if (withPictures.length > 0) {
    items.push({
      id: 'pictures',
      level: 'info',
      title: 'Pictures were not included',
      children: (
        <>
          <p>A text file holds only text, so anything inside a picture is not in it.</p>
          <ul>
            {withPictures.flatMap((d, i) =>
              d.image_warnings.map((w, j) => <li key={`${i}-${j}`}>{d.document_name}: {w}</li>))}
          </ul>
        </>
      ),
    });
  }

  return items;
}
