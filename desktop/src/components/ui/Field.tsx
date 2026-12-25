import { useId, type ReactNode } from 'react';
import { CircleAlert } from 'lucide-react';
import { cn } from './cn';
import { FieldContext } from './fieldContext';

export interface FieldProps {
  label: ReactNode;
  help?: ReactNode;
  error?: ReactNode;
  id?: string;
  className?: string;
  /** A <TextInput> or <TextArea> (or a control that calls useFieldProps). */
  children: ReactNode;
}

export function Field({ label, help, error, id, className, children }: FieldProps) {
  const autoId = useId();
  const controlId = id ?? autoId;
  const helpId = help ? `${controlId}-help` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  const describedBy = [helpId, errorId].filter(Boolean).join(' ') || undefined;

  return (
    <div className={cn('flex flex-col gap-1', className)}>
      <label htmlFor={controlId} className="text-sm font-semibold text-ink">
        {label}
      </label>
      {help && (
        <p id={helpId} className="text-sm text-muted">
          {help}
        </p>
      )}
      <FieldContext.Provider value={{ id: controlId, describedBy, invalid: !!error }}>
        {children}
      </FieldContext.Provider>
      {error && (
        <p id={errorId} role="alert" className="flex items-start gap-1.5 text-sm text-danger">
          <CircleAlert size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </p>
      )}
    </div>
  );
}
