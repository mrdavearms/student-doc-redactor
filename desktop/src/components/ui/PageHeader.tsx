import { useEffect, useRef, type ReactNode } from 'react';
import { cn } from './cn';

export interface PageHeaderProps {
  title: ReactNode;
  lead?: ReactNode;
  className?: string;
}

/**
 * The heading of a screen. It takes focus when the screen appears so screen
 * readers announce the change (unless a dialog is open over it).
 */
export function PageHeader({ title, lead, className }: PageHeaderProps) {
  const ref = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (document.querySelector('[aria-modal="true"]')) return;
    ref.current?.focus({ preventScroll: true });
  }, []);

  return (
    <header className={cn('mb-6', className)}>
      <h1 ref={ref} tabIndex={-1} data-page-heading="" className="font-serif text-2xl font-bold text-ink">
        {title}
      </h1>
      {lead && <p className="mt-2 max-w-[68ch] text-base text-muted">{lead}</p>}
    </header>
  );
}
