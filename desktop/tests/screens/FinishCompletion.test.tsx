// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import Completion from '../../src/pages/Completion';
import DeidentifyCompletion from '../../src/pages/DeidentifyCompletion';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import type { DeidentifyResults, RedactionResults } from '../../src/types';
import { axeViolations } from '../helpers/a11y';
import {
  conversion, deidDoc, deidResults, detection, redactDoc, redactResults,
} from '../helpers/finishData';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  vi.spyOn(api, 'previewPage').mockResolvedValue({ image_base64: 'eA==', total_pages: 2, page_num: 0 });
  useStore.getState().reset();
  useStore.setState({ detectionResults: detection(), conversionResults: conversion(), userSelections: { '/s/report.pdf_0': true } });
});
afterEach(() => vi.restoreAllMocks());

const showRedact = (results: RedactionResults) => {
  useStore.setState({ redactionResults: results });
  return render(<Completion />);
};
const showDeid = (results: DeidentifyResults) => {
  useStore.setState({ deidentifyResults: results });
  return render(<DeidentifyCompletion />);
};
const verdict = () => screen.getByTestId('verdict');
const share = () => screen.queryByRole('region', { name: 'Before you share' });

describe('Completion (black out)', () => {
  it('is green, with one primary button, when everything was checked', async () => {
    const { container } = showRedact(redactResults());
    expect(verdict()).toHaveAttribute('data-tone', 'success');
    expect(verdict()).toHaveTextContent('1 document was checked and is ready');
    expect(share()).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /open folder/i })).toHaveClass('bg-accent');
    expect(screen.getByRole('button', { name: /start again/i })).not.toHaveClass('bg-accent');
    expect(await screen.findByRole('img', { name: 'Original: page 1 of 2 of report.pdf' })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('puts an older unchecked file first, on a failed document too', async () => {
    const warning = 'An OLDER report_redacted.pdf is still in the folder. It has not been checked.';
    const { container } = showRedact(redactResults([redactDoc({
      success: false, output_path: null, error_message: 'Redaction failed: boom',
      stale_output_exists: true, stale_output_warning: warning,
    })], { verification_failures: [] }));
    expect(verdict()).toHaveAttribute('data-tone', 'danger');
    expect(verdict()).toHaveTextContent('An older file that was not checked');
    const first = within(share()!).getAllByRole('listitem')[0];
    expect(first).toHaveAttribute('data-level', 'danger');
    expect(first).toHaveTextContent(warning);
    // On the card without opening it, and not presented as a scanned-page note.
    expect(screen.getAllByText(warning, { exact: false })).toHaveLength(2);
    expect(share()).not.toHaveTextContent('Look at the scanned pages and pictures');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('does not go green when the engine says nothing about older files', () => {
    showRedact(redactResults([redactDoc({ stale_output_exists: undefined, stale_output_warning: undefined })]));
    expect(verdict()).toHaveAttribute('data-tone', 'warning');
    expect(verdict()).toHaveTextContent('could not confirm');
    expect(screen.getByRole('button', { name: /report\.pdf.*not confirmed/i })).toBeInTheDocument();
  });

  it('shows gaps: unread pages and files left out', async () => {
    useStore.setState({ conversionResults: conversion({ password_protected: ['/s/locked.pdf'] }) });
    const unread = redactDoc({
      not_fully_checked: true, unread_pages: [2],
      ocr_warnings: ['Not fully checked: page 2 could not be read, so names there may not have been found.'],
    });
    const { container } = showRedact(redactResults([unread]));
    expect(verdict()).toHaveAttribute('data-tone', 'warning');
    expect(verdict()).toHaveTextContent('Checked, with gaps');
    expect(verdict()).toHaveTextContent('report.pdf: page 2 could not be read');
    expect(share()).toHaveTextContent('1 file was not looked at');
    const list = screen.getByRole('region', { name: /files not checked \(2\)/i });
    expect(list).toHaveTextContent('locked.pdf');
    expect(list).toHaveTextContent('It has a password.');
    const card = screen.getByRole('button', { name: /report\.pdf.*not fully checked/i });
    expect(card.querySelector('.text-success')).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('puts failures above warnings and never looks successful', async () => {
    const { container } = showRedact(redactResults([
      redactDoc({
        document_name: 'q.pdf', success: false, output_path: null,
        quarantine_path: '/s/redacted/q.UNVERIFIED.pdf', verification_failures: ['Page 1: text still visible'],
      }),
      redactDoc({ document_name: 'e.pdf', success: false, output_path: null, error_message: 'Redaction failed: boom' }),
    ], { output_folder_holds_originals: true, ocr_warnings: [{ filename: 'q.pdf', count: 2 }] }));
    expect(verdict()).toHaveAttribute('data-tone', 'danger');
    expect(verdict()).toHaveTextContent('Do not share these files yet');
    const levels = within(share()!).getAllByRole('listitem').map((li) => li.getAttribute('data-level')).filter(Boolean);
    expect(levels).toEqual(['danger', 'danger', 'danger', 'warning']);
    expect(share()).toHaveTextContent('set aside with UNVERIFIED in its name');
    expect(share()).toHaveTextContent('q.pdf: 2 items were found on scanned pages.');
    expect(share()).toHaveTextContent('redaction_log.txt');
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([[true], [undefined], [false]])('warns about originals in the folder unless told false (%s)', (holds) => {
    showRedact(redactResults([redactDoc()], { output_folder_holds_originals: holds as boolean }));
    if (holds === false) expect(screen.queryByText("Don't share this folder")).not.toBeInTheDocument();
    else expect(screen.getByText("Don't share this folder")).toBeInTheDocument();
    expect(verdict()).toHaveAttribute('data-tone', holds === false ? 'success' : 'warning');
  });

  it('treats a result without the new fields as unknown', () => {
    showRedact(redactResults([redactDoc({ not_fully_checked: undefined, unread_pages: undefined })]));
    expect(verdict()).toHaveAttribute('data-tone', 'warning');
    expect(screen.getByRole('button', { name: /report\.pdf.*not confirmed/i })).toBeInTheDocument();
  });

  it('keeps the everyday-word note with the scanned pages', () => {
    const d = detection();
    d.documents[0].matches[0].common_word = true;
    useStore.setState({ detectionResults: d });
    showRedact(redactResults([redactDoc()], { ocr_warnings: [{ filename: 'report.pdf', count: 0 }] }));
    expect(share()).toHaveTextContent('report.pdf: has scanned pages to check');
    expect(share()).toHaveTextContent('everyday word');
  });

  it('copes with a long list', async () => {
    const names = Array.from({ length: 40 }, (_, i) => `doc${i}.pdf`);
    useStore.setState({ detectionResults: detection(names) });
    const { container } = showRedact(redactResults(names.map((document_name) =>
      redactDoc({ document_name, not_fully_checked: true, unread_pages: [1] }))));
    expect(screen.getByRole('region', { name: /files not checked \(40\)/i })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says why the folder would not open', async () => {
    vi.spyOn(api, 'openFolder').mockRejectedValue(new Error('That folder is not part of this session.'));
    showRedact(redactResults());
    await userEvent.click(screen.getByRole('button', { name: /open folder/i }));
    expect(await screen.findByText(/only open folders it has used/)).toBeInTheDocument();
  });
});

describe('DeidentifyCompletion', () => {
  it('is green when all checked, with a neutral key notice naming the file', async () => {
    const { container } = showDeid(deidResults());
    expect(verdict()).toHaveAttribute('data-tone', 'success');
    expect(share()).toHaveTextContent('DO-NOT-UPLOAD-name-key 2026-12-25 101010.txt');
    expect(share()).toHaveTextContent('kept out of the output folder');
    expect(within(share()!).getByRole('listitem')).toHaveAttribute('data-level', 'private');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('keeps every warning and stops reassuring', async () => {
    const { container } = showDeid(deidResults([
      deidDoc({
        leftover_name_warnings: ['Priya'], image_warnings: ['1 picture was not included'],
        ocr_warnings: ['1 scanned page was read from its picture. Check the text.'],
      }),
    ]));
    expect(verdict()).toHaveAttribute('data-tone', 'warning');
    expect(share()).toHaveTextContent('still contains "Priya"');
    expect(share()).toHaveTextContent('1 picture was not included');
    expect(share()).toHaveTextContent('1 scanned page was read from its picture');
    expect(share()).not.toHaveTextContent('kept out of the output folder');
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([[true], [undefined]])('warns when the output folder may hold the originals (%s)', (holds) => {
    showDeid(deidResults([deidDoc()], { output_folder_holds_originals: holds as boolean }));
    expect(screen.getByText("Don't share this folder")).toBeInTheDocument();
    expect(verdict()).not.toHaveAttribute('data-tone', 'success');
  });

  it('deletes set-aside files, and says when it could not', async () => {
    const cleanup = vi.spyOn(api, 'cleanup')
      .mockResolvedValue({ deleted: [], failed: [{ path: '/s/deidentified/q.UNVERIFIED.txt', reason: 'locked' }] });
    const { container } = showDeid(deidResults([deidDoc({
      success: false, output_path: null, quarantine_path: '/s/deidentified/q.UNVERIFIED.txt',
      verification_failures: ['Possible remaining reference'],
    })]));
    expect(verdict()).toHaveAttribute('data-tone', 'danger');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: /delete this file/i }));
    expect(cleanup).toHaveBeenCalledWith('/s/deidentified', ['/s/deidentified/q.UNVERIFIED.txt']);
    expect(await screen.findByText(/Could not delete: q\.UNVERIFIED\.txt/)).toBeInTheDocument();
  });

  it('copies a text file and announces it', async () => {
    const user = userEvent.setup();
    vi.spyOn(api, 'readOutput').mockResolvedValue({ content: '[Student] reads well.' });
    showDeid(deidResults());
    await user.click(screen.getByRole('button', { name: /copy text of/i }));
    expect(await screen.findByText('Text copied.')).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe('[Student] reads well.');
  });
});

describe('what else the engine says about a black-out run', () => {
  const item = (title: RegExp) => within(share()!).getByText(title).closest('[data-level]');

  it('a ticked item that was not found is not called an unread page', () => {
    showRedact(redactResults([redactDoc({
      not_fully_checked: true, unmatched_selections: 1,
      ocr_warnings: ['Not fully checked: 1 selected item could not be found when redacting, so nothing was removed for it. Check by eye before sharing.'],
    })]));
    expect(verdict()).toHaveTextContent('1 ticked item could not be found in report.pdf');
    expect(item(/Some documents were not fully checked/)).toHaveTextContent('nothing was removed for it');
    expect(share()).not.toHaveTextContent('Some pages could not be read');
  });

  it('a file name that may hold a name is said first, on the card too', async () => {
    const { container } = showRedact(redactResults([redactDoc({ name_may_be_in_file_name: true })]));
    expect(verdict()).toHaveAttribute('data-tone', 'warning');
    expect(item(/A file name may still show a name/)).toHaveTextContent('report.pdf');
    expect(screen.getByText('Check the file name')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('files an earlier run left unfinished', () => {
    showRedact(redactResults([redactDoc()], { leftover_unverified_files: ['old.CHECKING.UNVERIFIED.pdf'] }));
    expect(verdict()).toHaveAttribute('data-tone', 'warning');
    expect(item(/An earlier run left an unfinished file/)).toHaveTextContent('old.CHECKING.UNVERIFIED.pdf');
  });

  it('a log that was not saved, without the engine\'s error name', () => {
    showRedact(redactResults([redactDoc()], { log_path: null, log_warning: 'The log could not be saved (PermissionError).' }));
    expect(item(/The log was not saved/)).toHaveAttribute('data-level', 'info');
    expect(share()).not.toHaveTextContent('PermissionError');
  });

  it('says why a file has another name, and never that names were taken out when they were not', async () => {
    const note = 'Saved as report_redacted_2.pdf, because a file named report_redacted.pdf appeared in the output folder during the run.';
    showRedact(redactResults([redactDoc({ output_path: '/s/redacted/report_redacted_2.pdf', output_name_note: note })]));
    await userEvent.click(screen.getByRole('button', { name: /report\.pdf.*Checked/ }));
    expect(screen.getByText(note)).toBeInTheDocument();
    expect(screen.queryByText(/changed to take names out/)).not.toBeInTheDocument();
  });
});
