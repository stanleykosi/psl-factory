// Which company or workspace Setup is reading (F-74). Pure choices from what GET /setup/scopes returned, and the loader that follows its pages.
import { readScopes, type OrganisationPolicy, type Workspace } from './api';

export type ScopeData = { organisations: string[]; workspaces: Workspace[]; policies: OrganisationPolicy[]; limited: boolean;
  /** Each organisation's home workspace, where its organisation-wide rules are kept (API 1.37). */
  homes?: { organisation: string; case_id: string }[] };

/** Workspace pages read before stopping; what was read is kept. */
export const MAX_SCOPE_PAGES = 10;

/** The companies and workspaces, following `next_page`. A failure on a later page keeps what was read; only the first page may fail the read. */
export async function loadScopes(): Promise<ScopeData> {
  const first = await readScopes();
  const data: ScopeData = { organisations: first.organisations, workspaces: [...first.workspaces], policies: first.organisation_policies, limited: first.organisation_policies_limited, homes: first.organisation_homes ?? [] };
  let next = first.next_page;
  for (let pages = 1; next !== null && pages < MAX_SCOPE_PAGES; pages += 1) {
    try {
      const page = await readScopes(next);
      data.workspaces.push(...page.workspaces);
      next = page.next_page;
    } catch {
      break;
    }
  }
  return data;
}

export type CompanyScope = {
  company: string;
  /** The case the company's policies are read through: the first policy entry's. Undefined when the company has no policies. */
  caseId: string | undefined;
  /** From the matching workspaces[] entry; false when it is not found. */
  canConfigure: boolean;
};

/** The company asked for, or the first when none or an unknown one is asked for. Undefined when the person manages no company. */
export function resolveCompany(data: ScopeData, asked: string | null | undefined): CompanyScope | undefined {
  const company = asked && data.organisations.includes(asked) ? asked : data.organisations[0];
  if (company === undefined) return undefined;
  // A new organisation has no published organisation rule yet: its home workspace holds its settings.
  const caseId = data.policies.find((p) => p.organisation === company)?.case_id ?? data.homes?.find((h) => h.organisation === company)?.case_id;
  const canConfigure = caseId !== undefined && data.workspaces.some((w) => w.case_id === caseId && w.can_configure);
  return { company, caseId, canConfigure };
}

export type HomeScope = { company: string; caseId: string };

/** The home workspace of the company asked for (or the first) among those the person may read; undefined when they read none. */
export function resolveHome(data: ScopeData, asked: string | null | undefined): HomeScope | undefined {
  const homes = data.homes ?? [];
  const home = homes.find((h) => h.organisation === asked) ?? homes[0];
  return home ? { company: home.organisation, caseId: home.case_id } : undefined;
}

export type WorkspaceScope = { caseId: string | undefined; canConfigure: boolean };

/** The workspace asked for (tried even when it is not listed, so its read decides), or the first listed. */
export function resolveWorkspace(data: ScopeData, asked: string | null | undefined): WorkspaceScope {
  const caseId = asked || data.workspaces[0]?.case_id;
  return { caseId, canConfigure: data.workspaces.some((w) => w.case_id === caseId && w.can_configure) };
}

/** Workspaces for the selector, grouped by company in first-appearance order. */
export const workspaceOptions = (data: ScopeData) => data.workspaces.map((w) => ({ value: w.case_id, label: w.name, group: w.organisation }));
