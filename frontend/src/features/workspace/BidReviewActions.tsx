'use client';

import { useState } from 'react';
import type { paths } from '@/api/live-schema';
import { Button, Callout, Select, TextArea, TextField, useToastWhen } from '@/components';
import { makeCommand, readPanel, type LineActionsProps, type LineAdapter } from './adapter';
import { useWorkCommand } from './useWorkCommand';

type Bid = paths['/api/v1/work/{work_id}/bid-review']['get']['responses'][200]['content']['application/json'];
const labels = { set_quote:'Record opening quotation', request: 'Request discount', counter: 'Make counteroffer', accept: 'Accept requested price', apply: 'Use agreed price', return: 'Return price request' };
const decisions = { approve: 'Approve', return: 'Return for changes', reject: 'Reject' };

function BidReviewActions({ readback: bid, ctx, commands, reload, onAccessLost }: LineActionsProps<Bid>) {
  const send = useWorkCommand({item:ctx, reload, onAccessLost});
  const [reason, setReason] = useState('');
  const [amount, setAmount] = useState('');
  const [mode, setMode] = useState('amount');
  const [proof, setProof] = useState('');
  const [terms, setTerms] = useState('');
  const [basis, setBasis] = useState('');
  const [cover,setCover] = useState<string>();
  const [extension,setExtension] = useState<string>();
  const [count,setCount] = useState<string>();
  const [size,setSize] = useState<string>();
  const [sizeRule,setSizeRule] = useState<string>();
  const currentPack = bid.pack_values;
  const coverText = cover ?? currentPack?.cover_note ?? '';
  const ext = extension ?? currentPack?.file_extension ?? '';
  const fileCount = count ?? String(currentPack?.file_count ?? '');
  const bytes = size ?? String(currentPack?.file_size_bytes ?? '');
  const rule = sizeRule ?? (currentPack?.file_size_rule || 'at_most');
  const pricing = bid.price_actions;
  const offers = pricing.includes('counter') || pricing.includes('request');
  useToastWhen(send.notice?.kind === 'success' ? send.notice.text : null);
  return <div className="wr-actions">
    {bid.requirements.map(row => <p key={row.key}><strong>{row.key}</strong> · {row.response}</p>)}
    {bid.original && <p>Current quotation · NGN {bid.original} · {bid.terms}</p>}
    {bid.last && <p>Latest price decision · {bid.last.step} · NGN {bid.last.after} · {bid.last.reason}</p>}
    {bid.document_preview?.length > 0 && <section aria-label="Final submission wording"><h3>Final submission wording</h3>
      {bid.document_preview.map(s=><div key={s.heading}><strong>{s.heading.replaceAll('_',' ')}</strong><p>{s.text}</p></div>)}</section>}
    {bid.pack_response_id && <details><summary>{bid.pack_id ? 'Edit submission pack' : 'Prepare submission pack'}</summary>
      <TextArea label="Cover note" value={coverText} onChange={e=>setCover(e.target.value)} />
      <TextField label="Requested file extension (optional)" value={ext} onChange={e=>setExtension(e.target.value)} />
      <TextField label="Requested number of files (optional)" value={fileCount} onChange={e=>setCount(e.target.value)} />
      <TextField label="File size limit in bytes (optional)" value={bytes} onChange={e=>setSize(e.target.value)} />
      {bytes && <Select label="File size rule" placeholder="Choose a rule" value={rule || undefined}
        options={[{ value: 'at_most', label: 'At most' }, { value: 'less_than', label: 'Less than' }]} onChange={setSizeRule} />}
      <Button kind="secondary" disabled={send.busy} onClick={()=>void send.run(makeCommand({id:'bid-pack.save',label:'Save submission pack',url:'/api/v1/work/'+ctx.workId+'/bid-pack',
        tokens:{expected_revision:bid.expected_revision,case_revision:bid.case_revision},action:null,successStatuses:[200]}),{response_id:bid.pack_response_id,base_pack_id:bid.pack_id,
        cover_note:coverText,file_extension:ext,file_count:fileCount ? parseInt(fileCount, 10) : null,file_size_rule:bytes ? rule : '',file_size_bytes:bytes ? parseInt(bytes, 10) : null})}>Save submission pack</Button>
    </details>}
    {commands.length > 0 && <TextArea label="Reason for your decision" value={reason} onChange={e=>setReason(e.target.value)} />}
    {pricing.includes('set_quote') && <><TextField label="Opening quotation in naira" value={amount} onChange={e=>setAmount(e.target.value)} /><TextField label="What the amount covers" value={basis} onChange={e=>setBasis(e.target.value)} /></>}
    {offers && <>
      <Select label="Discount type" placeholder="Choose a discount type" value={mode || undefined}
        options={[{ value: 'amount', label: 'Naira off the quoted price' }, { value: 'percentage', label: 'Percentage off the quoted price' }]} onChange={setMode} />
      <TextField label="Discount" value={amount} onChange={e=>setAmount(e.target.value)} />
    </>}
    {pricing.includes('request') && <Select label="Client request evidence" placeholder="Choose a record" value={proof || undefined}
      options={bid.proofs.map(p=>({ value: String(p.id), label: `${p.kind} · ${p.id}` }))} onChange={setProof} />}
    {(pricing.includes('apply') || pricing.includes('set_quote')) && <TextArea label="Exact terms to show the client" value={terms} onChange={e=>setTerms(e.target.value)} />}
    <div className="wr-buttons">{commands.map(c=>{
      const action = c.id.split('.').at(-1);
      const offer = action === 'request' || action === 'counter';
      const invalid = !reason.trim() || (offer && !amount.trim()) || (action === 'request' && !proof) || (action === 'apply' && !terms.trim());
      const review = c.id.startsWith('bid-decision.');
      const inputs = review ? { note:reason } : { reason, ...(offer ? {mode,value:amount} : {}), ...(action === 'request' ? {proof_id:parseInt(proof, 10)} : {}), ...(action === 'apply' ? {terms} : {}), ...(action === 'set_quote' ? {terms, value:amount, basis:basis.trim().toLowerCase().replace(/ +/g,'_')} : {}) };
      return <Button key={c.id} kind="secondary" disabled={invalid || send.busy || !!send.lockedReason(c.id)} onClick={()=>void send.run(c, inputs)}>{c.label}</Button>;
    })}</div>
    {send.notice?.kind==='error' && <Callout kind="problem">{send.notice.text} {send.notice.detail}</Callout>}
  </div>;
}

export const bidReviewAdapter: LineAdapter<Bid> = {
  key:'bid-review', read:ref=>readPanel<Bid>(ref),
  sections:bid=>[{key:'response',kind:'text',title:'Bid review and price discussion',items:[{id:'response',text:bid.number ? 'Response version '+bid.number+' · '+bid.response : 'Waiting for the current bid response.'}]}],
  commands:(bid,ctx)=>{
    const root='/api/v1/work/'+ctx.workId;
    const tokens={expected_revision:bid.expected_revision,case_revision:bid.case_revision};
    return [
      ...bid.decisions.flatMap(d=>d.verdicts.map(v=>makeCommand({id:['bid-decision',d.kind,d.role,v].join('.'), label:decisions[v]+' · '+d.title,
        url:root+'/reviews', tokens, action:null, fixed:{kind:'bid',subject:d.kind,target_id:d.target,role:d.role,verdict:v,evidence_id:d.kind==='response' ? bid.proof_id : null},successStatuses:[200]}))),
      ...bid.price_actions.map(a=>makeCommand({id:'bid-review.'+a,label:labels[a],url:root+'/bid-review',tokens,action:a,fixed:{previous:bid.last?.id??null},successStatuses:[200]}))
    ];
  }, Actions:BidReviewActions
};
