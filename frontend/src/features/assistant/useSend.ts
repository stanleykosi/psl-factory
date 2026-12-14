'use client';

// One explicit press has one key, including when the first message needs a new conversation.
// A lost response triggers a read. Only the person can retry a write.
import { useCallback, useEffect, useRef, useState } from 'react';

import { createConversation, fetchConversation, postMessage, uploadAttachment } from './api';
import { IMAGE_LIMIT, IMAGE_TOO_BIG, IMAGE_UNSURE, MAX_IMAGE_BYTES, MAX_IMAGES, MAX_SOURCES, NEW_REFUSED, SEND_UNSURE, SETUP_MISSING, SOURCE_LIMIT, TEXT_LIMIT, TOO_MANY, tooLong } from './labels';
import type { AgentName, Conversation, ConversationRow, Message } from './types';

export type Attachment = {
  id: string; kind: 'document' | 'image'; name: string; src: string; caseId: string;
  state: 'uploading' | 'ready' | 'error'; error?: string; uploadId?: number;
};
export type Pending = { id: string; text: string; at: string; sending: boolean };
type Props = {
  working: boolean;
  listChanged: () => void;
  uploadCaseId?: string;
} & (
  | { home: { agent: AgentName; initialText?: string; prepare: (id: string) => void; open: (row: ConversationRow, message?: Message) => void } }
  | { home?: never; conversationId: string; caseId: string; reload: () => Promise<Conversation | undefined>; append: (message: Message) => void }
);

const notSetUp = (message: string) => /configured model/i.test(message);
const release = (file: Attachment) => { if (file.src) URL.revokeObjectURL(file.src); };

export function useSend(props: Props) {
  const { working, listChanged, home, uploadCaseId } = props;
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
  const action = useRef<{ key: string; signature: string }>(undefined);
  const opening = useRef<{ key: string; row?: ConversationRow }>(undefined);
  const present = useRef(true);
  useEffect(() => {
    present.current = true;
    return () => { present.current = false; };
  }, []);

  const trimmed = text.trim();
  const over = text.length > TEXT_LIMIT;
  const uploading = images.some((file) => file.state === 'uploading');
  const invalidDocument = images.some((file) => file.kind === 'document' && (file.caseId !== uploadCaseId || file.state === 'error'));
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
      const target = document ? uploadCaseId : caseId;
      if (!target || (!document && (uploadCaseId || !file.type.startsWith('image/')))) {
        setLimit(uploadCaseId ? 'Choose a document in the requested format.' : 'Choose an image for this message.');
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
        if (done.kind === 'ok') return patch(id, { state: 'ready', uploadId: done.data.upload_id });
        patch(id, { state: 'error', error: done.kind === 'refused' ? done.error.message : IMAGE_UNSURE });
      });
    }
    setImages((all) => [...all, ...added]);
  }, [caseId, images, patch, uploadCaseId]);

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
    if (writing.current || busy || restricted || signedOut || (again === undefined ? !canSend : !again.trim())) return;
    writing.current = true;
    setError(undefined);
    setSetup(false);
    setLimit(undefined);
    const files = again === undefined ? images.filter((file) => file.state === 'ready') : [];
    const documents = files.filter((file) => file.kind === 'document').map((file) => file.uploadId!);
    const sent = {
      text: again === undefined ? trimmed : again.trim(),
      source_keys: again === undefined ? sources : [],
      image_upload_ids: files.filter((file) => file.kind === 'image').map((file) => file.uploadId!),
      ...(documents.length ? { file_upload_ids: documents } : {}),
    };
    const signature = JSON.stringify(sent);
    if (action.current?.signature !== signature) action.current = { key: crypto.randomUUID(), signature };
    const key = action.current.key;
    setPending({ id: key, text: sent.text, at: new Date().toISOString(), sending: true });
    try {
      let id: string;
      if (!('conversationId' in props)) {
        const home = props.home;
        opening.current ??= { key: crypto.randomUUID() };
        if (!opening.current.row) {
          const created = await createConversation({ agent: home.agent, scope: 'department', idempotency_key: opening.current.key });
          if (created.kind === 'unsure') return setError('The conversation may have opened. Press Send to check it and continue.');
          if (created.kind === 'refused') {
            if (created.error.kind === 'unauthenticated') return setSignedOut(true);
            return setError(created.error.kind === 'forbidden' ? NEW_REFUSED : created.error.message);
          }
          opening.current.row = created.data;
          if (present.current) home.prepare(created.data.conversation_id);
        }
        id = opening.current.row.conversation_id;
      } else id = props.conversationId;
      const result = await postMessage(id, { ...sent, idempotency_key: key });
      if (result.kind === 'refused') {
        const { kind, message } = result.error;
        if (kind === 'unauthenticated') return setSignedOut(true);
        if (kind === 'forbidden') return setRestricted(true);
        if (kind === 'rate_limited') return setError(TOO_MANY);
        if (kind === 'invalid' && notSetUp(message)) return setSetup(true);
        return setError(result.error.fields[0]?.message ?? message);
      }
      if (result.kind === 'unsure') {
        const latest = 'reload' in props ? await props.reload() : await fetchConversation(id).catch(() => undefined);
        if (!latest?.messages.some((message) => message.id === key)) {
          return setError(SEND_UNSURE);
        }
      }
      action.current = undefined;
      if (again === undefined) {
        // Preserve anything typed while this request was in flight.
        setText((current) => current === text ? '' : current);
        setSources([]);
        images.forEach(release);
        setImages([]);
      }
      const message = result.kind === 'ok' && result.data.message?.id === key ? result.data.message : undefined;
      if (present.current && home && opening.current?.row) {
        const row = opening.current.row;
        opening.current = undefined;
        home.open(row, message);
      } else if (present.current && 'append' in props && result.kind === 'ok') {
        if (message) props.append(message);
        else {
          setPending((current) => current && { ...current, sending: false });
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
