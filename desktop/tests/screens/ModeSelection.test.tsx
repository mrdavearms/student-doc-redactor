// @vitest-environment jsdom
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ModeSelection from '../../src/pages/ModeSelection';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import { axeViolations } from '../helpers/a11y';
import { detection } from '../helpers/screens';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  useStore.getState().reset();
});

describe('ModeSelection screen', () => {
  it('offers both pathways by name', () => {
    render(<ModeSelection />);
    expect(screen.getByRole('heading', { name: /what would you like to do/i })).toBeInTheDocument();
    expect(screen.getByText('Redact documents')).toBeInTheDocument();
    expect(screen.getByText('De-identify for AI')).toBeInTheDocument();
  });

  it('chooses a pathway from the keyboard', async () => {
    render(<ModeSelection />);
    await userEvent.tab();
    expect(screen.getByRole('button', { name: /redact documents/i })).toHaveFocus();
    await userEvent.tab();
    await userEvent.keyboard('{Enter}');
    expect(useStore.getState().workflowMode).toBe('deidentify');
    expect(useStore.getState().currentScreen).toBe('folder_selection');
  });

  it('says in words which pathway the current work uses, and nothing before there is any', () => {
    const { unmount } = render(<ModeSelection />);
    expect(screen.queryByText('Your current choice')).not.toBeInTheDocument();
    unmount();
    useStore.getState().setDetectionResults(detection());
    render(<ModeSelection />);
    expect(screen.getAllByText('Your current choice')).toHaveLength(1);
    expect(screen.getByRole('button', { name: /redact documents/i })).toHaveAccessibleDescription(/your current choice/i);
  });

  it('offers a way back only once there is work to go back to', async () => {
    const { unmount } = render(<ModeSelection />);
    expect(screen.queryByRole('button', { name: /go back/i })).not.toBeInTheDocument();
    unmount();
    useStore.getState().setDetectionResults(detection());
    render(<ModeSelection />);
    await userEvent.click(screen.getByRole('button', { name: /go back/i }));
    expect(useStore.getState().currentScreen).toBe('document_review');
  });

  it('has no accessibility violations', async () => {
    const { container } = render(<ModeSelection />);
    expect(await axeViolations(container)).toEqual([]);
  });
});
