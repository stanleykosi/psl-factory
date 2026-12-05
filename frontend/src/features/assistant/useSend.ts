'use client';

// The composer's state and the one write that asks a question (POST …/messages, 202). One press is one request: a
// synchronous lock ignores a second press while one is in flight. The key is made when the person presses and kept with
// that exact action (same words, sources and images), so a press after an uncertain answer sends the same key and the
// server returns the same message; a changed action gets a new key. Nothing is ever resent automatically. The question
// shows in the thread at once as "Sending…" (`pending`) until the server's own copy is read. A refused send keeps the
// typed text, sources and images. Images (A-32) upload one request each, when chosen, to the conversation's case.
import { useCallback, useEffect, useRef, useState } from 'react';

import { fetchConversation, postMessage, uploadImage } from './api';
import { IMAGE_LIMIT, IMAGE_TOO_BIG, IMAGE_UNSURE, MAX_IMAGE_BYTES, MAX_IMAGES, MAX_SOURCES, SEND_UNSURE, SETUP_MISSING, SOURCE_LIMIT, TEXT_LIMIT, TOO_MANY, tooLong } from './labels';
import type { Conversation } from './types';

/** A chosen image: `src` is a local preview of the file in memory; `uploadId` is the server's answer. */
export type ImageItem = { id: string; name: string; src: string; state: 'uploading' | 'ready' | 'error'; error?: string; uploadId?: number };
export type Pending = { id: string; text: string; at: string; sending: boolean };

/** The backend's refusal when no model is configured for the assistant. */
const notSetUp = (message: string) => /configured model/i.test(message);

export function useSend({ conversationId, caseId, working, reload, listChanged }: {
  conversationId: string;
  caseId: string;
  /** A message is queued or running: the next question waits for it. */
  working: boolean;
  /** Re-reads the open thread (the thread's own hook). */
  reload: () => Promise<Conversation | undefined>;
  /** The list should be read again. */
  listChanged: () => void;
}) {
  const [text, setText] = useState('');
  const [sources, setSources] = useState<string[]>([]);
  const [images, setImages] = useState<ImageItem[]>([]);
  const [pending, setPending] = useState<Pending>();
  const [error, setError] = useState<string>();
  const [limit, setLimit] = useState<string>();
  const [unsure, setUnsure] = useState(false);
  const [setup, setSetup] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const [restricted, setRestricted] = useState(false);
  const writing = useRef(false);
  const counter = useRef(0);
  const action = useRef<{ key: string; signature: string }>(undefined);

  const trimmed = text.trim();
  const over = text.length > TEXT_LIMIT;
  const uploading = images.some((image) => image.state === 'uploading');
  const canSend = trimmed !== '' && !over && !uploading && !restricted;
  // Busy from the press until the agent has answered: one question at a time.
  const busy = pending !== undefined || working;

  const toggleSource = useCallback((key: string) => {
    setLimit(undefined);
    setSources((all) => {
      if (all.includes(key)) return all.filter((k) => k !== key);
      if (all.length >= MAX_SOURCES) {
        setLimit(SOURCE_LIMIT);
        return all;
      }
      return [...all, key];
    });
  }, []);

  const patchImage = useCallback((id: string, patch: Partial<ImageItem>) => setImages((all) => all.map((image) => (image.id === id ? { ...image, ...patch } : image))), []);
  const attach = useCallback((files: File[]) => {
    setLimit(undefined);
    // Images that failed do not count; a fourth is blocked, and so is one over 5 MiB, before any request.
    const room = Math.max(0, MAX_IMAGES - images.filter((image) => image.state !== 'error').length);
    const picked = files.slice(0, room);
    if (files.length > picked.length) setLimit(IMAGE_LIMIT);
    const fits = picked.filter((file) => file.size <= MAX_IMAGE_BYTES);
    if (fits.length < picked.length) setLimit(IMAGE_TOO_BIG);
    const added = fits.map((file) => ({ file, item: { id: `i${counter.current++}`, name: file.name, src: URL.createObjectURL(file), state: 'uploading' as const } }));
    setImages((all) => [...all, ...added.map(({ item }) => item)]);
    for (const { file, item } of added) {
      void uploadImage(caseId, file).then((done) => {
        if (done.kind === 'ok') return patchImage(item.id, { state: 'ready', uploadId: done.data.upload_id });
        // Never resent: a refused one says why; one that may have gone through is for the person to add again.
        patchImage(item.id, { state: 'error', error: done.kind === 'refused' ? done.error.message : IMAGE_UNSURE });
      });
    }
  }, [caseId, images, patchImage]);
  const removeImage = useCallback((id: string) => {
    setLimit(undefined);
    setImages((all) => all.filter((image) => image.id !== id));
  }, []);
  // Previews of images that are never sent are let go with the composer.
  const live = useRef(images);
  useEffect(() => {
    live.current = images;
  });
  useEffect(() => () => live.current.forEach((image) => URL.revokeObjectURL(image.src)), []);

  // `again` re-asks an earlier question as it was asked, without the composer's sources or images, and leaves the
  // composer as it is.
  const submit = useCallback(async (again?: string) => {
    if (writing.current || busy || (again === undefined ? !canSend : !again.trim())) return;
    writing.current = true;
    setError(undefined);
    setUnsure(false);
    setSetup(false);
    const sent = again === undefined
      ? { text: trimmed, source_keys: sources, image_upload_ids: images.filter((i) => i.state === 'ready').map((i) => i.uploadId!) }
      : { text: again.trim(), source_keys: [], image_upload_ids: [] };
    const clear = () => {
      if (again !== undefined) return;
      setText('');
      setSources([]);
      setImages([]);
    };
    const signature = JSON.stringify(sent);
    if (action.current?.signature !== signature) action.current = { key: crypto.randomUUID(), signature };
    const key = action.current.key;
    setPending({ id: key, text: sent.text, at: new Date().toISOString(), sending: true });
    try {
      const result = await postMessage(conversationId, { ...sent, idempotency_key: key });
      if (result.kind === 'ok') {
        action.current = undefined;
        clear();
        // The server's copy replaces "Sending…" once it is read.
        setPending((now) => now && { ...now, sending: false });
        const latest = await reload();
        if (latest?.messages.some((m) => m.id === key)) setPending(undefined);
        listChanged();
        return;
      }
      if (result.kind === 'refused') {
        setPending(undefined);
        const { kind, message } = result.error;
        if (kind === 'unauthenticated') return setSignedOut(true);
        if (kind === 'forbidden') return setRestricted(true);
        if (kind === 'rate_limited') return setError(TOO_MANY);
        if (kind === 'invalid' && notSetUp(message)) return setSetup(true);
        return setError(result.error.fields[0]?.message ?? message);
      }
      // Uncertain: read it again. The message's id is the key, so it is there if it landed.
      const latest = await fetchConversation(conversationId).catch(() => undefined);
      setPending(undefined);
      if (latest?.messages.some((m) => m.id === key)) {
        action.current = undefined;
        clear();
        await reload();
        listChanged();
        return;
      }
      setUnsure(true);
      setError(SEND_UNSURE);
    } finally {
      writing.current = false;
    }
  }, [busy, canSend, conversationId, images, listChanged, reload, sources, trimmed]);
  const send = useCallback(() => submit(), [submit]);
  const askAgain = useCallback((question: string) => submit(question), [submit]);

  return {
    text, setText, sources, toggleSource, images, attach, removeImage, pending, busy, canSend, unsure, setup, signedOut, restricted, working,
    error: over ? tooLong(text.length) : (error ?? limit),
    setupText: SETUP_MISSING,
    send,
    askAgain,
  };
}
