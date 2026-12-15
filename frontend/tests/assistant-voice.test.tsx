// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Composer } from '@/components/Composer';

let active: LocalSpeech;
function onStart(speech: LocalSpeech) {
  active = speech;
  started(speech.processLocally);
}
const started = vi.fn();
class LocalSpeech {
  private local = false;
  lang = '';
  continuous = false;
  interimResults = false;
  static available = vi.fn(async () => 'available');
  static install = vi.fn(async () => true);
  get processLocally() { return this.local; }
  set processLocally(value: boolean) { this.local = value; }
  onresult!: (result: { results: { isFinal: boolean; 0: { transcript: string } }[] }) => void;
  onerror!: (error: { error: string }) => void;
  onend!: () => void;
  start() { onStart(this); }
  stop = vi.fn();
  abort = vi.fn();
  words(...words: string[]) {
    this.onresult({ results: words.map((transcript, i) => ({ isFinal: i < words.length - 1, 0: { transcript } })) });
  }
}
const submitted = vi.fn();
function Draft() {
  const [text, change] = useState('Please');
  return <Composer dictation agentName="Chidi" value={text} onChange={change} onSend={() => submitted(text)} canSend={Boolean(text)} />;
}
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
const field = () => screen.getByRole('textbox') as HTMLTextAreaElement;
const dictate = async () => {
  await waitFor(() => expect(button('Dictate message').disabled).toBe(false));
  fireEvent.click(button('Dictate message'));
};
beforeEach(() => {
  sessionStorage.removeItem('psl.voice.prepared');
  vi.stubGlobal('isSecureContext', true);
  vi.stubGlobal('SpeechRecognition', LocalSpeech);
  LocalSpeech.available.mockResolvedValue('available');
  LocalSpeech.install.mockResolvedValue(true);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('private dictation in the message composer', () => {
  it('shows an interim transcript, applies corrections once and waits for explicit review and Send', async () => {
    render(<Draft />);
    expect(started).not.toHaveBeenCalled();
    await dictate();
    expect(LocalSpeech.available).toHaveBeenCalledWith(expect.objectContaining({ processLocally: true, quality: 'dictation' }));
    expect(started).toHaveBeenCalledWith(true);
    expect(active.interimResults).toBe(true);
    act(() => active.words('check', 'my invoice'));
    expect(field().value).toBe('Please check my invoice');
    expect(field().readOnly).toBe(true);
    fireEvent.click(button('Send'));
    fireEvent.keyDown(field(), { key: 'Enter' });
    expect(submitted).not.toHaveBeenCalled();
    fireEvent.click(button('Stop dictation'));
    expect(active.stop).toHaveBeenCalledTimes(1);
    act(() => { active.words('check', 'my invoices'); active.words('check', 'my invoices'); active.onend(); });
    expect(field().value).toBe('Please check my invoices');
    expect(field().readOnly).toBe(false);
    expect(field()).toBe(document.activeElement);
    expect(submitted).not.toHaveBeenCalled();
    fireEvent.change(field(), { target: { value: 'Check open invoices' } });
    fireEvent.click(button('Send'));
    expect(submitted).toHaveBeenCalledWith('Check open invoices');
  });

  it('discards late words and stops local recognition on navigation and unmount', async () => {
    const { unmount } = render(<Draft />);
    await dictate();
    const old = active;
    act(() => old.words('wrong'));
    fireEvent.click(button('Discard dictation'));
    expect(old.abort).toHaveBeenCalledTimes(1);
    expect(field().value).toBe('Please');
    await dictate();
    act(() => { active.words('review'); old.words('never'); old.onend(); });
    expect(field().value).toBe('Please review');
    fireEvent(window, new Event('pagehide'));
    expect(active.abort).toHaveBeenCalledTimes(1);
    expect(field().readOnly).toBe(false);
    expect(field().value).toBe('Please review');
    await dictate();
    unmount();
    expect(active.abort).toHaveBeenCalledTimes(1);
    expect(submitted).not.toHaveBeenCalled();
  });

  it('returns an editable draft if the device never finishes stopping', async () => {
    render(<Draft />);
    await dictate();
    vi.useFakeTimers();
    act(() => active.words('show reports'));
    fireEvent.click(button('Stop dictation'));
    act(() => { vi.advanceTimersByTime(4000); });
    expect(field().readOnly).toBe(false);
    expect(field().value).toBe('Please show reports');
    expect(submitted).not.toHaveBeenCalled();
  });

  it('installs a language pack only on request, separately from opening the microphone', async () => {
    LocalSpeech.available.mockResolvedValue('downloadable');
    render(<Draft />);
    const setup = await screen.findByRole('button', { name: 'Set up dictation' });
    expect(LocalSpeech.install).not.toHaveBeenCalled();
    fireEvent.click(setup);
    await screen.findByText(/Ready. Press the microphone/);
    expect(LocalSpeech.install).toHaveBeenCalledWith(expect.objectContaining({ processLocally: true }));
    expect(started).not.toHaveBeenCalled();
    await dictate();
    act(() => active.onerror({ error: 'not-allowed' }));
    expect(screen.getByText(/Allow microphone access/)).toBeTruthy();
    expect(field().value).toBe('Please');
    expect(field().readOnly).toBe(false);
  });

  it('does not fall back to a cloud recognizer when no local speech API exists', async () => {
    class CloudSpeech { start = started; }
    vi.stubGlobal('SpeechRecognition', CloudSpeech);
    vi.stubGlobal('webkitSpeechRecognition', CloudSpeech);
    render(<Draft />);
    await dictate();
    expect(started).not.toHaveBeenCalled();
    expect(screen.getByText(/privacy settings apply/)).toBeTruthy();
    expect(field()).toBe(document.activeElement);
    expect(field().value).toBe('Please');
  });

  it('prefers installed English recognition over requesting another pack', async () => {
    LocalSpeech.available.mockResolvedValueOnce('downloadable').mockResolvedValueOnce('available');
    render(<Draft />);
    await dictate();
    expect(LocalSpeech.install).not.toHaveBeenCalled();
    expect(started).toHaveBeenCalledWith(true);
    fireEvent.keyDown(button('Stop dictation'), { key: 'Escape' });
    expect(field().value).toBe('Please');
    expect(active.abort).toHaveBeenCalledOnce();
  });

  it('points Windows users to local Voice access when the browser has no speech pack', async () => {
    const device = vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Windows NT 10.0');
    try {
      LocalSpeech.available.mockResolvedValue('unavailable');
      render(<Draft />);
      await dictate();
      expect(screen.getByText(/Windows 11.*Voice access/)).toBeTruthy();
      expect(field()).toBe(document.activeElement);
      expect(started).not.toHaveBeenCalled();
    } finally {
      device.mockRestore();
    }
  });

  it('keeps the input available when a local speech pack cannot be loaded', async () => {
    LocalSpeech.available.mockRejectedValue(new Error('blocked'));
    render(<Draft />);
    await dictate();
    expect(started).not.toHaveBeenCalled();
    expect(field().readOnly).toBe(false);
    expect(screen.getByText(/privacy settings apply/)).toBeTruthy();
  });
});

const download = 'Download English speech pack (about 46 MB)';

// Drive the actual hook, capture lifecycle and worker protocol. No speech pack or
// microphone is needed in these tests. Chromium runs the real worker separately.
function offlineDevice(agent = 'HeadlessChrome/121', webdriver = false) {
  const track = { stop: vi.fn(), onended: null as (() => void) | null };
  const stream = { getTracks: () => [track], getAudioTracks: () => [track] };
  const microphone = vi.fn(async () => stream);
  const port = {
    onmessage: null as ((data: { data: Float32Array | null }) => void) | null,
    postMessage: vi.fn(), close: vi.fn(),
  };
  const close = vi.fn(async () => {});
  const addModule = vi.fn(async () => {});
  const messages: { action: string; recognizerId?: string; modelUrl?: string; cacheOnly?: boolean }[] = [];
  const terminate = vi.fn();
  const created = vi.fn();
  const workers: OfflineWorker[] = [];
  class OfflineWorker {
    onmessage: ((message: { data: unknown }) => void) | null = null;
    onerror: (() => void) | null = null;
    constructor(url: string) { created(url); workers.push(this); }
    postMessage(message: typeof messages[number]) { messages.push(message); }
    terminate = terminate;
  }
  vi.stubGlobal('navigator', { language: 'en-NG', userAgent: agent, webdriver, mediaDevices: { getUserMedia: microphone } });
  vi.stubGlobal('indexedDB', {});
  vi.stubGlobal('Worker', OfflineWorker);
  vi.stubGlobal('AudioContext', class {
    sampleRate = 16000;
    audioWorklet = { addModule };
    resume = async () => {};
    close = close;
    createMediaStreamSource() { return { connect: vi.fn(), disconnect: vi.fn() }; }
  });
  vi.stubGlobal('AudioWorkletNode', class {
    port = port;
    connect = vi.fn();
    disconnect = vi.fn();
  });

  const emit = (data: unknown) => workers.at(-1)?.onmessage?.({ data });
  async function prepare() {
    fireEvent.click(await screen.findByRole('button', { name: 'Set up dictation' }));
    fireEvent.click(button(download));
    await act(async () => emit({ event: 'load', result: true }));
  }
  async function listen() {
    await dictate();
    await screen.findByText(/Listening on this device/);
    return messages.findLast((message) => message.action === 'create')!.recognizerId;
  }
  return { track, stream, microphone, port, close, addModule, created, terminate, messages, emit, prepare, listen };
}

describe('on-device English speech when a browser has no local service', () => {
  it('requires opt-in for the pack, then separate microphone access and a final draft review', async () => {
    const device = offlineDevice();
    const { unmount } = render(<Draft />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up dictation' }));
    expect(screen.getByText(/46 MB.*Audio stays on this device/)).toBeTruthy();
    expect(LocalSpeech.available).not.toHaveBeenCalled();
    expect(device.created).not.toHaveBeenCalled();
    fireEvent.click(button('Hide dictation tip'));
    fireEvent.click(button('Set up dictation'));
    expect(device.created).not.toHaveBeenCalled();
    fireEvent.click(button(download));
    expect(device.created).toHaveBeenCalledWith('/voice-en-v1/recognizer-29504515.js');
    expect(device.messages[1].modelUrl).toBe(location.origin + '/voice-en-v1/english-f0b24bb9.tar.gz');
    expect(field().readOnly).toBe(false);
    await act(async () => device.emit({ event: 'load', result: true }));
    expect(device.microphone).not.toHaveBeenCalled();
    const recognizerId = await device.listen();
    expect(device.addModule).toHaveBeenCalledWith('/voice-capture-v1.js');
    expect(device.microphone).toHaveBeenCalledOnce();
    expect(field().readOnly).toBe(true);
    const block = () => device.port.onmessage?.({ data: new Float32Array(2048) });
    act(() => {
      block();
      device.emit({ event: 'result', recognizerId, result: { text: 'check' } });
      block();
      device.emit({ event: 'partialresult', recognizerId, result: { partial: 'in voice' } });
      block();
    });
    expect(field().value).toBe('Please check in voice');
    fireEvent.click(button('Send'));
    fireEvent.click(button('Stop dictation'));
    expect(device.track.stop).toHaveBeenCalledOnce();
    expect(device.port.postMessage).toHaveBeenCalledWith('flush');
    act(() => {
      device.port.onmessage?.({ data: null });
      device.emit({ event: 'partialresult', recognizerId, result: { partial: 'invoices' } });
    });
    expect(device.close).toHaveBeenCalledOnce();
    expect(device.messages.at(-1)).toEqual({ action: 'remove', recognizerId });
    expect(field().readOnly).toBe(true);
    act(() => device.emit({ event: 'result', recognizerId, result: { text: 'invoices' } }));
    expect(field().value).toBe('Please check invoices');
    expect(field().readOnly).toBe(false);
    expect(submitted).not.toHaveBeenCalled();
    unmount();
    expect(device.terminate).toHaveBeenCalledOnce();
  });

  it('skips native availability probes in automated Chromium with a desktop user agent', async () => {
    const device = offlineDevice('Chrome/121', true);
    render(<Draft />);
    expect(await screen.findByRole('button', { name: 'Set up dictation' })).toBeTruthy();
    expect(LocalSpeech.available).not.toHaveBeenCalled();
    expect(device.created).not.toHaveBeenCalled();
    expect(device.microphone).not.toHaveBeenCalled();
  });

  it('prefers installed native speech, offering local setup if that service refuses to start', async () => {
    const device = offlineDevice('Chrome/121');
    render(<Draft />);
    await dictate();
    expect(started).toHaveBeenCalledWith(true);
    act(() => active.onerror({ error: 'service-not-allowed' }));
    expect(button('Set up dictation')).toBeTruthy();
    expect(device.created).not.toHaveBeenCalled();
    expect(device.microphone).not.toHaveBeenCalled();
  });

  it('keeps the original draft on discard, ignores late words and frees the engine on page hide', async () => {
    const device = offlineDevice();
    render(<Draft />);
    await device.prepare();
    const first = await device.listen();
    act(() => device.emit({ event: 'partialresult', recognizerId: first, result: { partial: 'wrong' } }));
    fireEvent.click(button('Discard dictation'));
    expect(field().value).toBe('Please');
    expect(device.track.stop).toHaveBeenCalledOnce();
    const second = await device.listen();
    act(() => {
      device.emit({ event: 'partialresult', recognizerId: second, result: { partial: 'generate a report' } });
      device.emit({ event: 'result', recognizerId: first, result: { text: 'discarded' } });
    });
    fireEvent(window, new Event('pagehide'));
    expect(device.created).toHaveBeenCalledOnce();
    expect(device.terminate).toHaveBeenCalledOnce();
    expect(device.track.stop).toHaveBeenCalledTimes(2);
    expect(field().value).toBe('Please generate a report');
    expect(field().readOnly).toBe(false);
    expect(submitted).not.toHaveBeenCalled();
  });

  it('stops a late microphone grant after the user has discarded the recording', async () => {
    const device = offlineDevice();
    let grant!: () => void;
    device.microphone.mockImplementationOnce(() => new Promise((resolve) => { grant = () => resolve(device.stream); }));
    render(<Draft />);
    await device.prepare();
    await dictate();
    fireEvent.click(button('Discard dictation'));
    await act(async () => grant());
    expect(device.track.stop).toHaveBeenCalledOnce();
    expect(device.close).toHaveBeenCalledOnce();
    expect(device.messages.some(({ action }) => action === 'create')).toBe(false);
    expect(field().value).toBe('Please');
    expect(submitted).not.toHaveBeenCalled();
  });

  it('reopens an installed pack in a new chat only on Dictate and requires consent again on a cache miss', async () => {
    const device = offlineDevice();
    const home = render(<Draft />);
    await device.prepare();
    home.unmount();
    const thread = render(<Draft />);
    expect(device.created).toHaveBeenCalledOnce();
    expect(device.microphone).not.toHaveBeenCalled();
    await dictate();
    expect(device.messages.at(-1)).toMatchObject({ action: 'load', cacheOnly: true });
    expect(device.microphone).not.toHaveBeenCalled();
    await act(async () => device.emit({ event: 'load', result: true }));
    expect(device.microphone).toHaveBeenCalledOnce();
    fireEvent.click(button('Discard dictation'));
    thread.unmount();
    render(<Draft />);
    await dictate();
    await act(async () => device.emit({ event: 'error' }));
    expect(screen.getByText(/Use Set up to download/)).toBeTruthy();
    fireEvent.click(button('Set up dictation'));
    expect(button(download)).toBeTruthy();
    expect(device.created).toHaveBeenCalledTimes(3);
    expect(device.microphone).toHaveBeenCalledOnce();
    expect(submitted).not.toHaveBeenCalled();
  });

  it('cancels a pending download without changing the draft or requesting audio', async () => {
    const device = offlineDevice();
    render(<Draft />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up dictation' }));
    fireEvent.click(button(download));
    fireEvent.click(button('Cancel speech setup'));
    await act(async () => device.emit({ event: 'load', result: true }));
    expect(device.terminate).toHaveBeenCalledOnce();
    expect(device.microphone).not.toHaveBeenCalled();
    expect(button('Set up dictation')).toBeTruthy();
    expect(field().value).toBe('Please');
    expect(sessionStorage.getItem('psl.voice.prepared')).toBeNull();
  });

  it('keeps typing available on permission denial and releases the idle worker', async () => {
    const device = offlineDevice();
    device.microphone.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'));
    render(<Draft />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up dictation' }));
    vi.useFakeTimers();
    fireEvent.click(button(download));
    await act(async () => device.emit({ event: 'load', result: true }));
    await act(async () => { fireEvent.click(button('Dictate message')); });
    expect(screen.getByText(/Allow microphone access/)).toBeTruthy();
    expect(device.close).toHaveBeenCalledOnce();
    expect(field().readOnly).toBe(false);
    expect(field().value).toBe('Please');
    act(() => { vi.advanceTimersByTime(5 * 60_000); });
    expect(device.terminate).toHaveBeenCalledOnce();
    expect(button('Dictate message')).toBeTruthy();
    expect(submitted).not.toHaveBeenCalled();
  });

  it('allows typing on setup failure and cancels an installation in progress on unmount', async () => {
    const device = offlineDevice();
    const { unmount } = render(<Draft />);
    fireEvent.click(await screen.findByRole('button', { name: 'Set up dictation' }));
    fireEvent.click(button(download));
    await act(async () => device.emit({ event: 'error' }));
    expect(device.terminate).toHaveBeenCalledOnce();
    expect(screen.getByText(/Couldn’t load the English/)).toBeTruthy();
    fireEvent.change(field(), { target: { value: 'What is missing?' } });
    expect(field().value).toBe('What is missing?');
    fireEvent.click(button('Set up dictation'));
    fireEvent.click(button(download));
    unmount();
    expect(device.terminate).toHaveBeenCalledTimes(2);
    expect(device.microphone).not.toHaveBeenCalled();
  });
});
