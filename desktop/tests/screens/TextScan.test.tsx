// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import TextScan from '../../src/pages/TextScan';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import { axeViolations } from '../helpers/a11y';
import { detection } from '../helpers/screens';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  useStore.getState().reset();
  useStore.getState().setInputMode('paste');
  useStore.getState().setStudentName('Billy Bob');
});
afterEach(() => vi.restoreAllMocks());

describe('TextScan screen', () => {
  it('says there is nothing to scan', async () => {
    const { container } = render(<TextScan />);
    expect(screen.getByRole('status')).toHaveTextContent("There's no text to scan");
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows progress while scanning and can be left from the keyboard', async () => {
    useStore.getState().setPastedText('Billy Bob '.repeat(3000));
    vi.spyOn(api, 'detectText').mockImplementation(() => new Promise(() => {}));
    const { container } = render(<TextScan />);
    expect(screen.getByRole('progressbar', { name: /reading your text/i })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    screen.getByRole('button', { name: 'Back' }).focus();
    await userEvent.keyboard('{Enter}');
    expect(useStore.getState().currentScreen).toBe('folder_selection');
    expect(useStore.getState().loading).toBe(false);
  });

  it('says the scan did not finish when it fails', async () => {
    useStore.getState().setPastedText('Billy Bob');
    vi.spyOn(api, 'detectText').mockRejectedValue(new Error('Detection failed'));
    const { container } = render(<TextScan />);
    expect(await screen.findByText(/could not finish/i)).toBeInTheDocument();
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('moves on by itself when the scan works', async () => {
    useStore.getState().setPastedText('Nothing here');
    vi.spyOn(api, 'detectText').mockResolvedValue(detection());
    render(<TextScan />);
    await vi.waitFor(() => expect(useStore.getState().currentScreen).toBe('no_pii_found'));
  });
});
