'use client';

// SCR-17 reset, asking for a link. The answer is the same for every address: the page never says whether an account exists.
import Link from 'next/link';
import { useEffect, useRef, useState, type FormEvent } from 'react';

import { call, csrfHeader, liveApi, refreshSession } from '@/api/client';
import { ApiError } from '@/api/errors';
import { Button, Callout, TextField, useIsPhone } from '@/components';

import { BrandColumn } from '../sign-in/BrandColumn';
import { RECOVERY_LINK_MINUTES } from '../sign-in/password-policy';
import '../sign-in/sign-in.css';
import './recovery.css';

/** The fixed wording for a failed request; a 422 on a field shows the server's own message under the field instead. */
export function requestProblem(error: unknown): string {
  if (!(error instanceof ApiError)) return 'Reset isn’t working right now. Try again in a moment. Nothing was changed.';
  if (error.kind === 'csrf') return 'Your session was refreshed. Press Send reset link again. Nothing was changed.';
  if (error.kind === 'rate_limited') return 'Too many tries. Try again later.';
  if (error.kind === 'network') return 'We could not reach PSL Factory. Check your connection and try again.';
  return 'Reset isn’t working right now. Try again in a moment. Nothing was changed.';
}

export function RecoveryRequestView() {
  const phone = useIsPhone();
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ text: string; n: number } | null>(null);
  const [fieldError, setFieldError] = useState<string>();
  const emailRef = useRef<HTMLInputElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const sending = useRef(false);

  useEffect(() => {
    if (sent) headingRef.current?.focus();
  }, [sent]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.current) return;
    const address = email.trim();
    if (!address.includes('@')) {
      setFieldError('Enter your work email.');
      emailRef.current?.focus();
      return;
    }
    setFieldError(undefined);
    sending.current = true;
    setBusy(true);
    setProblem(null);
    const send = async () => {
      await refreshSession();
      return call(liveApi.POST('/api/v1/accounts/recovery/request', { params: csrfHeader, body: { email: address } }));
    };
    try {
      try {
        await send();
      } catch (error) {
        // A refused token means the request never reached the handler (A-3): send it once more with the new token.
        if (!(error instanceof ApiError) || error.kind !== 'csrf') throw error;
        await send();
      }
      setSent(true);
    } catch (error) {
      const fields = error instanceof ApiError && error.kind === 'invalid' ? error.fields : [];
      const forEmail = fields.find((field) => field.name === 'email');
      const other = fields.filter((field) => field.name !== 'email').map((field) => field.message);
      if (forEmail) {
        setFieldError(forEmail.message);
        emailRef.current?.focus();
      }
      if (!forEmail || other.length > 0) {
        const text = other.length > 0 ? other.join(' ') : error instanceof ApiError && error.kind === 'invalid' ? error.message : requestProblem(error);
        setProblem((previous) => ({ text, n: (previous?.n ?? 0) + 1 }));
      }
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  let body;
  if (sent) {
    body = (
      <div className="signin-form">
        <h1 ref={headingRef} tabIndex={-1} className="signin-title recovery-title">
          Check your email.
        </h1>
        <p className="recovery-note">If {email.trim()} has an account, a link is on its way. It won’t say whether the account exists, to keep accounts private.</p>
        <Link className="psl-link recovery-link" href="/sign-in">
          Back to sign in
        </Link>
        <Button kind="link" onClick={() => setSent(false)}>
          Use a different email
        </Button>
      </div>
    );
  } else {
    body = (
      <form className="signin-form recovery-form" method="post" noValidate onSubmit={(event) => void submit(event)}>
        <h1 className="signin-title">Reset your password</h1>
        {problem && (
          <Callout key={problem.n} kind="problem" focusOnShow>
            {problem.text}
          </Callout>
        )}
        <p className="recovery-note">Enter your work email. If it has an account, we’ll send a reset link that works for {RECOVERY_LINK_MINUTES} minutes.</p>
        <TextField
          ref={emailRef}
          label="Work email"
          name="email"
          type="email"
          autoComplete="email"
          autoCapitalize="none"
          spellCheck={false}
          phone={phone}
          value={email}
          error={fieldError}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Button type="submit" size="lg" block={phone} busy={busy} busyLabel="Sending…">
          Send reset link
        </Button>
        <Link className="psl-link recovery-link" href="/sign-in">
          Back to sign in
        </Link>
      </form>
    );
  }

  return (
    <main className="signin">
      <BrandColumn />
      {body}
    </main>
  );
}
