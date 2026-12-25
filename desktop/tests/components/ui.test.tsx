// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  Alert, Badge, Button, Card, Checkbox, Field, LiveRegion, PageHeader, Progress, RedactionBar, TextArea, TextInput,
} from '../../src/components/ui';
import { axeViolations } from '../helpers/a11y';

describe('Button', () => {
  it('is a real button that does not submit forms by default', async () => {
    const onSubmit = vi.fn((e: React.FormEvent) => e.preventDefault());
    const onClick = vi.fn();
    render(
      <form onSubmit={onSubmit}>
        <Button onClick={onClick}>Save</Button>
      </form>,
    );
    const button = screen.getByRole('button', { name: 'Save' });
    expect(button).toHaveAttribute('type', 'button');
    await userEvent.click(button);
    expect(onClick).toHaveBeenCalledOnce();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('ignores clicks while loading and says it is busy', async () => {
    const onClick = vi.fn();
    render(<Button loading onClick={onClick}>Saving</Button>);
    const button = screen.getByRole('button', { name: 'Saving' });
    expect(button).toHaveAttribute('aria-busy', 'true');
    expect(button).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it('has no accessibility violations in any variant', async () => {
    const { container } = render(
      <>
        <Button>One</Button>
        <Button variant="secondary">Two</Button>
        <Button variant="quiet" size="sm">Three</Button>
        <Button variant="danger" disabled>Four</Button>
      </>,
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('Alert', () => {
  it('uses role="alert" for danger only', () => {
    render(
      <>
        <Alert tone="danger" title="Not safe to share">A name is still readable.</Alert>
        <Alert tone="warning">Check page 2.</Alert>
      </>,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('Problem: Not safe to share');
    expect(screen.getByRole('status')).toHaveTextContent('Warning: Check page 2.');
  });

  it('carries an icon and a spoken tone, not colour alone', () => {
    const { container } = render(<Alert tone="success">All files checked.</Alert>);
    expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByText('Success:')).toBeInTheDocument();
  });

  it('has no accessibility violations', async () => {
    const { container } = render(
      <>
        <Alert>Information</Alert>
        <Alert tone="danger" title="Stop">Details</Alert>
      </>,
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('Card and Badge', () => {
  it('render their content with no violations', async () => {
    const { container } = render(
      <Card as="section" aria-label="Summary">
        <Badge tone="warning" icon="!">Check</Badge>
      </Card>,
    );
    expect(screen.getByRole('region', { name: 'Summary' })).toHaveTextContent('Check');
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('Checkbox', () => {
  it('is a native checkbox toggled by its label', async () => {
    const onChange = vi.fn();
    render(<Checkbox label="Remove headers" description="Blank the top of each page." onChange={onChange} />);
    const box = screen.getByRole('checkbox', { name: 'Remove headers' });
    expect(box.tagName).toBe('INPUT');
    expect(box).toHaveAccessibleDescription('Blank the top of each page.');
    await userEvent.click(screen.getByText('Remove headers'));
    expect(box).toBeChecked();
    expect(onChange).toHaveBeenCalledOnce();
  });

  it('has no accessibility violations', async () => {
    const { container } = render(<Checkbox label="Include" />);
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('Field, TextInput and TextArea', () => {
  it('ties the label, help and error to the control', async () => {
    render(
      <Field label="Student name" help="First and last name." error="Enter a name.">
        <TextInput />
      </Field>,
    );
    const input = screen.getByRole('textbox', { name: 'Student name' });
    expect(input).toHaveAccessibleDescription('First and last name. Enter a name.');
    expect(input).toHaveAttribute('aria-invalid', 'true');
    await userEvent.type(input, 'Sam');
    expect(input).toHaveValue('Sam');
  });

  it('leaves a valid field unmarked', () => {
    render(
      <Field label="Notes">
        <TextArea />
      </Field>,
    );
    const area = screen.getByRole('textbox', { name: 'Notes' });
    expect(area).not.toHaveAttribute('aria-invalid');
    expect(area).not.toHaveAttribute('aria-describedby');
  });

  it('has no accessibility violations', async () => {
    const { container } = render(
      <Field label="Parent names" help="Separate with commas." error="Too long.">
        <TextInput />
      </Field>,
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('PageHeader', () => {
  it('takes focus so the new screen is announced', () => {
    render(<PageHeader title="Choose documents" lead="Pick a file or a folder." />);
    const heading = screen.getByRole('heading', { level: 1, name: 'Choose documents' });
    expect(heading).toHaveFocus();
    expect(heading).toHaveAttribute('tabindex', '-1');
  });

  it('leaves focus alone while a dialog is open', () => {
    render(
      <>
        <div role="dialog" aria-modal="true" aria-label="Guide" />
        <PageHeader title="Behind" />
      </>,
    );
    expect(screen.getByRole('heading', { name: 'Behind' })).not.toHaveFocus();
  });

  it('has no accessibility violations', async () => {
    const { container } = render(<PageHeader title="Title" lead="Lead" />);
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('Progress', () => {
  it('reports a known value', () => {
    render(<Progress label="Converting 2 of 4" value={2} max={4} />);
    const bar = screen.getByRole('progressbar', { name: 'Converting 2 of 4' });
    expect(bar).toHaveAttribute('aria-valuenow', '2');
    expect(bar).toHaveAttribute('aria-valuemin', '0');
    expect(bar).toHaveAttribute('aria-valuemax', '4');
    expect(bar.firstElementChild).toHaveStyle({ width: '50%' });
  });

  it('has no value when indeterminate', () => {
    render(<Progress label="Scanning" />);
    expect(screen.getByRole('progressbar', { name: 'Scanning' })).not.toHaveAttribute('aria-valuenow');
  });

  it('has no accessibility violations', async () => {
    const { container } = render(<Progress label="Working" value={10} hideLabel />);
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('LiveRegion and RedactionBar', () => {
  it('announces politely and hides decoration', async () => {
    const { container, rerender } = render(<LiveRegion message="" />);
    const region = screen.getByRole('status');
    rerender(<LiveRegion message="3 files ready" />);
    expect(region).toHaveAttribute('aria-live', 'polite');
    expect(within(region).getByText('3 files ready')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);

    const bar = render(<RedactionBar />).container.firstElementChild;
    expect(bar).toHaveAttribute('aria-hidden', 'true');
  });
});
