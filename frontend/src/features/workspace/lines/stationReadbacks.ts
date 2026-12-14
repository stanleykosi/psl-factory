// Readback adapters for live STATION_PANELS that do not own a separate full write-form feature yet.
// Every panel renders its live API readback cleanly in the shared Section layout instead of returning null,
// keeping unknown/null values explicitly labelled ("Not recorded"), never 0.
import { readPanel, registerLineAdapter, type PanelRef } from '../adapter';
import type { Item, Section } from '../labels';

const NOT_RECORDED = 'Not recorded';

const IGNORED_KEYS = new Set([
  'expected_revision',
  'case_revision',
  'revision',
  'work_id',
  'case_id',
]);

function humanLabel(key: string): string {
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function summarizeValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return NOT_RECORDED;
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'number' || typeof value === 'string') return String(value);
  if (Array.isArray(value)) {
    if (value.length === 0) return 'None';
    if (value.every((item) => typeof item === 'string' || typeof item === 'number')) {
      return value.slice(0, 8).map(String).join(', ') + (value.length > 8 ? ` (+${value.length - 8} more)` : '');
    }
    return `${value.length} ${value.length === 1 ? 'item' : 'items'}`;
  }
  if (typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    const summary = obj.summary ?? obj.label ?? obj.name ?? obj.status ?? obj.reference ?? obj.title;
    if (typeof summary === 'string' && summary.trim() !== '') return summary;
    const keys = Object.keys(obj);
    return keys.length === 0 ? 'None' : `${keys.length} fields recorded`;
  }
  return NOT_RECORDED;
}

function toItems(data: unknown): Item[] {
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    return [{ id: 'status', label: 'Status', value: summarizeValue(data) }];
  }
  const entries = Object.entries(data as Record<string, unknown>).filter(([key]) => !IGNORED_KEYS.has(key));
  if (entries.length === 0) return [{ id: 'empty', label: 'Status', value: 'No records yet' }];
  return entries.slice(0, 16).map(([key, value]) => ({
    id: key,
    label: humanLabel(key),
    value: summarizeValue(value),
  }));
}

function registerReadbackPanel(key: string, title: string, itemsOf: (data: unknown) => Item[] = toItems) {
  registerLineAdapter({
    key,
    read: (ref: PanelRef) => readPanel<Record<string, unknown>>(ref),
    sections: (readback: unknown): Section[] => {
      const items = itemsOf(readback);
      return items.length ? [{ key: `${key}-readback`, kind: 'facts', title, items }] : [];
    },
  });
}

// Older open work may still link to the proof and stop readbacks. Only display actual records.
registerReadbackPanel('invoice-milestone-proof', 'Milestone completion proof', data => {
  const result = data as { proof?: { filename: string } | null; request?: { milestone: string } | null };
  return [
    ...(result?.proof ? [{ id: 'proof', label: 'File', value: summarizeValue(result.proof.filename) }] : []),
    ...(result?.request ? [{ id: 'request', label: 'Proof requested for', value: summarizeValue(result.request.milestone) }] : []),
  ];
});
// Eligibility to stop a draft does not mean the draft has been stopped.
registerReadbackPanel('invoice-draft-stop', 'Invoice checks', data => {
  const result = data as { existing_issue?: { reference: string } | null; recorded_stop?: { reason: string } | null };
  return [
    ...(result?.existing_issue ? [{ id: 'issue', label: 'Already issued', value: summarizeValue(result.existing_issue.reference) }] : []),
    ...(result?.recorded_stop ? [{ id: 'stop', label: 'Draft stopped', value: summarizeValue(result.recorded_stop.reason) }] : []),
  ];
});
registerReadbackPanel('bid-outcomes', 'Bid outcome and follow-up');
registerReadbackPanel('security-estimate', 'Security estimate');
registerReadbackPanel('client-testing-pack', 'Client testing pack');
