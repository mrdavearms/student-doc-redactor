// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import NoPiiFound from '../../src/pages/NoPiiFound';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import { axeViolations } from '../helpers/a11y';
import { conversion, detection } from '../helpers/screens';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  useStore.getState().reset();
});
afterEach(() => vi.restoreAllMocks());

const text = () => document.body.textContent ?? '';

describe('NoPiiFound screen', () => {
  it('renders nothing without a scan', () => {
    const { container } = render(<NoPiiFound />);
    expect(container).toBeEmptyDOMElement();
  });

  it('reports nothing found without calling the documents clean', async () => {
    useStore.getState().setDetectionResults(detection());
    const { container } = render(<NoPiiFound />);
    expect(screen.getByRole('heading', { name: 'Nothing to redact' })).toBeInTheDocument();
    expect(text()).not.toMatch(/clean|not everything/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each(['redact', 'deidentify'] as const)('names unread pages (%s)', async (mode) => {
    useStore.getState().setWorkflowMode(mode);
    useStore.getState().setDetectionResults(detection([
      { unread_pages: [2, 5] },
      { not_fully_checked: true },
      {},
    ]));
    const { container } = render(<NoPiiFound />);
    expect(screen.getByRole('heading', { name: 'Not everything could be checked' })).toBeInTheDocument();
    expect(text()).toContain('report-0.pdf: pages 2 and 5 could not be read');
    expect(text()).toContain('report-1.pdf: some pages could not be read');
    expect(text()).not.toContain('report-2.pdf');
    expect(text()).not.toMatch(/clean/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  // The full reply of POST /api/pii/detect: DetectionResultsResponse in
  // backend/schemas.py, plus unread_pages and not_fully_checked per document.
  const reply = (fields: Record<string, unknown>) => ({
    documents: [{
      path: '/synthetic/docs/Assessment.pdf',
      filename: 'Assessment.pdf',
      matches: [],
      ocr_pages: [1, 2],
      ...fields,
    }],
    total_matches: 0,
    failed_documents: [],
  });

  it.each([
    ['fully read', { unread_pages: [], not_fully_checked: false }, 'Nothing to redact'],
    ['unread', { unread_pages: [2], not_fully_checked: true }, 'Not everything could be checked'],
    ['silent (older engine)', {}, 'We could not confirm every page was read'],
    ['malformed', { unread_pages: null, not_fully_checked: false }, 'We could not confirm every page was read'],
  ])('reads a full detection reply: %s', async (_name, fields, heading) => {
    useStore.getState().setDetectionResults(reply(fields));
    const { container } = render(<NoPiiFound />);
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(heading);
    if (heading !== 'Nothing to redact') {
      expect(screen.queryByRole('heading', { name: 'Nothing to redact' })).not.toBeInTheDocument();
      expect(text()).toContain('Assessment.pdf');
      expect(text()).not.toMatch(/clean/i);
    }
    expect(await axeViolations(container)).toEqual([]);
  });

  it('lists failed, locked and skipped files too', async () => {
    useStore.getState().setConversionResults(conversion({
      password_protected: ['/synthetic/docs/locked.pdf'],
      skipped_files: [{ name: 'notes.xyz', reason: 'unsupported_type' }],
    }));
    useStore.getState().setDetectionResults(detection([{}], [
      { path: '/synthetic/docs/broken.pdf', filename: 'broken.pdf', reason: 'Error extracting text from PDF' },
    ]));
    const { container } = render(<NoPiiFound />);
    expect(screen.getByRole('heading', { name: 'Not everything could be checked' })).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('1 document could not be scanned');
    expect(text()).toContain('locked.pdf: Password protected');
    expect(text()).toContain('notes.xyz');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('goes back to the names from the keyboard', async () => {
    useStore.getState().setDetectionResults(detection());
    render(<NoPiiFound />);
    screen.getByRole('button', { name: /check the names/i }).focus();
    await userEvent.keyboard('{Enter}');
    expect(useStore.getState().currentScreen).toBe('folder_selection');
  });

  it('lets a de-identify run continue, and starts again', async () => {
    useStore.getState().setWorkflowMode('deidentify');
    useStore.getState().setDetectionResults(detection());
    render(<NoPiiFound />);
    await userEvent.click(screen.getByRole('button', { name: /create the text file anyway/i }));
    expect(useStore.getState().currentScreen).toBe('final_confirmation');
    await userEvent.click(screen.getByRole('button', { name: /start again/i }));
    expect(useStore.getState().currentScreen).toBe('mode_selection');
  });

  it('gives back pasted text', async () => {
    const long = 'A synthetic sentence about nothing. '.repeat(400);
    useStore.getState().setInputMode('paste');
    useStore.getState().setPastedText(long);
    useStore.getState().setDetectionResults(detection());
    const user = userEvent.setup();
    const { container } = render(<NoPiiFound />);
    expect(screen.getByLabelText('Your text')).toHaveValue(long);
    expect(await axeViolations(container)).toEqual([]);
    await user.click(screen.getByRole('button', { name: /copy text/i }));
    expect(await navigator.clipboard.readText()).toBe(long);
  });
});
