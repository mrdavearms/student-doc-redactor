/** Small stateful pieces that sit inside "Before you share" items. */
import { useState } from 'react';
import { FolderOpen, Trash2 } from 'lucide-react';
import { api } from '../api';
import { friendlyError } from '../lib/errorMessage';
import { useOpenFolder } from '../lib/finishOpenFolder';
import type { KeyPanelWording } from '../lib/keyPanelWording';
import { basename, dirname } from '../lib/paths';
import { Alert, Button } from './ui';

export function KeyNotice({ path, name, wording }: {
  path: string; name: string; wording: KeyPanelWording;
}) {
  const { open, problem } = useOpenFolder();
  return (
    <>
      <p>
        A file named <span className="break-all font-mono font-semibold">{name}</span> was saved
        with your original documents. It turns the labels back into real names, so never upload
        it or paste it into an AI tool.{' '}
        {wording === 'holds-originals'
          ? 'Your output folder can reach it too.'
          : wording === 'review-first'
          ? 'Do not upload anything listed here as needing review.'
          : 'It is deliberately kept out of the output folder.'}
      </p>
      <p className="mt-1 break-all font-mono text-muted">{path}</p>
      <Button variant="secondary" size="sm" className="mt-2" onClick={() => open(dirname(path))}>
        <FolderOpen size={14} aria-hidden="true" /> Show where the key is
      </Button>
      {problem && <Alert tone="danger" className="mt-2">{problem}</Alert>}
    </>
  );
}

/** Set-aside files hold text that was NOT fully de-identified, in the folder the
 *  user is about to share: removing them is one click. */
export function DeleteFlagged({ folder, paths }: { folder: string; paths: string[] }) {
  const [deleting, setDeleting] = useState(false);
  const [deleted, setDeleted] = useState(false);
  const [problem, setProblem] = useState('');

  const remove = async () => {
    setDeleting(true);
    setProblem('');
    try {
      const res = await api.cleanup(folder, paths);
      if (res.failed.length) {
        setProblem(
          `Could not delete: ${res.failed.map((f) => basename(f.path)).join(', ')}. Delete ${res.failed.length === 1 ? 'it' : 'them'} yourself.`);
      } else {
        setDeleted(true);
      }
    } catch (e) {
      setProblem(friendlyError(e));
    } finally {
      setDeleting(false);
    }
  };

  return (
    <>
      {paths.length > 0 && !deleted && (
        <Button variant="danger" size="sm" className="mt-2" loading={deleting} onClick={remove}>
          <Trash2 size={14} aria-hidden="true" />
          {`Delete ${paths.length === 1 ? 'this file' : 'these files'}`}
        </Button>
      )}
      {deleted && <p className="mt-2 font-semibold">The set-aside files were deleted.</p>}
      {problem && <p className="mt-2 font-semibold">{problem}</p>}
    </>
  );
}
