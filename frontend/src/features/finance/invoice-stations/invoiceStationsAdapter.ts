// 14 Dec 2026 (F01 · Invoicing boards): the invoice line (pmo-finance/v1). The work read lists one panel, `invoice-stations`, whose url
// is GET /api/v1/work/{id}/invoice-stations. Writes are described in model.ts and drawn by InvoiceStations.
import { call, liveApi } from '@/api/client';
import { registerLineAdapter, type LineAdapter } from '@/features/workspace/adapter';

import { InvoiceStations } from './InvoiceStations';
import { invoiceCommands, type Readback } from './model';

async function read(_ref: { key: string; url: string }, ctx?: { workId: number }): Promise<Readback> {
  if (!ctx) throw new Error('The invoice page needs its work item.');
  return call(liveApi.GET('/api/v1/work/{work_id}/invoice-stations', { params: { path: { work_id: ctx.workId } } }));
}

export const invoiceStationsAdapter: LineAdapter<Readback> = {
  key: 'invoice-stations',
  read,
  // the invoice's records sit behind the station pages' Reference links (InvoiceStations)
  sections: () => [],
  commands: invoiceCommands,
  Actions: InvoiceStations,
};

registerLineAdapter(invoiceStationsAdapter as LineAdapter);
