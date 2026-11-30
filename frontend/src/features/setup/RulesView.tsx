'use client';

// /setup/rules (SCR-13-desktop-rules, SCR-13-mobile-rules), read through the company's authority workspace (F-74). Every row shows its
// label, area, version, value or roles and a status text. A rule's value is not edited here: no rule row has a draft path (spec N1).
// Both layouts render and CSS shows one; the phone is read-only as drawn (D-15).
import { Suspense, useState } from 'react';

import { Callout, DisclosureLink, Link, PageTitle, Table } from '@/components';

import type { RuleItem } from './api';
import { SetupReadState } from './ReadStates';
import { areaRoute, notSetCount, ownPage, roleNames, statusText } from './rules';
import { ScopedPage } from './SetupScope';
import { useSetupPhoneBack, useSetupRead } from './SetupFrame';
import { useSetupRules } from './useSetupRules';
import { VersionList } from './VersionList';

export function notSetBanner(n: number) {
  return n === 1
    ? '1 rule isn’t set yet. Work that needs it waits as “Setup needed”; nothing guesses a rule. These are PSL’s decisions (see the approvals worksheet).'
    : `${n} rules aren’t set yet. Work that needs them waits as “Setup needed”; nothing guesses a rule. These are PSL’s decisions (see the approvals worksheet).`;
}

/** The value, or the roles by name, then the details, then the status text: every row says where it stands. */
export function RuleValue({ item, names }: { item: RuleItem; names: Map<string, string> }) {
  const roles = roleNames(item.roles, names).join(', ');
  const shown = [item.value, roles].filter((part): part is string => Boolean(part));
  return (
    <>
      {shown.map((text) => (
        <span key={text} className="setup-deleg__line">
          {text}
        </span>
      ))}
      {item.details.map((text) => (
        <span key={text} className="setup-meta setup-deleg__line">
          {text}
        </span>
      ))}
      <span className={item.status === 'ACTIVE' ? 'setup-status' : 'setup-notset'}>{statusText(item.status)}</span>
    </>
  );
}

export const versionLabel = (item: RuleItem) => (item.version === null ? null : `v${item.version}`);

export function OpenLink({ item }: { item: RuleItem }) {
  const href = ownPage(item.url);
  return href ? (
    <Link href={href} aria-label={`Open ${item.label}`}>
      Open
    </Link>
  ) : null;
}

export function RulesPageView() {
  return (
    <Suspense>
      <ScopedPage>{({ caseId }) => <RulesBody caseId={caseId} />}</ScopedPage>
    </Suspense>
  );
}

function RulesBody({ caseId }: { caseId: string }) {
  const { state, retry, names } = useSetupRules(caseId);
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set());
  const items = state.status === 'ready' ? state.data.items : [];
  const notSet = state.status === 'ready' ? notSetCount(items) : undefined;
  useSetupPhoneBack();
  useSetupRead(state.status === 'error' ? 'ready' : state.status, { notSet });
  if (state.status !== 'ready') return <SetupReadState state={state} retry={() => void retry()} what="the rules" />;

  const toggle = (component: string) =>
    setOpen((current) => {
      const next = new Set(current);
      if (!next.delete(component)) next.add(component);
      return next;
    });
  const empty = items.length === 0;

  return (
    <>
      <div className="setup-page setup-desktop">
        {empty ? (
          <Callout kind="info">No rules to show.</Callout>
        ) : (
          <>
            {notSet !== undefined && notSet > 0 && <Callout kind="warning">{notSetBanner(notSet)}</Callout>}
            <section className="setup-main" aria-label="Rules">
              <Table
                caption="Rules and their current values"
                className="setup-table"
                columns={[
                  { key: 'rule', header: 'RULE', cell: (row) => <strong>{row.label}</strong> },
                  { key: 'area', header: 'AREA', cell: (row) => <AreaText area={row.area} /> },
                  { key: 'value', header: 'CURRENT VALUE', cell: (row) => <RuleValue item={row} names={names} /> },
                  { key: 'version', header: 'VERSION', cell: (row) => <span className="setup-version">{versionLabel(row)}</span> },
                  {
                    key: 'more',
                    header: 'More',
                    hideHeader: true,
                    cell: (row) => (
                      <div className="setup-rowactions">
                        <OpenLink item={row} />
                        <DisclosureLink open={open.has(row.component)} onToggle={() => toggle(row.component)} controls={`versions-${row.component}`} openLabel="Hide versions">
                          Versions
                        </DisclosureLink>
                      </div>
                    ),
                  },
                ]}
                rows={items}
                rowKey={(row) => row.component}
                empty="No rules to show."
                expanded={(row) => (open.has(row.component) ? <div id={`versions-${row.component}`}><VersionList caseId={caseId} label={row.label} component={row.component} /></div> : null)}
              />
            </section>
          </>
        )}
      </div>

      <div className="setup-page setup-phone">
        <PageTitle phoneSize={22}>{notSet === undefined ? 'Rules' : `Rules · ${notSet} not set`}</PageTitle>
        {empty ? (
          <Callout kind="info">No rules to show.</Callout>
        ) : (
          <ul className="setup-cards">
            {items.map((row) => (
              <li key={row.component} className="setup-card">
                <strong>{row.label}</strong>
                <span className="setup-card__line">
                  <AreaText area={row.area} />
                  {versionLabel(row) && ` · ${versionLabel(row)}`}
                </span>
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

function AreaText({ area }: { area: string }) {
  const href = areaRoute(area);
  return href ? <Link href={href}>{area}</Link> : <>{area}</>;
}
