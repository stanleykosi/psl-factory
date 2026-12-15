'use client';

import { useState } from 'react';

import { Button } from '@/components';
import { useMe } from '@/shell/AppShell';

import { StartWorkDrawer } from '@/features/start-work/StartWorkDrawer';

/** A shortcut to the same authorised form as Start work. The drawer rechecks /lines before opening it. */
export function PrepareInvoiceButton({ caseId }: { caseId?: string }) {
  const me = useMe();
  const [open, setOpen] = useState(false);
  if (!me.startable_lines.includes('pmo-finance/v1')) return null;
  return (
    <>
      <Button kind="secondary" onClick={() => setOpen(true)}>Prepare an invoice</Button>
      {open && <StartWorkDrawer caseId={caseId} prefill={{ line_key: 'pmo-finance/v1', intake: {} }} onClose={() => setOpen(false)} />}
    </>
  );
}
