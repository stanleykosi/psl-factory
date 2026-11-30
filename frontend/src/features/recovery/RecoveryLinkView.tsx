'use client';

// SCR-17 reset, opening the emailed link. The link's fragment holds the token: it is read once, kept in memory, removed
// from the address bar, and sent only in the body of one request. The page never says why a link can't be used.
import Link from 'next/link';
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';

import { call, csrfHeader, liveApi, refreshSession } from '@/api/client';
import { ApiError } from '@/api/errors';
import { Button, buttonClass, Callout, Loading, Skeleton, useIsPhone } from '@/components';

import { BrandColumn } from '../sign-in/BrandColumn';
import { NewPasswordFields, newPasswordProblems, type NewPasswordProblems } from '../sign-in/NewPasswordFields';
import { MIN_PASSWORD_LENGTH } from '../sign-in/password-policy';
import '../sign-in/sign-in.css';
import './recovery.css';

type Phase = 'loading' | 'cannot-open' | 'unusable' | 'form' | 'done';
type Problem = { text: string; trySigningIn: boolean; n: number };

const LINK = '/api/v1/accounts/recovery/link' as const;
const PASSWORD = '/api/v1/accounts/recovery/password' as const;

/** The fixed wording for a failed change; a 422 shows the server's own message instead. */
function changeProblem(error: unknown): string {
  if (!(error instanceof ApiError)) return 'Changing your password isn’t working right now. Try again in a moment. Nothing was changed.';
  if (error.kind === 'invalid') return error.message;
  if (error.kind === 'csrf') return 'Your session was refreshed. Press Change password again. Nothing was changed.';
  if (error.kind === 'rate_limited') return 'Too many tries. Try again later.';
  if (error.kind === 'network') return 'We could not reach PSL Factory. Check your connection and try again.';
  return 'Changing your password isn’t working right now. Try again in a moment. Nothing was changed.';
}

const isUnavailable = (error: unknown) => error instanceof ApiError && error.kind === 'invalid' && error.code === 'recovery_unavailable';

/** Run a write; a refused token means it never reached the handler (A-3), so send it once more after the session read. */
async function once<T>(send: () => Promise<T>): Promise<T> {
  try {
    return await send();
  } catch (error) {
    if (!(error instanceof ApiError) || error.kind !== 'csrf') throw error;
    return send();
  }
}

export function RecoveryLinkView() {
  const phone = useIsPhone();
  const [phase, setPhase] = useState<Phase>('loading');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [errors, setErrors] = useState<NewPasswordProblems>({});
  const [announceUnusable, setAnnounceUnusable] = useState(false);
  const token = useRef<string | null>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const confirmRef = useRef<HTMLInputElement>(null);
  const doneRef = useRef<HTMLHeadingElement>(null);
  const sending = useRef(false);

  const open = useCallback(async () => {
    setPhase('loading');
    try {
      await refreshSession();
      const held = token.current;
      let ready: boolean;
      if (held) {
        ready = (await once(() => call(liveApi.POST(LINK, { params: csrfHeader, body: { token: held } })))).ready;
        // The link answer cycled the session key: read it again before the form is used.
        if (ready) await refreshSession();
      } else {
        // No token held (none in the link, or the page was reloaded): ask whether this session still holds a valid link.
        ready = (await call(liveApi.GET(PASSWORD))).ready;
      }
      if (ready) token.current = '';
      setPhase(ready ? 'form' : 'unusable');
    } catch {
      setPhase('cannot-open');
    }
  }, []);

  useEffect(() => {
    // The fragment is read once and removed; a second run of this effect keeps the value already held.
    if (token.current === null) {
      const value = window.location.hash.replace(/^#/, '');
      token.current = value.length <= 128 ? value : '';
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
    }
    // The first state change in open() is the loading phase of a request this effect starts.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void open();
  }, [open]);

  useEffect(() => {
    if (phase === 'done') doneRef.current?.focus();
  }, [phase]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.current) return;
    const found = newPasswordProblems(password, confirm);
    setErrors(found ?? {});
    if (found) {
      (found.password ? passwordRef : confirmRef).current?.focus();
      return;
    }
    const body = { new_password1: password, new_password2: confirm };
    sending.current = true;
    setBusy(true);
    setProblem(null);
    try {
      await once(() => call(liveApi.POST(PASSWORD, { params: csrfHeader, body })));
      setPassword('');
      setConfirm('');
      setPhase('done');
    } catch (error) {
      setPassword('');
      setConfirm('');
      if (isUnavailable(error)) {
        setAnnounceUnusable(true);
        return setPhase('unusable');
      }
      const fields = error instanceof ApiError && error.kind === 'invalid' ? error.fields : [];
      const known: NewPasswordProblems = {};
      const other: string[] = [];
      for (const field of fields) {
        if (field.name === 'new_password1') known.password = field.message;
        else if (field.name === 'new_password2') known.confirm = field.message;
        else other.push(field.message);
      }
      setErrors(known);
      if (fields.length > 0 && other.length === 0) {
        (known.password ? passwordRef : confirmRef).current?.focus();
        return;
      }
      const text = other.length > 0 ? other.join(' ') : changeProblem(error);
      const trySigningIn = error instanceof ApiError && (error.kind === 'network' || error.status >= 500);
      setProblem((previous) => ({ text, trySigningIn, n: (previous?.n ?? 0) + 1 }));
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  let content;
  if (phase === 'loading') {
    content = (
      <div className="signin-form">
        <h1 className="signin-title">Choose a new password</h1>
        <Skeleton widths={[60, 90, 90]} />
        <Loading>Opening your link…</Loading>
      </div>
    );
  } else if (phase === 'cannot-open') {
    content = (
      <div className="signin-form">
        <h1 className="signin-title">Choose a new password</h1>
        <Callout kind="problem" announce={false}>
          We couldn’t open your link. Nothing was changed.
        </Callout>
        <Button kind="secondary" size="lg" onClick={() => void open()}>
          Try again
        </Button>
      </div>
    );
  } else if (phase === 'unusable') {
    content = (
      <div className="signin-form">
        <Callout kind="problem" announce={announceUnusable} focusOnShow={announceUnusable} plain>
          <div>
            <h1 className="signin-title">This link can’t be used</h1>
            <p className="recovery-note">It may have expired or already been used. You can ask for a new one.</p>
          </div>
        </Callout>
        <Link className={`${buttonClass('primary', 'lg', phone)} recovery-link`} href="/accounts/recovery/">
          Send me a new link
        </Link>
        <Link className="psl-link recovery-link" href="/sign-in">
          Back to sign in
        </Link>
      </div>
    );
  } else if (phase === 'done') {
    content = (
      <div className="signin-form">
        <h1 ref={doneRef} tabIndex={-1} className="signin-title recovery-title">
          Your password is changed.
        </h1>
        <p className="recovery-note">Sign in with your new password.</p>
        <Link className={`${buttonClass('primary', 'lg', phone)} recovery-link`} href="/sign-in">
          Sign in
        </Link>
      </div>
    );
  } else {
    content = (
      <form className="signin-form recovery-form" method="post" noValidate onSubmit={(event) => void submit(event)}>
        <h1 className="signin-title">Choose a new password</h1>
        {problem && (
          <Callout key={problem.n} kind="problem" focusOnShow>
            {problem.text}
            {problem.trySigningIn && (
              <>
                {' '}
                Your password may already be changed. If this keeps happening, try signing in.{' '}
                <Link className="psl-link" href="/sign-in">
                  Sign in
                </Link>
              </>
            )}
          </Callout>
        )}
        <p className="recovery-note">Choose a new password for your account.</p>
        <NewPasswordFields
          password={password}
          confirm={confirm}
          onPassword={setPassword}
          onConfirm={setConfirm}
          errors={errors}
          hint={`At least ${MIN_PASSWORD_LENGTH} characters`}
          passwordRef={passwordRef}
          confirmRef={confirmRef}
        />
        <Button type="submit" size="lg" block={phone} busy={busy} busyLabel="Changing…">
          Change password
        </Button>
      </form>
    );
  }

  return (
    <main className="signin">
      <BrandColumn />
      {content}
    </main>
  );
}
