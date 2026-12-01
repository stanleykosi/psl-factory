'use client';

// F-141: Management accounts (SCR-04-*-accounts). The accounts source the person chose, then the adjustments filed against it. The
// server names no amount here and neither does this form.
import { TextControl, WaitingRecord } from '../engine/controls';
import type { StartBody } from '../types';
import { chosen, control, hasIntake, idsOf, ListMany, missingOf, optionOf, optionsOf, SourceOne, targeter, textOf } from './financeControls';
import type { LineForm, LineFormProps } from './index';

const KEY = 'finance-accounts/v1';
const SOURCE = control('source_id', 'Accounts source', true);
const ADJUSTMENTS = control('adjustment_ids', 'Adjustments', false);

function AccountsFields({ values, setValue, errors, readOnly, caseId, onRevision }: LineFormProps) {
  const source = optionOf(values.source_id);
  const common = { caseId, lineKey: KEY, onRevision, disabled: readOnly };
  return (
    <>
      <SourceOne
        {...common}
        field={SOURCE}
        sourceField="source_id"
        value={source}
        error={errors.source_id}
        onChange={(next) => {
          setValue('source_id', next);
          setValue('adjustment_ids', undefined);
        }}
      />
      {source ? (
        <ListMany {...common} name="adjustment_ids" label="Adjustments" optional sourceField="adjustment_ids" parentId={Number.parseInt(source.value, 10)} value={optionsOf(values.adjustment_ids)} error={errors.adjustment_ids} onChange={(next) => setValue('adjustment_ids', next.length > 0 ? next : undefined)} />
      ) : (
        <WaitingRecord field={ADJUSTMENTS} why="Choose the accounts source first." />
      )}
      <TextControl name="reference" label="Reference" required maxLength={160} value={textOf(values.reference)} onChange={(v) => setValue('reference', v)} disabled={readOnly} error={errors.reference} />
    </>
  );
}

export const financeAccounts: LineForm = {
  key: KEY,
  startLabel: 'Start accounts',
  drawerTitle: 'Management accounts',
  projectBound: ['source_id', 'adjustment_ids'],
  Form: AccountsFields,
  available: hasIntake,
  missing: (values) => missingOf([['source_id', 'Accounts source', chosen(values.source_id)], ['reference', 'Reference', textOf(values.reference) !== '']]),
  buildBody: (values, ctx) =>
    ({
      line: KEY,
      case_id: ctx.caseId,
      case_revision: ctx.caseRevision,
      idempotency_key: ctx.idempotencyKey,
      intake: { source_id: Number.parseInt(optionOf(values.source_id)!.value, 10), adjustment_ids: idsOf(values.adjustment_ids) },
      reference: textOf(values.reference),
    }) as StartBody,
  target: targeter({ source_id: 'source_id', adjustment_ids: 'adjustment_ids' }),
};
