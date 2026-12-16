// Run with the frontend Playwright installation. Input credentials are read from a private pipe.
// Browser exercise only. No staff setup, invoice, project edit, decision, mail or publication.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { join } from 'node:path';
import { strict as assert } from 'node:assert';

const { chromium } = createRequire(join(process.cwd(), 'frontend', 'package.json'))('playwright');
const args = JSON.parse(readFileSync(0, 'utf8'));
const agent = args.agent;
const live = args.live === true;
const mode = args.mode || 'full';
if (mode === 'demo' && (!live || agent !== 'chidi')) throw Error('The short rehearsal requires live Finance.');
const running = (...names) => mode === 'full' || names.includes(mode);
const origin = live ? 'https://psl-factory.up.railway.app' : 'http://127.0.0.1:8981';
const small = args.phone === true;
const base = origin + '/assistant?agent=' + agent;
if (!['tola', 'chidi'].includes(agent) || !args.username || !args.password) throw Error('Missing test identity.');
// A fixed, synthetic WAV (generated on the private Railway test service) is the only
// microphone this test can use. There is no path to a real user's input device.
const audio = args.voice === true;
const flags = ['--disable-dev-shm-usage','--disable-gpu','--disable-software-rasterizer'];
if(audio) flags.push('--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
  '--use-file-for-fake-audio-capture=/tmp/psl-chat-voice.wav');
const browser = await chromium.launch({headless:true, args:flags});
const context = await browser.newContext({
  timezoneId: 'Africa/Lagos', locale: 'en-GB', acceptDownloads: true,
  viewport: small ? {width: 390, height: 844} : {width: 1440, height: 980},
});
await context.grantPermissions(['clipboard-read', 'clipboard-write'], {origin});
const page = await context.newPage();
page.setDefaultTimeout(35000);
let current = 'login', signedIn = false, polls = 0, appErrors = 0, latest, duringVoice = false;
const voiceRequests = [];
let openPosts = 0, turnPosts = 0, openedId = '';
page.on('request', r => {
  const url = new URL(r.url());
  if (r.method() === 'POST' && url.origin === origin) {
    if (url.pathname === '/api/v1/assistant/conversations') openPosts++;
    if (url.pathname.endsWith('/messages')) turnPosts++;
  }
  if(duringVoice && (r.method() !== 'GET' || ![origin, 'null'].includes(url.origin))) {
    voiceRequests.push(r.method());
  }
});
const output = (label, info) => console.log(JSON.stringify({agent, step: label, ...info}));
page.on('pageerror', () => ++appErrors);
page.on('response', async response => {
  const path = new URL(response.url()).pathname;
  if (response.status() >= 400 && path.startsWith('/api/')) {
    output('http', {family: path.split('/').slice(1,4).join('/'), status:response.status()});
  }
  if (/^\/api\/v1\/assistant\/turns\/[\da-f-]+$/.test(path)) {
    polls++;
    try {latest = await response.json();} catch {}
  }
});
const date = new Intl.DateTimeFormat('en-GB', {timeZone:'Africa/Lagos',month:'long',year:'numeric'});
const monthParts = new Intl.DateTimeFormat('en-GB', {timeZone:'Africa/Lagos',month:'numeric',year:'numeric'}).formatToParts(new Date());
const part = key => Number(monthParts.find(p=>p.type===key).value);
const monthsBack = n => date.format(new Date(Date.UTC(part('year'),part('month')-1-n,15)));
const lastMonth = monthsBack(1);
async function screen(label) {
  if (label === 'home' || (label === 'briefing' && !small)) {
    const portrait = page.locator(small ? '.as__idle:visible' : '.as__pose img:visible');
    await portrait.waitFor({state:'visible', timeout:10000});
    await portrait.evaluate(async image => { await image.decode(); });
    assert((await portrait.getAttribute('src')).startsWith('/agents/' + agent + '-'));
  }
  if (live) return;
  await page.screenshot({path:'/tmp/qa-' + agent + '-' + (small?'phone-':'') + label + '.png', animations:'disabled'});
}
const input = page.locator('.as__composer textarea.cmp-composer__input, .as__composer textarea').last();
const message = page.locator('.as-turn .cmp-chat--agent').last();
async function ask(id, text, pattern, kind) {
  current = id;
  latest = undefined;
  polls = 0;
  const matching = page.locator('.as-turn').filter({has:page.locator('.cmp-chat--person').filter({hasText:text})});
  const before = await matching.count();
  await input.fill(text);
  const start = performance.now();
  const request = page.waitForResponse(r=>r.url().endsWith('/messages') && r.request().method()==='POST');
  await input.press('Enter');
  const response = await request;
  const sent = performance.now();
  assert(response.status()===202, 'turn refused');
  const payload = await response.json();
  if (id === 'priorities') {
    assert.equal(openPosts, 0, 'opening chat used a separate request');
    assert.equal(turnPosts, 1, 'first send was submitted more than once');
    assert(payload.conversation?.conversation_id && payload.message_id, 'missing opening receipt');
    openedId = payload.conversation.conversation_id;
    assert.equal(payload.conversation.agent,agent);
    assert.equal(new URL(response.url()).pathname,'/api/v1/assistant/conversations/'+openedId+'/messages');
    output('first send', {openPosts, turnPosts});
  }
  const posted = payload.message;
  const turn = matching.nth(before);
  await turn.locator('.as-answer, .cmp-chat__cannot').first().waitFor({state:'visible', timeout:110000});
  const answer = await turn.locator('.cmp-chat--agent').innerText();
  const reply = posted?.status === 'answered' ? posted : latest;
  const result = reply?.result;
  const timing = reply?.finished_at ? {
    serverMs: Date.parse(reply.finished_at) - Date.parse(reply.at),
    queueMs: reply.started_at ? Date.parse(reply.started_at) - Date.parse(reply.at) : 0,
  } : {};
  const matched = (!kind || result?.kind===kind) && (!pattern || pattern.test(answer));
  const mixed = !!result?.status?.includes('Partly cached');
  if (mixed) {
    assert.match(answer, /I reused \d+ of \d+ readings/);
    assert.match(answer, /Oldest reading/);
  }
  const layout = await page.evaluate(() => ({
    overflow:document.documentElement.scrollWidth>window.innerWidth+1,
    reachable:!!document.querySelector('.cmp-composer__send') &&
      document.querySelector('.cmp-composer__send').getBoundingClientRect().bottom <= window.innerHeight+2,
  }));
  output(id, {acceptedMs: Math.round(sent-start), visibleMs: Math.round(performance.now()-start), ...timing,
    status: reply?.status, kind:result?.kind, metrics:result?.metrics.length, cached:!!result?.status?.includes('Cached'), mixed,
    choices:result?.suggestions.length, links:result?.links.length, size:answer.length, polls, matched, ...layout});
  if(!matched && !live) console.log(answer.slice(0,510));
  assert(matched, 'unexpected answer');
  assert(!layout.overflow, 'viewport overflow');
  assert(layout.reachable, 'composer out of reach');
  return {answer, reply};
}
// Exercise only this disposable browser context. Sign out the test user
// from a second tab, then make the hidden tab recheck its real session.
async function logoutSession() {
  const token=await fetch('/api/v1/session').then(r=>r.json());
  const csrf=token.csrf_token||token.csrf;
  if(!csrf) return false;
  const response=await fetch('/api/v1/session/logout',{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf},body:'{}'});
  return response.ok;
}

async function privateTabCheck() {
  current='tab resume';
  const sent=turnPosts;
  const draft='Keep this unsent while the tab is away.';
  await input.fill(draft);
  const before = await page.locator('.as-turn').count();
  assert(before>0 && openedId);
  // Headless Chromium does not change document visibility on tab focus.
  const resume=()=>page.evaluate(()=>{document.dispatchEvent(new Event('visibilitychange'));});
  const response=(path)=>page.waitForResponse(r=>new URL(r.url()).pathname===path && r.request().method()==='GET');
  const [me, detail, history]=await Promise.all([
    response('/api/v1/me'),response('/api/v1/assistant/conversations/'+openedId),
    response('/api/v1/assistant/conversations'),resume(),
  ]);
  assert(me.ok() && detail.ok() && history.ok());
  assert(/^[0-9a-f]{64}$/.test((await me.json()).viewer_scope));
  await input.waitFor({state:'visible'});
  assert.equal(await input.inputValue(), draft);
  assert.equal(await page.locator('.as-turn').count(), Math.min(sent,30));
  assert.equal(turnPosts,sent);
  output(current,{sameDraft:true,checkedHistory:true,checkedThread:true});
  current='other tab sign-out';
  const other=await context.newPage();
  await other.goto(origin+'/legal/privacy',{waitUntil:'domcontentloaded'});
  assert.equal(new URL(other.url()).origin,origin);
  assert(await other.evaluate(logoutSession));
  signedIn=false;
  const [check]=await Promise.all([response('/api/v1/me'),resume()]);
  assert.equal(check.status(),401);
  await page.getByRole('link',{name:'Sign in',exact:true}).first().waitFor();
  assert.equal(await page.locator('.as-turn, .as-entry, .as__composer').count(),0);
  assert.equal(turnPosts,sent);
  await other.close();
  output(current,{privateRows:0,additionalMessages:0});
  output('logout',{ok:true});
}

async function organizeThisTest() {
  // Only the fresh conversation opened by this run may be renamed or archived.
  assert(/^[a-f0-9-]{36}$/.test(openedId));
  assert.equal(new URL(page.url()).pathname, '/assistant/'+openedId);
  current = 'personal history';
  if (small) {
    await page.goto(origin+'/assistant?agent='+agent);
    await page.getByRole('button',{name:/earlier|History/i}).first().click();
    await page.getByRole('dialog',{name:'Earlier conversations'}).waitFor();
  }
  const entry = page.locator('.as-entry[data-conversation="'+openedId+'"]');
  const action = async (label, expected) => {
    current = 'history '+label.toLowerCase();
    await entry.locator('button[aria-haspopup=menu]').click();
    const response = page.waitForResponse(r=>r.url()===origin+'/api/v1/assistant/conversations/'+openedId+'/organize'
      && r.request().method()==='POST');
    await page.getByRole('menuitem',{name:label,exact:true}).click();
    if (label==='Rename') {
      const dialog = page.getByRole('dialog',{name:'Rename conversation'});
      await dialog.getByRole('textbox',{name:'Conversation name'}).fill(expected.custom_title);
      await dialog.getByRole('button',{name:'Save name'}).click();
    }
    const saved = await response;
    assert.equal(saved.status(),200);
    const row = await saved.json();
    assert.equal(row.conversation_id,openedId);
    for(const [field,value] of Object.entries(expected)) assert.equal(row[field],value);
    if(label==='Archive'||label==='Restore') await entry.waitFor({state:'hidden'});
    output(current, {ok:true});
  };
  if(!small && mode==='full') {
    const name = 'Finance rehearsal · '+lastMonth;
    await action('Rename', {custom_title:name});
    await entry.getByText(name,{exact:true}).waitFor();
    await action('Pin', {pinned:true});
    await entry.getByText('Pinned',{exact:true}).waitFor();
    await action('Archive', {archived:true,pinned:false});
    await page.getByRole('radio',{name:'Archived',exact:true}).click();
    await entry.getByText(name,{exact:true}).waitFor();
    await action('Restore', {archived:false});
    await page.getByRole('radio',{name:'Recent',exact:true}).click();
  }
  await action('Archive',{archived:true,pinned:false});
}

async function dictate(reopen=false) {
  current='voice setup';
  const button = name => page.getByRole('button',{name,exact:true});
  await input.fill('Please check. ');
  const start=performance.now();
  if (!reopen) {
    await button('Set up dictation').click();
    await button('Download English speech pack (about 46 MB)').click();
  }
  await button('Dictate message').waitFor({timeout:105000});
  await button('Dictate message').click();
  await page.getByText(/Listening on this device/).first().waitFor({timeout:15000});
  const listening=performance.now();
  duringVoice=true;
  current=reopen?'voice re-use':'voice capture';
  await screen('voice');
  assert(await input.getAttribute('readonly')!==null, 'microphone must not submit a draft');
  await page.waitForTimeout(5550);
  await button('Stop dictation').click();
  await page.waitForFunction(()=>!document.querySelector('.as__composer textarea')?.readOnly);
  duringVoice=false;
  const heard=await input.inputValue();
  const extra=heard.slice('Please check.'.length).trim();
  if(!live) console.log('Synthetic recognition',extra.slice(0,85));
  const recognized=/(what|have|today|left|review|report|please|finance)/i.test(extra);
  output(current,{setupMs:Math.round(listening-start),editable:await input.isEditable(),added:extra.length,
    retained:heard.startsWith('Please check.'),recognized,unwantedRequests:voiceRequests.length});
  assert.equal(voiceRequests.length,0);
  assert(heard.startsWith('Please check.') && extra.length>4 && recognized, 'voice transcript');
  assert(await input.isEditable());
  assert.equal(await page.locator('.as-turn').count(),reopen?1:0);
  await input.fill('');
}
async function copy() {
  current = 'copy';
  await message.locator('.as-copy').first().click();
  await message.getByText('Copied', {exact:true}).first().waitFor();
  const length = await page.evaluate(async() => (await navigator.clipboard.readText()).length);
  assert(length>20);
  output(current, {copied:true, size:length});
}
async function download(expectBooks, report, balances=false, overdue=false, template=false) {
  current = template ? 'template workbook' : report ? 'report workbook' : 'accounting workbook';
  const ready = page.waitForEvent('download');
  await message.getByRole('button',{name:/download/i}).first().click();
  const file = await ready;
  assert(/\.xlsx$/i.test(file.suggestedFilename()));
  const verified = spawnSync('python', ['-c', [
    'from zipfile import ZipFile',
    'from xml.etree.ElementTree import fromstring',
    'import sys,json',
    'z=ZipFile(sys.argv[1]);assert z.testzip() is None',
    'tabs=[s.attrib["name"] for s in fromstring(z.read("xl/workbook.xml")).findall(".//{*}sheet")]',
    'assert not any("externalLinks/" in n or "vbaProject" in n for n in z.namelist())',
    'assert not any(fromstring(z.read(n)).findall(".//{*}f") for n in z.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))',
    'info=dict(sheets=len(tabs),quickbooks=any(x.startswith("QuickBooks") for x in tabs),income="Income statement" in tabs)',
    'info.update(statements=sum(n in tabs for n in ("QuickBooks P&L", "QuickBooks balance sheet", "QuickBooks cash flow")))',
    'def sheet(name):',
    '    return fromstring(z.read("xl/worksheets/sheet%d.xml" % (tabs.index(name)+1)))',
    'if "Template check" in tabs:',
    '    assert "Account matches" in tabs and "Monthly checks" in tabs',
    '    overview=sheet("Template check").findall(".//{*}row")',
    '    assert "Private" in "".join(overview[0].itertext()) and "Unapproved" in "".join(overview[0].itertext())',
    '    def at(r,key): return next(("".join(c.itertext()) for c in r if c.attrib.get("r","").startswith(key)), "")',
    '    def items(tab): return [r for r in sheet(tab).findall(".//{*}row") if int(r.attrib["r"])>=5]',
    '    accounts=items("Account matches")',
    '    matched=sum(bool(at(r,"G")) for r in accounts)',
    '    assert at(overview[4],"B")==f"{matched} of {len(accounts)}"',
    '    info.update(private=True, rows=len(accounts), matched=matched)',
    '    if "Posted sales" in tabs:',
    '        rows=items("Posted sales")',
    '        assert at(overview[4],"C")==str(len(rows))',
    '        assert all(at(r,"C") and at(r,"D") and at(r,"F") and at(r,"G") and at(r,"H") for r in rows)',
    '        info.update(sales=len(rows))',
    'if "Draft and coverage" in tabs:',
    '    title=" ".join(sheet("Draft and coverage").find(".//{*}row").itertext())',
    '    assert "Private" in title and "Unapproved" in title',
    '    assert "Incomplete working draft" in title or "Input checklist" in title',
    '    checks=sheet("Inputs and checks")',
    '    info.update(private=True, gaps=sum("Unknown" in " ".join(r.itertext()) for r in checks.findall(".//{*}row")))',
    '    missing=[r for r in checks.findall(".//{*}row") if any("Unknown" in "".join(c.itertext()) and c.attrib.get("r","").startswith("E") for c in r)]',
    '    assert all(all(c.find("{*}v") is None for c in row if c.attrib.get("r","").startswith("E")) for row in missing)',
    '    info.update(unknownCounts=len(missing))',
    'if "Ledger accounts" in tabs:',
    '    page=tabs.index("Ledger accounts")+1',
    '    ledger=fromstring(z.read(f"xl/worksheets/sheet{page}.xml"))',
    '    rows=[row for row in ledger.findall(".//{*}row") if int(row.attrib.get("r"))>4]',
    '    info.update(entries=len(rows), linked=sum(any(c.attrib.get("r","").startswith("A") and any(c.itertext()) for c in row) for row in rows))',
    'if "Balance check" in tabs:',
    '    from decimal import Decimal',
    '    grid=sheet("Balance check")',
    '    assert "Matches" in "".join(grid.findall(".//{*}row")[1].itertext())',
    '    rows=[r for r in grid.findall(".//{*}row") if int(r.attrib["r"])>=5]',
    '    assert len(rows)>=2',
    '    def values(row):return [Decimal(e.find("{*}v").text) for e in row if e.attrib["r"][0] in "BCDEFG"]',
    '    for row in rows:',
    '        count,pos,neg,net,reported,delta=values(row)',
    '        assert count>0 and pos>=0 and neg<=0 and pos+neg==net==reported and delta==0',
    '    assert [sum(c) for c in zip(*[values(row) for row in rows[:-1]])]==values(rows[-1])',
    '    info.update(balanceCheck=True,names=len(rows)-1,openLines=int(values(rows[-1])[0]))',
    'if "Overdue by name" in tabs:',
    '    grid=sheet("Overdue by name")',
    '    assert "91+ days" in "".join(grid.findall(".//{*}row")[3].itertext())',
    '    rows=[r for r in grid.findall(".//{*}row") if int(r.attrib["r"])>=5]',
    '    assert len(rows)==info["names"]',
    '    info.update(overdueNames=len(rows))',
    'print(json.dumps(info))',
  ].join('\n'), await file.path()], {encoding:'utf8'});
  await file.delete();
  assert(verified.status===0, 'download validation');
  const info=JSON.parse(verified.stdout);
  output(current, info);
  assert(!expectBooks || info.quickbooks);
  if (template) {
    assert(info.private && info.rows && info.matched && info.matched<=info.rows);
    assert(info.sales>0, 'no mapped sales schedule returned');
    return info;
  }
  if (balances) assert(info.balanceCheck, 'expected matched summary and signed open amounts');
  if (overdue) assert(info.overdueNames>0,'expected name-level ageing worksheet');
  assert(!report || (info.income && info.private));
  if(live && report && expectBooks) {
    assert(info.entries>0 && info.linked>0 && info.linked<=info.entries, 'expected verified ledger details');
    assert.equal(info.statements,3,'expected three source statements');
  }
}
try {
  await page.goto(origin+'/sign-in?next='+encodeURIComponent('/assistant?agent='+agent));
  if (new URL(page.url()).origin!==origin) throw Error('Unexpected login origin.');
  await page.locator('input[name="username"]').fill(args.username);
  await page.locator('input[name="password"]').fill(args.password);
  if (new URL(page.url()).origin!==origin) throw Error('Unexpected login origin.');
  const login=page.waitForResponse(r=>r.url().endsWith('/api/v1/session') && r.request().method()==='POST');
  await page.locator('form button[type="submit"]').click();
  const accepted=await login;
  if(!accepted.ok()) throw Error('Sign-in was refused.');
  signedIn=true;
  await page.waitForURL(url=>url.pathname!=='/sign-in', {timeout:20000});
  if (!page.url().startsWith(base)) await page.goto(base);
  current = 'assistant home';
  await input.waitFor();
  assert((await input.getAttribute('placeholder')).toLowerCase().includes(agent));
  await page.locator('.cmp-composer__mic').waitFor();
  const voice=await page.locator('.cmp-composer__mic').getAttribute('aria-label');
  output(current, {signedIn:true, viewport:small?'phone':'desktop', prompts:await page.locator('.as-starter').count(),voice});
  await screen('home');
  if (live && agent === 'chidi' && mode === 'full') {
    current='session contract';
    const response=await context.request.get(origin+'/api/v1/openapi.json');
    assert.equal(response.status(),200);
    const { info, paths }=await response.json();
    for (const name of ['/api/v1/work/{work_id}/invoice-stations/refresh',
      '/api/v1/projects/{case_id}/assistant/shared-bids/{bid_id}/releases/{sharing_id}',
      '/api/v1/assistant/conversations/{conversation_id}/organize',
      '/api/v1/assistant/conversations/{conversation_id}/messages']) assert(Object.hasOwn(paths,name));
    output(current,{version:info.version,paths:Object.keys(paths).length});
  }
  if (audio) await dictate();
  const priority=await ask('priorities','What do I have left to do?',/checked|briefing/i,'briefing');
  assert(priority.reply.result.metrics.length>=2);
  output('priority coverage',{complete:priority.reply.result.status==='Checked'});
  if (live) assert.equal(priority.reply.result.status, 'Checked', 'priorities missing one or more sources');
  await screen('briefing');
  if(audio) await dictate(true);
  if(live && running('natural')){
    for(const [label, question, heading] of [
      ['assigned to me', 'Show my assignments', 'Your assignments'],
      ['team assignments', 'Show team assignments', 'Team assignments'],
    ]) {
      const list=await ask(label,question,/assignment/i,'briefing');
      assert(!list.reply.started_work_id);
      assert.equal(list.reply.result.title,heading);
    }
    const projects=await ask('project overview','Show me our projects',/project/i,'briefing');
    assert.equal(projects.reply.result.title,'Project overview');
    assert.equal(projects.reply.result.links.length, Math.min(Number(projects.reply.result.metrics[0].value),6));
    assert(projects.reply.result.links.every(l=>/^\/projects\/[a-f0-9-]{36}$/.test(l.url)));
    if(projects.reply.result.suggestions.includes('Next projects')){
      const next=await ask('more projects','Next projects',/projects 7/i,'briefing');
      assert(!next.reply.started_work_id && next.reply.result.suggestions.includes('Previous projects'));
      assert(!next.reply.result.links.some(l=>projects.reply.result.links.some(first=>first.url===l.url)));
    }
  }
  if(agent==='chidi'){
    if (live && mode === 'dialogue') {
      const questions = [
        ['arithmetic', 'For a fictional workshop divide 9876.42 equally among three tables. Show the arithmetic.', /3,?292\.14/],
        ['analogy', 'In one sentence compare those tables to three branches of a tree. Retain the amount.', /3,?292\.14/],
        ['investigate', 'Why did our profit change last month?', /profit|income|loss|result/i],
        ['margin', 'What was our net margin?', /margin|revenue|income/i],
        ['cash', 'If we made a profit where did the cash go? Explain in ordinary words.', /cash|bank/i],
        ['simplify', 'Can you explain that to a first time founder in two short sentences?', /money|cash|income|profit|bank|paid|cost/i],
        ['pack', 'Prepare the month-end pack for ' + lastMonth, /month-end pack/i],
        ['pack status', 'Check pack status', /forecast/i],
      ];
      for(const [id, prompt, expected] of questions) {
        const row = await ask(id, prompt, expected);
        assert(!row.reply.started_work_id && row.reply.result.status !== 'Interrupted');
        if (id === 'arithmetic') assert(row.reply.result.metrics.some(m => m.label === 'Calculation'));
        if (id === 'investigate') assert(row.reply.result.comparison?.rows.length);
        if (id === 'pack') assert(row.reply.result.suggestions.includes('Check pack status'));
      }
    }
    if (mode === 'demo') {
      // Run on a previously checked, incomplete reporting month. Never confirm a saved report.
      await ask('choose report', 'Can you generate a report for me?', /which report/i, 'reports');
      await ask('choose period', 'Management accounts', /which period/i, 'reports');
      const inputs = await ask('last month', 'Last month', /missing|checklist|not supplied|inputs|gaps/i, 'reports');
      assert(inputs.answer.includes(lastMonth) && /QuickBooks/i.test(inputs.answer));
      assert(['Inputs needed', 'Waiting for records'].includes(inputs.reply.result.status));
      assert(!inputs.reply.started_work_id);
      const match = await ask('template match', 'Match QuickBooks to the template',
        /matched|available ledger|verify/i, 'reports');
      assert.equal(match.reply.result.status, 'Private analysis');
      assert.equal(match.reply.result.title, 'Template check · ' + lastMonth);
      assert(!match.reply.started_work_id);
      const comparison = await download(false, false, false, false, true);
      const metrics = Object.fromEntries(match.reply.result.metrics.map(m => [m.label, m.value.replaceAll(',', '')]));
      assert.equal(metrics['Template matches'], comparison.matched + ' of ' + comparison.rows);
      output('template coverage', {
        matchedRows: comparison.matched, ledgerRows: comparison.rows, sales: comparison.sales,
      });
      const draft = await ask('private draft', 'Go ahead anyway', /checklist|incomplete/i, 'reports');
      assert(!draft.reply.started_work_id && draft.reply.result.status === 'Incomplete draft');
      output('preview delivery', {immediate: !draft.reply.started_at, dated: /Cached reading/i.test(draft.answer)});
      await copy();
      await download(true, true);
    }
    if(live && running('finance')) {
      for(const [id, question, expected, title] of [
        ['late PSL', "What’s overdue?", /PSL payment records/i, 'Overdue invoices'],
        ['follow up', 'Who should we chase first?', /PSL payment records/i, 'Suggested payment follow-ups'],
        ['client payment question', 'What did a client pay this month?', /which client/i, 'Payment history'],
        ['milestones ready', 'Which milestones are ready to invoice?', /signed|billing/i, 'Milestone billing'],
        ['billing ready', 'What can we invoice now?', /signed|billing/i, 'Invoice readiness'],
      ]) {
        const item = await ask(id, question, expected, 'briefing');
        assert.equal(item.reply.result.title,title);
        assert(!item.reply.started_work_id);
      }
      const books = await ask('ledger ageing','Which customers are overdue?',/past due/i,'books');
      assert(books.reply.result.metrics.length>=3 && !books.reply.started_work_id);
      for(const [id, question, expected] of [
        ['references awaiting review','What ledger references are waiting for me?',/reference|ledger|work/i],
        ['unmapped accounts','Which accounts aren’t mapped?',/account|work|mapping|source/i],
      ]){
        const reading=await ask(id,question,expected,'lines');
        assert(!reading.reply.started_work_id);
      }
    }
    if(live && running('files')){
      const inventory=await ask('inventory','Refresh QuickBooks inventory',/record types|chart has/i,'books');
      assert(!/Partial|Unavailable/i.test(inventory.reply.result.status), 'inventory incomplete');
      assert(/active accounts/i.test(inventory.answer) && inventory.reply.result.metrics.length===4);
      assert(/26 QuickBooks record types/i.test(inventory.answer));
      output('inventory coverage',{complete:true,types:26});
      const cached=await ask('inventory cached','What can you see in QuickBooks?',/record types|chart has/i,'books');
      assert.match(cached.reply.result.status,/Cached/);
      assert(!/Partial|Unavailable/i.test(cached.reply.result.status));
      assert.deepEqual(cached.reply.result.metrics,inventory.reply.result.metrics);
      assert.equal(polls,0, 'complete cached inventory waited for a worker');
      await ask('files','Show QuickBooks files',/attachment|file details/i,'books');
      const files=await ask('inspect files','Inspect QuickBooks files',/readable content/i,'books');
      assert(files.reply.result.metrics.some(m=>m.label==='Readable files' && !m.value.startsWith('0 of')));
      output('attachment coverage',{selected:files.reply.result.metrics[0].value});
    }
    if(live && running('insights','speed','spot')) {
      // Prime all seven inputs together. An older reading from another thread may expire between questions.
      const summary=await ask('previous month','Refresh my QuickBooks summary for last month',/income|expenses/i,'books');
      assert(!/cached/i.test(summary.reply.result.status), 'explicit refresh reused a reading');
      assert(summary.answer.includes(lastMonth));
      assert(summary.reply.result.metrics.length>=2);
      await ask('insights','What stands out in these numbers?',/what i.d check next/i,'books');
      if(running('insights')) await download(true,false);
      const comparison=await ask('comparison','Compare with the previous month',/compared with/i,'books');
      assert(comparison.reply.result.comparison.rows.length>0);
      current='comparison view';
      await message.getByRole('button',{name:'Show as table'}).click();
      const table=message.getByRole('table',{name:'Comparison values'});
      assert.equal(await table.getByRole('columnheader').count(),4);
      assert((await table.innerText()).includes(lastMonth));
      await message.getByRole('button',{name:'Show bars'}).click();
      assert.equal(await message.locator('.as-measure').count(),comparison.reply.result.comparison.rows.length*2);
      output(current,{matched:true,pairs:comparison.reply.result.comparison.rows.length});
      if (running('insights')) {
        const earlier=await ask('previous follow-up','And the month before?',/income|expenses|no report rows/i,'books');
        assert(earlier.answer.includes(monthsBack(2)));
        const year=await ask('prior year follow-up','Same month last year',/QuickBooks/i,'books');
        assert(year.answer.includes(monthsBack(14)));
        await ask('fiscal clarification','Show QuickBooks cash flow for the last fiscal quarter',/which dates/i,'books');
        const range=await ask('calendar quarter','Last calendar quarter',/calendar quarter/i,'books');
        assert(range.answer.includes('QuickBooks'));
        const journals=await ask('two transaction counts',
          'Compare QuickBooks journal entries for '+lastMonth+' and '+monthsBack(2),
          /numbers of transactions by date/i,'books');
        const counts=journals.reply.result.comparison;
        assert(counts.current===lastMonth && counts.previous===monthsBack(2));
        assert.equal(counts.rows[0].label,'Journal entries');
        assert(/^\d[\d,]*$/.test(counts.rows[0].current) && /^\d[\d,]*$/.test(counts.rows[0].previous));
      }
      const now=await ask('current','How are we doing in QuickBooks this month?',/income|expenses/i,'books');
      assert(now.reply.result.metrics.length>=2);
      await ask('aging','Who owes us in QuickBooks?',/open balances by customer/i,'books');
      if (running('insights')) {
        const net = await ask('customer offsets','Show entries and offsets',/net open balance/i,'books');
        assert(net.answer.includes('ageing summary') && net.reply.result.metrics.some(m=>m.label==='Names matched'));
        await download(true,false,true);
      }
      await ask('payables','Who do we owe?',/open balances by supplier/i,'books');
      if (running('insights')) {
        await ask('supplier entry check','Do the open entries add up?',/net open balance/i,'books');
        await download(true,false,true);
      }
      await ask('expenses','Show my biggest expenses in QuickBooks for last month',/expenses/i,'books');
      const repeat=await ask('cache','Summarise QuickBooks for last month',/income|expenses/i,'books');
      assert(repeat.reply.result.status.includes('Cached'), 'cache did not hit');
      assert.deepEqual(repeat.reply.result.metrics,summary.reply.result.metrics);
      assert.equal(polls,0, 'complete cached summary waited for a worker');
      if (live && mode === 'full') {
        const brief = await ask('leadership briefing','What should I tell the CEO?',/provisional/i,'reports');
        assert(!brief.reply.started_work_id);
        assert(brief.answer.includes(lastMonth) && /QuickBooks/i.test(brief.answer));
        assert(/inputs? still need|check/.test(brief.answer));
        const shorter = await ask('talking points','Give me the short version',/provisional/i,'reports');
        assert.equal(polls,0);
        assert(shorter.answer.includes(lastMonth) && shorter.answer.length < brief.answer.length);
      }
    }
    if(live && running('natural')){
      const openInvoices=await ask('unpaid invoices','Any unpaid invoices?',/PSL payment records/i,'briefing');
      assert.equal(openInvoices.reply.result.title,'Unpaid invoices');
      assert(!openInvoices.reply.started_work_id);
      const recent=await ask('posting dates','How up to date is QuickBooks?',/bank feed/i,'books');
      assert.equal(recent.reply.result.title,'Latest transaction dates');
      assert(!/Partial|Unavailable/.test(recent.reply.result.status));
      const cash=await ask('cash position','How much cash do we have right now?',/closing cash|bank balance/i,'books');
      assert(/restrictions|can’t confirm/i.test(cash.answer));
      const result=await ask('profitability','Were we profitable last month?',/net income|a profit of|a loss of/i,'books');
      assert(result.answer.includes(lastMonth));
      const late=await ask('overdue customers','Which customers are overdue this month?',/past due/i,'books');
      assert(late.reply.result.metrics.length>=3);
      const oldest=await ask('oldest balances','Who is over 90 days late?',/91\+ days past due/i,'books');
      assert(!oldest.reply.started_work_id);
      await download(true,false,true,true);
      const supplier=await ask('late suppliers','Which suppliers are over 90 days late?',/91\+ days past due/i,'books');
      assert(supplier.reply.result.title.includes('supplier'));
      await download(true,false,true,true);
    }
    if(running('reports','spot')){
      await ask('report choices','Can you generate a report for me?',/which report/i,'reports');
      await ask('period','Management accounts',/which period/i,'reports');
      const inputs=await ask('check inputs','Last month',/missing|checklist|not supplied|inputs|gaps/i,'reports');
      assert(inputs.answer.includes(lastMonth));
      if(live) assert(/QuickBooks/i.test(inputs.answer));
      await screen('preflight');
      assert(['Inputs needed','Waiting for records'].includes(inputs.reply.result.status));
      assert(inputs.reply.result.suggestions.some(s=>/incomplete draft|checklist anyway/i.test(s)));
      if (live) {
        const guide=await ask('source guide','Where do I get the missing inputs?',/Where to get the inputs|records|ledger reading/i,'reports');
        assert.equal(guide.reply.result.title, 'Where to get the inputs');
        assert.equal(guide.reply.result.status, 'Inputs needed');
        assert(!guide.reply.started_work_id && guide.reply.result.suggestions.some(s=>/incomplete draft/i.test(s)));
      }
      const draft=await ask('draft','Go ahead anyway',/checklist|incomplete/i,'reports');
      assert(['Incomplete draft','Checklist only'].includes(draft.reply.result.status));
      assert(!draft.reply.started_work_id);
      await screen('draft');
      await copy();
      await download(live,true);
      if(live) {
        await ask('ledger follow-up','Which account is missing a number?',/no linked number|every returned trial balance/i,'reports');
        await ask('explain report','Explain the profit',/income|profit|loss/i,'reports');
        await ask('interim report','Check management accounts as of today',/through|interim|month|inputs/i,'reports');
        const dated=await ask('earlier cutoff','Check management accounts as of 15 '+lastMonth,/through|cutoff|interim/i,'reports');
        assert(!dated.reply.started_work_id && dated.answer.includes('15 '+lastMonth));
        const explanation=await ask('cutoff explanation','Explain the profit',/Full-month Finance figures are excluded/i,'reports');
        assert(explanation.answer.includes('15 '+lastMonth));
        assert(!explanation.reply.result.metrics.some(m=>m.detail?.startsWith('Finance · ')));
      }
      if(live && mode==='reports') {
        for(const [label,query] of [['units','Check the business unit report for last month'],
            ['receivables','Check the receivables report for last month'],
            ['forecast','Check the cash flow forecast for this month']]) {
          const result=await ask(label,query,/inputs|missing|checklist|incomplete|records|gaps/i,'reports');
          assert(!result.reply.started_work_id);
          assert(/QuickBooks/i.test(result.answer));
        }
      }
    }
    if(live && running('register')) {
      const due=await ask('receivables','Check receivables for last month',/receivables|ageing/i,'reports');
      assert(due.answer.includes(lastMonth) && !due.reply.started_work_id);
      const issued=await ask('issued invoices','Show the invoice register',/issued (through|invoices)/i,'reports');
      assert(issued.answer.includes(lastMonth) && !issued.reply.started_work_id);
      assert.equal(issued.reply.result.status,'Issued invoices');
      const back=issued.reply.result.suggestions.find(s=>s.startsWith('Check receivables for '));
      assert(back && back.includes(lastMonth));
      const again=await ask('back to report',back,/receivables|ageing/i,'reports');
      assert(again.answer.includes(lastMonth) && !again.reply.started_work_id);
    }
    if(live && running('template')) {
      const initial=await ask('sales availability','Review posted sales for '+lastMonth,/ledger|sales|books|sheet/i,'reports');
      assert(!initial.reply.started_work_id);
      assert(initial.reply.result.title.includes(lastMonth));
      const match=await ask('template check','Match QuickBooks to the template',/matched|available ledger|verify/i,'reports');
      assert.equal(match.reply.result.status,'Private analysis');
      assert.equal(match.reply.result.title,'Template check · '+lastMonth);
      assert(!match.reply.started_work_id);
      const book=await download(false,false,false,false,true);
      const values=Object.fromEntries(match.reply.result.metrics.map(m=>[m.label,m.value.replaceAll(',','')]));
      assert.equal(values['Template matches'],book.matched+' of '+book.rows);
      assert.equal(values['Posted sales'],String(book.sales));
      const accounts=await ask('unmatched accounts','Which accounts did not match?',/accounts|reference/i,'reports');
      assert.equal(accounts.reply.result.title,'Accounts to check');
      assert.equal(polls,0);
      const monthly=await ask('monthly breakdown','Show sales by month',/posting month/i,'reports');
      assert(monthly.answer.includes(lastMonth));
      assert.equal(polls,0);
      const checks=await ask('outstanding checks','Which checks need attention?',/inputs|checks|Finance/i,'reports');
      assert(!checks.reply.started_work_id);
      assert.equal(polls,0);
      const repeat=await ask('template reused','Match QuickBooks to the template',/Cached reading/i,'reports');
      assert.deepEqual(repeat.reply.result.metrics,match.reply.result.metrics);
      const privateDraft=await ask('draft after analysis','Go ahead anyway',/incomplete|checklist/i,'reports');
      assert(!privateDraft.reply.started_work_id && privateDraft.reply.result.status==='Incomplete draft');
    }
    if(running('spot','selfcheck')) {
      await ask('available work','What can I start?',/work|start|role/i,'lines');
      const invoice=await ask('invoices','Review my invoices',/invoice|project|work|payment/i,'lines');
      if(live && invoice.reply.result.suggestions.includes('Show invoice history')) {
        const history=await ask('invoice history','Show invoice history',/WAT|Client (send|copy)|invoice history|payment/i,'lines');
        assert.equal(history.reply.result.status,invoice.reply.result.status);
        if(history.reply.result.status==='Paid') assert(!history.reply.result.refresh);
      }
    }
    if(live && running('desk')) {
      const list=await ask('process catalogue','Show all Finance processes',/F01/i,'processes');
      assert.equal(list.reply.result.metrics[0].value,'45');
      for(const [label,query,expected] of [
        ['close','Check month-end close',/close|month|project|workspace|snapshot|case|capture|receivables/i],
        ['reviews','Show open Finance reviews',/review|workspace|project|assignment|case/i],
        ['readings','Show Finance readings',/reading|document|workspace|project|case/i],
      ]) {
        const item=await ask(label,query,expected,'lines');
        assert(!item.reply.started_work_id);
      }
      const check=await ask('ledger options','Check management accounts for last month',/inputs|month|gaps|missing|records/i,'reports');
      const offer=check.reply.result.suggestions.find(s=>/^(?:refresh|review) ledger proposals$/i.test(s));
      output('ledger offered',{offered:!!offer,refresh:!!offer && /^refresh/i.test(offer)});
      if(offer) {
        const preview=await ask('ledger review',offer,/ledger|schedule|refresh|proposal|mappings/i,'reports');
        assert(!preview.reply.started_work_id);
        if(/^refresh/i.test(offer)) assert(preview.reply.result.suggestions.some(s=>/^Confirm ledger refresh$/i.test(s)));
      }
    }
    if(live && running('guidance')) {
      const writing=await ask('guidance','How can we improve collections?',/guidance|collections?/i,'guidance');
      assert.equal(writing.reply.result.status,'No company records used');
      assert(writing.reply.answer.length>64);
      if (mode==='full') {
        await ask('voice-friendly help','What can you help me with?',/report|invoice|QuickBooks/i,'briefing');
        await ask('my approvals','Which decisions are waiting on my approval?',/reviews|review|approval|decision/i,'briefing');
      }
    }
  }else{
    if(live && running('natural')){
      const pending=await ask('escalation queue','What escalations are waiting for me?',/active escalations/i,'lines');
      assert(!pending.reply.started_work_id);
      const pasted=await ask('pasted issue preview','Log an issue from this email: Please check the sample note before the demo.',/wording|pasted|project|sample note/i,'lines');
      assert(!pasted.reply.started_work_id);
      await ask('cancel pasted issue','Cancel',/cancel|aside|unchanged/i);
      const change=await ask('pasted change preview','Create a change request from this email: Show a total on a sample screen.',/wording|pasted|project|total on a sample/i,'lines');
      assert(!change.reply.started_work_id);
      await ask('cancel pasted change','Cancel',/cancel|aside|unchanged/i);
      const openIssues=await ask('unresolved issues','How many unresolved issues do I have?',/unresolved|issue register/i,'briefing');
      assert(!openIssues.reply.started_work_id);
      const release=await ask('release readiness','Are we ready to go live?',/release|readiness|work|project/i,'lines');
      // The assistant also links an existing item under started_work_id for a read-only preview.
      if (release.reply.started_work_id) {
        const id = String(release.reply.started_work_id);
        assert(/^\d+$/.test(id) && release.reply.result.links.some(l => l.url === '/work/'+id));
        assert.equal(release.reply.result.status, 'Release checks');
        const response = await context.request.get(origin+'/api/v1/work/'+id);
        assert.equal(response.status(), 200);
        const existing = await response.json();
        assert.equal(String(existing.id), id);
        assert.equal(existing.line, 'delivery-release/v1');
        assert(Date.parse(existing.started_at) < Date.parse(release.reply.at));
        output('release readback', {priorWork:true});
      }
      const prompt=await ask('report audience','I need to produce a report',/client|leadership/i,'lines');
      assert(!prompt.reply.started_work_id);
      await ask('dismiss report','Cancel',/cancel|aside|unchanged/i);
    }
    await ask('available work','What can I start?',/work|start|role/i,'lines');
    const list=await ask('process catalogue','Show all PMO processes',/P01/i,'processes');
    assert.equal(list.reply.result.metrics[0].value,'63');
    await ask('issue preview','Log an issue',/project|issue|role/i,'lines');
    await screen('intake');
    await ask('cancel','Cancel',/cancel|aside|unchanged/i);
    await ask('weekly','Start a weekly client report',/project|report|role/i,'lines');
    await screen('weekly');
  }
  current='reopen';
  await page.reload({waitUntil:'domcontentloaded'});
  await input.waitFor();
  await page.locator('.as-answer').first().waitFor();
  output('reopened',{turns:await page.locator('.as-turn').count(),errors:appErrors});
  if(live && mode==='full' && agent==='chidi') {
    current='earlier messages';
    assert(turnPosts>30);
    const history=page.getByRole('region',{name:'Earlier messages'});
    const earlier=history.locator('[data-earlier-turn]');
    const total=turnPosts-30;
    for (let offset=0;offset<total;offset+=30) {
      current='earlier messages page '+(1+offset/30);
      await history.getByRole('button',{name:'Show earlier messages'}).click();
      const expected=Math.min(total,offset+30);
      await earlier.nth(expected-1).waitFor();
      assert.equal(await earlier.count(),expected);
    }
    assert(await history.getByText('Beginning of conversation',{exact:true}).isVisible());
    assert((await history.innerText()).includes('What do I have left to do?'));
    assert.equal(await earlier.locator('a,form,input,textarea,button[type=submit]').count(),0);
    assert.equal(await earlier.getByRole('button',{name:/confirm|approve|send|start|download|retry/i}).count(),0);
    output('earlier messages',{earlier:total,pages:Math.ceil(total/30),readOnly:true});
  }
  if (live) await organizeThisTest();
  if (live && !small && agent==='chidi' && mode==='full') await privateTabCheck();
  assert.equal(appErrors,0);
  output('complete',{ok:true});
} catch(error) {
  const state = new URL(page.url()).pathname.split('/')[1];
  output(current, {failure:error.name, at:['sign-in','assistant','my-work','overview'].includes(state)?state:'other',
    turns:await page.locator('.as-turn').count().catch(()=>-1), errors:appErrors});
  if(!live){
    if (signedIn) await screen('failure').catch(()=>{});
    console.log(String(error.message).slice(0,420));
    if(current.startsWith('voice')) console.log((await page.locator('.cmp-speech').allInnerTexts()).map(t=>t.slice(0,210)));
  }
  process.exitCode=1;
} finally {
  if(signedIn) {
    const closed=await page.evaluate(logoutSession).catch(()=>false);
    output('logout',{ok:closed});
    if(!closed) process.exitCode=1;
  }
  await context.close();
  await browser.close();
}
