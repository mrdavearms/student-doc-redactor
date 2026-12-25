import type { FailedDocument } from '../types';
import { friendlyDocumentError } from '../lib/errorMessage';
import type { NotCheckedFile } from '../lib/finishNotChecked';
import { Alert, Card } from './ui';

interface FailedDocumentsNoticeProps {
  /** Documents detection could not read (the review and "nothing found" screens). */
  failed?: FailedDocument[];
  /** The completion screens' fuller list: everything that was not checked. */
  files?: NotCheckedFile[];
}

/**
 * Documents detection could not read are not in the review list and will not be
 * in the output, so the user is told here rather than finding a file missing
 * from the redacted folder later.
 */
export default function FailedDocumentsNotice({ failed = [], files }: FailedDocumentsNoticeProps) {
  if (files) {
    if (files.length === 0) return null;
    return (
      <Card as="section" aria-labelledby="not-checked-h">
        <h2 id="not-checked-h" className="text-lg font-semibold text-ink">
          Files not checked ({files.length})
        </h2>
        <p className="mt-1 text-sm text-muted">
          Do not assume any of these is safe to share.
        </p>
        <ul className="mt-3 max-h-80 divide-y divide-line overflow-y-auto" tabIndex={0} aria-label="Files not checked">
          {files.map((f) => (
            <li key={f.id} className="py-2 text-sm">
              <p className="break-all font-mono font-medium text-ink">{f.name}</p>
              <p className="text-ink">{f.reason}</p>
              <p className="text-muted">What to do: {f.action}</p>
            </li>
          ))}
        </ul>
      </Card>
    );
  }

  if (failed.length === 0) return null;
  return (
    <Alert
      tone="danger"
      className="w-full text-left"
      title={`${failed.length} document${failed.length === 1 ? '' : 's'} could not be scanned`}
    >
      <p>
        These files were skipped. They are not in the review below and no output
        will be produced for them — do not share them until they have been checked.
      </p>
      <ul className="mt-2 space-y-1">
        {failed.map((f) => (
          <li key={f.path} className="break-words">
            {f.filename}: {friendlyDocumentError(f.reason)}
          </li>
        ))}
      </ul>
    </Alert>
  );
}
