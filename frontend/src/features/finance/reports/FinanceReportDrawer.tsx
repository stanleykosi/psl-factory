'use client';

import { useRouter } from 'next/navigation';
import { useRef, useState } from 'react';

import { Button, Callout, FileUpload, Loading, Select, TextField } from '@/components';
import { coordinate, errorText, month, options, today, upload, useData, type Kind } from './service';
import { DrawerFrame } from '@/features/start-work/DrawerFrame';

type Props = { kind: Kind; title: string; onBack: () => void; onClose: () => void };

export function FinanceReportDrawer({ kind, title, onBack, onClose }: Props) {
  const router = useRouter();
  const { data, error } = useData(options);
  const [scope,setScope] = useState('');
  const [period,setPeriod] = useState(today().slice(0,7));
  const [file,setFile] = useState<File>();
  const [busy,setBusy] = useState(false);
  const writing = useRef(false);
  const [notice,setNotice] = useState('');
  const id = scope || data?.company?.id || (data?.finance.length===1 ? data.finance[0].id : '');
  const start = async () => {
    if (!id || !period || writing.current) return;
    writing.current = true;
    setBusy(true); setNotice('');
    try {
      const query = new URLSearchParams({ case: id, period });
      if (file) {
        const board = await month(id,period);
        const prior = board.reports.find(r=>r.kind===kind);
        if (prior && prior.state!=='returned') {
          setNotice('There is already a report for this month. Remove the file and choose Prepare report to review the saved version.');
          return;
        }
        const row = await upload(id,period,kind,prior?.id ?? 0,file);
        query.set('report',String(row.id));
      } else {
        const run = await coordinate(id,period,kind);
        if (run.edition) query.set('report',String(run.edition));
        else {
          query.set('generate',kind);
          query.set('prepare','1');
        }
      }
      onClose();
      router.push('/finance/reports?'+query.toString());
    } catch (e) { setNotice(errorText(e)); } finally { writing.current = false; setBusy(false); }
  };
  return <DrawerFrame eyebrow="START WORK" title={title} subline="Step 2 of 2" onClose={() => { if (!writing.current) onClose(); }} focusKey={kind}
    footer={<><Button kind="secondary" className="sw-secondary" onClick={onBack} disabled={busy}>Back</Button>
      <Button kind="start" className="sw-primary" disabled={!period || !id || busy} onClick={() => void start()}>
        {busy ? 'Checking…' : file ? 'Check workbook' : 'Prepare report'}
      </Button></>}>
    {!data && !error && <Loading>Reading workspaces…</Loading>}
    {(error || notice) && <Callout kind="problem">{error || notice}</Callout>}
    {data && !data.finance.length && <Callout kind="problem">You need access to a Finance workspace. Ask your administrator to check your assignment.</Callout>}
    {data && data.finance.length > 0 && <>
      <Select label="Finance workspace" placeholder="Choose a workspace" options={data.finance.map(s=>({value:s.id,label:s.name+(s.sample?' (sample)':'')}))}
        value={id} onChange={s=>{ setScope(s); setFile(undefined); setNotice(''); }} disabled={busy} />
      {id && id===data.company?.id && <p>Chidi will check the connected books for this period. You can review the figures before using them.</p>}
      <TextField label={kind==='forecast' ? 'First month in the forecast' : 'Report month'} type="month" disabled={busy} value={period} onChange={e=>{ setPeriod(e.target.value); setFile(undefined); setNotice(''); }} />
      <p className="psl-hint">Chidi checks the records for this period, prepares a draft or opens the current version, and explains any gaps. Finance reviews the figures before approval.</p>
      <details><summary>Check a completed workbook instead</summary>
      <FileUpload label="Finance workbook" accept={['.xlsx']} maxBytes={5242880} hint="Choose an existing report, up to 5 MB."
        state={file ? {status:'uploaded',name:file.name,size:file.size} : {status:'empty'}} pending={busy}
        onFile={f=>{setFile(f); setNotice('');}} onRemove={()=>{setFile(undefined); setNotice('');}} />
      </details>
    </>}
  </DrawerFrame>;
}
