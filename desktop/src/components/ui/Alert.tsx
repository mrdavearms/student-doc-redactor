import type { ComponentProps, ReactNode } from 'react';
import { CircleCheck, Info, OctagonAlert, TriangleAlert } from 'lucide-react';
import { cn } from './cn';

export type AlertTone = 'info' | 'success' | 'warning' | 'danger';

export interface AlertProps extends Omit<ComponentProps<'div'>, 'title'> {
  tone?: AlertTone;
  title?: ReactNode;
}

const TONES = {
  info: { Icon: Info, box: 'bg-surface border-control-line', ink: 'text-accent', prefix: 'Note:' },
  success: { Icon: CircleCheck, box: 'bg-success-tint border-success', ink: 'text-success', prefix: 'Success:' },
  warning: { Icon: TriangleAlert, box: 'bg-warning-tint border-warning', ink: 'text-warning', prefix: 'Warning:' },
  danger: { Icon: OctagonAlert, box: 'bg-danger-tint border-danger', ink: 'text-danger', prefix: 'Problem:' },
} as const;

export function Alert({ tone = 'info', title, className, children, role, ...rest }: AlertProps) {
  const { Icon, box, ink, prefix } = TONES[tone];
  return (
    <div
      {...rest}
      role={role ?? (tone === 'danger' ? 'alert' : 'status')}
      data-tone={tone}
      className={cn('flex gap-3 rounded-card border px-4 py-3 text-sm text-ink', box, className)}
    >
      <Icon size={20} aria-hidden="true" className={cn('mt-0.5 shrink-0', ink)} />
      <div className="min-w-0 flex-1">
        <span className="sr-only">{prefix} </span>
        {title && <p className={cn('font-semibold', ink)}>{title}</p>}
        {children}
      </div>
    </div>
  );
}
