// @vitest-environment jsdom
/** While the app is working, nothing behind the cover can be pressed. */
import { it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from '../../src/api';
import { useStore } from '../../src/store';
import { axeViolations } from '../helpers/a11y';
import { at, conversion, deferred, mockEngine, press, readyFolder, readyPaste, renderApp, settle } from '../helpers/app';

let engine: ReturnType<typeof mockEngine>;
beforeEach(() => { engine = mockEngine(); });
afterEach(() => vi.restoreAllMocks());

it('makes the page behind it inert, and covers the visible area', async () => {
  vi.spyOn(api, 'cleanText').mockReturnValue(new Promise(() => {}));
  readyPaste();
  const { container } = renderApp();
  const button = await screen.findByRole('button', { name: /Black out my text/ });
  await userEvent.click(button);
  const covered = button.closest('[inert]');
  expect(covered).not.toBeNull();
  expect(covered).toHaveAttribute('aria-hidden', 'true');
  expect(button).toBeDisabled();
  const cover = screen.getByTestId('busy-cover');
  expect(covered).not.toContainElement(cover);
  // Fixed to the window, so scrolling the page cannot uncover a button.
  expect(cover).toHaveClass('fixed');
  expect(cover).toHaveFocus();
  expect(await axeViolations(container)).toEqual([]);
});

it('sends one request however often the button is pressed', async () => {
  const clean = vi.spyOn(api, 'cleanText').mockReturnValue(new Promise(() => {}));
  readyPaste();
  renderApp();
  const button = await screen.findByRole('button', { name: /Black out my text/ });
  act(() => { button.click(); button.click(); });
  fireEvent.click(button);
  expect(clean).toHaveBeenCalledOnce();
});

it('sends one document run however often the button is pressed', async () => {
  engine.redact.mockReturnValue(new Promise(() => {}));
  readyFolder();
  renderApp();
  const button = await screen.findByRole('button', { name: /Black out and save/ });
  act(() => { button.click(); button.click(); });
  expect(engine.redact).toHaveBeenCalledOnce();
});

it('searches once however often the button is pressed, and can be cancelled', async () => {
  const reply = deferred<never>();
  engine.detect.mockReturnValue(reply.promise);
  vi.spyOn(api, 'processFolder').mockResolvedValue(conversion({ pdf_files: ['/s/a.pdf'] }));
  useStore.setState({ folderPath: '/s', studentName: 'Mei Li', currentScreen: 'conversion_status' });
  renderApp();
  const button = await screen.findByRole('button', { name: /Find personal/ });
  act(() => { button.click(); button.click(); });
  expect(engine.detect).toHaveBeenCalledOnce();
  await press(/Cancel and go back/);
  await settle();
  expect(at()).toBe('folder_selection');
  expect(useStore.getState().loading).toBe(false);
  expect(screen.queryByTestId('busy-cover')).not.toBeInTheDocument();
});
