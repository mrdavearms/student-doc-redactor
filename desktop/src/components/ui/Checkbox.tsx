import { useId, type ComponentProps, type ReactNode } from 'react';
import { cn } from './cn';

export interface CheckboxProps extends Omit<ComponentProps<'input'>, 'type'> {
  label: ReactNode;
  description?: ReactNode;
}

// The native box is kept on purpose: it stays visible in Windows high-contrast
// mode and behaves the way people expect.
export function Checkbox({ label, description, id, className, ...rest }: CheckboxProps) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const descriptionId = `${inputId}-description`;

  return (
    <div className={cn('flex items-start gap-3', className)}>
      <input
        {...rest}
        id={inputId}
        type="checkbox"
        aria-describedby={description ? descriptionId : rest['aria-describedby']}
        className="m-0 h-6 w-6 shrink-0 cursor-pointer accent-accent disabled:cursor-not-allowed"
      />
      <div className="min-w-0 text-sm">
        <label htmlFor={inputId} className="block min-h-6 cursor-pointer py-px text-ink">
          {label}
        </label>
        {description && (
          <p id={descriptionId} className="text-muted">
            {description}
          </p>
        )}
      </div>
    </div>
  );
}
