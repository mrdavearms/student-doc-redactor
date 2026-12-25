import type { ComponentProps, MouseEvent } from 'react';
import { LoaderCircle } from 'lucide-react';
import { cn } from './cn';

export type ButtonVariant = 'primary' | 'secondary' | 'quiet' | 'danger';
export type ButtonSize = 'md' | 'sm';

export interface ButtonProps extends ComponentProps<'button'> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Shows a spinner and ignores clicks. The button keeps keyboard focus. */
  loading?: boolean;
}

const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-accent text-white border-transparent enabled:hover:bg-accent-strong enabled:active:bg-accent-strong',
  secondary: 'bg-surface text-ink border-control-line enabled:hover:bg-paper enabled:active:bg-line',
  quiet: 'bg-transparent text-accent border-transparent enabled:hover:bg-primary-50 enabled:hover:text-accent-strong',
  danger: 'bg-danger text-white border-transparent enabled:hover:brightness-90',
};

const SIZES: Record<ButtonSize, string> = {
  md: 'min-h-10 px-4 py-2 text-sm',
  sm: 'min-h-8 px-3 py-1 text-sm',
};

export function Button({
  variant = 'primary',
  size = 'md',
  loading = false,
  type = 'button',
  className,
  children,
  onClick,
  ...rest
}: ButtonProps) {
  const handleClick = (e: MouseEvent<HTMLButtonElement>) => {
    if (loading) {
      e.preventDefault();
      return;
    }
    onClick?.(e);
  };

  return (
    <button
      {...rest}
      type={type}
      onClick={handleClick}
      aria-busy={loading || undefined}
      aria-disabled={loading || undefined}
      className={cn(
        'btn-press inline-flex items-center justify-center gap-2 rounded-control border font-semibold',
        'disabled:cursor-not-allowed disabled:opacity-50',
        VARIANTS[variant],
        SIZES[size],
        loading && 'cursor-progress',
        className,
      )}
    >
      {loading && <LoaderCircle size={16} aria-hidden="true" className="animate-spin" />}
      {children}
    </button>
  );
}
