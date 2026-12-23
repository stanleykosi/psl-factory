'use client';

// A new department chat and its first message share one request, each with its own stable ID.
// A lost response triggers a read. Only the person can retry a write.
import { useCallback, useEffect, useRef, useState } from 'react';

import { positiveId } from '@/api/validate';
import { ApiError } from '@/api/errors';

import { fetchConversation, postMessage, uploadAttachment } from './api';
import { IMAGE_LIMIT, IMAGE_TOO_BIG, IMAGE_UNSURE, MAX_IMAGE_BYTES, MAX_IMAGES, MAX_SOURCES, NEW_REFUSED, SEND_UNSURE, SETUP_MISSING, SOURCE_LIMIT, TEXT_LIMIT, TOO_MANY, tooLong } from './labels';
import type { AgentName, Conversation, ConversationRow, Message } from './types';

export type Attachment = {
  id: string; kind: 'document' | 'image'; name: string; src: string; caseId: string;
  state: 'uploading' | 'ready' | 'error'; error?: string; uploadId?: number;
};
export type Pending = { id: string; text: string; at: string; phase: 'sending' | 'checking' | 'received' };
type Props = {
  working: boolean;
  listChanged: () => void;
  uploadCaseId?: string;
  allowDocuments?: boolean;
} & (
  | { home: { agent: AgentName; initialText?: string; prepare: (id: string) => void; open: (row: ConversationRow, message?: Message) => void } }
  | { home?: never; conversationId: string; caseId: string; reload: () => Promise<Conversation | undefined>; append: (message: Message) => void }
);

const OPEN_UNSURE = 'We couldn’t confirm it was sent. Press Send again with the same question to retry safely.';

function isOpening(row: ConversationRow | null | undefined, id: string, agent: AgentName): row is ConversationRow {
  return row?.conversation_id === id && row.agent === agent && row.scope === 'department';
}

const notSetUp = (message: string) => /configured model/i.test(message);
const release = (file: Attachment) => { if (file.src) URL.revokeObjectURL(file.src); };

export function useSend(props: Props) {
  const { working, listChanged, home, uploadCaseId, allowDocuments = false } = props;
  const caseId = 'caseId' in props ? props.caseId : undefined;
  const [text, setText] = useState(home?.initialText ?? '');
  const [sources, setSources] = useState<string[]>([]);
  const [images, setImages] = useState<Attachment[]>([]);
  const [pending, setPending] = useState<Pending>();
  const [error, setError] = useState<string>();
  const [limit, setLimit] = useState<string>();
  const [setup, setSetup] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const [restricted, setRestricted] = useState(false);
  const writing = useRef(false);
  const counter = useRef(0);
  const action = useRef<{ id: string; key: string; signature: string }>(undefined);
  const present = useRef(true);
  useEffect(() => {
    present.current = true;
    return () => { present.current = false; };
  }, []);

  const trimmed = text.trim();
  const over = text.length > TEXT_LIMIT;
  const uploading = images.some((file) => file.state === 'uploading');
  const docCaseId = uploadCaseId ?? (allowDocuments ? caseId : undefined);
  const invalidDocument = images.some((file) => file.kind === 'document' && (file.caseId !== docCaseId || file.state === 'error'));
  const canSend = !!trimmed && !over && !uploading && !invalidDocument && !restricted;
  const busy = !!pending || working;

  const toggleSource = useCallback((key: string) => {
    setLimit(undefined);
    if (sources.includes(key)) setSources(sources.filter((id) => id !== key));
    else if (sources.length >= MAX_SOURCES) setLimit(SOURCE_LIMIT);
    else setSources([...sources, key]);
  }, [sources]);

  const patch = useCallback((id: string, fields: Partial<Attachment>) => {
    setImages((all) => all.map((file) => file.id === id ? { ...file, ...fields } : file));
  }, []);
  const attach = useCallback((files: File[]) => {
    if (!caseId || writing.current) return;
    setLimit(undefined);
    const added: Attachment[] = [];
    for (const file of files) {
      const document = /\.(pdf|docx|txt|csv|xlsx)$/i.test(file.name);
      const kind = document ? 'document' : 'image';
      const target = document ? docCaseId : caseId;
      if (!target || (!document && (uploadCaseId || !file.type.startsWith('image/')))) {
        setLimit(uploadCaseId
          ? 'Choose a document in the requested format.'
          : allowDocuments
            ? 'Choose an image or document (.pdf, .docx, .xlsx, .csv, .txt).'
            : 'Choose an image for this message.');
        continue;
      }
      if ([...images, ...added].some((item) => item.kind !== kind && item.state !== 'error')) {
        setLimit('Send images and documents in separate messages.');
        continue;
      }
      const used = [...images, ...added].filter((item) => item.kind === kind && item.state !== 'error').length;
      if (used >= (document ? 3 : MAX_IMAGES)) {
        setLimit(document ? 'Up to 3 documents' : IMAGE_LIMIT);
        continue;
      }
      if (file.size > MAX_IMAGE_BYTES) {
        setLimit(document ? 'Documents can be up to 5 MB each.' : IMAGE_TOO_BIG);
        continue;
      }
      const id = 'attachment-' + counter.current++;
      added.push({ id, kind, name: file.name, src: document ? '' : URL.createObjectURL(file), state: 'uploading', caseId: target });
      void uploadAttachment(target, file).then((done) => {
        if (!present.current) return;
        if (done.kind === 'ok' && positiveId(done.data?.upload_id)) return patch(id, { state: 'ready', uploadId: done.data.upload_id });
        patch(id, { state: 'error', error: done.kind === 'refused' ? done.error.message : IMAGE_UNSURE });
      }).catch(() => {
        if (present.current) patch(id, { state: 'error', error: IMAGE_UNSURE });
      });
    }
    setImages((all) => [...all, ...added]);
  }, [allowDocuments, caseId, docCaseId, images, patch, uploadCaseId]);

  const removeImage = useCallback((id: string) => {
    setLimit(undefined);
    const removed = images.find((item) => item.id === id);
    if (removed) release(removed);
    setImages((all) => all.filter((item) => item.id !== id));
  }, [images]);
  const live = useRef(images);
  useEffect(() => { live.current = images; });
  useEffect(() => () => live.current.forEach(release), []);

  async function submit(again?: string) {
    // Only the new-chat page has single-press, read-only starters. An existing
    // conversation must always send the person's reviewed composer contents.
    if (writing.current || busy || restricted || signedOut || (again === undefined ? !canSend : !home || !again.trim())) return;
    writing.current = true;
    setError(undefined);
    setSetup(false);
    setLimit(undefined);
    const files = again === undefined ? images.filter((file) => file.state === 'ready') : [];
    const uploadIds = (kind: Attachment['kind']) => files.filter(file => file.kind === kind).map(file => file.uploadId).filter(positiveId);
    const documents = uploadIds('document');
    const sent = {
      text: again === undefined ? trimmed : again.trim(),
      source_keys: again === undefined ? sources : [],
      image_upload_ids: uploadIds('image'),
      ...(documents.length ? { file_upload_ids: documents } : {}),
      ...(home ? { open_with: home.agent } : {}),
    };
    const signature = JSON.stringify(sent);
    // A different question must never inherit the context of an uncertain opening.
    if (action.current?.signature !== signature) {
      action.current = {
        id: 'conversationId' in props ? props.conversationId : crypto.randomUUID(),
        key: crypto.randomUUID(),
        signature,
      };
    }
    const { id, key } = action.current;
    if (home && again !== undefined) setText(sent.text);
    setPending({ id: key, text: sent.text, at: new Date().toISOString(), phase: 'sending' });
    try {
      home?.prepare(id);
      const result = await postMessage(id, { ...sent, idempotency_key: key });
      if (!present.current) return;
      if (result.kind === 'refused') {
        const { kind, message } = result.error;
        if (kind === 'unauthenticated') return setSignedOut(true);
        if (kind === 'forbidden') return home ? setError(NEW_REFUSED) : setRestricted(true);
        if (kind === 'rate_limited') return setError(TOO_MANY);
        if (kind === 'invalid' && notSetUp(message)) return setSetup(true);
        return setError(result.error.fields[0]?.message ?? message);
      }
      const accepted = result.kind === 'ok' ? result.data : undefined;
      let message = accepted?.message?.id === key ? accepted.message : undefined;
      const acknowledged = accepted?.message_id === key && (!accepted.message || !!message);
      let row = accepted?.conversation;
      if (home) {
        // Never hand another thread, agent or turn to the destination page. A lost
        // or incomplete acknowledgement can only be recovered through a read.
        if (!acknowledged || !isOpening(row, id, home.agent)) {
          setPending((current) => current && { ...current, phase: 'checking' });
          try {
            const latest = await fetchConversation(id);
            if (!isOpening(latest, id, home.agent) || latest.messages?.[0]?.id !== key) return setError(OPEN_UNSURE);
            row = latest;
            // A resumed thread needs all of its history and any question restrictions.
            message = latest.messages.length === 1 && !latest.questions_only ? latest.messages[0] : undefined;
          } catch (error) {
            if (error instanceof ApiError && error.kind === 'unauthenticated') return setSignedOut(true);
            if (error instanceof ApiError && error.kind === 'forbidden') return setError(NEW_REFUSED);
            return setError(OPEN_UNSURE);
          }
        }
      } else if (!acknowledged && 'reload' in props) {
        setPending((current) => current && { ...current, phase: 'checking' });
        const latest = await props.reload();
        if (!latest?.messages.some((item) => item.id === key)) return setError(SEND_UNSURE);
      }
      action.current = undefined;
      // Preserve anything typed while this request was in flight.
      const original = again === undefined ? text : sent.text;
      setText((current) => current === original ? '' : current);
      setSources([]);
      images.forEach(release);
      setImages([]);
      if (present.current && home && row) {
        home.open(row, message);
      } else if (present.current && 'append' in props && acknowledged) {
        if (message) props.append(message);
        else {
          setPending((current) => current && { ...current, phase: 'received' });
          const updated = await props.reload();
          if (!updated?.messages.some((item) => item.id === key)) setError('Your question was received. Reload to see the answer.');
        }
      }
      listChanged();
    } finally {
      setPending(undefined);
      writing.current = false;
    }
  }

  return {
    text, setText, sources, toggleSource, images, attach, removeImage, pending, busy, canSend, setup, signedOut, restricted, working,
    error: over ? tooLong(text.length) : invalidDocument ? 'Remove the unavailable document and choose it again for this request.' : (error ?? limit),
    setupText: SETUP_MISSING,
    send: () => submit(),
    askAgain: (question: string) => submit(question),
  };
}
