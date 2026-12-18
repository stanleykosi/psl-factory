'use client';

import Link from 'next/link';
import { useEffect, useState, type ReactNode } from 'react';
import { call, liveApi } from '@/api/client';
import { Callout, Loading } from '@/components';

const inbox = () => call(liveApi.GET('/api/v1/finance/reports/inbox'));
const action = { submitted: 'Review figures', draft: 'Check draft', returned: 'Make corrections' };

export function useFinanceInbox(enabled: boolean, refresh?: string) {
  const [rows, setRows] = useState<Awaited<ReturnType<typeof inbox>>>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!enabled || !refresh) return;
    let active = true;
    void inbox().then(result => {
      if (active) { setRows(result); setFailed(false); }
    }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [refresh, enabled]);
  return { rows: enabled && !failed ? rows : undefined, failed };
}

export function FinanceInbox({ data, empty }: { data: ReturnType<typeof useFinanceInbox>; empty?: ReactNode }) {
  const { rows, failed } = data;
  if (failed) return <Callout kind="problem" announce={false}>Couldn’t check your Finance reviews. <Link href="/finance/reports" className="psl-link">Open Finance reports</Link></Callout>;
  if (!rows) return <Loading>Checking Finance reviews…</Loading>;
  if (!rows.items.length) return <>{empty}</>;
  return <section className="my-work__finance" aria-label="Finance reviews">
    <h2>Finance reviews · {rows.items.length}{rows.more && '+'}</h2>
    {rows.items.map(row => <Link key={row.edition}
      href={'/finance/reports?' + new URLSearchParams({case:row.case_id,period:row.period,report:String(row.edition)})}>
      <span><strong>{row.title} · {row.period}</strong><small>{row.workspace}{row.sample && ' (sample)'} · Version {row.version}</small></span>
      <strong>{action[row.state]} →</strong>
    </Link>)}
    {rows.more && <Link href="/finance/reports">Find earlier reports by workspace and month</Link>}
  </section>;
}
