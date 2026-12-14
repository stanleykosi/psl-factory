'use client';

// Only local recognition is allowed. A prefixed implementation without processLocally
// must never receive microphone input. Raw audio is neither stored nor sent by PSL.
import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';

import {
  createLocalSpeech, englishPrepared, loadEnglish, rememberEnglish, restoreLocalSpeech, supportsLocalSpeech, type SpeechEvents,
} from './localDictation';

type Pack = { langs: string[]; processLocally: true; quality: 'dictation' };
type Recognition = {
  lang: string;
  processLocally: boolean;
  continuous: boolean;
  interimResults: boolean;
  onresult: (event: { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start(): void;
  stop(): void;
  abort(): void;
};
type SpeechAPI = {
  new (): Recognition;
  available(options: Pack): Promise<'available' | 'downloadable' | 'downloading' | 'unavailable'>;
  install?(options: Pack): Promise<boolean>;
};

type Mode = 'checking' | 'unavailable' | 'install' | 'consent' | 'loading' | 'installing' | 'ready' | 'listening' | 'stopping';
type Speech = Pick<Recognition, 'start' | 'stop' | 'abort'>;
type Session = {
  speech: Speech;
  finish: (discard?: boolean, note?: string) => void;
  timer?: ReturnType<typeof setTimeout>;
};

function localAPI() {
  const browser = window as Window & { SpeechRecognition?: SpeechAPI; webkitSpeechRecognition?: SpeechAPI };
  // The Chromium headless shell exposes the JS API without the underlying speech service.
  // Calling available() there terminates the renderer before any promise can reject.
  // Browser automation can also advertise a plain desktop Chrome user agent.
  if (!window.isSecureContext || navigator.webdriver || /HeadlessChrome\//i.test(navigator.userAgent)) return;
  return [browser.SpeechRecognition, browser.webkitSpeechRecognition].find(
    (api) => api?.prototype && 'processLocally' in api.prototype && typeof api.available === 'function',
  );
}

function deviceHelp() {
  const device = navigator.userAgent;
  const hint = /Windows/i.test(device) ? 'On Windows 11, open Start and search for Voice access, then dictate into this box.'
    : /iPhone|iPad|Mac/i.test(device) ? 'Turn on Voice Control in Accessibility settings, then dictate into this box.'
    : /Android/i.test(device) ? 'If your keyboard supports offline voice typing, choose it and tap the keyboard microphone.'
    : 'Use offline voice typing on your device or type here.';
  return 'Local dictation is unavailable in this browser. ' + hint + ' Your device’s privacy settings apply.';
}

const problems: Record<string, string> = {
  'pack-expired': 'The English pack isn’t available on this device. Use Set up to download it again.',
  'device-too-slow': 'This device couldn’t keep up. Review the words so far and try shorter phrases.',
  'engine-failed': 'Local dictation stopped. Review the draft and set up speech again.',
  'not-allowed': 'Allow microphone access in your browser, then try again.',
  'service-not-allowed': 'Your browser blocked local speech. Check the language pack or type your message.',
  'audio-capture': 'Check that your microphone is connected and available.',
  'no-speech': 'I didn’t hear anything. Try speaking a little closer to your microphone.',
};

const listening = 'Listening on this device. Stop to review your message.';
const ready = 'Ready. Press the microphone when you want to speak.';

export function useDictation(enabled: boolean, field: RefObject<HTMLTextAreaElement | null>, onChange: (value: string) => void) {
  const [mode, setMode] = useState<Mode>('checking');
  const [notice, setNotice] = useState('');
  const [preview, setPreview] = useState('');
  const pack = useRef<Pack | null>(null);
  const session = useRef<Session | null>(null);
  const lifecycle = useRef<AbortSignal | null>(null);

  const setup = useRef<AbortController | null>(null);
  const engine = useRef<Worker | null>(null);
  const idle = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const release = useCallback(() => {
    clearTimeout(idle.current);
    setup.current?.abort();
    setup.current = null;
    engine.current?.terminate();
    engine.current = null;
  }, []);

  function releaseWhenIdle() {
    clearTimeout(idle.current);
    const worker = engine.current;
    if (!worker) return;
    idle.current = setTimeout(() => {
      if (engine.current !== worker || session.current) return;
      release();
      setMode(englishPrepared() ? 'ready' : 'install');
    }, 5 * 60_000);
  }

  useEffect(() => {
    if (!enabled) return;
    const api = localAPI();
    const controller = new AbortController();
    const { signal } = controller;
    lifecycle.current = signal;
    pack.current = null;
    let checking = true;
    const unavailable = () => {
      if (!signal.aborted && checking) {
        checking = false;
        setMode(!supportsLocalSpeech() ? 'unavailable' : englishPrepared() ? 'ready' : 'install');
      }
    };
    const watchdog = setTimeout(unavailable, 4000);
    async function check() {
      if (!api) return unavailable();
      let installable: Pack | null = null;
      // Prefer the browser's English locale, including en-NG. An installed local
      // pack always wins over asking for another download.
      const languages = [...new Set([navigator.language, 'en-US', 'en-GB'].filter((lang) => /^en(?:-|$)/i.test(lang)))];
      for (const language of languages) {
        const options: Pack = { langs: [language], processLocally: true, quality: 'dictation' };
        const status = await api.available(options).catch(() => 'unavailable');
        if (signal.aborted || !checking) return;
        if (status === 'available') {
          checking = false;
          pack.current = options;
          setMode('ready');
          return;
        }
        if ((status === 'downloadable' || status === 'downloading') && api.install) installable ??= options;
      }
      if (!installable) return unavailable();
      checking = false;
      pack.current = installable;
      setMode('install');
    }
    void check().catch(unavailable).finally(() => clearTimeout(watchdog));
    function leave() {
      session.current?.finish(false, 'Dictation stopped when you left this page. Check your words before sending.');
      if (engine.current || setup.current) {
        if (setup.current) setNotice('Setup paused. Press the microphone to try again.');
        release();
        setMode(englishPrepared() ? 'ready' : 'install');
      }
    }
    function visible() {
      if (document.hidden) leave();
    }
    document.addEventListener('visibilitychange', visible);
    window.addEventListener('pagehide', leave);
    return () => {
      controller.abort();
      clearTimeout(watchdog);
      document.removeEventListener('visibilitychange', visible);
      window.removeEventListener('pagehide', leave);
      const current = session.current;
      session.current = null;
      if (current) {
        clearTimeout(current.timer);
        try { current.speech.abort(); } catch { /* Already closed. */ }
      }
      release();
    };
  }, [enabled, release]);

  async function install(api: SpeechAPI, options: Pack) {
    const signal = lifecycle.current;
    if (!signal || signal.aborted) return;
    setMode('installing');
    setNotice('Preparing on-device speech. You can keep typing.');
    // The browser requires an explicit gesture and may prompt to download the language data.
    try {
      if (await api.install?.(options)) {
        if (!signal.aborted) {
          setMode('ready');
          setNotice(ready);
        }
        return;
      }
    } catch { /* A declined or interrupted installation is safe to retry. */ }
    if (!signal.aborted) {
      setMode('install');
      if (supportsLocalSpeech()) pack.current = null;
      setNotice('The speech pack wasn’t installed. Try setup again or type here.');
    }
  }

  async function prepareEnglish() {
    if (setup.current || engine.current) return;
    const controller = new AbortController();
    setup.current = controller;
    setMode('loading');
    setNotice('Preparing English dictation on this device. You can keep typing or press the microphone to cancel.');
    try {
      const worker = await loadEnglish(controller.signal);
      if (controller.signal.aborted) {
        worker.terminate();
        return;
      }
      engine.current = worker;
      rememberEnglish(true);
      releaseWhenIdle();
      setMode('ready');
      setNotice(ready);
    } catch {
      if (controller.signal.aborted) return;
      setMode('install');
      setNotice('Couldn’t load the English speech pack. Check your connection and browser storage or type here.');
    } finally {
      if (setup.current === controller) setup.current = null;
    }
  }

  function stop() {
    const current = session.current;
    if (!current || current.timer) return;
    setMode('stopping');
    setNotice('Finishing your last words…');
    current.timer = setTimeout(() => {
      if (session.current !== current) return;
      current.finish();
      if (engine.current) {
        release();
        setMode(englishPrepared() ? 'ready' : 'install');
      }
    }, 4000);
    try { current.speech.stop(); } catch { current.finish(); }
  }

  function start(text: string) {
    if (session.current) return;
    clearTimeout(idle.current);
    const worker = engine.current;
    const restore = !worker && !pack.current && englishPrepared();
    let speech: Speech;
    let draft = text;

    function finish(discard = false, note?: string) {
      const current = session.current;
      if (!current || current.speech !== speech) return;
      session.current = null;
      clearTimeout(current.timer);
      try { speech.abort(); } catch { /* The browser may already have ended recognition. */ }
      if (!discard && draft !== text) onChange(draft);
      setPreview('');
      setMode('ready');
      setNotice(note ?? (discard ? 'Dictation discarded.' : draft !== text ? 'Review the words, then send when ready.' : problems['no-speech']));
      releaseWhenIdle();
      if (!document.hidden) field.current?.focus();
    }

    function words(transcript: string) {
      if (session.current?.speech !== speech) return;
      draft = text + (text && transcript && !/\s$/.test(text) ? ' ' : '') + transcript;
      setPreview(draft);
    }

    function unavailable() {
      pack.current = null;
      release();
      if (supportsLocalSpeech()) {
        setMode('install');
        setNotice('Local speech stopped. Press the microphone to set up English dictation on this device.');
      } else {
        setMode('unavailable');
        setNotice(deviceHelp());
      }
      field.current?.focus();
    }

    try {
      if (worker || restore) {
        const events: SpeechEvents = {
          listening: () => setNotice(listening),
          stopped: stop,
          words,
          end: () => finish(),
          error(code) {
            if (session.current?.speech !== speech) return;
            finish(false, problems[code]);
            if (code === 'engine-failed' || code === 'device-too-slow' || code === 'pack-expired') {
              rememberEnglish(false);
              release();
              setMode('install');
            }
          },
        };
        speech = worker ? createLocalSpeech(worker, events) : restoreLocalSpeech(events, (loaded) => {
          engine.current = loaded;
          setNotice('Waiting for microphone access…');
        });
      } else {
        const api = localAPI();
        if (!api || !pack.current) return unavailable();
        const native = new api();
        native.processLocally = true;
        if (native.processLocally !== true) return unavailable();
        native.lang = pack.current.langs[0];
        native.interimResults = true;
        native.continuous = true;
        // Native events include every sentence plus any correction to the last phrase.
        native.onresult = (event) => words(Array.from(event.results, (result) => result[0]?.transcript.trim()).filter(Boolean).join(' '));
        native.onend = () => finish();
        native.onerror = ({ error }) => {
          if (session.current?.speech !== native) return;
          finish(false, problems[error] ?? 'Dictation stopped. Check the words or try again.');
          if (['service-not-allowed', 'language-not-supported'].includes(error) && supportsLocalSpeech()) unavailable();
        };
        speech = native;
      }
      session.current = { speech, finish };
      setMode('listening');
      setPreview(text);
      setNotice(restore ? 'Opening on-device English dictation…' : worker ? 'Waiting for microphone access…' : listening);
      speech.start();
    } catch {
      session.current?.finish(true);
      unavailable();
    }
  }

  function press(text: string) {
    if (session.current) return stop();
    if (mode === 'loading') {
      release();
      setMode('install');
      setNotice('Setup cancelled. You can try again whenever you’re ready.');
      return;
    }
    if (mode === 'ready') return start(text);
    if (mode === 'consent') return void prepareEnglish();
    if (mode === 'install') {
      const api = localAPI();
      if (api && pack.current) return void install(api, pack.current);
      setMode('consent');
      setNotice('Press the microphone again to download English dictation (about 46 MB). Audio stays on this device.');
    } else if (mode === 'unavailable') {
      setNotice(deviceHelp());
      field.current?.focus();
    }
  }

  const active = enabled && (mode === 'listening' || mode === 'stopping');
  const label = mode === 'install' ? 'Set up dictation'
    : mode === 'consent' ? 'Download English speech pack (about 46 MB)'
    : mode === 'loading' ? 'Cancel speech setup'
    : mode === 'installing' ? 'Setting up dictation'
    : active ? 'Stop dictation' : 'Dictate message';
  return {
    active, label, mode, notice, preview, press,
    disabled: mode === 'checking' || mode === 'stopping' || mode === 'installing',
    discard: () => session.current?.finish(true),
    clearNotice: () => {
      if (mode === 'consent') setMode('install');
      setNotice('');
    },
  };
}
