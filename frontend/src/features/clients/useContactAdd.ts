'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import type { ApiError } from '@/api/errors';

import { fetchContactOptions, saveProjectContact, type ContactInput, type ContactOptions } from './api';

export type AddState = { status: 'loading' } | { status: 'denied' } | { status: 'ready'; options: ContactOptions };
export type SaveState = { status: 'idle' } | { status: 'saving' } | { status: 'refused'; error: ApiError } | { status: 'unsure' };

/** clients_contact_options (project): the server answers only for people who may record project contacts, so a refusal means no add control. */
export function useContactAdd(caseId: string, onSaved: () => void) {
  const [state, setState] = useState<AddState>({ status: 'loading' });
  const [save, setSave] = useState<SaveState>({ status: 'idle' });
  const pressed = useRef(false);

  const load = useCallback(async () => {
    try {
      setState({ status: 'ready', options: await fetchContactOptions(caseId) });
    } catch {
      setState({ status: 'denied' });
    }
  }, [caseId]);

  useEffect(() => {
    // The effect only starts the request.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const submit = async (evidenceId: number, input: ContactInput): Promise<boolean> => {
    if (state.status !== 'ready' || pressed.current) return false;
    pressed.current = true;
    setSave({ status: 'saving' });
    const outcome = await saveProjectContact(caseId, state.options.revision, evidenceId, input);
    pressed.current = false;
    if (outcome.kind === 'ok') {
      setSave({ status: 'idle' });
      await load();
      onSaved();
      return true;
    }
    setSave(outcome.kind === 'refused' ? { status: 'refused', error: outcome.error } : { status: 'unsure' });
    return false;
  };

  return { state, save, submit, reset: () => setSave({ status: 'idle' }) };
}
