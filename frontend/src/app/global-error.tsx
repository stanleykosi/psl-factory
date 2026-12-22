'use client';

// Global root boundary for errors thrown inside the root layout itself. Renders a minimal, self-contained HTML shell.
export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: 'system-ui, sans-serif', margin: '3rem auto', maxWidth: '38rem', padding: '0 1.5rem' }}>
        <h1>We couldn&rsquo;t load PSL Factory</h1>
        <p>We couldn’t display this page. Check the latest record before repeating an action.</p>
        {/* eslint-disable-next-line no-restricted-syntax -- global-error renders outside the app shell and component providers */}
        <button type="button" onClick={reset} style={{ padding: '0.5rem 1rem', cursor: 'pointer' }}>
          Try again
        </button>
      </body>
    </html>
  );
}
