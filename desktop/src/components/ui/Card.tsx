import type { ComponentProps } from 'react';
import { cn } from './cn';

export interface CardProps extends ComponentProps<'div'> {
  as?: 'div' | 'section' | 'article';
}

export function Card({ as: Tag = 'div', className, ...rest }: CardProps) {
  return <Tag {...rest} className={cn('rounded-card border border-line bg-surface p-5', className)} />;
}
