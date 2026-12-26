// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import Layout from '../../src/components/Layout';
import Walkthrough from '../../src/components/Walkthrough';
import AboutModal from '../../src/components/AboutModal';
import HelpTip from '../../src/components/HelpTip';
import UpdateBanner from '../../src/components/UpdateBanner';
import UpdateCard from '../../src/components/UpdateCard';
import ErrorFallback from '../../src/components/ErrorFallback';
import { useStore } from '../../src/store';
import { WALKTHROUGH_STORAGE_KEY as KEY } from '../../src/lib/walkthrough';
import { axeViolations } from '../helpers/a11y';

beforeEach(() => {
  // jsdom's localStorage is not reliably present under this test runner.
  const items = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => items.get(k) ?? null,
    setItem: (k: string, v: string) => void items.set(k, String(v)),
    removeItem: (k: string) => void items.delete(k),
  });
  useStore.getState().reset();
});

const noop = () => {};

const layout = () => (
  <Layout updateState={{ status: 'idle' }} onCheckForUpdates={noop}>
    <p>Page body</p>
  </Layout>
);

describe('Layout and Sidebar', () => {
  beforeEach(() => localStorage.setItem(KEY, 'true'));

  it('marks the current step and labels finished ones', () => {
    useStore.getState().navigateTo('document_review');
    render(layout());
    const steps = within(screen.getByRole('navigation', { name: 'Progress' })).getAllByRole('listitem');
    const current = steps.filter((li) => li.getAttribute('aria-current') === 'step');
    expect(current).toHaveLength(1);
    expect(current[0]).toHaveTextContent('Review findings');
    expect(steps[0]).toHaveTextContent('Select Documents (done)');
    expect(steps[4]).not.toHaveTextContent('(done)');
  });

  it('scrolls the main area back to the top when the screen changes', () => {
    render(layout());
    const main = screen.getByRole('main');
    main.scrollTop = 240;
    act(() => useStore.getState().navigateTo('folder_selection'));
    expect(main.scrollTop).toBe(0);
  });

  it('has a skip link that moves focus to the main area', async () => {
    render(layout());
    await userEvent.click(screen.getByRole('link', { name: 'Skip to main content' }));
    expect(screen.getByRole('main')).toHaveFocus();
  });

  it('announces the loading message politely', () => {
    render(layout());
    act(() => useStore.setState({ loading: true, loadingMessage: 'Reading your documents' }));
    expect(screen.getByRole('status')).toHaveTextContent('Reading your documents');
    expect(screen.getByRole('progressbar', { name: 'Reading your documents' })).toBeInTheDocument();
  });

  it('has no accessibility violations', async () => {
    useStore.getState().navigateTo('folder_selection');
    const { container } = render(layout());
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('Walkthrough', () => {
  it.each(['Skip', 'Close'])('remembers being dismissed with %s', async (name) => {
    const onClose = vi.fn();
    render(<Walkthrough forceOpen onClose={onClose} />);
    await userEvent.click(screen.getByRole('button', { name }));
    expect(localStorage.getItem(KEY)).toBe('true');
    expect(onClose).toHaveBeenCalledOnce();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('closes on Escape and remembers', async () => {
    render(<Walkthrough forceOpen />);
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(localStorage.getItem(KEY)).toBe('true');
  });

  it('names its page buttons and moves between pages', async () => {
    render(<Walkthrough forceOpen />);
    const third = screen.getByRole('button', { name: 'Page 3 of 4: Tips for good results' });
    await userEvent.click(third);
    expect(third).toHaveAttribute('aria-current', 'page');
    const dialog = screen.getByRole('dialog', { name: 'Tips for good results' });
    expect(dialog).toHaveTextContent('two ways');
    expect(dialog).not.toHaveTextContent('three detection engines');
  });

  it('keeps keyboard focus on a button at the first and last page', async () => {
    render(<Walkthrough forceOpen />);
    screen.getByRole('button', { name: /next/i }).focus();
    await userEvent.keyboard('{Enter}{Enter}{Enter}');
    expect(screen.getByRole('button', { name: 'Start' })).toHaveFocus();
    screen.getByRole('button', { name: 'Back' }).focus();
    await userEvent.keyboard('{Enter}{Enter}{Enter}');
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /next/i })).toHaveFocus();
  });

  it('mentions every way of giving it work', async () => {
    render(<Walkthrough forceOpen />);
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    expect(screen.getByRole('dialog')).toHaveTextContent('One document, a whole folder');
    expect(screen.getByRole('dialog')).toHaveTextContent('text you paste in');
  });

  it('has no accessibility violations on any page', async () => {
    render(<Walkthrough forceOpen />);
    for (let i = 0; i < 4; i++) {
      await userEvent.click(screen.getByRole('button', { name: new RegExp(`^Page ${i + 1} of 4`) }));
      expect(await axeViolations(screen.getByRole('dialog'))).toEqual([]);
    }
  });
});

describe('AboutModal', () => {
  it('says what is kept, where, and when the internet is used', async () => {
    render(<AboutModal open onClose={noop} onShowWalkthrough={noop} updateState={{ status: 'idle' }} onCheckForUpdates={noop} />);
    await userEvent.click(screen.getByRole('tab', { name: 'Privacy' }));
    const panel = screen.getByRole('tabpanel');
    expect(panel).toHaveTextContent('not uploaded');
    expect(panel).toHaveTextContent('only to look for a new version');
    // The two files that hold real names must both be named.
    expect(panel).toHaveTextContent('redaction_log.txt');
    expect(panel).toHaveTextContent('DO-NOT-UPLOAD-name-key');
  });

  const about = (onClose = noop) => (
    <AboutModal open onClose={onClose} onShowWalkthrough={noop} updateState={{ status: 'idle' }} onCheckForUpdates={noop} />
  );

  it('closes on Escape', async () => {
    const onClose = vi.fn();
    render(about(onClose));
    await userEvent.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('switches tabs with the arrow keys and has no violations', async () => {
    render(about());
    screen.getByRole('tab', { name: 'About' }).focus();
    expect(await axeViolations(screen.getByRole('dialog'))).toEqual([]);
    for (const name of ['How to use', 'What it looks for', 'Privacy']) {
      await userEvent.keyboard('{ArrowRight}');
      expect(screen.getByRole('tab', { name })).toHaveFocus();
      expect(screen.getByRole('tab', { name })).toHaveAttribute('aria-selected', 'true');
      expect(await axeViolations(screen.getByRole('dialog'))).toEqual([]);
    }
  });
});

describe('HelpTip', () => {
  it('opens, closes on Escape and returns focus', async () => {
    const { container } = render(<HelpTip text="Names of parents or carers." />);
    const button = screen.getByRole('button', { name: 'Help' });
    await userEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('note')).toHaveTextContent('Names of parents or carers.');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.keyboard('{Escape}');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button).toHaveFocus();
  });
});

describe('Update notices', () => {
  const handlers = { onRestart: noop, onDismiss: noop, onDownloadLatest: noop };

  it.each([
    { status: 'ready', version: '2.0.0' },
    { status: 'downloading', version: '2.0.0', percent: 40 },
    { status: 'available', version: '2.0.0' },
    { status: 'error', message: 'Could not update.' },
  ] as const)('have no violations when $status', async (updateState) => {
    const { container } = render(
      <>
        <UpdateBanner updateState={updateState} {...handlers} />
        <UpdateCard updateState={updateState} {...handlers} />
      </>,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('will not restart while documents are being processed', () => {
    useStore.setState({ isProcessing: true });
    render(<UpdateCard updateState={{ status: 'ready', version: '2.0.0' }} {...handlers} />);
    expect(screen.getByRole('button', { name: /restart/i })).toBeDisabled();
  });
});

describe('ErrorFallback', () => {
  it('offers a way out and shows details on request', async () => {
    const onReset = vi.fn();
    const { container } = render(<ErrorFallback error={new Error('boom')} onReset={onReset} />);
    await userEvent.click(screen.getByRole('button', { name: /technical details/i }));
    expect(screen.getByText(/boom/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: /start over/i }));
    expect(onReset).toHaveBeenCalledOnce();
  });
});
