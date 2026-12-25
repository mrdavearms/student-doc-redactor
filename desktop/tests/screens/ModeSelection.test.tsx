// @vitest-environment jsdom
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import ModeSelection from '../../src/pages/ModeSelection';
import { axeViolations } from '../helpers/a11y';

describe('ModeSelection screen', () => {
  it('offers both pathways by name', () => {
    render(<ModeSelection />);
    expect(screen.getByRole('heading', { name: /what would you like to do/i })).toBeInTheDocument();
    expect(screen.getByText('Redact documents')).toBeInTheDocument();
    expect(screen.getByText('De-identify for AI')).toBeInTheDocument();
  });

  it('has no accessibility violations', async () => {
    const { container } = render(<ModeSelection />);
    expect(await axeViolations(container)).toEqual([]);
  });
});
