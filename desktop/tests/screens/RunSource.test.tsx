// @vitest-environment jsdom
/** Results made from one source or set of names are never used for another. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import { api } from '../../src/api';
import { useStore } from '../../src/store';
import {
  at, conversion, goTo, mockEngine, press, readyFolder, renderApp, settle, type,
} from '../helpers/app';

// Each test walks through several screens; on a busy machine that passes 5 s.
vi.setConfig({ testTimeout: 20_000 });

let engine: ReturnType<typeof mockEngine>;
beforeEach(() => { engine = mockEngine(); });
afterEach(() => vi.restoreAllMocks());

const runNow = async () => {
  await goTo('final_confirmation');
  await press(/Black out and save/);
  await settle();
};
const ranOn = () => engine.redact.mock.calls.map((c) => c[0].documents);
const backTo = async (target: string) => {
  for (let i = 0; i < 4 && at() !== target; i++) { await press(/^Back( to |$)/); await settle(); }
  expect(at()).toBe(target);
};
const startFolder = async (folder: string, name = 'Mei Li') => {
  await press(/Redact documents/);
  await screen.findByLabelText('Folder');
  type('Folder', folder);
  type(/Student full name/, name);
  await screen.findByText('Folder found');
  await press(/Start Processing/);
};

describe('a second source', () => {
  it('works on the second document, not the first', async () => {
    const prepare = vi.spyOn(api, 'processFile').mockImplementation(async (p) => conversion({ pdf_files: [p] }));
    renderApp();
    await press(/Redact documents/);
    await press(/One document/);
    type('Document', '/s/first.pdf');
    type(/Student full name/, 'Mei Li');
    await screen.findByText('Document found');
    await press(/Start Processing/);
    await waitFor(() => expect(at()).toBe('document_review'));
    await settle();
    await backTo('folder_selection');
    type('Document', '/s/second.pdf');
    await screen.findByText('Document found');
    await press(/Start Processing/);
    await waitFor(() => expect(at()).toBe('document_review'));
    await settle();
    expect(prepare.mock.calls.map((c) => c[0])).toEqual(['/s/first.pdf', '/s/second.pdf']);
    expect(engine.detect.mock.calls.map((c) => c[0].pdf_paths)).toEqual([['/s/first.pdf'], ['/s/second.pdf']]);
    await runNow();
    expect(ranOn()).toEqual([['/s/second.pdf']]);
  });

  it('offers nothing to continue with while a new folder is still being prepared', async () => {
    vi.spyOn(api, 'processFolder').mockReturnValue(new Promise(() => {}));
    const s = useStore.getState();
    s.setFolderPath('/A');
    s.setStudentName('Mei Li');
    s.setConversionResults(conversion({ pdf_files: ['/A/mei.pdf'] }));
    s.setFolderPath('/B');
    useStore.setState({ currentScreen: 'conversion_status' });
    renderApp();
    expect(await screen.findByText('Preparing your documents…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Find personal information/ })).not.toBeInTheDocument();
    expect(screen.queryByText('mei.pdf')).not.toBeInTheDocument();
  });

  it('searches again when another folder converts to the same file path', async () => {
    // Converted Word files are numbered, so two folders holding one
    // "Report.docx" each give the same PDF path.
    vi.spyOn(api, 'processFolder').mockResolvedValue(conversion({ pdf_files: [], converted_files: ['/tmp/x/001/Report.pdf'] }));
    renderApp();
    await startFolder('/A');
    await press(/Find personal/);
    await waitFor(() => expect(at()).toBe('document_review'));
    await settle();
    await backTo('folder_selection');
    type('Folder', '/B');
    await screen.findByText('Folder found');
    await press(/Start Processing/);
    await press(/Find personal/);
    await settle();
    expect(engine.detect).toHaveBeenCalledTimes(2);
  });

  it('keeps output beside the document when a folder was picked in between', async () => {
    vi.spyOn(api, 'processFile').mockImplementation(async (p) => conversion({ pdf_files: [p] }));
    renderApp();
    await press(/Redact documents/);
    await press(/One document/);
    type('Document', '/mine/first.pdf');
    type(/Student full name/, 'Mei Li');
    await press(/A whole folder/);
    type('Folder', '/other');
    await press(/One document/);
    await screen.findByText('Document found');
    expect(useStore.getState().folderPath).toBe('/mine');
  });
});

describe('changed names', () => {
  it('does not offer the way back once a name has changed', async () => {
    vi.spyOn(api, 'processFolder').mockResolvedValue(conversion({ pdf_files: ['/s/report.pdf'] }));
    renderApp();
    await startFolder('/s');
    await press(/Find personal/);
    await waitFor(() => expect(at()).toBe('document_review'));
    await settle();
    await press(/^change$/);
    await settle();
    expect(screen.getByRole('button', { name: /Never mind/ })).toBeInTheDocument();
    await press(/Redact documents/);
    await screen.findByLabelText(/Student full name/);
    type(/Student full name/, 'Grace Young');
    await press(/^change$/);
    await settle();
    expect(screen.queryByRole('button', { name: /Never mind/ })).not.toBeInTheDocument();
  });

  it.each<[string, () => void]>([
    ['the student', () => useStore.getState().setStudentName('Grace Young')],
    ['a parent', () => useStore.getState().setParentNames('Ana Li')],
    ['a relative', () => useStore.getState().setFamilyNames('Tom Li')],
    ['an organisation', () => useStore.getState().setOrganisationNames('Hill School')],
    ['the folder', () => useStore.getState().setFolderPath('/elsewhere')],
    ['the prepared files', () => useStore.getState().setConversionResults(conversion({ pdf_files: ['/s/b.pdf'] }))],
  ])('refuses to run, and sends the user back, when %s changed after the search', async (_n, change) => {
    readyFolder();
    act(change);
    renderApp();
    await press(/Black out and save/);
    await settle();
    expect(engine.redact).not.toHaveBeenCalled();
    expect(at()).toBe('folder_selection');
    expect(screen.getByText(/changed since the app last searched/i)).toBeInTheDocument();
  });

  it('refuses a de-identify run and a pasted run in the same way', async () => {
    const deid = vi.spyOn(api, 'deidentify');
    readyFolder(['/s/report.pdf'], 'deidentify');
    act(() => useStore.getState().setStudentName('Grace Young'));
    const view = renderApp();
    await press(/Replace names and save/);
    await settle();
    expect(deid).not.toHaveBeenCalled();
    expect(at()).toBe('folder_selection');
    view.unmount();

    const clean = vi.spyOn(api, 'cleanText');
    useStore.getState().reset();
    const { readyPaste } = await import('../helpers/app');
    readyPaste();
    act(() => useStore.getState().setPastedText('Grace Young instead'));
    renderApp();
    await press(/Black out my text/);
    await settle();
    expect(clean).not.toHaveBeenCalled();
    expect(at()).toBe('folder_selection');
  });

  it('still runs when nothing has changed', async () => {
    readyFolder();
    renderApp();
    await press(/Black out and save/);
    await settle();
    expect(ranOn()).toEqual([['/s/report.pdf']]);
    expect(at()).toBe('completion');
  });
});

describe('starting again on the same folder', () => {
  it('looks in the folder again and includes a file added since', async () => {
    let files = ['/s/a.pdf'];
    const prepare = vi.spyOn(api, 'processFolder').mockImplementation(async () =>
      conversion({ pdf_files: files, total_files: files.length, processable_count: files.length }));
    renderApp();
    await startFolder('/s');
    await screen.findByRole('button', { name: /Find personal/ });
    await backTo('folder_selection');
    files = ['/s/a.pdf', '/s/b.pdf'];
    await press(/Start Processing/);
    await press(/Find personal/);
    await waitFor(() => expect(at()).toBe('document_review'));
    expect(prepare).toHaveBeenCalledTimes(2);
    await settle();
    await runNow();
    expect(ranOn()).toEqual([['/s/a.pdf', '/s/b.pdf']]);
  });

  const reviewedThenStartAgain = async () => {
    vi.spyOn(api, 'processFolder').mockResolvedValue(conversion({ pdf_files: ['/s/a.pdf'] }));
    renderApp();
    await startFolder('/s');
    await press(/Find personal/);
    await waitFor(() => expect(at()).toBe('document_review'));
    await settle();
  };

  it('reads the documents again, because their content may have changed', async () => {
    await reviewedThenStartAgain();
    await backTo('folder_selection');
    await press(/Start Processing/);
    await press(/Find personal/);
    await settle();
    expect(engine.detect).toHaveBeenCalledTimes(2);
    expect(engine.confirm).not.toHaveBeenCalled(); // no choices to lose
  });

  it('asks before replacing review choices, and Cancel never carries the old review forward', async () => {
    await reviewedThenStartAgain();
    act(() => useStore.getState().toggleSelection('/s/a.pdf_0'));
    await backTo('folder_selection');
    await press(/Start Processing/);
    engine.confirm.mockReturnValue(false);
    await press(/Find personal/);
    await settle();
    expect(engine.confirm).toHaveBeenCalledOnce();
    expect(engine.confirm.mock.calls[0][0]).toMatch(/read again/i);
    expect(engine.detect).toHaveBeenCalledOnce();
    // The files were prepared again, so the old review may be about other
    // content. Cancel stays here; it does not reuse that review.
    expect(at()).toBe('conversion_status');
    engine.confirm.mockReturnValue(true);
    await press(/Find personal/);
    await settle();
    expect(engine.detect).toHaveBeenCalledTimes(2);
  });

  it('goes back one step and forward again without a new search', async () => {
    await reviewedThenStartAgain();
    act(() => useStore.getState().toggleSelection('/s/a.pdf_0'));
    await backTo('conversion_status');
    await press(/Find personal/);
    await settle();
    expect(engine.detect).toHaveBeenCalledOnce();
    expect(engine.confirm).not.toHaveBeenCalled();
    expect(at()).toBe('document_review');
  });
});
