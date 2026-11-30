// F-87: the work item's own controls as commands (POST /work/{id}/actions, /control, /background). One per control the API lists
// for this person; a control it does not list is not built. `adopt_profile` and every other value are ignored.
// F-90: `release_invoice` is listed by the same rule, with the body's `action` set by name (the id's last part is not it).
// None of these bodies has a key field or a case_revision (the contract forbids both), so there is no key; duplicates are
// stopped by the press lock, the uncertain lock and the revision check. A null revision stays null and holds every command.
import type { LiveTracking, LiveWorkItem } from '@/api/types';

import { makeCommand, type CommandDescriptor } from './adapter';
import { observationUrl, sameOriginUrl, type Effect } from './deliveryObservation';

export const NO_VERSION = 'We don’t have this item’s current version yet. Reload and try again.';

type Item = Pick<LiveWorkItem, 'id' | 'revision' | 'actions' | 'available_control'>;

export function workItemCommands(item: Item): CommandDescriptor[] {
  const base = `/api/v1/work/${item.id}`;
  const tokens = { expected_revision: item.revision };
  const hold = item.revision === null ? { disabledReason: NO_VERSION } : {};
  const out: CommandDescriptor[] = [];
  if (item.actions.includes('reconcile')) {
    out.push(makeCommand({ id: 'work.reconcile', label: 'Check what happened', url: `${base}/actions`, tokens, successStatuses: [202], ...hold }));
  }
  if (item.actions.includes('release_invoice')) {
    out.push(makeCommand({ id: 'invoice.release', label: 'Release invoice', url: `${base}/actions`, tokens, action: 'release_invoice', successStatuses: [202], ...hold }));
  }
  for (const [action, label] of [['resume', 'Resume'], ['cancel', 'Cancel']] as const) {
    if (item.available_control.includes(action)) out.push(makeCommand({ id: `work.${action}`, label, url: `${base}/control`, tokens, successStatuses: [200], ...hold }));
  }
  if (item.actions.includes('background')) {
    for (const [id, label] of [['pause', 'Pause background work'], ['continue', 'Continue background work']] as const) {
      const command = makeCommand({ id: `work.background.${id}`, label, url: `${base}/background`, tokens, action: null, successStatuses: [202], ...hold });
      // `enabled` is the descriptor's own field, so an input cannot flip it
      out.push({ ...command, body: (inputs) => ({ ...command.body(inputs), enabled: id === 'continue' }) });
    }
  }
  return out;
}

/** F-93: one `work.observe.<job id>` per uncertain effect the tracking read serves, when it says this person may record and gives this
 *  work item's own observations URL; otherwise none (no panel). The body has no key; both tokens are copied as loaded, and a null holds the button. */
export function observeCommands(item: Pick<LiveWorkItem, 'id' | 'revision' | 'case_revision'>, tracking: LiveTracking | null): { effect: Effect; command: CommandDescriptor }[] {
  const url = tracking && tracking.can_record_delivery_observation === true ? sameOriginUrl(tracking.delivery_observation_url, observationUrl(item.id)) : null;
  if (!tracking || !url) return [];
  const hold = item.revision === null || item.case_revision === null ? { disabledReason: NO_VERSION } : {};
  return tracking.uncertain_effects.map((effect) => ({
    effect,
    command: makeCommand({ id: `work.observe.${effect.job_id}`, label: 'Record and continue', url, tokens: { expected_revision: item.revision, case_revision: item.case_revision }, action: null, fixed: { effect }, successStatuses: [201], ...hold }),
  }));
}
