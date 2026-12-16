// 14 Dec 2026 (FL4 Fixed assets boards): the fixed asset line's work page as five stations. The line reads its own stations (GET
// /work/{id}/ppe-stations) beside the existing asset read (GET /work/{id}/assets: the review options, the evidence, the dates form and the
// returned register's proof). The reviews, dates and corrected proof are that read's own commands (features/fixed-assets); the one new
// command records that the person checked the register. Nothing here adds up an amount: the read's figures are shown as given.
import type { LiveAssets } from '@/api/types';
import type { paths } from '@/api/live-schema';
import { assetsCommands, reviewForms } from '@/features/fixed-assets/assetsModel';
import { type CommandDescriptor, type LineContext } from '@/features/workspace/adapter';

import { recordCommand } from '../line-stations/record';

type Get<P extends keyof paths> = paths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type PpeRead = Get<'/api/v1/work/{work_id}/ppe-stations'>;
export type Readback = { st: PpeRead; assets: LiveAssets | null };
export type PpeStation = 'register' | 'review_register' | 'prepare' | 'review' | 'verify';
export const STATIONS: PpeStation[] = ['register', 'review_register', 'prepare', 'review', 'verify'];

export const RECORD = 'ppe.record';
export const TEXT = {
  noVersion: 'We don’t have this item’s current version yet. Reload and try again.',
  notInvestigated: 'Chidi has not finished reading the register.',
  alreadySent: 'The register has been sent for review.',
} as const;

/** The station the line is at: the one the tracking read calls current, drawn from the read's own facts. */
export function stationOf(st: PpeRead): PpeStation {
  if (st.stage === 'returned') return st.schedule === null ? 'register' : 'prepare';
  if (st.stage === 'source_review' || st.stage === 'basis_review') return st.sent === null ? 'register' : 'review_register';
  if (st.stage === 'calculation') return 'prepare';
  if (st.stage === 'output_review') return 'review';
  if (st.stage === 'complete') return 'verify';
  return 'register';
}

/** What the person presses to say they checked the register; off, with its reason, until Chidi has read it. */
export function ppeCommands(r: Readback, ctx: LineContext): CommandDescriptor[] {
  const out: CommandDescriptor[] = [];
  if (r.st.can_record && r.st.sent === null) out.push(recordCommand(RECORD, 'Send the register for review', 'register', ctx.workId, r.st));
  return [...out, ...(r.assets ? assetsCommands(r.assets, ctx) : [])];
}

export const reviewFormsOf = (r: Readback) => (r.assets ? reviewForms(r.assets) : []);
