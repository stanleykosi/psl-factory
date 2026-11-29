'use client';

import { Callout } from '@/components';

export type Notice = { tone: 'success' | 'problem' | 'warning'; text: string };

/** A save outcome callout; it takes focus when shown. */
export function OutcomeNotice({ notice }: { notice: Notice }) {
  const box = (
    <Callout kind={notice.tone} focusOnShow className="setup-notice">
      {notice.text}
    </Callout>
  );
  // a warning Callout has no live role of its own: the outcome answers the press, so it is an alert
  return notice.tone === 'warning' ? <div role="alert">{box}</div> : box;
}
