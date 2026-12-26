// F-103B: the mock's reads keep the contract's shapes (1.25.0), and the bodies the forms build are valid requests of the contract's own write routes.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import Ajv2020 from 'ajv/dist/2020';
import addFormats from 'ajv-formats';
import { describe, expect, it } from 'vitest';

import type { LiveForecast } from '@/api/types';
import { IDS, actualInputs, disclosureInputs, forecastCommands, leaveUnmatchedCommand, matchInputs, operateInputs, reviewInputs } from '@/features/forecast/forecastCommands';

// @ts-expect-error plain ESM module without type declarations
import { FORECAST_ACTIONS_PATH, forecastActionsLive, resetForecastActionsLive } from '../mock/forecast-actions-live.mjs';

type Op = { requestBody?: { content: Record<string, { schema: object }> }; responses: Record<string, { content?: { 'application/json': { schema: object } } }> };
const contract = JSON.parse(readFileSync(join(__dirname, '../../contracts/psl-factory.openapi.json'), 'utf8')) as { paths: Record<string, Record<string, Op>> };
const ajv = new Ajv2020({ allErrors: true, strict: false });
addFormats(ajv);
const response = (path: string) => ajv.compile(contract.paths[path].get.responses['200'].content!['application/json'].schema);
const request = (path: string) => ajv.compile(contract.paths[path].post.requestBody!.content['application/json'].schema);
const get = (path: string, scenario?: string) => forecastActionsLive({ method: 'get', url: new URL(path, 'http://m.local'), scenario, csrfOk: true, persona: 'finance_lead' }) as [number, unknown];
const post = (path: string, body: unknown, scenario?: string) =>
  forecastActionsLive({ method: 'post', url: new URL(path, 'http://m.local'), scenario, csrfOk: true, persona: 'finance_lead', rawBytes: Buffer.from(JSON.stringify(body)) }) as [number, Record<string, unknown>];
const IDS_ALL = [8201, 8202, 8203, 8204, 8205, 8207, 8208, 8209, 8210];

describe('the forecast writes mock', () => {
  it.each(IDS_ALL)('forecast %i, its month and its work item are valid answers', (id) => {
    const forecast = response('/api/v1/work/{work_id}/forecast');
    const month = response('/api/v1/work/{work_id}/forecast/actuals/{month}');
    const work = response('/api/v1/work/{work_id}');
    const history = response('/api/v1/work/{work_id}/history');
    expect(forecast(get(`/api/v1/work/${id}/forecast`)[1]), JSON.stringify(forecast.errors)).toBe(true);
    expect(month(get(`/api/v1/work/${id}/forecast/actuals/2026-11`)[1]), JSON.stringify(month.errors)).toBe(true);
    expect(work(get(`/api/v1/work/${id}`)[1]), JSON.stringify(work.errors)).toBe(true);
    expect(history(get(`/api/v1/work/${id}/history?kind=evidence`)[1]), JSON.stringify(history.errors)).toBe(true);
  });

  it('8206 is the poisoned variant: it breaks the contract on purpose (a staff name and pay), so only the page guard is tested on it', () => {
    expect(response('/api/v1/work/{work_id}/forecast')(get('/api/v1/work/8206/forecast')[1])).toBe(false);
  });

  it('owns only 8201 to 8212; 8212 is unavailable; other ids fall through', () => {
    expect(FORECAST_ACTIONS_PATH.test('/api/v1/work/8200/forecast')).toBe(false);
    expect(FORECAST_ACTIONS_PATH.test('/api/v1/work/8213/forecast')).toBe(false);
    expect(FORECAST_ACTIONS_PATH.test('/api/v1/work/4301/forecast')).toBe(false);
    expect(get('/api/v1/work/8212/forecast')[0]).toBe(404);
  });

  it('the bodies the forms build are valid requests of the contract', () => {
    resetForecastActionsLive();
    const f = get('/api/v1/work/8201/forecast')[1] as LiveForecast;
    const ctx = { workId: 8201 };
    const by = (g: LiveForecast, id: string) => forecastCommands(g, ctx).find((c) => c.id === id)!;
    const forecastBody = request('/api/v1/work/{work_id}/forecast');
    const bodies = [
      by(f, IDS.review).body(reviewInputs({ role: 'Finance', verdict: 'approve', evidence: '88', note: 'ok' }, false)),
      by(f, IDS.actual).body(actualInputs({ evidence: '188' })),
      by(f, IDS.match).body(matchInputs({ itemKey: 'kola-receipt', actual: '5', amount: '1000000.00', evidence: '189' }, 'm-1')),
      by(get('/api/v1/work/8204/forecast')[1] as LiveForecast, IDS.groupReview).body(reviewInputs({ role: 'Finance', verdict: 'return', evidence: '', note: 'n' }, true)),
    ];
    for (const b of bodies) expect(forecastBody(b), JSON.stringify([b, forecastBody.errors])).toBe(true);
    const unmatched = request('/api/v1/work/{work_id}/forecast/actuals/{month}');
    const u = leaveUnmatchedCommand(f, ctx, '2026-11')!.body({ item_key: 'kola-receipt', actual_id: 5, reason: 'r' });
    expect(unmatched(u), JSON.stringify(unmatched.errors)).toBe(true);
    const d = by(get('/api/v1/work/8205/forecast')[1] as LiveForecast, IDS.disclosure).body(
      disclosureInputs({ rows: ['rent'], fields: ['kind'], metadata: ['entity'], recipients: [3], oracle: '14', decision: '15', reviewerRoles: ['Finance'], publisherRoles: ['Finance'], allowPreparerReview: false, effectiveFrom: '2026-11-30T09:00' }),
    );
    const disclosure = request('/api/v1/work/{work_id}/forecast/disclosure');
    expect(disclosure(d), JSON.stringify([d, disclosure.errors])).toBe(true);
    const lifecycle = request('/api/v1/work/{work_id}/forecast/lifecycle');
    const o = by(get('/api/v1/work/8208/forecast')[1] as LiveForecast, IDS.operate).body(operateInputs({ jobId: 2, operation: 'retry', reason: 'r' }));
    expect(lifecycle(o), JSON.stringify([o, lifecycle.errors])).toBe(true);
  });

  it('a write changes the state only when accepted, and a stale one is a 409', () => {
    resetForecastActionsLive();
    const body = { action: 'match', expected_revision: 7, case_revision: 12, scenario_id: 3, item_key: 'kola-receipt', actual_id: 5, amount: '1000000.00', operation_key: 'k', evidence_id: 189 };
    expect(post('/api/v1/work/8201/forecast', { ...body, expected_revision: 6 })[0]).toBe(409);
    expect(post('/api/v1/work/8201/forecast', { ...body, evidence_id: 188 })[0]).toBe(400);
    expect(post('/api/v1/work/8201/forecast', { ...body, amount: 'abc' })[0]).toBe(400);
    expect((get('/api/v1/work/8201/forecast/actuals/2026-11')[1] as { rows: { status: string }[] }).rows[0].status).toBe('open');
    expect(post('/api/v1/work/8201/forecast', body)[0]).toBe(201);
    const month = get('/api/v1/work/8201/forecast/actuals/2026-11')[1] as { rows: { status: string }[] };
    expect(month.rows[0].status).toBe('Matched');
    expect((get('/api/v1/work/8201/forecast')[1] as LiveForecast).expected_revision).toBe(8);
    resetForecastActionsLive();
  });
});
