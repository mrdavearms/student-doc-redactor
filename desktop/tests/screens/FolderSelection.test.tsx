// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import FolderSelection from '../../src/pages/FolderSelection';
import { useStore } from '../../src/store';
import { api, BackendUnreachableError } from '../../src/api';
import { axeViolations } from '../helpers/a11y';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  vi.spyOn(api, 'discardText').mockResolvedValue({ discarded: true });
  vi.spyOn(api, 'validateFolder').mockImplementation(async (p) => ({
    exists: !p.includes('missing'), is_directory: true, path: p,
  }));
  vi.spyOn(api, 'validateFile').mockImplementation(async (p) => ({
    exists: true, is_file: true, supported: !p.endsWith('.xyz'), path: p,
  }));
  useStore.getState().reset();
});

afterEach(() => {
  delete (window as { electronAPI?: unknown }).electronAPI;
  vi.restoreAllMocks();
});

const start = () => screen.getByRole('button', { name: /start processing/i });
const student = () => screen.getByLabelText(/student full name/i);

/** A drop as Chromium reports one; `directory` mimics a dropped folder. */
function drop(path: string, directory = false, count = 1) {
  const files = Array.from({ length: count }, () => ({ path }));
  const dataTransfer = {
    types: ['Files'],
    files,
    items: [{ webkitGetAsEntry: () => ({ isDirectory: directory }) }],
  };
  fireEvent.dragEnter(window, { dataTransfer });
  return () => fireEvent.drop(window, { dataTransfer });
}

const withPathAccess = () => {
  (window as { electronAPI?: unknown }).electronAPI = {
    platform: 'darwin',
    getPathForFile: (f: { path: string }) => f.path,
  };
};

describe('FolderSelection screen', () => {
  it('starts empty, with a labelled form and nothing to submit', async () => {
    const { container } = render(<FolderSelection />);
    expect(screen.getByLabelText('Folder')).toHaveAccessibleDescription(/holds the documents/i);
    expect(student()).toBeRequired();
    expect(screen.getByLabelText('Parent or guardian names')).toBeInTheDocument();
    expect(screen.getByLabelText('Other family members')).toBeInTheDocument();
    expect(screen.getByLabelText('Organisation names')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /headers and footers/i })).toBeInTheDocument();
    expect(start()).toBeDisabled();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('submits with Enter once the folder and name are in', async () => {
    render(<FolderSelection />);
    await userEvent.type(screen.getByLabelText('Folder'), '/synthetic/docs');
    await screen.findByText('Folder found');
    await userEvent.type(student(), 'Billy Bob{Enter}');
    expect(useStore.getState().currentScreen).toBe('conversion_status');
  });

  it('does not submit with Enter while something is missing', async () => {
    render(<FolderSelection />);
    await userEvent.type(student(), 'Billy Bob{Enter}');
    expect(useStore.getState().currentScreen).toBe('mode_selection');
  });

  it('announces a folder that is not there', async () => {
    const { container } = render(<FolderSelection />);
    await userEvent.type(screen.getByLabelText('Folder'), '/missing');
    expect(await screen.findByRole('alert')).toHaveTextContent('Folder not found');
    expect(screen.getByLabelText('Folder')).toBeInvalid();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows it is checking, and leaves the result alone if the engine is down', async () => {
    vi.spyOn(api, 'validateFolder').mockImplementation(() => new Promise(() => {}));
    const view = render(<FolderSelection />);
    fireEvent.change(screen.getByLabelText('Folder'), { target: { value: '/synthetic' } });
    expect(screen.getByRole('status')).toHaveTextContent('Checking folder…');
    view.unmount();

    useStore.getState().reset();
    useStore.getState().setFolderValid(true);
    vi.spyOn(api, 'validateFolder').mockRejectedValue(new BackendUnreachableError());
    render(<FolderSelection />);
    fireEvent.change(screen.getByLabelText('Folder'), { target: { value: '/synthetic' } });
    await waitFor(() => expect(useStore.getState().backendReachable).toBe(false));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says why a single file cannot be used', async () => {
    render(<FolderSelection />);
    await userEvent.click(screen.getByRole('button', { name: /one document/i }));
    fireEvent.change(screen.getByLabelText('Document'), { target: { value: '/synthetic/notes.xyz' } });
    expect(await screen.findByRole('alert')).toHaveTextContent(/not supported/i);
  });

  it('takes pasted text and refuses text over the limit', async () => {
    const { container } = render(<FolderSelection />);
    await userEvent.click(screen.getByRole('button', { name: /paste text/i }));
    const box = screen.getByLabelText('Paste your text');
    fireEvent.change(box, { target: { value: 'a'.repeat(50_001) } });
    fireEvent.change(student(), { target: { value: 'Billy Bob' } });
    expect(screen.getByRole('alert')).toHaveTextContent(/too long/i);
    expect(start()).toBeDisabled();
    expect(await axeViolations(container)).toEqual([]);
    fireEvent.change(box, { target: { value: 'Billy Bob is in Year 3.' } });
    await userEvent.click(start());
    expect(useStore.getState().currentScreen).toBe('text_scan');
  });

  it('offers no drag and drop when the app cannot read a dropped path', () => {
    render(<FolderSelection />);
    expect(screen.queryByText(/drag a folder/i)).not.toBeInTheDocument();
    act(() => { drop('/synthetic/docs', true)(); });
    expect(screen.queryByTestId('drop-target')).not.toBeInTheDocument();
    expect(useStore.getState().folderPath).toBe('');
  });

  it('shows where to drop, then takes a folder', async () => {
    withPathAccess();
    render(<FolderSelection />);
    expect(screen.getByText(/drag a folder/i)).toBeInTheDocument();
    let release!: () => void;
    act(() => { release = drop('/synthetic/docs', true); });
    expect(screen.getByTestId('drop-target')).toHaveTextContent('Drop to choose it');
    act(() => { release(); });
    expect(screen.queryByTestId('drop-target')).not.toBeInTheDocument();
    expect(await screen.findByText('Folder found')).toBeInTheDocument();
    expect(useStore.getState().folderPath).toBe('/synthetic/docs');
  });

  it('takes a single dropped file', async () => {
    withPathAccess();
    render(<FolderSelection />);
    act(() => { drop('/synthetic/docs/report.pdf')(); });
    expect(await screen.findByText('Document found')).toBeInTheDocument();
    expect(useStore.getState().inputMode).toBe('file');
    expect(useStore.getState().filePath).toBe('/synthetic/docs/report.pdf');
  });

  it('refuses several items, and never throws away pasted text', async () => {
    withPathAccess();
    render(<FolderSelection />);
    act(() => { drop('/synthetic/a.pdf', false, 2)(); });
    expect(screen.getByText(/one folder or one document at a time/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /paste text/i }));
    await userEvent.type(screen.getByLabelText('Paste your text'), 'Keep me');
    act(() => { drop('/synthetic/a.pdf')(); });
    expect(screen.getByText(/pasted text is still here/i)).toBeInTheDocument();
    expect(useStore.getState().pastedText).toBe('Keep me');
  });
});
