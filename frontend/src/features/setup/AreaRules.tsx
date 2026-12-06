'use client';

// /setup/rules/finance and /setup/rules/delivery (SCR-13-desktop-finance-rules, SCR-13-desktop-delivery-rules): the same read as Rules,
// filtered by area, read-only. Nothing the read does not carry is drawn (no used-by list, no groups).
import { Suspense } from 'react';

import { Breadcrumb, Callout, PageGate, PageTitle, Panel, Table } from '@/components';

import { SetupReadState } from './ReadStates';
import { RuleValue, OpenLink, versionLabel } from './RulesView';
import { AREA_LABELS, inArea, notSetCount, type RulesArea } from './rules';
import { ScopedPage } from './SetupScope';
import { SetupGate, useKeptQuery, useSetupPhoneBack } from './SetupFrame';
import { useSetupRules } from './useSetupRules';

const TITLES: Record<RulesArea, string> = { finance: 'Finance rules', delivery: 'Delivery rules' };
const LEADS: Record<RulesArea, string> = {
  finance: 'Every value the Finance lines need before they can run. Each is decided by PSL; the factory never guesses.',
  delivery: 'These are PSL’s decisions. Until a rule is set, the line that needs it stops as “Setup needed” instead of guessing.',
};

export function AreaPageView({ area }: { area: RulesArea }) {
  return (
    <SetupGate>
      <PageGate key={area}>
        <Suspense>
          <ScopedPage>{({ caseId }) => <AreaBody area={area} caseId={caseId} />}</ScopedPage>
        </Suspense>
      </PageGate>
    </SetupGate>
  );
}

function AreaBody({ area, caseId }: { area: RulesArea; caseId: string }) {
  const { state, retry, names } = useSetupRules(caseId);
  const query = useKeptQuery();
  useSetupPhoneBack('RULES');
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what={`the ${AREA_LABELS[area].toLowerCase()} rules`} />;

  const rows = inArea(state.data.items, area);
  const notSet = notSetCount(rows);
  const empty = rows.length === 0;
  const body = empty ? (
    <Callout kind="info">No rules to show.</Callout>
  ) : (
    <Panel head={<h2>{AREA_LABELS[area]}</h2>}>
      <Table
        caption={`${TITLES[area]} and their current values`}
        className="setup-deliverytable"
        columns={[
          { key: 'rule', header: 'RULE', cell: (row) => row.label },
          { key: 'value', header: 'VALUE', cell: (row) => <RuleValue item={row} names={names} /> },
          { key: 'version', header: 'VERSION', cell: (row) => <span className="setup-version">{versionLabel(row)}</span> },
          { key: 'more', header: 'More', hideHeader: true, cell: (row) => <OpenLink item={row} /> },
        ]}
        rows={rows}
        rowKey={(row) => row.component}
        empty="No rules to show."
      />
    </Panel>
  );

  return (
    <>
      <div className="setup-page setup-desktop">
        <Breadcrumb
          items={[
            { label: 'SETUP', href: `/setup${query}` },
            { label: 'RULES', href: `/setup/rules${query}` },
          ]}
          current={AREA_LABELS[area].toUpperCase()}
        />
        <PageTitle size={32}>{TITLES[area]}</PageTitle>
        <p className="psl-hint setup-lead">{LEADS[area]}</p>
        {notSet > 0 && <Callout kind="warning">{notSet === 1 ? '1 value is not set.' : `${notSet} values are not set.`}</Callout>}
        {body}
      </div>

      <div className="setup-page setup-phone">
        <PageTitle phoneSize={20}>{TITLES[area]}</PageTitle>
        {empty ? (
          <Callout kind="info">No rules to show.</Callout>
        ) : (
          <ul className="setup-cards">
            {rows.map((row) => (
              <li key={row.component} className="setup-card">
                <strong>{row.label}</strong>
                <RuleValue item={row} names={names} />
                <OpenLink item={row} />
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
