/** Drives the whole app, with every engine call replaced, for the flow tests. */
import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createElement, StrictMode } from 'react';
import { vi } from 'vitest';
import App from '../../src/App';
import { api } from '../../src/api';
import { clearSensitive } from '../../src/lib/pasteResult';
import { useStore } from '../../src/store';
import type { DetectionResults, RedactionResults } from '../../src/types';
import { detection, redactDoc, redactResults } from './finishData';
import { conversion as firstConversion, deps } from './screens';

export const baseName = (path: string) => path.split('/').pop()!;
export const conversion = (over: Record<string, unknown> = {}) =>
  firstConversion({ skipped_files: [], ...over });

/** A detection result for these paths, as the engine would send it. */
export const found = (paths: string[]): DetectionResults => {
  const d = detection(paths.map(baseName));
  d.documents.forEach((doc, i) => { doc.path = paths[i]; });
  return d;
};
/** A clean redaction result for these paths. */
export const redacted = (paths: string[]): RedactionResults =>
  redactResults(paths.map((p) => redactDoc({ document_name: baseName(p), source_path: p })));

export function mockEngine() {
  localStorage.setItem('walkthrough_dismissed', '1');
  vi.spyOn(api, 'checkDependencies').mockResolvedValue(deps());
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  vi.spyOn(api, 'discardText').mockResolvedValue({ discarded: true });
  vi.spyOn(api, 'validateFile').mockImplementation(async (p) => ({ exists: true, is_file: true, supported: true, path: p }));
  vi.spyOn(api, 'validateFolder').mockImplementation(async (p) => ({ exists: true, is_directory: true, path: p }));
  vi.spyOn(api, 'previewPage').mockResolvedValue({ image_base64: '', total_pages: 1, page_num: 0 });
  vi.spyOn(api, 'getRunProgress').mockResolvedValue({
    running: false, phase: 'idle', document_index: 0, document_count: 0, page: null, page_count: null,
  });
  useStore.getState().reset();
  vi.mocked(api.discardDetection).mockClear(); // reset() calls it
  clearSensitive();
  return {
    detect: vi.spyOn(api, 'detectPII').mockImplementation(async (r) => found(r.pdf_paths)),
    redact: vi.spyOn(api, 'redact').mockImplementation(async (r) => redacted(r.documents)),
    confirm: vi.spyOn(window, 'confirm').mockReturnValue(true),
  };
}

export const renderApp = (strict = false) =>
  render(strict ? createElement(StrictMode, null, createElement(App)) : createElement(App));

/** Longer than the screen change animation. */
export const settle = (ms = 400) => act(() => new Promise<void>((r) => { setTimeout(r, ms); }));
export const press = async (name: RegExp) => userEvent.click(await screen.findByRole('button', { name }));
export const type = (label: RegExp | string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
export const at = () => useStore.getState().currentScreen;
export const goTo = async (name: ReturnType<typeof at>) => {
  act(() => useStore.getState().navigateTo(name));
  await settle();
};
export const deferred = <T,>() => {
  let resolve!: (v: T) => void;
  let reject!: (e: Error) => void;
  const promise = new Promise<T>((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject };
};

export const PASTED = '<pasted-text>';
/** A reviewed paste, one press away from the result. */
export function readyPaste(mode: 'redact' | 'deidentify' = 'redact') {
  const s = useStore.getState();
  s.setInputMode('paste');
  s.setWorkflowMode(mode);
  s.setPastedText('Mei Li was sad about home');
  s.setStudentName('Mei Li');
  const d = found([PASTED]);
  d.documents[0].matches[0].context = 'Mei Li was sad about home';
  s.setDetectionResults(d);
  useStore.setState({ currentScreen: 'final_confirmation' });
}
/** A reviewed folder, one press away from the run. */
export function readyFolder(paths = ['/s/report.pdf'], mode: 'redact' | 'deidentify' = 'redact') {
  const s = useStore.getState();
  s.setWorkflowMode(mode);
  s.setFolderPath('/s');
  s.setFolderValid(true);
  s.setStudentName('Mei Li');
  s.setConversionResults(conversion({ pdf_files: paths, total_files: paths.length, processable_count: paths.length }));
  s.setDetectionResults(found(paths));
  useStore.setState({ currentScreen: 'final_confirmation' });
}
