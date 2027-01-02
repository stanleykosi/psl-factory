import { useCallback, useEffect, useState } from 'react';

import { call, csrfHeader, liveApi } from '@/api/client';
import { expectResponse, positiveId } from '@/api/validate';
import { naira as formatNaira } from '../naira';
import type { MappingReview } from '../mappingReview';
import type { operations } from '@/api/live-schema';

export const options = () => call(liveApi.GET('/api/v1/finance/reports'));
export const month = (case_id: string, period: string) =>
  call(liveApi.GET('/api/v1/finance/reports/{case_id}/month/{period}', { params: { path: { case_id, period } } }));
export const report = (case_id: string, edition_id: number) =>
  call(liveApi.GET('/api/v1/finance/reports/{case_id}/edition/{edition_id}', { params: { path: { case_id, edition_id } } }));
export const tracker = (case_id: string, day: string) =>
  call(liveApi.GET('/api/v1/finance/revenue/{case_id}/{day}', { params: { path: { case_id, day } } }));

export type Options = Awaited<ReturnType<typeof options>>;
export type Month = Awaited<ReturnType<typeof month>>;
export const hubStart = (case_id: string, period: string, key: HubKey, source?: string) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/hub/{key}/start', { params: { path: { case_id, period, key }, ...csrfHeader }, body: source ? { source } : {} }));
/** Adds the missing source record for the month right on the page; the start that follows picks it up. */
export const hubSource = (case_id: string, period: string, key: HubKey, file: File) => {
  const form = new FormData();
  form.append('file', file);
  return call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/hub/{key}/source', {
    params: { path: { case_id, period, key }, ...csrfHeader }, body: { file: '' }, bodySerializer: () => form }));
};
/** Chidi makes the input's starting records from the month's stored accounting read. */
export const hubPrepare = (case_id: string, period: string, key: HubKey) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/hub/{key}/prepare', { params: { path: { case_id, period, key }, ...csrfHeader }, body: {} }));
/** Draw the mapping again after a finance rule changed it. It confirms nothing. */
export const hubRedraw = (case_id: string, period: string, key: HubKey) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/hub/{key}/redraw', { params: { path: { case_id, period, key }, ...csrfHeader }, body: {} }));
/** Finance confirms the account mapping Chidi drafted (the mapping service's own source review). */
export const hubConfirm = (case_id: string, period: string, key: HubKey, { mapping_id, source_version, review_fingerprint }: MappingReview) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/hub/{key}/confirm', { params: { path: { case_id, period, key }, ...csrfHeader }, body: { mapping_id, source_version, review_fingerprint } })).then(receipt => {
    expectResponse(positiveId(receipt.mapping_id));
    return receipt;
  });

export class OldServer extends Error {}

/** The hub includes only a preview. Fetch all pages of this exact run before allowing confirmation. Naming it by its fingerprint lets it be read after a rule changed, while its rows are still the same. */
export async function mappedAccounts(case_id: string, period: string | null, { mapping_id, review_fingerprint }: MappingReview, total: number | null, signal: AbortSignal) {
  const rows: { account: string; line: string | null; unit: string | null }[] = [];
  const absent: string[] = [];
  let offset = 0;
  for (;;) {
    const page = await call(liveApi.GET('/api/v1/projects/{case_id}/accounting-mappings/{mapping_id}', {
      params: { path: { case_id, mapping_id }, query: { after_row: offset, confirming: review_fingerprint } }, signal, cache: 'no-store',
    }));
    expectResponse(page.id === mapping_id && (period === null || page.period === period) && Array.isArray(page.rows) &&
      typeof page.has_more_rows === 'boolean' && (!page.has_more_rows || page.rows.length > 0));
    for (const row of page.rows) {
      if (row.origin !== 'import' && row.origin !== 'missing_source') continue;
      // a server older than this page sends no words: never show the account's key in their place
      if (typeof row.account_name !== 'string' || typeof row.unit_label !== 'string') throw new OldServer();
      if (row.origin === 'missing_source') {
        absent.push(row.account_name);
        continue;
      }
      expectResponse(row.line_label === null || typeof row.line_label === 'string');
      rows.push({ account: row.account_name, line: row.line_label, unit: row.unit_label });
    }
    expectResponse(total === null || rows.length <= total);
    if (!page.has_more_rows) break;
    offset += page.rows.length;
  }
  expectResponse(total === null || rows.length === total);
  // unmapped first, as the short list has them
  return { rows: rows.sort((a, b) => Number(a.line !== null) - Number(b.line !== null)), absent };
}
/** The Finance Lead's one press: use the books' figures shown on the card (the pin says which) and prepare the draft. */
export const draftWithBooks = (case_id: string, period: string, kind: Kind, pin: string) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/draft/{kind}', { params: { path: { case_id, period, kind }, ...csrfHeader }, body: { pin } }));
export const hubRemind = (case_id: string, period: string, key: HubKey) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/hub/{key}/remind', { params: { path: { case_id, period, key }, ...csrfHeader }, body: {} }));
export type Report = Awaited<ReturnType<typeof report>>;
export type Kind = Report['kind'];
export type HubKey = NonNullable<Month['hub']>['inputs'][number]['key'];
const preparationPath = '/api/v1/finance/reports/{case_id}/month/{period}/coordinate/{kind}';
export const coordinate = (case_id: string, period: string, kind: Kind, refresh = false, corrects?:string) =>
  call(liveApi.POST(preparationPath, { params: { path: { case_id, period, kind }, ...csrfHeader },
    body: { ...(refresh ? {refresh_books:true} : {}), ...(corrects ? {corrects} : {}) } }));
export const progress = (case_id: string, period: string, kind: Kind) =>
  call(liveApi.GET(preparationPath, { params: { path: { case_id, period, kind } } }));
export type Preparation = Awaited<ReturnType<typeof progress>>;
export const readiness = (case_id: string, period: string, kind: Kind) =>
  call(liveApi.GET('/api/v1/finance/reports/{case_id}/month/{period}/generate/{kind}', {
    params: { path: { case_id, period, kind } },
  }));
export type Requirements = Awaited<ReturnType<typeof readiness>>;
export type Source = Requirements['inputs'][number];
export type Books = NonNullable<Requirements['books']>;
export type LedgerApproval = operations['finance_reports_confirm_books']['requestBody']['content']['application/json'];
export function confirmBooks(case_id:string, period:string, kind:Kind, body:LedgerApproval) {
  return call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/ledger/{kind}', {
    params: {path:{ case_id, period, kind }, ...csrfHeader}, body,
  }));
}
type SalesKind = 'accounts'|'units';
export async function downloadSales(case_id:string, period:string, kind:SalesKind, pin:string, descriptions:boolean) {
  const data = await call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/sales-sheet/{kind}',{
    params:{path:{case_id,period,kind},...csrfHeader},body:{pin,descriptions},parseAs:'blob',cache:'no-store',
  }));
  const url=URL.createObjectURL(data as unknown as Blob);
  try {
    const a=document.createElement('a');
    a.href=url;
    a.download='sales-review-'+period+'.xlsx';
    a.click();
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function confirmSales(case_id:string, period:string, kind:SalesKind, pin:string, prior:string, note:string, file:File, corrects?:string) {
  const body={pin,prior,note,coverage:'all-postings-reviewed' as const,...(corrects ? {corrects} : {})};
  const form=new FormData();
  Object.entries(body).forEach(([key,value])=>form.append(key,value));
  form.append('file',file);
  return call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/sales-review/{kind}',{
    params:{path:{case_id,period,kind},...csrfHeader},body:{...body,file:file.name},bodySerializer:()=>form,
  }));
}

export function installLayout(case_id:string, file:File) {
  const form = new FormData();
  form.append('file',file);
  return call(liveApi.POST('/api/v1/finance/reports/{case_id}/ledger-template', {
    params:{path:{case_id}, ...csrfHeader},body:{file:file.name},bodySerializer:()=>form,
  }));
}
export const invoiceRegister = (case_id:string, period:string, before?:number) =>
  call(liveApi.GET('/api/v1/finance/reports/{case_id}/month/{period}/invoice-register', {
    params:{path:{case_id,period},query:before ? {before}:{}},
  }));
export type RegisterPage = Awaited<ReturnType<typeof invoiceRegister>>;
type Selection = operations['finance_reports_link_invoices']['requestBody']['content']['application/json'];
export const linkInvoices = (case_id:string, period:string, body:Selection) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/invoice-register', {
    params:{path:{case_id,period},...csrfHeader},body,
  }));
export const generate = (case_id: string, period: string, kind: Kind, prior: number, pin: string) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/generate/{kind}', {
    params: { path: { case_id, period, kind }, ...csrfHeader }, body: { prior: String(prior), pin },
  }));
export function receive(case_id: string, period: string, input: Source, file: File) {
  if (input.source === 'posted') throw new Error('These totals come from the books.');
  const body = { source: input.source, prior: input.prior, coverage: 'complete-for-listed-periods' as const };
  const form = new FormData();
  Object.entries(body).forEach(([k,v]) => form.append(k,v));
  form.append('file',file);
  return call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/inputs', {
    params: { path: { case_id, period }, ...csrfHeader }, body: { ...body, file: file.name }, bodySerializer: () => form,
  }));
}
export type Activity = operations['finance_reports_capture']['requestBody']['content']['application/json'];
type Review = operations['finance_reports_review']['requestBody']['content']['application/json'];

export function upload(case_id: string, period: string, kind: Kind, prior: number, file: File) {
  const form = new FormData();
  form.append('kind', kind);
  form.append('prior', String(prior));
  form.append('file', file);
  return call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}', {
    params: { path: { case_id, period }, ...csrfHeader },
    body: { file: file.name, prior: String(prior), kind }, bodySerializer: () => form,
  }));
}

export const review = (case_id: string, edition_id: number, body: Review) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/edition/{edition_id}', { params: { path: { case_id, edition_id }, ...csrfHeader }, body }));
export const ask = (case_id: string, edition_id: number, question: string, key?: string) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/edition/{edition_id}/explain', {
    params: { path: { case_id, edition_id }, ...csrfHeader }, body: { question, ...(key ? { key } : {}) },
  }));
export const capture = (case_id: string, body: Activity) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/activity', { params: { path: { case_id }, ...csrfHeader }, body }));
export const decide = (case_id: string, entry_id: number, accept: boolean, reason: string) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/activity/{entry_id}', { params: { path: { case_id, entry_id }, ...csrfHeader }, body: { accept, reason } }));

export function nextMonthUpdate(board: Month) {
  const jobs = board.preparations ?? [];
  if (jobs.some(j => j.state === 'queued' || j.state === 'running')) return 3000;
  if (jobs.some(j => j.state === 'waiting')) return 15000;
  return undefined;
}

export function useData<T>(load: () => Promise<T>, updateAfter?: (value:T) => number | undefined) {
  const [data, setData] = useState<T>();
  const [revision, refresh] = useState(0);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    let timer:ReturnType<typeof setTimeout>;
    const read = async () => {
      try {
        const next = await load();
        if (!active) return;
        setData(next);
        setError('');
        const delay = updateAfter?.(next);
        if (delay) timer = setTimeout(read,delay);
      } catch (e) {
        if (active) setError(errorText(e));
      }
    };
    void read();
    return () => { active = false; clearTimeout(timer); };
  }, [load,updateAfter,revision]);
  const reload = useCallback(() => refresh(old=>old+1), []);
  return { data, error, reload, setData };
}

export function errorText(e: unknown) {
  return e instanceof Error ? e.message : 'Unable to load this record. Refresh and try again.';
}

export function naira(value: unknown) {
  const amount = formatNaira(value, '');
  if (!amount) return 'Unavailable';
  return amount.includes('.') ? amount : `${amount}.00`;
}

export { today } from '../calendar';
