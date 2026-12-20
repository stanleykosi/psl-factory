'use client';

// Composer (design/system/project/components/ChatMessage, "Composer"): a text box with Send, the focus ring on the
// whole box. Enter sends and Shift+Enter adds a line. Picked mentions show as chips with a remove button above the
// text. The paperclip ("Attach images", D-161) opens the image chooser; each chosen image is a thumbnail with a remove
// button, a busy state while it uploads and its own error line (the caller uploads; this only draws and reports). On-device dictation is opt-in.
// A transcript stays in the field until the person reviews and sends it.
import { useCallback, useId, useLayoutEffect, useRef, useState, type DragEvent, type ReactNode, type RefObject } from 'react';

import { Icon } from './Icon';
import { assignRef, cx, usePhone } from './internal';
import { useDictation } from './useDictation';
import { VisuallyHidden } from './VisuallyHidden';

export type ComposerChip = { id: string; label: string };
export type ComposerImage = { kind?: 'image' | 'document'; id: string; name: string; /** What the thumbnail shows (a local preview). */ src: string; state: 'uploading' | 'ready' | 'error'; /** The server's words, for `error`. */ error?: string };

export function Composer({ agentName, inputRef, value, onChange, onSend, canSend, busy = false, placeholder, error, chips = [], onRemoveChip, toolbar, dictation = false, documents = false, allowDocuments = false, images, onAttach, onRemoveImage, className }: {
  /** Names the box for screen readers: "Message Tola". */
  agentName: string;
  inputRef?: RefObject<HTMLTextAreaElement | null>;
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  /** False while the text is blank or too long; Enter and Send then do nothing. */
  canSend: boolean;
  /** A send is in flight: the button shows the busy squares and presses are ignored. */
  busy?: boolean;
  placeholder?: string;
  /** Shown under the box in a role="alert" (a 422, the length limit). */
  error?: ReactNode;
  chips?: ComposerChip[];
  onRemoveChip?: (id: string) => void;
  toolbar?: ReactNode;
  /** People can dictate an editable draft, using on-device recognition only. */
  dictation?: boolean;
  /** The server has requested a document for the current case. */
  documents?: boolean;
  /** Also allow attaching documents (.pdf, .docx, .xlsx, .csv, .txt) in free-form chat. */
  allowDocuments?: boolean;
  /** The chosen images, in order. */
  images?: ComposerImage[];
  /** Opens the relevant file chooser, then receives the person's selection. */
  onAttach?: (files: File[]) => void;
  onRemoveImage?: (id: string) => void;
  className?: string;
}) {
  const phone = usePhone();
  const errorId = useId();
  const inputId = useId();
  const picker = useRef<HTMLInputElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const setField = useCallback((element: HTMLTextAreaElement | null) => {
    field.current = element;
    assignRef(inputRef, element);
  }, [inputRef]);
  const voice = useDictation(dictation, field, onChange);
  const voiceId = useId();
  const dragDepth = useRef(0);
  const [dragging, setDragging] = useState(false);
  const canDrop = !!onAttach && !busy && !voice.active;
  const hasFiles = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes('Files');
  const handleDragEnter = (event: DragEvent) => {
    if (!canDrop || !hasFiles(event)) return;
    event.preventDefault();
    dragDepth.current += 1;
    setDragging(true);
  };
  const handleDragOver = (event: DragEvent) => {
    if (!canDrop || !hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'copy';
  };
  const handleDragLeave = (event: DragEvent) => {
    if (!canDrop) return;
    event.preventDefault();
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragging(false);
  };
  const handleDrop = (event: DragEvent) => {
    if (!canDrop) return;
    event.preventDefault();
    dragDepth.current = 0;
    setDragging(false);
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length > 0) onAttach?.(files);
  };
  const display = voice.active ? voice.preview : value;
  useLayoutEffect(() => {
    const input = field.current;
    if (!input) return;
    input.style.height = 'auto';
    if (input.scrollHeight > 0) input.style.height = Math.min(168, input.scrollHeight + 2) + 'px';
    if (voice.active) input.scrollTop = input.scrollHeight;
  }, [display, voice.active]);
  const send = () => {
    if (canSend && !busy && !voice.active) {
      voice.clearNotice();
      onSend();
    }
  };
  return (
    <form
      className={cx('cmp-composer', className)}
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      <div
        className={cx('cmp-composer__box', dragging && 'cmp-composer__box--drag')}
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        {dragging && (
          <div className="cmp-composer__drop" role="status">
            <Icon name="doc" />
            <span>{documents || allowDocuments ? 'Drop files to attach (.pdf, .docx, .xlsx, .csv, .txt or images)' : 'Drop images to attach'}</span>
          </div>
        )}
        {chips.length > 0 && (
          <ul className="cmp-composer__chips" aria-label="Mentions">
            {chips.map((chip) => (
              <li key={chip.id} className="cmp-composer__chip">
                {chip.label}
                <button type="button" className="cmp-composer__remove" aria-label={`Remove ${chip.label}`} onClick={() => onRemoveChip?.(chip.id)}>
                  <span aria-hidden="true">×</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {images && images.length > 0 && (
          <ul className="cmp-composer__images" aria-label={documents ? 'Attachments' : 'Images'}>
            {images.map((image) => (
              <li key={image.id} className={cx('cmp-composer__image', `cmp-composer__image--${image.state}`)} aria-busy={image.state === 'uploading' || undefined}>
                <span className={cx('cmp-composer__thumb', image.kind === 'document' && 'cmp-composer__doc')}>
                  {image.kind === 'document' ? (
                    <><Icon name="doc" />{image.name}</>
                  ) : (
                    // eslint-disable-next-line @next/next/no-img-element -- local preview, never sent to another host
                    <img src={image.src} alt={image.name} />
                  )}
                  {image.state === 'uploading' && (
                    <span className="psl-busy cmp-composer__uploading" role="status" aria-label={`Uploading ${image.name}`}>
                      <i />
                      <i />
                      <i />
                    </span>
                  )}
                  <button type="button" className="cmp-composer__remove" aria-label={`Remove ${image.name}`} onClick={() => onRemoveImage?.(image.id)}>
                    <span aria-hidden="true">×</span>
                  </button>
                </span>
                {image.state === 'error' && (
                  <span className="psl-error cmp-composer__imgerr" role="alert">
                    {image.error}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        <VisuallyHidden>
          <label htmlFor={inputId}>Message {agentName}</label>
        </VisuallyHidden>
        <textarea
          ref={setField}
          id={inputId}
          className="cmp-composer__input"
          rows={2}
          value={display}
          readOnly={voice.active}
          placeholder={placeholder}
          aria-invalid={error ? true : undefined}
          aria-describedby={cx(error && errorId, dictation && voice.notice && voiceId) || undefined}
          onChange={(event) => {
            if (voice.active) return;
            voice.clearNotice();
            onChange(event.target.value);
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && voice.active) {
              event.preventDefault();
              voice.discard();
              return;
            }
            if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            send();
          }}
        />
        {dictation && voice.notice && (
          <div className={cx('cmp-speech', voice.active && 'is-listening')}>
            <span id={voiceId} role="status">{voice.notice}</span>
            {voice.active ? (
              <button type="button" className="psl-link cmp-speech__action" aria-label="Discard dictation" onClick={voice.discard}>Discard</button>
            ) : (
              <button type="button" className="psl-iconbtn cmp-speech__action" aria-label="Hide dictation tip" onClick={voice.clearNotice}><Icon name="close" /></button>
            )}
          </div>
        )}
        <div className="cmp-composer__tools">
          {toolbar}
          <span className="cmp-composer__end">
            {onAttach && (
              <>
                <button type="button" className="psl-iconbtn cmp-composer__attach" aria-label={documents ? 'Attach documents' : 'Attach images'} title={documents ? 'Attach documents (.pdf, .docx, .xlsx, .csv, .txt)' : allowDocuments ? 'Attach images or documents (.pdf, .docx, .xlsx, .csv, .txt)' : 'Attach images'} disabled={voice.active || busy} onClick={() => picker.current?.click()}>
                  <svg className="psl-icon" aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="square">
                    <path d="M16 9l-6.5 6.5a3.5 3.5 0 0 1-5-5L11 4a2.3 2.3 0 0 1 3.3 3.3L7.8 13.8a1.2 1.2 0 0 1-1.7-1.7L12 6.2" />
                  </svg>
                </button>
                {/* accept="image/*" lets phones offer the camera as well as the photo library */}
                <input
                  ref={picker}
                  type="file"
                  accept={documents ? '.pdf,.docx,.csv,.xlsx,.txt' : allowDocuments ? 'image/*,.pdf,.docx,.csv,.xlsx,.txt' : 'image/*'}
                  multiple
                  hidden
                  tabIndex={-1}
                  data-cmp-attach=""
                  onChange={(event) => {
                    const files = Array.from(event.target.files ?? []);
                    event.target.value = '';
                    if (files.length > 0) onAttach(files);
                  }}
                />
              </>
            )}
            {dictation && (
              <button
                type="button"
                className={cx('psl-iconbtn cmp-composer__mic', voice.active && 'is-listening', voice.mode === 'install' && 'needs-pack')}
                aria-label={voice.label}
                title={voice.mode === 'install' ? 'Set up on-device dictation. Your browser may download an English speech pack.' : voice.label}
                aria-pressed={voice.active}
                disabled={voice.disabled || (busy && !voice.active)}
                onKeyDown={(event) => {
                  if (event.key === 'Escape' && voice.active) {
                    event.preventDefault();
                    voice.discard();
                  }
                }}
                onClick={() => voice.press(value)}
              >
                <svg className="psl-icon" aria-hidden="true" focusable="false" width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
                  {voice.active ? <rect x="4" y="4" width="12" height="12" fill="currentColor" /> : (
                    <><rect x="7" y="1.6" width="6" height="10.5" rx="3" /><path d="M4 9v1a6 6 0 0 0 12 0V9M10 16v3" /></>
                  )}
                </svg>
                {voice.mode === 'install' && <span>Set up</span>}
                {voice.active && <span>Stop</span>}
              </button>
            )}
            <button type="submit" className="cmp-composer__send" aria-label="Send" aria-disabled={!canSend || busy || voice.active || undefined} aria-busy={busy || undefined}>
              {busy ? (
                <span className="psl-busy" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
              ) : phone ? (
                <Icon name="send" />
              ) : (
                <svg className="psl-icon" aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="square">
                  <path d="M10 16V4M4 10l6-6 6 6" />
                </svg>
              )}
            </button>
          </span>
        </div>
      </div>
      {error && (
        <p className="psl-error" id={errorId} role="alert">
          <Icon name="warn" />
          <span>{error}</span>
        </p>
      )}
    </form>
  );
}
