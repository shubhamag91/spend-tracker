import { format, parseISO } from 'date-fns';

export function formatCurrency(amount: number): string {
  if (!Number.isFinite(amount)) amount = 0;  // guard NaN/undefined → "₹0", never "₹NaN"
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(amount);
}

// ₹4.2Cr / ₹3.5L / ₹12k — for chart axes, where full figures crowd out the plot
export function formatCompactINR(v: number): string {
  if (!Number.isFinite(v)) return '₹0';
  const sign = v < 0 ? '-' : '';
  const a = Math.abs(v);
  if (a >= 1e7) return `${sign}₹${(a / 1e7).toFixed(1)}Cr`;
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(1)}L`;
  if (a >= 1e3) return `${sign}₹${Math.round(a / 1e3)}k`;
  return `${sign}₹${a}`;
}

export function formatDate(dateStr: string): string {
  try {
    return format(parseISO(dateStr), 'dd MMM yyyy');
  } catch {
    return dateStr;
  }
}

export function formatMonthLabel(label: string): string {
  // label is "YYYY-MM"
  try {
    return format(parseISO(label + '-01'), 'MMM yy');
  } catch {
    return label;
  }
}

export function formatWeekLabel(label: string): string {
  // label is "YYYY-Www"
  return label.replace('W', 'W');
}
