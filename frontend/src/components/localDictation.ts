// The worker lives on our origin and is loaded only after a separate setup gesture.
// It uses CPU WebAssembly and IndexedDB for the English model. Audio never enters storage.
const ENGINE = '/voice-en-v1/recognizer-29504515.js';
const MODEL = '/voice-en-v1/english-f0b24bb9.tar.gz';
const CAPTURE = '/voice-capture-v1.js';
const LOAD_LIMIT = 100_000;
const CONSENT = 'psl.voice.prepared';

// Keep only the pinned asset versions in this tab. They grant no microphone
// permission. A cache miss requires a fresh, explicit download decision.
export function englishPrepared() {
  try { return sessionStorage.getItem(CONSENT) === ENGINE + MODEL; } catch { return false; }
}

export function rememberEnglish(ready: boolean) {
  try {
    if (ready) sessionStorage.setItem(CONSENT, ENGINE + MODEL);
    else sessionStorage.removeItem(CONSENT);
  } catch { /* Private browsing may block session storage. */ }
}

export function supportsLocalSpeech() {
  try {
    return window.isSecureContext && typeof Worker === 'function' && typeof WebAssembly === 'object'
      && typeof AudioContext === 'function' && typeof AudioWorkletNode === 'function'
      && Boolean(window.indexedDB) && typeof navigator.mediaDevices?.getUserMedia === 'function';
  } catch {
    return false;
  }
}

export async function loadEnglish(signal: AbortSignal, cacheOnly = false): Promise<Worker> {
  signal.throwIfAborted();
  const worker = new window.Worker(ENGINE, { name: 'English dictation' });
  return new Promise((resolve, reject) => {
    let done = false;
    const timer = setTimeout(fail, cacheOnly ? 20_000 : LOAD_LIMIT);
    function settle(ready: boolean) {
      if (done) return;
      done = true;
      clearTimeout(timer);
      signal.removeEventListener('abort', fail);
      worker.onmessage = worker.onerror = worker.onmessageerror = null;
      if (ready && !signal.aborted) resolve(worker);
      else {
        worker.terminate();
        reject(new Error('On-device speech could not be loaded.'));
      }
    }
    function fail() { settle(false); }
    signal.addEventListener('abort', fail, { once: true });
    worker.onmessage = ({ data }) => {
      if (data?.event === 'load') settle(data.result === true);
      if (data?.event === 'error') fail();
    };
    worker.onerror = worker.onmessageerror = fail;
    try {
      worker.postMessage({ action: 'set', key: 'logLevel', value: -1 });
      worker.postMessage({ action: 'load', cacheOnly, modelUrl: new URL(MODEL, window.location.origin).href });
    } catch { fail(); }
  });
}

export type SpeechEvents = {
  listening(): void;
  stopped(): void;
  words(text: string): void;
  end(): void;
  error(code: 'not-allowed' | 'audio-capture' | 'device-too-slow' | 'engine-failed' | 'pack-expired'): void;
};

type Message = {
  recognizerId?: string;
  event: 'result' | 'partialresult' | 'error';
  result?: { text?: string; partial?: string };
};

let sequence = 0;

export function createLocalSpeech(worker: Worker, events: SpeechEvents) {
  const recognizerId = String(++sequence);
  let closed = false;
  let stopping = false;
  let created = false;
  let finalizing = false;
  let pending = 0;
  let sentences = '';
  let context: AudioContext | null = null;
  let stream: MediaStream | null = null;
  let input: AudioWorkletNode | null = null;
  let source: MediaStreamAudioSourceNode | null = null;
  let permissionTimer: ReturnType<typeof setTimeout> | undefined;

  function closeMic() {
    stream?.getTracks().forEach((track) => {
      track.onended = null;
      track.stop();
    });
    stream = null;
  }

  function releaseAudio() {
    clearTimeout(permissionTimer);
    closeMic();
    if (input) {
      input.port.onmessage = null;
      input.onprocessorerror = null;
      input.port.close();
      input.disconnect();
    }
    source?.disconnect();
    input = null;
    source = null;
    if (context && context.state !== 'closed') void context.close().catch(() => {});
    context = null;
  }

  function abort() {
    if (closed) return;
    closed = true;
    releaseAudio();
    worker.onmessage = worker.onerror = worker.onmessageerror = null;
    if (created && !finalizing) {
      try { worker.postMessage({ action: 'remove', recognizerId }); } catch { /* Already disposed. */ }
    }
  }

  function fail() {
    if (!closed) events.error('engine-failed');
  }

  function receive({ data }: MessageEvent<Message | undefined>) {
    if (closed || !data || (data.recognizerId && data.recognizerId !== recognizerId)) return;
    if (data.event === 'error') return fail();
    if (data.recognizerId !== recognizerId || !data.result) return;
    // Each PCM block produces one ordered result. Once they drain, the subsequent
    // result belongs to remove(), which finalizes and releases the recognizer.
    const last = finalizing && pending === 0;
    if (pending) pending--;
    const text = (data.result.text ?? data.result.partial ?? '').trim();
    const draft = [sentences, text].filter(Boolean).join(' ');
    if (data.event === 'result') sentences = draft;
    events.words(draft);
    if (last) events.end();
  }

  function block({ data }: MessageEvent<Float32Array | null>) {
    if (closed || finalizing || !context) return;
    try {
      if (data === null) {
        finalizing = true;
        releaseAudio();
        worker.postMessage({ action: 'remove', recognizerId });
        return;
      }
      const sampleRate = context.sampleRate;
      // Bound queued speech to approximately four seconds even on a very slow device.
      if (pending >= Math.ceil(sampleRate * 4 / 2048)) return events.error('device-too-slow');
      pending++;
      worker.postMessage({ action: 'audioChunk', recognizerId, data, sampleRate }, [data.buffer]);
    } catch { fail(); }
  }

  function stop() {
    if (closed || stopping) return;
    stopping = true;
    closeMic();
    if (!input) return events.end();
    input.port.postMessage('flush');
  }

  async function connect() {
    try {
      const audio = new AudioContext({ sampleRate: 16000 });
      context = audio;
      permissionTimer = setTimeout(() => {
        if (!closed) events.error('audio-capture');
      }, 30_000);
      const microphone = navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }, video: false,
      }).then((opened) => {
        // Browsers cannot cancel a pending permission request. Close any late track immediately.
        if (closed || stopping) opened.getTracks().forEach((track) => track.stop());
        else stream = opened;
        return opened;
      });
      const [opened] = await Promise.all([microphone, audio.resume(), audio.audioWorklet.addModule(CAPTURE)]);
      clearTimeout(permissionTimer);
      if (closed || stopping) return;
      worker.onmessage = receive;
      worker.onerror = worker.onmessageerror = fail;
      worker.postMessage({ action: 'create', recognizerId, sampleRate: audio.sampleRate });
      created = true;
      source = audio.createMediaStreamSource(opened);
      input = new AudioWorkletNode(audio, 'psl-dictation-input', {
        channelCount: 1, channelCountMode: 'explicit', outputChannelCount: [1],
      });
      input.port.onmessage = block;
      input.onprocessorerror = fail;
      source.connect(input);
      input.connect(audio.destination);
      opened.getAudioTracks().forEach((track) => { track.onended = () => { if (!closed) events.stopped(); }; });
      events.listening();
    } catch (error) {
      if (!closed) events.error(error instanceof DOMException && error.name === 'NotAllowedError' ? 'not-allowed' : 'audio-capture');
    }
  }

  return { start: () => { void connect(); }, stop, abort };
}

// A new composer, or a tab returning from the background, has no live worker.
// Reopen only after Dictate is pressed. Never capture while the model loads.
export function restoreLocalSpeech(events: SpeechEvents, ready: (worker: Worker) => void) {
  const controller = new AbortController();
  let active: ReturnType<typeof createLocalSpeech> | undefined;
  async function open() {
    try {
      const worker = await loadEnglish(controller.signal, true);
      if (controller.signal.aborted) {
        worker.terminate();
        return;
      }
      active = createLocalSpeech(worker, events);
      ready(worker);
      active.start();
    } catch {
      if (!controller.signal.aborted) events.error('pack-expired');
    }
  }
  return {
    start() { void open(); },
    stop() {
      if (active) active.stop();
      else events.end();
    },
    abort() {
      controller.abort();
      active?.abort();
    },
  };
}
