const FALLBACK_MESSAGE = 'Something went wrong. Please try again.';

const isObject = (value) => value !== null && typeof value === 'object';

function formatValidationItem(item, seen) {
  if (typeof item === 'string') return item.trim();
  if (Array.isArray(item)) {
    if (seen.has(item)) return '';
    seen.add(item);
    return item.map((entry) => formatValidationItem(entry, seen)).filter(Boolean).join('; ');
  }
  if (!isObject(item) || seen.has(item)) return '';

  if (typeof item.msg === 'string') {
    const location = Array.isArray(item.loc)
      ? item.loc.filter((part) => part !== 'body').map(String).join('.')
      : '';
    return location ? `${location}: ${item.msg}` : item.msg;
  }
  return '';
}

export function formatError(value, fallback = FALLBACK_MESSAGE, seen = new Set()) {
  if (typeof value === 'string') return value.trim() || fallback;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (!isObject(value) || seen.has(value)) return fallback;
  if (Array.isArray(value)) {
    const message = formatValidationItem(value, seen);
    return message || fallback;
  }
  const validationMessage = formatValidationItem(value, seen);
  if (validationMessage) return validationMessage;
  seen.add(value);

  const responseData = value.response?.data;
  if (responseData !== undefined) {
    const responseMessage = formatError(responseData, '', seen);
    if (responseMessage) return responseMessage;
  }

  if (typeof value.message === 'string' && value.message.trim()) return value.message.trim();

  for (const candidate of [value.error?.message, value.detail, value.error, value.errors]) {
    if (candidate === undefined || candidate === null) continue;
    const validationMessage = formatValidationItem(candidate, seen);
    if (validationMessage) return validationMessage;
    const message = formatError(candidate, '', seen);
    if (message) return message;
  }

  return fallback;
}

export { FALLBACK_MESSAGE };
