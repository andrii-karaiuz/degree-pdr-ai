import { ChevronRight } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

export function MenuIcon({ icon: Icon }: { icon: LucideIcon }) {
  return <Icon className="menu-row-icon" size={24} strokeWidth={2} aria-hidden="true" />;
}

export function MenuChevron() {
  return <ChevronRight className="menu-row-chevron" size={20} strokeWidth={1.75} aria-hidden="true" />;
}
