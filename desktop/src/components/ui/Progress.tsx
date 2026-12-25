import { useId, type ReactNode } from 'react';
import { cn } from './cn';

export interface ProgressProps {
  /** What is progressing. Always given to screen readers. */
  label: ReactNode;
  /** Leave out when the amount of work is unknown. */
  value?: number;
  max?: number;
  hideLabel?: boolean;
  className?: string;
}

export function Progress({ label, value, max = 100, hideLabel = false, className }: ProgressProps) {
  const labelId = useId();
  const known = value !== undefined;
  const now = known ? Math.min(Math.max(value, 0), max) : undefined;

  return (
    <div className={cn('w-full', className)}>
      <p id={labelId} className={cn('mb-1.5 text-sm text-muted', hideLabel && 'sr-only')}>
        {label}
      </p>
      <div
        role="progressbar"
        aria-labelledby={labelId}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={now}
        className="ui-progress-track h-2 w-full overflow-hidden rounded-full bg-line"
      >
        <div
          className={cn(
            'ui-progress-fill h-full rounded-full bg-accent',
            known ? 'transition-[width] duration-300' : 'ui-progress-indeterminate w-1/3 animate-indeterminate',
          )}
          style={known ? { width: `${max > 0 ? ((now as number) / max) * 100 : 0}%` } : undefined}
        />
      </div>
    </div>
  );
}
