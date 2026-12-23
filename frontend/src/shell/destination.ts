/** App links stay local. Only explicitly external links may leave the site. */
export function destination(url: unknown, kind: 'local' | 'web' | 'consent' = 'local'): string | null {
  if (typeof url !== 'string' || !url || url.trim() !== url || Array.from(url).some(c => c === '\\' || c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127)) return null;
  if (/^#[\w-]+$/.test(url)) return url;
  if (kind !== 'consent' && /^\/(?!\/)/.test(url)) {
    const path = url.split(/[?#]/, 1)[0];
    if (/%(?:2f|5c|0a|0d)/i.test(path) || /(?:^|\/)(?:\.|%2e){1,2}(?:\/|$)/i.test(path)) return null;
    return url;
  }
  if (kind === 'local' || !/^https?:\/\/[^/]/i.test(url)) return null;
  try {
    const parsed = new URL(url);
    if (parsed.username || parsed.password) return null;
    if (kind === 'consent' && (parsed.origin !== 'https://appcenter.intuit.com' || parsed.pathname !== '/connect/oauth2')) return null;
    return url;
  } catch {
    return null;
  }
}
