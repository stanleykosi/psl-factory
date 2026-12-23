import { ApiError } from './errors';

export function expectResponse(ok: unknown): asserts ok {
  if (!ok) throw new ApiError(502, 'server', 'invalid_response', 'The server returned an incomplete record. Check the latest record before continuing.');
}

export function record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function positiveId(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
}

export function revision(value: unknown): value is number {
  return value === 0 || positiveId(value);
}

export function nonempty(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}
