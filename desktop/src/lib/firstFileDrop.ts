/**
 * Drag a folder or a single document onto the window.
 *
 * Electron no longer puts a path on a dropped File, so this needs
 * `window.electronAPI.getPathForFile` from the preload script. Without it the
 * whole feature stays off: no listeners, no drop styling, no hint.
 */
import { useEffect, useRef, useState } from 'react';

export type DropResult =
  | { kind: 'file' | 'folder'; path: string }
  | { kind: 'several' | 'unreadable' };

type PathGetter = (file: File) => string;

function pathGetter(): PathGetter | undefined {
  const api = typeof window === 'undefined' ? undefined : window.electronAPI;
  return (api as { getPathForFile?: PathGetter } | undefined)?.getPathForFile;
}

function readDrop(data: DataTransfer, getPath: PathGetter): DropResult {
  if (data.files.length !== 1) return { kind: data.files.length > 1 ? 'several' : 'unreadable' };
  let path = '';
  try {
    path = getPath(data.files[0]);
  } catch {
    // Handled below as unreadable.
  }
  if (!path) return { kind: 'unreadable' };
  const entry = data.items?.[0]?.webkitGetAsEntry?.();
  return { kind: entry?.isDirectory ? 'folder' : 'file', path };
}

export function useFileDrop(onDrop: (result: DropResult) => void) {
  const available = Boolean(pathGetter());
  const [dragging, setDragging] = useState(false);
  const handler = useRef(onDrop);
  useEffect(() => {
    handler.current = onDrop;
  });

  useEffect(() => {
    const getPath = pathGetter();
    if (!getPath) return;
    // Only files: dragging selected text into a box must keep working.
    const wanted = (e: DragEvent) =>
      Boolean(e.dataTransfer?.types.includes('Files'))
      && !document.querySelector('[aria-modal="true"]');

    const over = (e: DragEvent) => {
      if (!wanted(e)) return;
      e.preventDefault();
      setDragging(true);
    };
    const leave = (e: DragEvent) => {
      if (!e.relatedTarget) setDragging(false);
    };
    const drop = (e: DragEvent) => {
      setDragging(false);
      if (!wanted(e)) return;
      e.preventDefault();
      handler.current(readDrop(e.dataTransfer!, getPath));
    };
    window.addEventListener('dragenter', over);
    window.addEventListener('dragover', over);
    window.addEventListener('dragleave', leave);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragenter', over);
      window.removeEventListener('dragover', over);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('drop', drop);
    };
  }, []);

  return { available, dragging };
}
