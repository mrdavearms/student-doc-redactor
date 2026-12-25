// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ConversionStatus from '../../src/pages/ConversionStatus';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import { axeViolations } from '../helpers/a11y';
import { conversion, deps, detection } from '../helpers/screens';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  vi.spyOn(api, 'checkDependencies').mockResolvedValue(deps());
  useStore.getState().reset();
  useStore.getState().setFolderPath('/synthetic/docs');
  useStore.getState().setStudentName('Billy Bob');
});
afterEach(() => vi.restoreAllMocks());

describe('ConversionStatus screen', () => {
  it('shows progress while preparing', async () => {
    vi.spyOn(api, 'processFolder').mockImplementation(() => new Promise(() => {}));
    const { container } = render(<ConversionStatus />);
    expect(await screen.findByRole('progressbar', { name: /preparing your documents/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says so when preparing fails', async () => {
    vi.spyOn(api, 'processFolder').mockRejectedValue(new Error('Folder processing failed'));
    const { container } = render(<ConversionStatus />);
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be prepared');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says so when there is nothing to check', async () => {
    vi.spyOn(api, 'processFolder').mockResolvedValue(
      conversion({ pdf_files: [], total_files: 0, processable_count: 0 }),
    );
    render(<ConversionStatus />);
    expect(await screen.findByRole('alert')).toHaveTextContent('no files that can be checked');
    expect(screen.queryByRole('button', { name: /find personal/i })).not.toBeInTheDocument();
  });

  it('lists what was not looked at, by reason, and counts system files', async () => {
    vi.spyOn(api, 'processFolder').mockResolvedValue(conversion({
      failed_conversions: [{ path: '/synthetic/docs/broken.pdf', reason: 'This file is damaged, or is not really a PDF.' }],
      password_protected: ['/synthetic/docs/locked.pdf'],
      flagged_count: 2,
      skipped_files: [
        { name: 'notes.xyz', reason: 'unsupported_type' },
        { name: 'Older reports', reason: 'subfolder' },
        { name: '.DS_Store', reason: 'hidden_or_lock' },
        ...Array.from({ length: 30 }, (_, i) => ({ name: `a-very-long-picture-name-${'x'.repeat(60)}-${i}.png`, reason: 'unsupported_type' })),
      ],
    }));
    const { container } = render(<ConversionStatus />);
    expect(await screen.findByText('Files not looked at (32)')).toBeInTheDocument();
    expect(screen.getByText('notes.xyz')).toBeInTheDocument();
    expect(screen.getByText('Older reports')).toBeInTheDocument();
    expect(screen.queryByText('.DS_Store')).not.toBeInTheDocument();
    expect(screen.getByText(/1 hidden or temporary system file was/)).toBeInTheDocument();
    expect(screen.getByText(/This file is damaged/)).toBeInTheDocument();
    expect(screen.getByText('Password protected (1)')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('continues to detection from the keyboard', async () => {
    vi.spyOn(api, 'processFolder').mockResolvedValue(conversion());
    const detect = vi.spyOn(api, 'detectPII').mockResolvedValue(detection());
    render(<ConversionStatus />);
    (await screen.findByRole('button', { name: /find personal information/i })).focus();
    await userEvent.keyboard('{Enter}');
    expect(detect).toHaveBeenCalledOnce();
    expect(useStore.getState().currentScreen).toBe('no_pii_found');
  });
});
