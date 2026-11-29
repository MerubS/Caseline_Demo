import type { ComponentProps } from 'react';

type Variant = 'primary' | 'secondary' | 'ghost' | 'ok' | 'bad';
type Size = 'md' | 'sm';

const VARIANTS: Record<Variant, string> = {
  primary: 'bg-accent text-white border-accent hover:bg-[#0E33B8] disabled:bg-line-strong disabled:border-line-strong',
  secondary: 'bg-surface text-ink border-line-strong hover:bg-subtle disabled:text-muted',
  ghost: 'bg-transparent text-secondary border-transparent hover:bg-subtle hover:text-ink disabled:text-muted',
  ok: 'bg-surface text-ok border-line-strong hover:bg-ok-tint disabled:text-muted',
  bad: 'bg-surface text-bad border-line-strong hover:bg-bad-tint disabled:text-muted',
};
const SIZES: Record<Size, string> = {
  md: 'min-h-11 px-4 text-body', // 44px target for primary actions
  sm: 'min-h-8 px-2.5 text-label',
};

export function Button({
  variant = 'secondary', size = 'md', className = '', type = 'button', ...rest
}: ComponentProps<'button'> & { variant?: Variant; size?: Size }) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-1.5 rounded-md border font-medium whitespace-nowrap disabled:cursor-not-allowed ${VARIANTS[variant]} ${SIZES[size]} ${className}`}
      {...rest}
    />
  );
}
