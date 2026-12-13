'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { Button, Callout, FileUpload, Loading, Select, TextField } from '@/components';
import { errorText, month, options, today, upload, useData, type Kind } from '@/features/finance/reports/service';
import { DrawerFrame } from '@/features/start-work/DrawerFrame';

type Props = { kind: Kind; title: string; onBack: () => void; onClose: () => void };

export function FinanceReportDrawer({ kind, title, onBack, onClose }: Props) {
  const router = useRouter();
  const { data, error } = useData(options);
  const [scope,setScope] = useState('');
  const [period,setPeriod] = useState(today().slice(0,7));
  const [file,setFile] = useState<File>();
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState('');
  const id = scope || (data?.finance.length===1 ? data.finance[0].id : '');
  const start = async () => {
    if (!id || !period || busy) return;
    setBusy(true); setNotice('');
    try {
      const board = await month(id,period);
      const prior = board.reports.find(r=>r.kind===kind);
      if (file && prior && prior.state!=='returned') {
        setNotice('There is already a report for this month. Remove the file to open that report and check it before adding a revision.');
        return;
      }
      const row = file ? await upload(id,period,kind,prior?.id ?? 0,file) : prior;
      onClose();
      router.push('/finance/reports?case='+id+'&period='+period+(row ? '&report='+row.id : '&generate='+kind));
    } catch (e) { setNotice(errorText(e)); } finally { setBusy(false); }
  };
  return <DrawerFrame eyebrow="START WORK" title={title} subline="Step 2 of 2" onClose={onClose} focusKey={kind}
    footer={<><Button kind="secondary" className="sw-secondary" onClick={onBack} disabled={busy}>Back</Button>
      <Button kind="start" className="sw-primary" disabled={!period || !id || busy} onClick={() => void start()}>
        {busy ? 'Checking…' : file ? 'Generate draft' : 'Open saved report'}
      </Button></>}>
    {!data && !error && <Loading>Reading workspaces…</Loading>}
    {(error || notice) && <Callout kind="problem">{error || notice}</Callout>}
    {data && <>
      <Select label="Finance workspace" placeholder="Choose a workspace" options={data.finance.map(s=>({value:s.id,label:s.name+(s.sample?' (sample)':'')}))}
        value={id} onChange={s=>{ setScope(s); setFile(undefined); setNotice(''); }} disabled={busy} />
      <TextField label={kind==='forecast' ? 'First month in the forecast' : 'Report month'} type="month" disabled={busy} value={period} onChange={e=>{ setPeriod(e.target.value); setNotice(''); }} />
      <Button kind="start" disabled={!period || !id || busy} onClick={() => {
        onClose();
        router.push('/finance/reports?case='+id+'&period='+period+'&generate='+kind);
      }}>Generate from records</Button>
      <p className="psl-hint">See which records you have and what is missing. You can prepare a draft while you wait for the rest.</p>
      <details><summary>Check a completed workbook instead</summary>
      <FileUpload label="Finance workbook" accept={['.xlsx']} maxBytes={5242880} hint="Choose an existing report, up to 5 MB."
        state={file ? {status:'uploaded',name:file.name,size:file.size} : {status:'empty'}} pending={busy}
        onFile={f=>{setFile(f); setNotice('');}} onRemove={()=>{setFile(undefined); setNotice('');}} />
      </details>
      <p className="psl-hint">Chidi can explain the figures and flag missing records. Finance reviews the draft before approval.</p>
    </>}
  </DrawerFrame>;
}
