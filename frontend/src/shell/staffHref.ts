// Navigation metadata is a hint. It can point only to a current staff page.
// File endpoints and POST actions have their own contracts and never pass through here.
export const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const ROOTS = new Set([
  '/overview', '/my-work', '/exceptions', '/notifications', '/verified', '/clients', '/projects', '/assistant',
  '/finance/month-end', '/finance/payments', '/finance/reports', '/finance/reports/assets', '/finance/revenue',
  '/setup', '/setup/templates', '/setup/roles', '/setup/staff', '/setup/delegation', '/setup/rules/finance',
  '/setup/accounting-connection', '/setup/who-does-what', '/setup/your-team',
]);

export const invoiceDocumentHref = (caseId: string, invoiceId: number) =>
  UUID.test(caseId) && Number.isSafeInteger(invoiceId) && invoiceId > 0 ? '/finance/invoices/' + caseId + '/' + invoiceId : undefined;

function current(path: string): boolean {
  if (ROOTS.has(path)) return true;
  if (/^\/work\/[1-9]\d*(?:\/(?:history|decide|outcome|respond))?$/.test(path)) return true;
  if (/^\/setup\/staff\/[1-9]\d*$/.test(path)) return true;
  const project = /^\/projects\/([^/]+)(?:\/(?:delivery|milestones|documents|money|registers|actions|accounts|engineering|payroll|retrospective|documents\/[1-9]\d*|payroll\/reports\/[1-9]\d*|milestones\/complete))?$/.exec(path);
  if (project) return UUID.test(project[1]) || /^P-\d{4}$/.test(project[1]);
  const corrections = /^\/finance\/payroll\/corrections\/([^/]+)$/.exec(path);
  if (corrections) return UUID.test(corrections[1]);
  const payment = /^\/finance\/payments\/([^/]+)\/invoices\/[1-9]\d{0,9}\/(?:record|reminder)$/.exec(path);
  if (payment) return UUID.test(payment[1]);
  const invoice = /^\/finance\/invoices\/([^/]+)\/[1-9]\d*$/.exec(path);
  if (invoice) return UUID.test(invoice[1]);
  const record = /^\/(received-bids|clients|assistant)\/([^/]+)$/.exec(path);
  return !!record && (UUID.test(record[2]) || (record[1] === 'clients' && /^[1-9]\d*$/.test(record[2])));
}

// Previously saved citations and alerts. Map only records with an equivalent
// screen. Missing targets render as text rather than opening an unrelated form.
function replacement(path: string): string | undefined {
  const decision = /^\/work\/([1-9]\d*)\/decision$/.exec(path);
  if (decision) return '/work/' + decision[1] + '/decide';
  const project = /^\/projects\/([^/]+)\/(templates|month-end|journey)$/.exec(path);
  if (project && UUID.test(project[1])) {
    if (project[2] === 'templates') return '/setup/templates';
    if (project[2] === 'month-end') return '/finance/month-end';
    return '/projects/' + project[1];
  }
  const staff = /^\/setup\/([^/]+)\/(?:roles|people\/([1-9]\d*)\/(?:primary-role|team-scope))$/.exec(path);
  if (staff && UUID.test(staff[1])) return staff[2] ? '/setup/staff/' + staff[2] : '/setup/roles';
  const old = /^\/cases\/([^/]+)\/(.+)$/.exec(path);
  if (!old || !UUID.test(old[1])) return;
  const [, id, slug] = old;
  if (slug === 'rfp') return '/received-bids/' + id;
  if (slug === 'policy/delegation') return '/setup/delegation';
  if (slug === 'finance/settlement' || slug === 'settlement') return '/projects/' + id + '/money';
  const document = /^documents\/review\/([1-9]\d*)$/.exec(slug);
  if (document) return '/projects/' + id + '/documents/' + document[1];
  const pay = /^finance\/invoices\/([1-9]\d{0,9})\/payments\/new$/.exec(slug);
  if (pay) return '/finance/payments/' + id + '/invoices/' + pay[1] + '/record';
  const remind = /^finance\/reminders\/([1-9]\d{0,9})$/.exec(slug);
  if (remind) return '/finance/payments/' + id + '/invoices/' + remind[1] + '/reminder';
}

/** Catalogue links can offer a question for review. No free-form URL value is used as a prompt. */
export function processPrompt(agent: string | null, query: Pick<URLSearchParams, 'get' | 'getAll'>): string {
  const code = query.get('process');
  if (!code || agent !== query.get('agent') || query.getAll('process').length !== 1 || query.getAll('agent').length !== 1) return '';
  const supported = agent === 'chidi' ? /^F(?:0[1-9]|[1-3]\d|4[0-5])$/ : agent === 'tola' ? /^P(?:0[1-9]|[1-5]\d|6[0-3])$/ : undefined;
  if (!supported?.test(code)) return '';
  const tracking = query.getAll('track');
  if (tracking.length === 0) return 'Explain ' + code;
  return tracking.length === 1 && tracking[0] === '1' ? 'Track ' + code : '';
}

function validParameter(path: string, name: string, value: string): boolean {
  if (/^\/work\/[1-9]\d*\/(?:decide|respond)$/.test(path)) return name === 'task' && /^[1-9]\d*$/.test(value);
  if (path === '/setup/who-does-what') return name === 'workspace' && UUID.test(value);
  if (path.startsWith('/assistant/')) return name === 'assistant_turn' && UUID.test(value);
  if (path === '/assistant') {
    if (name === 'project') return UUID.test(value);
    return name === 'process' || name === 'track' || (name === 'agent' && /^(?:tola|chidi|zainab)$/.test(value));
  }
  if (path === '/finance/reports/assets') {
    if (name === 'period') return /^\d{4}-(?:0[1-9]|1[0-2])$/.test(value);
    return name === 'case' && UUID.test(value);
  }
  if (path === '/finance/month-end' || path === '/finance/reports') {
    if (name === 'period') return /^\d{4}-(?:0[1-9]|1[0-2])$/.test(value);
    if (path === '/finance/reports') {
      if (name === 'case') return UUID.test(value);
      if (name === 'generate') return /^[a-z][a-z0-9_-]{0,63}$/.test(value);
      if (name === 'prepare') return value === '1';
      if (name === 'report') return /^[1-9]\d*$/.test(value);
    }
  }
  if (path === '/my-work') {
    if (name === 'queue') return /^[a-z-]+$/.test(value);
    if (name === 'line') return /^[a-z0-9-]+\/v[1-9]\d*$/.test(value);
    if (name === 'assign') return UUID.test(value);
  }
  return false;
}

export function staffHref(url: string | null | undefined): string | undefined {
  if (!url?.startsWith('/') || /[\\\s<>]|\/\/|\.\./.test(url)) return;
  const parts = /^([^?#]+)(?:\?([^#]+))?(?:#([\w.-]+))?$/.exec(url);
  if (!parts) return;
  const path = parts[1].replace(/\/$/, '');
  const process = /^\/factory\/processes\/([PF]\d\d)\/(source|track)$/.exec(path);
  if (process) {
    if (parts[2] || parts[3]) return;
    const agent = process[1][0] === 'F' ? 'chidi' : 'tola';
    const query = new URLSearchParams({ agent, process: process[1] });
    if (process[2] === 'track') query.set('track', '1');
    return processPrompt(agent, query) ? '/assistant?' + query.toString() : undefined;
  }
  const target = current(path) ? path : replacement(path);
  if (!target) return;
  const query = new URLSearchParams(parts[2]);
  if (target === '/finance/reports/assets' && (!query.has('case') || !query.has('period'))) return;
  for (const [key, value] of query) {
    if (query.getAll(key).length !== 1 || !validParameter(target, key, value)) return;
  }
  if (query.has('process') || query.has('track')) {
    if (target !== '/assistant' || query.has('project') || !processPrompt(query.get('agent'), query)) return;
  }
  const search = query.toString();
  return target + (search ? '?' + search : '') + (parts[3] && path === target ? '#' + parts[3] : '');
}
