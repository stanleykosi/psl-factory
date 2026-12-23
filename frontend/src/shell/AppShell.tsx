'use client';

import { usePathname } from 'next/navigation';
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';

import { bindViewer, call, liveApi, refreshSession, setCsrfToken, unbindViewer, viewerKey } from '@/api/client';
import { ApiError, networkError } from '@/api/errors';
import type { Me } from '@/api/types';
import { PageShapeContext, RouteSkeleton, shapeForPath, ToastProvider, useIsPhone } from '@/components';
import { AlertsDrawer } from '@/features/alerts/AlertsDrawer';
import type { BellProps } from '@/features/alerts/AlertsBell';
import { needsYou } from '@/features/alerts/model';
import { useAlertsFeed } from '@/features/alerts/useAlertsFeed';

import { destinationForPath, visibleDestinations } from './destinations';
import { ForbiddenState, LoadErrorState, NoSectionsState, SignedOutState } from './FrameStates';
import { PhoneBar, type PhoneBack } from './PhoneBar';
import { TopNav } from './TopNav';
import { SessionCheck } from './SessionCheck';
import { clearReportHistory, bindReportHistory } from '@/features/finance/reports/seen';
import { clearUnreadLocks } from '@/features/workspace/useWriteLock';
import { useRoleWords } from './useRoleWords';

type MeState = { status: 'loading' } | { status: 'ready'; me: Me } | { status: 'error'; error: ApiError };

const MeContext = createContext<Me | null>(null);
const PhoneBackContext = createContext<((back: PhoneBack | null) => void) | null>(null);

/** The signed-in person from GET /api/v1/me, for pages inside the frame. */
export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error('useMe is only available inside a loaded AppShell');
  return me;
}

/**
 * A sub-page's back link for the phone bar ("← Queue" on SCR-10-mobile): while the page is mounted the bar
 * shows this link in place of Menu and PSL FACTORY, as the phone boards draw it. Pages that never call it keep
 * the menu bar.
 */
export function usePhoneBack({ label, href, note, onNote }: PhoneBack) {
  const setBack = useContext(PhoneBackContext);
  if (!setBack) throw new Error('usePhoneBack is only available inside AppShell');
  // Layout effect: the link is set and cleared before paint, so no frame shows the previous page's bar.
  useLayoutEffect(() => {
    const back = { label, href, note, onNote };
    setBack(back);
    return () => setBack(null);
  }, [setBack, label, href, note, onNote]);
}

/** Pages a signed-out person opens: no frame, so no /me read, no bars and no role words. F-59 and F-60 add theirs. */
export const PUBLIC_PATHS: readonly string[] = [
  '/sign-in',
  '/staff/join',
  '/accounts/recovery',
  '/accounts/recovery/link',
  '/legal/eula',
  '/legal/privacy',
  '/integrations/quickbooks/launch',
  '/integrations/quickbooks/connect',
  '/integrations/quickbooks/disconnect',
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? '/';
  if (PUBLIC_PATHS.includes(pathname.replace(/(.)\/$/, '$1'))) return <ToastProvider>{children}</ToastProvider>;
  // The frame mounts fresh each time the person leaves a public path, so a new sign-in reads /me and the role words again.
  return <FramedShell pathname={pathname}>{children}</FramedShell>;
}

function FramedShell({ pathname, children }: { pathname: string; children: ReactNode }) {
  const [state, setState] = useState<MeState>({ status: 'loading' });
  const [generation, setGeneration] = useState(0);
  const scope = useRef<string | null>(null);
  const denied = useCallback((error: ApiError) => {
    scope.current = null;
    unbindViewer();
    clearReportHistory();
    clearUnreadLocks();
    setGeneration(n => n + 1);
    setState({ status: 'error', error });
  }, []);
  const accept = useCallback((fresh: Me) => {
    const nextScope = viewerKey(fresh);
    if (scope.current !== null && (!fresh.viewer_scope || !fresh.authorization_revision || scope.current !== nextScope)) {
      clearReportHistory();
      clearUnreadLocks();
      setGeneration(n => n + 1);
    }
    bindReportHistory(fresh.viewer_scope, fresh.authorization_revision);
    scope.current = nextScope;
    bindViewer(fresh, denied);
    setState({ status: 'ready', me: fresh });
  }, [denied]);

  const requests = useRef(0);
  const load = useCallback(async () => {
    const ticket = ++requests.current;
    setState({ status: 'loading' });
    try {
      let me: Me;
      try {
        me = await call(liveApi.GET('/api/v1/me'));
      } catch (error) {
        if (!(error instanceof ApiError)) throw error;
        if (error.kind === 'unauthenticated') {
          // The session read prepares the token for sign-in; a session that appeared meanwhile gets one more /me.
          const session = await refreshSession().catch(() => null);
          if (!session?.signed_in) throw error;
        } else if (error.kind !== 'csrf') throw error;
        // csrf: call() has already refreshed the token. One more read, never more.
        me = await call(liveApi.GET('/api/v1/me'));
      }
      if (ticket === requests.current) accept(me);
    } catch (error) {
      if (ticket !== requests.current) return;
      clearReportHistory();
      clearUnreadLocks();
      const apiError = error instanceof ApiError ? error : networkError();
      // Signed out and csrf keep the token the session read just stored.
      if (apiError.kind !== 'unauthenticated' && apiError.kind !== 'csrf') setCsrfToken(null);
      setState({ status: 'error', error: apiError });
    }
  }, [accept]);

  useEffect(() => {
    // One /me call per page load; the effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
    return () => { requests.current++; unbindViewer(); };
  }, [load]);

  return (
    <>
      {state.status === 'ready' && <SessionCheck key={`check-${generation}`} accept={accept} denied={denied} />}
      <SessionFrame key={`frame-${generation}`} pathname={pathname} state={state} load={load}>{children}</SessionFrame>
    </>
  );
}

function SessionFrame({ pathname, children, state, load }: {
  pathname: string; children: ReactNode; state: MeState; load: () => Promise<void>;
}) {
  const [phoneBack, setPhoneBack] = useState<PhoneBack | null>(null);
  const me = state.status === 'ready' ? state.me : null;
  const roleWords = useRoleWords(me?.positions);
  const destinations = me ? visibleDestinations(me.destinations) : [];
  const current = destinations.find((d) => d.key === destinationForPath(pathname)?.key);

  // The alert bell (F-15): one feed and one drawer for both bars. The drawer is open on the path it was opened on,
  // so any route change closes it; on every close focus goes back to the bell that opened it.
  const ready = destinations.length > 0;
  const feed = useAlertsFeed(ready);
  const phone = useIsPhone();
  const [alertsAt, setAlertsAt] = useState<string | null>(null);
  const alertsOpen = ready && alertsAt === pathname;
  // Which bar's bell opened it: the phone bar remounts on a route change, so the bell is looked up again on close.
  const opener = useRef('.shell-topbar .shell-bell');
  const wasOpen = useRef(false);
  const leaving = useRef(false);
  const closeAlerts = useCallback(() => setAlertsAt(null), []);
  // Open and the footer links close the drawer and then change the page; the bar there is the one to take focus.
  // A link to the page already shown never changes the path, so it leaves the flag off and the close effect returns focus to the bell.
  const leaveAlerts = useCallback(
    (href: string) => {
      leaving.current = href.split(/[?#]/)[0] !== pathname;
      setAlertsAt(null);
    },
    [pathname],
  );
  useEffect(() => {
    if (!leaving.current) return;
    leaving.current = false;
    document.querySelector<HTMLElement>(opener.current)?.focus();
  }, [pathname]);
  useEffect(() => {
    if (alertsOpen) wasOpen.current = true;
    else if (wasOpen.current) {
      wasOpen.current = false;
      document.querySelector<HTMLElement>(opener.current)?.focus();
    }
  }, [alertsOpen]);

  let bell: BellProps | undefined;
  if (ready) {
    const ok = feed.data && !feed.error;
    const items = ok ? feed.data!.items : [];
    bell = {
      unread: ok ? feed.data!.unread : undefined,
      need: items.filter((alert) => needsYou(alert) && !alert.read).length,
      open: alertsOpen,
      onOpen: (button) => {
        if (alertsOpen) return closeAlerts();
        leaving.current = false;
        opener.current = button.closest('.shell-phone') ? '.shell-phone .shell-bell' : '.shell-topbar .shell-bell';
        setAlertsAt(pathname);
        void feed.refresh();
      },
    };
  }

  let main: ReactNode;
  if (state.status === 'loading') main = <RouteSkeleton />;
  else if (state.status === 'error') {
    const { error } = state;
    if (error.kind === 'unauthenticated') main = <SignedOutState pathname={`${pathname}${window.location.search}`} />;
    else if (error.kind === 'forbidden') main = <ForbiddenState error={error} />;
    else main = <LoadErrorState error={error} onRetry={() => void load()} />;
  } else if (destinations.length === 0) main = <NoSectionsState />;
  else
    main = (
      <MeContext.Provider value={state.me}>
        <PhoneBackContext.Provider value={setPhoneBack}>{children}</PhoneBackContext.Provider>
      </MeContext.Provider>
    );

  return (
    <ToastProvider>
      <a className="shell-skip" href="#main" inert={alertsOpen}>
        Skip to main content
      </a>
      <div className="shell-topbar">
        <TopNav me={me} roleWords={roleWords} destinations={destinations} current={current} bell={bell} />
      </div>
      <div className="shell-phone" inert={alertsOpen}>
        <PhoneBar key={pathname} me={me} roleWords={roleWords} destinations={destinations} current={current} back={phoneBack} bell={bell} />
      </div>
      <main id="main" tabIndex={-1} className="shell-main" inert={alertsOpen}>
        <PageShapeContext.Provider value={shapeForPath(pathname)}>{main}</PageShapeContext.Provider>
      </main>
      {alertsOpen && <AlertsDrawer feed={feed} phone={phone} pathname={pathname} onClose={closeAlerts} onLeave={leaveAlerts} />}
    </ToastProvider>
  );
}
