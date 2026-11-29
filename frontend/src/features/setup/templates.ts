// What a template row says, in plain words (SCR-34). Pure; the view draws it.
import type { TemplateItem } from './api';
import { boardDay } from './format';
import { ownPath } from './rules';

const KINDS: Record<string, string> = { minutes: 'Minutes', project_artifact: 'Project artifact', rfp_response: 'RFP response', sow: 'Statement of work', status_report: 'Status report' };

/** The document type as a plain phrase; an unknown type is shown as returned, without underscores. */
export function kindWord(type: string): string {
  if (Object.hasOwn(KINDS, type)) return KINDS[type];
  const text = type.replaceAll('_', ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** "Updated by Tunde Bello, 18 Nov"; the date only when the API returned one. */
export function updatedText(row: Pick<TemplateItem, 'registered_by' | 'registered_at'>): string {
  return row.registered_at ? `Updated by ${row.registered_by}, ${boardDay(row.registered_at)}` : `Updated by ${row.registered_by}`;
}

/** A download link never leaves the site. */
export const ownDownload = ownPath;

export const NO_UPLOAD = 'You don’t have permission to change templates.';
