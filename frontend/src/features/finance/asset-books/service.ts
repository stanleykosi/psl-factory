import { call, csrfHeader, liveApi } from '@/api/client';
import type { operations } from '@/api/live-schema';

export type Page = operations['asset_books_page']['responses']['200']['content']['application/json'];
export type Choice = operations['asset_books_confirm_accounts']['requestBody']['content']['application/json']['choices'][number];

const at = (case_id: string, period: string) => ({ path: { case_id, period } });

export const readPage = (case_id: string, period: string) =>
  call(liveApi.GET('/api/v1/finance/reports/{case_id}/month/{period}/assets', { params: at(case_id, period), cache: 'no-store' }));
export const confirmAccounts = (case_id: string, period: string, shown: string, choices: Choice[]) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/assets/accounts', { params: { ...at(case_id, period), ...csrfHeader }, body: { shown, choices } }));
export const approve = (case_id: string, period: string, pin: string) =>
  call(liveApi.POST('/api/v1/finance/reports/{case_id}/month/{period}/assets/approve', { params: { ...at(case_id, period), ...csrfHeader }, body: { pin } }));

export async function download(case_id: string, period: string) {
  const data = await call(liveApi.GET('/api/v1/finance/reports/{case_id}/month/{period}/assets/export', { params: at(case_id, period), parseAs: 'blob', cache: 'no-store' }));
  const url = URL.createObjectURL(data as unknown as Blob);
  try {
    const a = document.createElement('a');
    a.href = url;
    a.download = `fixed-asset-schedule-${period}.xlsx`;
    a.click();
  } finally {
    URL.revokeObjectURL(url);
  }
}
