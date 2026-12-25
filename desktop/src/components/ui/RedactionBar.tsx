import { cn } from './cn';

/** The black-bar motif. Decoration only: screen readers never see it. */
export function RedactionBar({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn('inline-block h-3 w-16 rounded-[1px] bg-bar align-middle forced-colors:bg-[CanvasText]', className)}
    />
  );
}
