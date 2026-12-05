// Words for the assistant page. The agent hello, ability lines and placeholders are frontend-owned copy (G-SCR05-6; the
// backend should own them). The neutral sentences are not business rules.
import { formatDayTime } from '@/components';

import type { AgentName, ConversationRow } from './types';

export const HOME_ABILITY: Record<AgentName, string> = {
  tola: 'I draft plans, SOWs, status reports and minutes, chase sign-offs, and explain where any project stands.',
  chidi: 'I draft invoices from completed milestones, answer questions about a project’s money, and explain what is holding a payment.',
  zainab: 'I match staff records for payroll, prepare HR summaries and answer HR questions, and I keep private details private.',
};

export const PLACEHOLDER: Record<AgentName, string> = {
  tola: 'Ask Tola to draft a SOW, plan or report, or ask about a project…',
  chidi: 'Ask Chidi to draft an invoice, or ask about a project’s billing…',
  zainab: 'Ask Zainab about staff matching or payroll preparation…',
};

export function hello(agent: AgentName, firstName: string): string {
  if (agent === 'tola') return `Hi ${firstName}, I’m Tola. What should we get moving?`;
  if (agent === 'chidi') return 'Hi, I’m Chidi. What do you need from Finance?';
  return 'Hi, I’m Zainab. How can I help with people and payroll?';
}

export const LIST_NOTE = 'Agents use only records you can see. Everything they create is a draft that goes through the usual review.';
export const CANNOT_NOTE = 'Agents draft, read and explain. They cannot approve, send, pay or change a record.';
export const TEXT_LIMIT = 4000;
export const MAX_SOURCES = 5;
export const MAX_IMAGES = 3;
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
export const NO_AGENTS = 'No agents are available to you.';
export const NO_CONVERSATIONS = 'No conversations yet.';
export const NO_QUESTIONS = 'No questions yet';
export const NOT_FOUND = 'We could not find that conversation.';
export const RESTRICTED = 'You can’t open this conversation.';
export const REFRESH_FAILED = 'Couldn’t refresh. Retrying.';
export const SENDING = 'Sending…';
export const NOT_PROVIDED = 'Not provided';
export const SETUP_MISSING = 'The assistant isn’t set up yet.';
export const SETUP_MISSING_DETAIL = 'Ask an admin to finish setting it up. Your question is still in the box.';
export const SEND_UNSURE = 'We couldn’t confirm it was sent. Check the thread before asking again.';
export const WRITE_UNSURE = 'We couldn’t confirm that this happened. Check the page before trying again.';
export const TOO_MANY = 'Too many questions. Wait a moment.';
export const STILL_WORKING = 'Still working. Reload to check again.';
export const WAIT_FOR_ANSWER = 'Waiting for the current answer before the next question.';
export const IMAGE_UNSURE = 'We couldn’t confirm this uploaded. Add it again.';
export const IMAGE_TOO_BIG = 'Images can be up to 5 MB';
export const IMAGE_LIMIT = 'Up to 3 images';
export const SOURCE_LIMIT = 'Up to 5 sources';
export const TRANSFER_REFUSED = 'You can’t pass this to that assistant.';
export const NEW_REFUSED = 'You can’t use this assistant here.';
export const OPEN_DETAIL = 'Ask about any of your projects. Name a project to look at it closely, or ask across all of them.';

export const tooLong = (length: number) => `Keep it under ${TEXT_LIMIT.toLocaleString('en-GB')} characters (${length.toLocaleString('en-GB')} now).`;
export const imagesAttached = (n: number) => `${n} ${n === 1 ? 'image' : 'images'} attached`;

export const SCOPE_WORDS: Record<ConversationRow['scope'], string> = { project: 'One project', department: 'All your projects' };

const BADGE_WORDS = { working: 'Working', answered: 'Answered', cant: 'Can’t answer' } as const;
export const badgeWords = (state: keyof typeof BADGE_WORDS) => BADGE_WORDS[state];

/** "12 Nov 16:40 WAT" (Africa/Lagos); "Not provided" for a missing or unreadable time, never a blank. */
export function watWords(value: string | null | undefined): string {
  const words = formatDayTime(value);
  return value && words !== 'Unknown' ? `${words} WAT` : NOT_PROVIDED;
}
