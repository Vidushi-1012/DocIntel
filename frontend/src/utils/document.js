import { displayValue } from './format';

export function getFieldValue(fields, ...names) {
  const field = fields?.find((item) => names.includes(item.field_name?.toLowerCase()));
  return field ? (field.verified_value ?? field.ai_value) : null;
}

export function getFieldText(fields, ...names) {
  const value = getFieldValue(fields, ...names);
  return value == null ? '' : displayValue(value);
}

export function parseAmount(value) {
  const text = String(value ?? '').replace(/,/g, '').replace(/[^\d.-]/g, '');
  const amount = Number(text);
  return Number.isFinite(amount) ? amount : null;
}

export function formatMoney(amount, currency) {
  if (!Number.isFinite(amount)) return '—';
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency: currency || 'USD',
      maximumFractionDigits: 2,
    }).format(amount);
  } catch {
    return `${currency ? `${currency} ` : ''}${amount.toFixed(2)}`;
  }
}
