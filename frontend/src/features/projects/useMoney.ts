'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { call, liveApi } from '@/api/client';
import { ApiError, networkError, UNEXPECTED_MESSAGE } from '@/api/errors';

import { isMoney, type Money } from './moneyModel';

export type MoneyState = { status: 'loading' } | { status: 'error'; error: ApiError } | { status: 'ready'; money: Money };

const unexpected = () => new ApiError(200, 'server', 'unexpected_response', UNEXPECTED_MESSAGE);
export const asApiError = (error: unknown) => (error instanceof ApiError ? error : networkError());

/** One GET /projects/{case_id}/money read; a body that fails the guard is an unexpected response. */
export async function readMoney(caseId: string, figure?: string): Promise<Money> {
  const data = await call(liveApi.GET('/api/v1/projects/{case_id}/money', { params: { path: { case_id: caseId }, query: figure === undefined ? {} : { figure } } }));
  if (!isMoney(data)) throw unexpected();
  return data;
}

/** One money read per opened tab, with its own Try again; a late answer for an earlier case or try is ignored. No polling. */
export function useMoney(caseId: string) {
  const [money, setMoney] = useState<MoneyState>({ status: 'loading' });
  const moneySeq = useRef(0);

  const loadMoney = useCallback(async () => {
    const mine = ++moneySeq.current;
    setMoney({ status: 'loading' });
    try {
      const data = await readMoney(caseId);
      if (mine !== moneySeq.current) return;
      setMoney({ status: 'ready', money: data });
    } catch (error) {
      if (mine !== moneySeq.current) return;
      setMoney({ status: 'error', error: asApiError(error) });
    }
  }, [caseId]);

  useEffect(() => {
    // The effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadMoney();
  }, [loadMoney]);

  return { money, retryMoney: loadMoney };
}
