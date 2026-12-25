import type { ComponentProps } from 'react';
import { cn } from '../ui';
import { useFieldProps } from '../ui/fieldContext';

/** A native select styled like TextInput. Goes inside <Field>. */
export function SelectInput({ className, ...rest }: ComponentProps<'select'>) {
  return (
    <select
      {...rest}
      {...useFieldProps(rest)}
      className={cn(
        'min-h-10 w-full rounded-control border border-control-line bg-surface px-3 text-sm text-ink',
        className,
      )}
    />
  );
}
