// Only the sibling Python runner supplies identities, waits for the worker and checks PostgreSQL.
import { randomUUID } from 'node:crypto';
import { createRequire } from 'node:module';
import { createInterface } from 'node:readline';

const env = process.env;
if (env.RAILWAY_SERVICE_NAME !== 'psl-chat-checks' || env.PGHOST !== '/tmp' ||
    !/^test_chat_browser_[0-9]+(?:_[0-9]+)*$/.test(env.PGDATABASE) || process.cwd() !== '/app' || process.stdin.isTTY) {
  process.exit(2);
}
const { chromium } = createRequire('/app/frontend/package.json')('@playwright/test');
const origin = 'http://127.0.0.1:3213';
const sessions = origin + '/api/v1/session';
const chats = origin + '/api/v1/assistant/conversations';
const input = createInterface({input: process.stdin});
const lines = input[Symbol.asyncIterator]();
const read = async () => JSON.parse((await lines.next()).value);
const signal = event => process.stdout.write(JSON.stringify(event) + '\n');
const checkpoint = async (step, data = {}) => {
  signal({step, ...data});
  return read();
};

let browser, stage = 'startup';
let pageErrors = 0;
function check(condition) {
  if (!condition) throw new Error('Check failed');
}

async function staff(identity, project, role) {
  stage = role + ' sign in';
  const ctx = await browser.newContext({timezoneId:'Africa/Lagos', locale:'en-GB', serviceWorkers:'block'});
  await ctx.route('**/*', route => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  const page = await ctx.newPage();
  page.on('pageerror', () => ++pageErrors);
  page.setDefaultTimeout(30000);
  await page.goto(origin + '/sign-in?next=%2Fassistant%3Fagent%3Dtola');
  check(new URL(page.url()).origin === origin);
  await page.locator('input[name="username"]').fill(identity.username);
  await page.locator('input[name="password"]').fill(identity.password);
  const login = page.waitForResponse(r => r.url() === sessions && r.request().method() === 'POST');
  await page.locator('form button[type="submit"]').click();
  const response = await login;
  check(response.ok());
  const session = await response.json();
  check(session.signed_in && session.csrf_token);
  await page.waitForURL(u => u.origin === origin && u.pathname !== '/sign-in');
  stage = role + ' project conversation';
  const room = randomUUID();
  // The home composer opens a department conversation. Select a project with the
  // standard authenticated endpoint and the CSRF token rotated by staff sign-in.
  const result = await ctx.request.post(chats, {
    maxRedirects: 0, headers: {Origin: origin, 'X-CSRFToken': session.csrf_token},
    data: {agent:'tola', scope:'project', case_id:project, idempotency_key:room},
  });
  check(result.status() === 200);
  const row = await result.json();
  check(row.conversation_id === room && row.scope === 'project' && row.case_id === project && row.agent === 'tola');
  const url = origin + '/assistant/' + room;
  const endpoint = chats + '/' + room + '/messages';
  const editor = page.locator('.as__composer textarea').last();
  await page.goto(url);
  await editor.waitFor();
  const portrait = page.locator('.as__pose img:visible');
  await portrait.waitFor({state:'visible', timeout:10000});
  await portrait.evaluate(async image => { await image.decode(); });
  check((await portrait.getAttribute('src')).startsWith('/agents/tola-'));
  let writes = 0;
  page.on('request', request => {
    if (request.method() === 'POST' && request.url() === endpoint) writes++;
  });
  async function ask(label, question, proposal, kind = 'lines') {
    stage = role + ' ' + label;
    const prior = writes;
    if (proposal) {
      await proposal.getByRole('button', {name:question, exact:true}).click();
      check((await editor.inputValue()) === question && writes === prior);
    } else {
      await editor.fill(question);
    }
    const sent = page.waitForResponse(r => r.url() === endpoint && r.request().method() === 'POST');
    await editor.press('Enter');
    const reply = await sent;
    check(reply.status() === 202);
    const body = reply.request().postDataJSON();
    const {message, message_id} = await reply.json();
    check(body.text === question && !body.open_with && message_id === body.idempotency_key);
    check(message.id === message_id && message.status === 'answered' && message.result?.kind === kind);
    const turn = page.locator('#as-turn-' + message_id);
    await turn.locator('.cmp-chat--agent .as-answer').first().waitFor();
    check(writes === prior + 1);
    return {turn, message};
  }
  return {page, url, ask, close: () => ctx.close()};
}

async function proposal(room, label, text, confirm, title) {
  const {turn, message} = await room.ask(label, text);
  check(message.result.status === 'Check before I proceed' && message.result.suggestions.includes(confirm));
  check((await turn.locator('.cmp-chat--agent').innerText()).includes(title));
  await turn.getByRole('button', {name:confirm, exact:true}).waitFor();
  return turn;
}

async function run() {
  const fixture = await read();
  browser = await chromium.launch({headless:true, args:['--disable-dev-shm-usage','--disable-gpu']});
  const pm = await staff(fixture.pm, fixture.project, 'pm');
  await proposal(pm, 'proposal',
    'Log an issue; title: Empty export; kind: Bug; owner: engineer.one; next action: Reproduce; evidence: requirements; note: Seen in QA; severity: skip',
    'Confirm start', 'Empty export');
  const edit = await proposal(pm, 'edit title', 'Change title to Empty CSV export', 'Confirm start', 'Empty CSV export');
  await checkpoint('edited proposal');
  const started = await pm.ask('start', 'Confirm start', edit);
  const work = started.message.started_work_id;
  check(Number.isSafeInteger(work) && work > 0);
  const path = '/work/' + work;
  const workLink = started.turn.locator('a[href="' + path + '"]');
  await workLink.waitFor();
  await checkpoint('confirmed start', {work});

  stage = 'open native work';
  const detail = pm.page.waitForResponse(r => r.url() === origin + '/api/v1' + path && r.request().method() === 'GET');
  await workLink.click();
  await pm.page.waitForURL(origin + path);
  const native = await detail;
  check(native.ok());
  const item = await native.json();
  check(item.id === work && item.case_id === fixture.project && item.line === 'pmo-issues/v1');
  await pm.page.locator('h1.shell-title:not(#work-unavailable)').first().waitFor();
  await pm.page.goto(pm.url);
  const denial = await pm.ask('owner boundary', 'Acknowledge this issue');
  check(denial.message.result.status === 'On hold' && !denial.message.result.suggestions.includes('Confirm issue update'));
  await pm.close();

  const owner = await staff(fixture.owner, fixture.project, 'owner');
  const confirm = 'Confirm issue update';
  const review = await proposal(owner, 'review', 'Acknowledge issue work #' + work +
    '; note: Investigating; next action: Check the output', confirm, 'Empty CSV export');
  await checkpoint('owner review');
  const saved = await owner.ask('acknowledgement', confirm, review);
  check(saved.message.started_work_id === work);
  let next = await checkpoint('owner acknowledgement');
  if (next.progress) {
    const preview = await proposal(owner, 'progress proposal',
      'Record progress; note: Found the cause; next action: Test the fix', confirm, 'Empty CSV export');
    const updated = await owner.ask('progress confirmation', confirm, preview);
    check(updated.message.started_work_id === work);
    next = await checkpoint('owner progress');
  }
  check(next.verified);
  const final = await owner.ask('verification', 'Check progress');
  check(final.message.started_work_id === work && final.message.result.status === 'Verified');
  check((await final.turn.locator('.cmp-chat--agent').innerText()).includes('QA and PM closure are separate checks'));
  await final.turn.locator('a[href="' + path + '"]').waitFor();
  const assignment = await checkpoint('verified readback');
  const id = assignment.assignment;
  check(Number.isInteger(id) && id > 0);
  const open = 'Open assignment #' + id;
  const denied = await owner.ask('other project', open, null, 'briefing');
  check(!denied.message.answer.includes('Review the export checklist'));
  await owner.close();

  const home = await staff(fixture.owner, assignment.home, 'assigned');
  const say = (label, text, from) => home.ask(label, text, from?.turn, 'briefing');
  const complete = 'Complete assignment #' + id;
  const confirmAction = 'Confirm completion for assignment #' + id;
  const briefing = await say('briefing', 'What do I have left to do?');
  check(briefing.message.result.suggestions.includes(open));
  const list = await say('active assignments', 'Show my assignments');
  check(list.message.answer.includes('Review the export checklist'));
  const action = await say('open', open, list);
  check(action.message.answer.includes('Review the export checklist'));
  await say('propose', complete, action);
  const held = await say('preview', 'Note First draft');
  await say('cancel', 'Cancel', held);
  const again = await say('reopen', open);
  await say('select', complete, again);
  const preview = await say('edited preview', 'Note Verified the export checklist');
  check(preview.message.answer.includes('Verified the export checklist'));
  check((await checkpoint('assignment check')).confirm);
  const completed = await say('confirm', confirmAction, preview);
  check(completed.message.result.status === 'Recorded');
  const recheck = await say('readback', open, completed);
  check(recheck.message.answer.includes('Verified the export checklist'));
  const remaining = await say('remaining assignments', 'Show my assignments');
  check(!remaining.message.answer.includes('Review the export checklist'));
  stage = 'browser cleanup';
  await home.close();
  check(pageErrors === 0);
  signal({step:'assignment complete'});
}

try {
  await run();
} catch {
  // Playwright exceptions may contain form input or private response bodies.
  signal({failed:stage});
  process.exitCode = 1;
} finally {
  input.close();
  await browser?.close();
}
