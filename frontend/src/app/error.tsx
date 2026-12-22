'use client';

import Link from 'next/link';

import { Button, Callout, PageTitle } from '@/components';

// Root route error boundary. Prints no thrown message or stack so staff details, figures or internal errors never leak.
export default function RootError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <section className="psl-panel" style={{ maxWidth: '38rem', margin: '3rem auto', padding: '1.5rem' }}>
      <PageTitle size={28}>We couldn&rsquo;t open this page</PageTitle>
      <Callout kind="problem">We couldn’t display this page. Check the latest record before repeating an action.</Callout>
      <p style={{ display: 'flex', gap: '0.75rem', marginTop: '1rem' }}>
        <Button kind="primary" onClick={reset}>
          Try again
        </Button>
        <Link className="psl-link" href="/my-work">
          Go to My work
        </Link>
      </p>
    </section>
  );
}
