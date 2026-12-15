// @vitest-environment jsdom
// F-59: password reset (ask, open the link, choose a password) against a fetch stub in the live shapes. Test values only.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setCsrfToken } from '@/api/client';
import { RecoveryLinkView } from '@/features/recovery/RecoveryLinkView';
import { RecoveryRequestView } from '@/features/recovery/RecoveryRequestView';
import { AppShell } from '@/shell/AppShell';

const nav = vi.hoisted(() => ({ pathname: '/accounts/recovery/' }));
vi.mock('next/navigation', () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
}));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const TOKEN = 'mock-recovery-good';
const GOOD = 'a-long-enough-password';
const CSRF = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const UNAVAILABLE = { code: 'recovery_unavailable', message: 'This recovery session is unavailable.' };
const session = (token = 'tok-1') => json(200, { csrf_token: token, signed_in: false, next_url: '/' });
const invalid = (fields: { name: string; message: string }[]) => json(422, { code: 'invalid_input', message: 'Check the new password fields.', fields });

type Handler = (request: Request) => Response | Promise<Response>;
let routes: Record<string, Handler>;
let fetchStub: ReturnType<typeof vi.fn<(request: Request) => Promise<Response>>>;
const REQUEST = 'POST /api/v1/accounts/recovery/request';
const LINK = 'POST /api/v1/accounts/recovery/link';
const PASSWORD = 'POST /api/v1/accounts/recovery/password';
const STATUS = 'GET /api/v1/accounts/recovery/password';
const key = (r: Request) => `${r.method} ${new URL(r.url).pathname}`;
const calls = (k: string) => fetchStub.mock.calls.map(([r]) => r).filter((r) => key(r) === k);
const bodyOf = async (request: Request) => JSON.parse(await request.clone().text()) as Record<string, unknown>;
const field = (label: string) => screen.getByLabelText(label) as HTMLInputElement;

function openAsk() {
  nav.pathname = '/accounts/recovery/';
  return render(
    <AppShell>
      <RecoveryRequestView />
    </AppShell>,
  );
}
function openLink(hash: string | null = TOKEN) {
  nav.pathname = '/accounts/recovery/link/';
  window.history.replaceState(null, '', `/accounts/recovery/link/${hash === null ? '' : `#${hash}`}`);
  return render(
    <AppShell>
      <RecoveryLinkView />
    </AppShell>,
  );
}
const formReady = () => screen.findByRole('button', { name: 'Change password' });
async function fillPasswords(password = GOOD, confirm = password) {
  await formReady();
  fireEvent.change(field('New password'), { target: { value: password } });
  fireEvent.change(field('Confirm new password'), { target: { value: confirm } });
}
const change = () => fireEvent.click(screen.getByRole('button', { name: 'Change password' }));
const sendLink = (address: string) => {
  fireEvent.change(field('Work email'), { target: { value: address } });
  fireEvent.click(screen.getByRole('button', { name: 'Send reset link' }));
};

beforeEach(() => {
  setCsrfToken(null);
  routes = {
    'GET /api/v1/session': () => session(),
    [REQUEST]: () => json(202, { requested: true }),
    [LINK]: () => json(200, { ready: true }),
    [STATUS]: () => json(200, { ready: true }),
    [PASSWORD]: () => json(200, { complete: true }),
  };
  fetchStub = vi.fn(async (request: Request) => {
    const handler = routes[key(request)];
    return handler ? handler(request) : json(404, { code: 'not_found', message: 'No.' });
  });
  vi.stubGlobal('fetch', fetchStub);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('shell and sign-in link', () => {
  it.each(['/accounts/recovery/', '/accounts/recovery/link/'])('%s makes no /me call and draws no bars', async (path) => {
    if (path.endsWith('link/')) openLink();
    else openAsk();
    await screen.findByRole('heading', { level: 1 });
    if (path.endsWith('link/')) await formReady();
    expect(fetchStub.mock.calls.some(([r]) => /\/me|role-dashboard/.test(new URL(r.url).pathname))).toBe(false);
    expect(document.querySelector('nav.psl-nav')).toBeNull();
    expect(document.querySelector('header.psl-phonebar')).toBeNull();
  });

  it('the pages set their titles and the link page sets no-referrer', () => {
    const ask = readFileSync(join(__dirname, '../src/app/accounts/recovery/page.tsx'), 'utf8');
    const link = readFileSync(join(__dirname, '../src/app/accounts/recovery/link/page.tsx'), 'utf8');
    expect(ask).toContain("title: 'Reset your password'");
    expect(link).toContain("referrer: 'no-referrer'");
    expect(link).toContain("title: 'Choose a new password'");
  });

  it('the two figures sit only in password-policy.ts', () => {
    const dir = join(__dirname, '../src/features/recovery');
    for (const name of ['RecoveryRequestView.tsx', 'RecoveryLinkView.tsx']) expect(readFileSync(join(dir, name), 'utf8')).not.toMatch(/\b(30|12)\b/);
    expect(readFileSync(join(__dirname, '../src/features/sign-in/password-policy.ts'), 'utf8')).toMatch(/= 30;[\s\S]*= 12;/);
  });
});

describe('ask for a link', () => {
  it('draws the board text with the 30 minutes', async () => {
    openAsk();
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Reset your password');
    expect(screen.getByText('Enter your work email. If it has an account, we’ll send a reset link that works for 30 minutes.')).toBeTruthy();
    expect(field('Work email').autocomplete).toBe('email');
    expect(document.querySelector('form')!.getAttribute('method')).toBe('post');
    expect(screen.getByRole('link', { name: 'Back to sign in' }).getAttribute('href')).toBe('/sign-in');
    expect(fetchStub).not.toHaveBeenCalled();
  });

  it.each(['', '   ', 'no-at-sign'])('"%s" makes no request and focuses the field', (value) => {
    openAsk();
    sendLink(value);
    expect(screen.getByText('Enter your work email.')).toBeTruthy();
    expect(document.activeElement).toBe(field('Work email'));
    expect(fetchStub).not.toHaveBeenCalled();
  });

  it('sends exactly the trimmed email with a token read at submit time', async () => {
    openAsk();
    sendLink('  ada.okafor@psl.example ');
    await screen.findByRole('heading', { name: 'Check your email.' });
    expect(fetchStub.mock.calls.map(([r]) => key(r))).toEqual(['GET /api/v1/session', REQUEST]);
    const [request] = calls(REQUEST);
    expect(await bodyOf(request)).toEqual({ email: 'ada.okafor@psl.example' });
    expect(request.headers.get('X-CSRFToken')).toBe('tok-1');
  });

  it('shows the same page for a known and an unknown address', async () => {
    const first = openAsk();
    sendLink('ada.okafor@psl.example');
    await screen.findByRole('heading', { name: 'Check your email.' });
    const known = first.container.innerHTML.replace('ada.okafor@psl.example', 'X');
    first.unmount();
    const second = openAsk();
    sendLink('unknown@psl.example');
    await screen.findByRole('heading', { name: 'Check your email.' });
    expect(second.container.innerHTML.replace('unknown@psl.example', 'X')).toBe(known);
    expect(screen.getByText('If unknown@psl.example has an account, a link is on its way. It won’t say whether the account exists, to keep accounts private.')).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Check your email.' })));
  });

  it('"Use a different email" returns to the form with the address kept', async () => {
    openAsk();
    sendLink('ada.okafor@psl.example');
    await screen.findByRole('heading', { name: 'Check your email.' });
    fireEvent.click(screen.getByRole('button', { name: 'Use a different email' }));
    expect(field('Work email').value).toBe('ada.okafor@psl.example');
  });

  it('shows the server message under the field for a 422', async () => {
    routes[REQUEST] = () => json(422, { code: 'invalid_input', message: 'Check the details.', fields: [{ name: 'email', message: 'Enter a valid email address.' }] });
    openAsk();
    sendLink('a@b');
    expect(await screen.findByText('Enter a valid email address.')).toBeTruthy();
    expect(document.activeElement).toBe(field('Work email'));
  });

  it('retries a csrf refusal once with the same body and shows no callout when it works', async () => {
    let n = 0;
    routes[REQUEST] = () => (++n === 1 ? json(403, CSRF) : json(202, { requested: true }));
    openAsk();
    sendLink('ada.okafor@psl.example');
    await screen.findByRole('heading', { name: 'Check your email.' });
    expect(calls(REQUEST)).toHaveLength(2);
    expect(await bodyOf(calls(REQUEST)[1])).toEqual({ email: 'ada.okafor@psl.example' });
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it.each([
    ['a second csrf refusal', () => json(403, CSRF), 'Your session was refreshed. Press Send reset link again. Nothing was changed.'],
    ['429', () => json(429, { code: 'rate_limited', message: 'Retry in 7 minutes.' }), 'Too many tries. Try again later.'],
    ['500', () => json(500, { code: 'server_error', message: 'Secret detail.' }), 'Reset isn’t working right now. Try again in a moment. Nothing was changed.'],
    ['503', () => json(503, { code: 'unavailable', message: 'Secret detail.' }), 'Reset isn’t working right now. Try again in a moment. Nothing was changed.'],
    ['a lost answer', () => Promise.reject(new TypeError('failed')), 'We could not reach PSL Factory. Check your connection and try again.'],
  ])('%s shows the fixed wording and keeps the address', async (_name, reply, text) => {
    routes[REQUEST] = reply as Handler;
    openAsk();
    sendLink('ada.okafor@psl.example');
    expect((await screen.findByRole('alert')).textContent).toBe(text);
    expect(field('Work email').value).toBe('ada.okafor@psl.example');
    expect(document.body.textContent).not.toMatch(/Secret|7 minutes/);
  });

  it('one press sends one request while busy', async () => {
    let release!: (r: Response) => void;
    routes[REQUEST] = () => new Promise<Response>((resolve) => (release = resolve));
    openAsk();
    sendLink('ada.okafor@psl.example');
    await waitFor(() => expect(calls(REQUEST)).toHaveLength(1));
    fireEvent.submit(document.querySelector('form')!);
    release(json(202, { requested: true }));
    await screen.findByRole('heading', { name: 'Check your email.' });
    expect(calls(REQUEST)).toHaveLength(1);
  });
});

describe('open the link', () => {
  it('clears the fragment; the token is in no URL, storage or console output and only in the link body', async () => {
    const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) => vi.spyOn(console, m));
    const store = vi.spyOn(Storage.prototype, 'setItem');
    const replace = vi.spyOn(window.history, 'replaceState');
    openLink();
    await fillPasswords();
    expect(window.location.hash).toBe('');
    expect(replace).toHaveBeenCalledWith(null, '', '/accounts/recovery/link/');
    change();
    await screen.findByRole('heading', { name: 'Your password is changed.' });
    for (const request of fetchStub.mock.calls.map(([r]) => r)) expect(request.url).not.toContain(TOKEN);
    expect(await bodyOf(calls(LINK)[0])).toEqual({ token: TOKEN });
    expect(JSON.stringify(await bodyOf(calls(PASSWORD)[0]))).not.toContain(TOKEN);
    expect(store).not.toHaveBeenCalled();
    expect(document.cookie).not.toContain(TOKEN);
    expect(JSON.stringify(spies.map((s) => s.mock.calls))).not.toContain(TOKEN);
    expect(document.body.innerHTML).not.toContain(TOKEN);
  });

  it('a good link reads the session, posts the token, reads the session again and shows the form with the hint', async () => {
    openLink();
    await formReady();
    expect(fetchStub.mock.calls.map(([r]) => key(r))).toEqual(['GET /api/v1/session', LINK, 'GET /api/v1/session']);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Choose a new password');
    const fieldNew = field('New password');
    expect(fieldNew.type).toBe('password');
    expect(fieldNew.autocomplete).toBe('new-password');
    expect(fieldNew.maxLength).toBe(128);
    expect(fieldNew.getAttribute('aria-describedby')).toBe(screen.getByText('At least 12 characters').id);
    expect(document.querySelector('form')!.getAttribute('method')).toBe('post');
  });

  it('a wrong, expired or used link shows one identical unusable state', async () => {
    routes[LINK] = () => json(200, { ready: false });
    const html: string[] = [];
    for (const hash of ['mock-recovery-expired', 'mock-recovery-used', 'wrong']) {
      const view = openLink(hash);
      await screen.findByText('This link can’t be used');
      html.push(view.container.innerHTML);
      view.unmount();
    }
    expect(new Set(html).size).toBe(1);
    openLink('wrong');
    await screen.findByText('This link can’t be used');
    expect(screen.getByText('It may have expired or already been used. You can ask for a new one.')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Send me a new link' }).getAttribute('href')).toBe('/accounts/recovery');
    expect(screen.getByRole('link', { name: 'Back to sign in' }).getAttribute('href')).toBe('/sign-in');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByLabelText('New password')).toBeNull();
  });

  it.each([
    ['no fragment', null],
    ['an empty fragment', ''],
    ['a fragment over 128 characters', 'x'.repeat(129)],
  ])('%s sends no link request and asks whether this session holds a link', async (_name, hash) => {
    openLink(hash);
    await formReady();
    expect(calls(LINK)).toHaveLength(0);
    expect(calls(STATUS)).toHaveLength(1);
  });

  it('with no token and no binding the page is unusable', async () => {
    routes[STATUS] = () => json(200, { ready: false });
    openLink(null);
    expect(await screen.findByText('This link can’t be used')).toBeTruthy();
    expect(calls(LINK)).toHaveLength(0);
  });

  it('a failed read shows the cannot-open callout and "Try again" repeats with the token still held', async () => {
    let n = 0;
    routes[LINK] = () => (++n === 1 ? json(500, { code: 'server_error', message: 'x' }) : json(200, { ready: true }));
    openLink();
    expect(await screen.findByText('We couldn’t open your link. Nothing was changed.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await formReady();
    expect(await bodyOf(calls(LINK)[1])).toEqual({ token: TOKEN });
  });

  it('a csrf refusal on the link post is retried once', async () => {
    let n = 0;
    routes[LINK] = () => (++n === 1 ? json(403, CSRF) : json(200, { ready: true }));
    openLink();
    await formReady();
    expect(calls(LINK)).toHaveLength(2);
  });
});

describe('choose a new password', () => {
  it('the three client messages make no request and focus the right field', async () => {
    openLink();
    await formReady();
    change();
    expect(screen.getByText('Enter a new password.')).toBeTruthy();
    expect(document.activeElement).toBe(field('New password'));
    fireEvent.change(field('New password'), { target: { value: 'abc' } });
    change();
    expect(screen.getByText('Enter the new password again.')).toBeTruthy();
    expect(document.activeElement).toBe(field('Confirm new password'));
    fireEvent.change(field('Confirm new password'), { target: { value: 'abd' } });
    change();
    expect(screen.getByText('The two passwords don’t match.')).toBeTruthy();
    expect(calls(PASSWORD)).toHaveLength(0);
  });

  it('a short password is not stopped by the page; the body has exactly the two keys', async () => {
    openLink();
    await fillPasswords('short');
    change();
    await screen.findByRole('heading', { name: 'Your password is changed.' });
    expect(await bodyOf(calls(PASSWORD)[0])).toEqual({ new_password1: 'short', new_password2: 'short' });
  });

  it('done shows plain text and a sign-in link, with no /me call, and fields are gone', async () => {
    openLink();
    await fillPasswords();
    change();
    await screen.findByRole('heading', { name: 'Your password is changed.' });
    expect(screen.getByText('Sign in with your new password.')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Sign in' }).getAttribute('href')).toBe('/sign-in');
    expect(document.querySelector('.psl-callout')).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Your password is changed.' })));
    expect(fetchStub.mock.calls.some(([r]) => /\/me/.test(new URL(r.url).pathname))).toBe(false);
    expect(screen.queryByLabelText('New password')).toBeNull();
  });

  it('shows field messages verbatim under the right fields and clears both fields', async () => {
    routes[PASSWORD] = () =>
      invalid([
        { name: 'new_password1', message: 'This password is too <b>common</b>.' },
        { name: 'new_password2', message: 'The two password fields didn’t match.' },
      ]);
    openLink();
    await fillPasswords();
    change();
    expect(await screen.findByText('This password is too <b>common</b>.')).toBeTruthy();
    expect(screen.getByText('The two password fields didn’t match.')).toBeTruthy();
    expect(field('New password').value).toBe('');
    expect(field('Confirm new password').value).toBe('');
    expect(document.querySelector('.psl-field b, form b')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('puts an unknown field name or a 422 with no fields into the callout', async () => {
    routes[PASSWORD] = () => invalid([{ name: 'other', message: 'Something else.' }]);
    openLink();
    await fillPasswords();
    change();
    expect((await screen.findByRole('alert')).textContent).toBe('Something else.');
    routes[PASSWORD] = () => json(422, { code: 'invalid_input', message: 'Check the new password fields.' });
    await fillPasswords();
    change();
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('Check the new password fields.'));
  });

  it('recovery_unavailable shows the unusable state, announced', async () => {
    routes[PASSWORD] = () => json(422, UNAVAILABLE);
    openLink();
    await fillPasswords();
    change();
    expect(await screen.findByText('This link can’t be used')).toBeTruthy();
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('retries a csrf refusal once with the same body, then shows the callout only when it fails again', async () => {
    let n = 0;
    routes[PASSWORD] = () => (++n === 1 ? json(403, CSRF) : json(200, { complete: true }));
    openLink();
    await fillPasswords();
    change();
    await screen.findByRole('heading', { name: 'Your password is changed.' });
    expect(calls(PASSWORD)).toHaveLength(2);
    expect(await bodyOf(calls(PASSWORD)[1])).toEqual({ new_password1: GOOD, new_password2: GOOD });
  });

  it('a second csrf refusal shows the callout and clears the fields', async () => {
    routes[PASSWORD] = () => json(403, CSRF);
    openLink();
    await fillPasswords();
    change();
    expect((await screen.findByRole('alert')).textContent).toBe('Your session was refreshed. Press Change password again. Nothing was changed.');
    expect(calls(PASSWORD)).toHaveLength(2);
    expect(field('New password').value).toBe('');
  });

  it.each([
    ['429', () => json(429, { code: 'rate_limited', message: 'Wait 9 minutes.' }), 'Too many tries. Try again later.', false],
    ['500', () => json(500, { code: 'server_error', message: 'Secret.' }), 'Changing your password isn’t working right now. Try again in a moment. Nothing was changed.', true],
    ['503', () => json(503, { code: 'unavailable', message: 'Secret.' }), 'Changing your password isn’t working right now. Try again in a moment. Nothing was changed.', true],
    ['a lost answer', () => Promise.reject(new TypeError('failed')), 'We could not reach PSL Factory. Check your connection and try again.', true],
  ])('%s shows the fixed wording', async (_name, reply, text, extra) => {
    routes[PASSWORD] = reply as Handler;
    openLink();
    await fillPasswords();
    change();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain(text);
    expect(alert.textContent?.includes('Your password may already be changed. If this keeps happening, try signing in.')).toBe(extra);
    expect(Boolean(alert.querySelector('a[href="/sign-in"]'))).toBe(extra);
    expect(document.body.textContent).not.toMatch(/Secret|9 minutes/);
    expect(field('New password').value).toBe('');
  });

  it('the password is in no URL, storage, console output or rendered text after a failure and after success', async () => {
    const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) => vi.spyOn(console, m));
    const store = vi.spyOn(Storage.prototype, 'setItem');
    routes[PASSWORD] = () => json(500, { code: 'server_error', message: 'x' });
    openLink();
    await fillPasswords();
    change();
    await screen.findByRole('alert');
    routes[PASSWORD] = () => json(200, { complete: true });
    await fillPasswords();
    change();
    await screen.findByRole('heading', { name: 'Your password is changed.' });
    for (const request of fetchStub.mock.calls.map(([r]) => r)) expect(request.url).not.toContain(GOOD);
    expect(store).not.toHaveBeenCalled();
    expect(document.cookie).not.toContain(GOOD);
    expect(JSON.stringify(spies.map((s) => s.mock.calls))).not.toContain(GOOD);
    expect(document.body.innerHTML).not.toContain(GOOD);
    expect(window.location.href).not.toContain(GOOD);
  });

  it('the recovery views compare no password length', () => {
    for (const name of ['RecoveryRequestView.tsx', 'RecoveryLinkView.tsx']) {
      const source = readFileSync(join(__dirname, '../src/features/recovery', name), 'utf8');
      expect(source).not.toMatch(/(password|confirm|new_password\d)\.length|MIN_PASSWORD_LENGTH\s*[<>]/);
    }
  });
});
