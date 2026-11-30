'use client';

// F-104B: one resolution packet that includes this source: its kind and version, its members, where it stands, and the review form.
// The three buttons share one note; a press locks all three of this card and no other. Which of them may be pressed by this person
// is the server's answer (the independent-reviewer rule); the page has no role check.
import { useState } from 'react';

import { Button, TextArea } from '@/components';

import { EVIDENCE_LIMIT, PACKET_WORDS, TEXT, VERDICT_WORDS, type Verdict } from './labels';
import { noteHeld, stateLine, verdictsFor, type Claim, type Packet } from './resolutionModel';

export function ResolutionCard({ packet, claims, idle, pending, lock, notice, onReview }: { packet: Packet; claims: Claim[]; idle: boolean; pending: boolean; lock: string | null; notice: React.ReactNode; onReview: (verdict: Verdict, note: string) => void }) {
  const [note, setNote] = useState('');
  const [pressed, setPressed] = useState<Verdict | null>(null);
  const verdicts = verdictsFor(packet);
  const held = lock ?? noteHeld(note);
  return (
    <section className="wr-block" aria-label={`${PACKET_WORDS[packet.mode]}, version ${packet.version}`}>
      <h3 className="wr-head">
        {PACKET_WORDS[packet.mode]} · version {packet.version}
      </h3>
      <ul className="wr-list">
        {packet.members.map((m) => (
          <li key={m.lineage_id}>
            {claims.find((c) => c.id === m.lineage_id)?.source_reference ?? 'Capture'} · {m.disposition}
          </li>
        ))}
      </ul>
      <p className="wr-line">{stateLine(packet)}</p>
      {verdicts.length > 0 && (
        <>
          <TextArea label="Note" limit={EVIDENCE_LIMIT} value={note} onChange={(ev) => setNote(ev.target.value)} />
          <div className="wr-buttons">
            {verdicts.map((verdict) => (
              <Button
                key={verdict}
                kind={verdict === 'confirm' ? 'primary' : 'secondary'}
                disabled={!idle || held !== null}
                busy={pending && pressed === verdict}
                busyLabel="Working…"
                reason={held}
                onClick={() => {
                  setPressed(verdict);
                  onReview(verdict, note);
                }}
              >
                {VERDICT_WORDS[verdict]}
              </Button>
            ))}
          </div>
          <p className="wr-line">{TEXT.reviewNote}</p>
        </>
      )}
      {notice}
    </section>
  );
}
