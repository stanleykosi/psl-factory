'use client';

// The layer every modal surface sits in: rendered into document.body over the scrim, which closes it on a pointer
// press (Esc and the close button are the keyboard ways). `closing` plays the exit in styles/motion.css (see
// useClosing). Not a design-system component of its own.
import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';

import { cx } from './internal';

export function Layer({ kind, onScrim, closing = false, children }: { kind: 'drawer' | 'sheet' | 'center'; onScrim?: () => void; closing?: boolean; children: ReactNode }) {
  return createPortal(
    <div className={cx('cmp-layer', `cmp-layer--${kind}`, closing && 'is-closing')}>
      <div className="psl-scrim" aria-hidden="true" onClick={onScrim} />
      {children}
    </div>,
    document.body,
  );
}
