'use client';

/** The workspace role names of GET /api/v1/me: unique, first-seen order, joined with ", "; null when there are none. */
export function roleWordsFrom(positions: readonly { name: string }[]): string | null {
  const names = [...new Set(positions.map((p) => p.name.trim()).filter((name) => name !== ''))];
  return names.length > 0 ? names.join(', ') : null;
}

export function useRoleWords(positions: readonly { name: string }[] = []): string | null {
  return roleWordsFrom(positions);
}
