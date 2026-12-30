import type { ReactNode } from 'react';

interface CardProps {
  id?: string;
  children: ReactNode;
  className?: string;
}

export function Card({ id, children, className = '' }: CardProps) {
  return (
    <div id={id} className={`rounded-2xl border border-slate-200 bg-white shadow-xs ${className}`}>
      {children}
    </div>
  );
}
