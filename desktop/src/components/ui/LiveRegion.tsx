import { cn } from './cn';

export interface LiveRegionProps {
  /** Announced politely whenever it changes. Keep the component mounted. */
  message: string;
  className?: string;
}

export function LiveRegion({ message, className }: LiveRegionProps) {
  return (
    <div role="status" aria-live="polite" aria-atomic="true" className={cn('sr-only', className)}>
      {message}
    </div>
  );
}
