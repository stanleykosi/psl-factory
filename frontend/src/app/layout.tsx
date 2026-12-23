import { connection } from 'next/server';
import type { Metadata, Viewport } from 'next';
import type { ReactNode } from 'react';

import '@/styles/fonts.css';
import '@fontsource/ibm-plex-sans/400.css';
import '@fontsource/ibm-plex-sans/500.css';
import '@fontsource/ibm-plex-sans/600.css';
import '@fontsource/ibm-plex-mono/400.css';
import '@fontsource/ibm-plex-mono/500.css';
import '@/styles/tokens.css';
import '@/styles/psl-bundle.css';
import '@/styles/shell.css';
import '@/styles/motion.css';

import { AppShell } from '@/shell/AppShell';
import { DemoBar } from '@/shell/DemoBar';

export const metadata: Metadata = { title: 'PSL Factory' };
export const viewport: Viewport = { width: 'device-width', initialScale: 1 };

export default async function RootLayout({ children }: { children: ReactNode }) {
  // The request CSP supplies a unique nonce for Next’s bootstrap and hydration scripts.
  await connection();
  return (
    <html lang="en">
      <body className="psl">
        <AppShell>{children}</AppShell>
        <DemoBar />
      </body>
    </html>
  );
}
