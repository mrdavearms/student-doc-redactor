import type { ComponentProps } from 'react';
import { cn } from './cn';
import { useFieldProps } from './fieldContext';

const CONTROL =
  'w-full rounded-control border border-control-line bg-surface px-3 text-sm text-ink ' +
  'placeholder:text-muted disabled:cursor-not-allowed disabled:opacity-60 aria-[invalid=true]:border-danger';

export function TextInput({ className, type = 'text', ...rest }: ComponentProps<'input'>) {
  return <input {...rest} {...useFieldProps(rest)} type={type} className={cn(CONTROL, 'min-h-10', className)} />;
}

export function TextArea({ className, ...rest }: ComponentProps<'textarea'>) {
  return <textarea {...rest} {...useFieldProps(rest)} className={cn(CONTROL, 'min-h-24 py-2', className)} />;
}
