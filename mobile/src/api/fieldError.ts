/** Return a provider validation message without losing the useful field error. */
export function fieldError(error: unknown, field: string): string | undefined {
  if (!error || typeof error !== 'object' || !('body' in error)) return undefined;
  const body = error.body;
  if (!body || typeof body !== 'object' || !('errors' in body)) return undefined;
  const errors = body.errors;
  if (!errors || typeof errors !== 'object' || !(field in errors)) return undefined;
  const value = (errors as Record<string, unknown>)[field];
  if (typeof value === 'string') return value;
  return Array.isArray(value) ? value.find((item): item is string => typeof item === 'string') : undefined;
}
