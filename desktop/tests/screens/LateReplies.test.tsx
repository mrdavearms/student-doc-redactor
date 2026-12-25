// @vitest-environment jsdom
/** An answer that arrives after the user has left, or for an older request, is dropped. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, screen } from '@testing-library/react';
import { api } from '../../src/api';
import { hasSensitive } from '../../src/lib/pasteResult';
import { useStore } from '../../src/store';
import type { CleanTextResult, ConversionResults, DetectionResults, PIIMatch } from '../../src/types';
import {
  at, conversion, deferred, found, goTo, mockEngine, press, readyFolder, readyPaste, renderApp, settle, type,
} from '../helpers/app';

let engine: ReturnType<typeof mockEngine>;
beforeEach(() => { engine = mockEngine(); });
afterEach(() => vi.restoreAllMocks());

const cleaned: CleanTextResult = {
  text: '████ was sad about home', replacements: 1, leftovers: ['Mei'],
  key_entries: [{ label: '[Student]', real_name: 'Mei Li' }],
  ambiguity_notes: [], leftover_name_warnings: ['Zachary Quillfeather'],
};
const storeText = () => JSON.stringify(useStore.getState());

describe('pasted text', () => {
  it.each([false, true])('does not bring names back after leaving (strict mode %s)', async (strict) => {
    const reply = deferred<CleanTextResult>();
    vi.spyOn(api, 'cleanText').mockReturnValue(reply.promise);
    readyPaste();
    renderApp(strict);
    await press(/Black out my text/);
    await goTo('folder_selection');
    await press(/A whole folder/);
    await act(async () => reply.resolve(cleaned));
    expect(hasSensitive()).toBe(false);
    expect(useStore.getState().pasteOutput).toBeNull();
    expect(at()).toBe('folder_selection');
    expect(useStore.getState().loading).toBe(false);
  });

  it('never puts the names that may still show in the store', async () => {
    vi.spyOn(api, 'cleanText').mockResolvedValue({ ...cleaned, leftovers: ['Quincy Fernhollow'] });
    readyPaste();
    renderApp();
    await press(/Black out my text/);
    await settle();
    expect(at()).toBe('completion');
    expect(screen.getByRole('region', { name: 'Before you share' })).toHaveTextContent('Quincy Fernhollow');
    expect(storeText()).not.toContain('Quincy');
    expect(storeText()).not.toContain('Quillfeather');
  });
});

describe('documents', () => {
  it('drops a prepared list that arrives after leaving', async () => {
    const reply = deferred<ConversionResults>();
    vi.spyOn(api, 'processFolder').mockReturnValue(reply.promise);
    useStore.setState({ folderPath: '/A', studentName: 'Mei Li', currentScreen: 'conversion_status' });
    renderApp();
    await screen.findByText('Preparing your documents…');
    await press(/^Back$/);
    act(() => useStore.getState().setFolderPath('/B'));
    await act(async () => reply.resolve(conversion({ pdf_files: ['/A/a.pdf'] })));
    expect(useStore.getState().conversionResults).toBeNull();
  });

  it('drops search results that arrive after leaving, even before the screen has faded', async () => {
    const reply = deferred<DetectionResults>();
    engine.detect.mockReturnValue(reply.promise);
    vi.spyOn(api, 'processFolder').mockResolvedValue(conversion({ pdf_files: ['/A/a.pdf'] }));
    useStore.setState({ folderPath: '/A', studentName: 'Mei Li', currentScreen: 'conversion_status' });
    renderApp();
    await press(/Find personal/);
    await act(async () => {
      useStore.getState().navigateTo('mode_selection');
      reply.resolve(found(['/A/a.pdf']));
    });
    await settle();
    expect(at()).toBe('mode_selection');
    expect(useStore.getState().detectionResults).toBeNull();
    expect(useStore.getState().loading).toBe(false);
  });

  it('drops an error that arrives after leaving', async () => {
    const reply = deferred<ConversionResults>();
    vi.spyOn(api, 'processFolder').mockReturnValue(reply.promise);
    useStore.setState({ folderPath: '/A', studentName: 'Mei Li', currentScreen: 'conversion_status' });
    renderApp();
    await screen.findByText('Preparing your documents…');
    await goTo('mode_selection');
    await act(async () => reply.reject(new Error('Folder processing failed')));
    expect(useStore.getState().error).toBeNull();
  });

  it('does not add an item to a later search', async () => {
    const reply = deferred<{ match: PIIMatch; index: number }>();
    vi.spyOn(api, 'addManualPII').mockReturnValue(reply.promise);
    readyFolder();
    useStore.setState({ currentScreen: 'document_review' });
    renderApp();
    await screen.findByLabelText('Text to remove');
    type('Text to remove', 'Ana Bell');
    await press(/^Add$/);
    act(() => useStore.getState().setDetectionResults(found(['/s/report.pdf'])));
    const added = { ...found(['/s/report.pdf']).documents[0].matches[0], text: 'Ana Bell', source: 'manual' };
    await act(async () => reply.resolve({ match: added, index: 1 }));
    await settle(50);
    expect(useStore.getState().detectionResults?.documents[0].matches).toHaveLength(1);
  });
});

describe('checking a path', () => {
  it('ignores a slow answer for an earlier folder', async () => {
    const replies: Record<string, ReturnType<typeof deferred<{ exists: boolean; is_directory: boolean; path: string }>>> = {};
    vi.spyOn(api, 'validateFolder').mockImplementation((p) => (replies[p] = deferred()).promise);
    useStore.setState({ currentScreen: 'folder_selection', studentName: 'Mei Li' });
    renderApp();
    const box = await screen.findByLabelText('Folder');
    fireEvent.change(box, { target: { value: '/s/good' } });
    fireEvent.change(box, { target: { value: '/s/goodx' } });
    await act(async () => replies['/s/goodx'].resolve({ exists: false, is_directory: false, path: '' }));
    await act(async () => replies['/s/good'].resolve({ exists: true, is_directory: true, path: '' }));
    expect(useStore.getState().folderValid).toBe(false);
    expect(screen.queryByText('Folder found')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Start Processing/ })).toBeDisabled();
  });

  it.each(['folder', 'file'] as const)('cannot start on a new %s until it has been checked', async (mode) => {
    vi.spyOn(api, 'validateFolder').mockReturnValue(new Promise(() => {}));
    vi.spyOn(api, 'validateFile').mockReturnValue(new Promise(() => {}));
    useStore.setState({
      currentScreen: 'folder_selection', studentName: 'Mei Li', inputMode: mode,
      folderPath: '/s', folderValid: true, filePath: '/s/a.pdf', fileValid: true,
    });
    renderApp();
    const label = mode === 'folder' ? 'Folder' : 'Document';
    await screen.findByLabelText(label);
    expect(screen.getByRole('button', { name: /Start Processing/ })).toBeEnabled();
    type(label, '/s/other.pdf');
    expect(screen.getByRole('button', { name: /Start Processing/ })).toBeDisabled();
  });
});
