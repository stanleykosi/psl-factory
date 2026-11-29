'use client';

// /setup/delegation (SCR-13-desktop-delegation, SCR-13-mobile-delegation), read through the company's authority workspace (F-74). Every
// row is drawn from what was returned (role, from, to, dates, reason, status); nothing is worked out from dates or roles. Adding saves a
// draft: the list does not gain the row until the draft has been reviewed and put in force, and the draft shows under "Waiting for review".
import { Suspense, useRef, useState, type ReactNode } from 'react';

import { Button, Drawer, EmptyState, PageTitle, Panel, Table, Tag } from '@/components';

import { readDelegations, type DelegationItem } from './api';
import { DRAFT_SAVED, personName, statusWord } from './delegation';
import { DelegationForm } from './DelegationForm';
import { boardDay } from './format';
import { SetupReadState } from './ReadStates';
import { useRead } from './read';
import { ScopedPage } from './SetupScope';
import { useSetupPhoneBack, useSetupRead } from './SetupFrame';
import { VersionList } from './VersionList';

export const NO_PERMISSION = 'You don’t have permission to change this setting.';

export function DelegationPageView() {
  return (
    <Suspense>
      <ScopedPage>{({ caseId, canConfigure }) => <DelegationBody caseId={caseId} canConfigure={canConfigure} />}</ScopedPage>
    </Suspense>
  );
}

function DelegationBody({ caseId, canConfigure }: { caseId: string; canConfigure: boolean }) {
  const { state, retry, refresh } = useRead(() => readDelegations(caseId));
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status);
  const [panel, setPanel] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [saved, setSaved] = useState<number | null>(null);
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the delegations" />;

  const items = state.data.items;
  const empty = items.length === 0;
  const onSaved = (configurationId: number) => {
    setPanel(false);
    setSheet(false);
    setSaved(configurationId);
    void refresh();
  };

  const emptyState = <EmptyState title="No delegations to show.">Delegations you may see will appear here.</EmptyState>;
  const status = (row: DelegationItem) => <Tag tone="neutral">{statusWord(row.status)}</Tag>;

  return (
    <>
      <h2 className="cmp-sr">Delegations</h2>
      {saved !== null && (
        <section className="setup-page setup-waiting" aria-label="Waiting for review">
          <p className="setup-plain" role="status">{DRAFT_SAVED}</p>
          <h3 className="setup-subhead">Waiting for review</h3>
          <VersionList caseId={caseId} label="Delegation" only={saved} />
        </section>
      )}
      <div className="setup-page setup-desktop">
        <div className="setup-columns">
          <section className="setup-main" aria-label="Delegations">
            {empty ? (
              emptyState
            ) : (
              <Table
                caption="Delegations"
                className="setup-table setup-table--deleg"
                columns={[
                  { key: 'role', header: 'ROLE', cell: (row) => row.role },
                  { key: 'from', header: 'FROM', cell: (row) => personName(row.principal) },
                  { key: 'to', header: 'TO', cell: (row) => personName(row.delegate) },
                  { key: 'from-date', header: 'VALID FROM', cell: (row) => boardDay(row.valid_from) },
                  { key: 'until', header: 'VALID UNTIL', cell: (row) => boardDay(row.valid_until) },
                  { key: 'reason', header: 'REASON', cell: (row) => row.reason ?? '' },
                  { key: 'state', header: 'STATE', cell: status },
                ]}
                rows={items}
                rowKey={(row) => `${row.role}-${row.principal_id}-${row.delegate_id}-${row.valid_from}`}
                empty="No delegations to show."
              />
            )}
          </section>
          <aside className="setup-aside" aria-label="Add a delegation">
            <Panel head={<h2>Add a delegation</h2>}>
              {panel ? (
                <DelegationForm caseId={caseId} onSaved={onSaved} onCancel={() => setPanel(false)} />
              ) : (
                <Button size="lg" block disabled={!canConfigure} reason={canConfigure ? undefined : NO_PERMISSION} aria-haspopup="dialog" onClick={() => { setSaved(null); setPanel(true); }}>
                  Add delegation
                </Button>
              )}
            </Panel>
          </aside>
        </div>
      </div>

      <div className="setup-page setup-phone setup-deleg--bar">
        <PageTitle phoneSize={22}>Delegation</PageTitle>
        {empty ? (
          emptyState
        ) : (
          // ARIA list roles on divs: the same list semantics as ul/li, laid out as the board's cards
          <div role="list" className="setup-cards">
            {items.map((row) => (
              <div role="listitem" key={`${row.role}-${row.principal_id}-${row.delegate_id}-${row.valid_from}`} className="setup-card">
                <strong>
                  {personName(row.principal)} → {personName(row.delegate)}
                </strong>
                <span className="setup-card__line">
                  {row.role} · {boardDay(row.valid_from)} – {boardDay(row.valid_until)}
                  {row.reason && <> · {row.reason}</>}
                </span>
                {status(row)}
              </div>
            ))}
          </div>
        )}
        <div className="psl-actionbar setup-deleg__bar">
          <Button size="lg" block disabled={!canConfigure} reason={canConfigure ? undefined : NO_PERMISSION} aria-haspopup="dialog" onClick={() => { setSaved(null); setSheet(true); }}>
            Add delegation
          </Button>
        </div>
        {sheet && (
          <DelegationForm
            caseId={caseId}
            onSaved={onSaved}
            onCancel={() => setSheet(false)}
            frame={(parts) => <SheetFrame {...parts} onClose={() => setSheet(false)} />}
          />
        )}
      </div>
    </>
  );
}

/** The phone sheet: the fields scroll, the buttons stay in its footer. It opens on its form, not on the first control. */
function SheetFrame({ fields, actions, note, onClose }: { fields: ReactNode; actions: ReactNode; note: ReactNode; onClose: () => void }) {
  const start = useRef<HTMLDivElement>(null);
  return (
    <Drawer title="Add a delegation" initialFocus={start} onClose={onClose} footer={actions}>
      <div ref={start} tabIndex={-1} className="setup-name setup-deleg__form">
        {fields}
        {note}
      </div>
    </Drawer>
  );
}
