'use client';

// The error boundary of the payroll routes. It prints nothing of what was thrown: a thrown value could carry a staff name or an amount.
import { Button, Callout } from '@/components';
import '@/features/finance/payroll/payroll.css';

export default function PayrollError({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="pr-stack">
      <Callout kind="problem">We couldn’t show this page. Try again.</Callout>
      <span>
        <Button kind="secondary" onClick={reset}>
          Try again
        </Button>
      </span>
    </div>
  );
}
