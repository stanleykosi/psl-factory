// What a rule row says, in plain words (SCR-13). Pure; the views draw it.
import type { RuleItem, Version } from './api';

/** The status text of every row. Unknown is never drawn as set or as zero. */
export function statusText(status: string): string {
  switch (status) {
    case 'ACTIVE':
      return 'Active';
    case 'MISSING':
      return 'Not set';
    case 'INVALID':
      return 'Not valid';
    case 'UNAVAILABLE':
      return 'Only its department reads it';
    default:
      return 'Can’t be read';
  }
}

/** The "not set" badge: rows the read says are MISSING, and nothing else (UNKNOWN, UNAVAILABLE and INVALID are not counted). */
export const notSetCount = (items: RuleItem[]) => items.filter((item) => item.status === 'MISSING').length;

export type RulesArea = 'finance' | 'delivery';
export const AREA_LABELS: Record<RulesArea, string> = { finance: 'Finance', delivery: 'Delivery' };
export const AREA_ROUTES: Record<string, string> = { finance: '/setup/rules/finance', delivery: '/setup/rules/delivery' };

/** The area page a row's area names, if it has one. */
export const areaRoute = (area: string) => AREA_ROUTES[area.toLowerCase()];

export const inArea = (items: RuleItem[], area: RulesArea) => items.filter((item) => item.area === AREA_LABELS[area]);

/** The role names for role keys; a key with no match shows as returned. */
export const roleNames = (keys: string[], names: Map<string, string>) => keys.map((key) => names.get(key) ?? key);

/**
 * An address on this site and nothing else: it starts with one slash, and holds no second slash first, backslash, control character or
 * space (a browser drops tabs and line breaks from an address, which would turn "/\t/host" into "//host").
 */
export const ownPath = (url: string | null): string | undefined => (url && /^\/(?![/\\])[^\s\\\u0000-\u001f\u007f]*$/.test(url) ? url : undefined);

/** A rule's own page. */
export const ownPage = ownPath;

const STATE_WORDS: Record<Version['state'], string> = { draft: 'Draft', validated: 'Reviewed', active: 'In force', revoked: 'Withdrawn', superseded: 'Replaced' };
export const stateWord = (state: Version['state']) => STATE_WORDS[state];

export const TRANSITION_LABELS: Record<Version['actions'][number], string> = { validated: 'Mark reviewed', active: 'Put in force', revoked: 'Withdraw' };
const CHANGE_WORDS: Record<Version['actions'][number], string> = { validated: 'mark it as reviewed', active: 'put it in force', revoked: 'withdraw it' };
/** The confirmation's sentence: the version and the change. */
export const confirmText = (label: string, version: number, transition: Version['actions'][number]) => `${label}, version ${version}: ${CHANGE_WORDS[transition]}.`;
