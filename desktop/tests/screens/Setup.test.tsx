// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import Setup from '../../src/pages/Setup';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import { axeViolations } from '../helpers/a11y';
import { deps } from '../helpers/screens';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  useStore.getState().reset();
});
afterEach(() => vi.restoreAllMocks());

const noWord = () => deps({ libreoffice_ok: false, can_convert_word: false });

describe('Setup screen', () => {
  it('claims nothing while it is still checking', async () => {
    vi.spyOn(api, 'checkDependencies').mockImplementation(() => new Promise(() => {}));
    const { container } = render(<Setup />);
    expect(screen.getByRole('progressbar', { name: /checking/i })).toBeInTheDocument();
    expect(screen.queryByText(/: ready/)).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says what is missing and what that means', async () => {
    vi.spyOn(api, 'checkDependencies').mockResolvedValue(
      deps({ libreoffice_ok: false, tesseract_ok: false }),
    );
    const { container } = render(<Setup />);
    expect(await screen.findByText('Scanned-page reader: missing')).toBeInTheDocument();
    expect(screen.getByText(/cannot be read until/i)).toBeInTheDocument();
    expect(screen.getByText('Word converter (LibreOffice): missing')).toBeInTheDocument();
    expect(screen.getByText('Name finder: ready')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('checks again from the keyboard and reports LibreOffice still missing', async () => {
    const check = vi.spyOn(api, 'checkDependencies').mockResolvedValue(noWord());
    render(<Setup />);
    await screen.findByText('Name finder: ready');
    screen.getByRole('button', { name: /check again/i }).focus();
    await userEvent.keyboard('{Enter}');
    expect(await screen.findByText(/LibreOffice was not found/)).toBeInTheDocument();
    expect(check).toHaveBeenCalledTimes(2);
  });

  it('shows the error and confirms nothing when the check fails', async () => {
    vi.spyOn(api, 'checkDependencies').mockRejectedValue(new Error('boom'));
    const { container } = render(<Setup />);
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByText(/nothing is confirmed/i)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows the long reason when the name finder fails', async () => {
    vi.spyOn(api, 'checkDependencies').mockResolvedValue(
      deps({ ner_ok: false, ner_message: 'model missing '.repeat(40) }),
    );
    const { container } = render(<Setup />);
    expect(await screen.findByText(/cannot redact safely without it\.$/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /get started/i })).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('offers to get started only when everything is ready', async () => {
    vi.spyOn(api, 'checkDependencies').mockResolvedValue(deps());
    const { container } = render(<Setup />);
    await userEvent.click(await screen.findByRole('button', { name: /get started/i }));
    expect(useStore.getState().currentScreen).toBe('mode_selection');
    expect(await axeViolations(container)).toEqual([]);
  });
});
