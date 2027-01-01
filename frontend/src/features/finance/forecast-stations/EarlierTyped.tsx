'use client';

// What the person typed before the forecast was redrafted from corrected books: read only. "Use again" puts a row or balance into the
// draft on screen; nothing counts until it is saved.
import { Button } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';

export type EarlierLine = { id: string; label: string; detail: string; why: string; held?: string; use?: () => void };

export function EarlierTyped({ lines, readOnly }: { lines: EarlierLine[]; readOnly: boolean }) {
  if (lines.length === 0) return null;
  return (
    <>
      <ColHead title="Typed before the books changed" note="Not counted until you use it and save" />
      {lines.map((line) => (
        <FieldRow key={line.id} label={line.label} bare>
          <RowText label={`${line.label}, typed before`}>
            <strong>{line.label}</strong> {line.detail} <span className="fls-aside">“{line.why}”</span>
          </RowText>
          {line.use ? (
            !readOnly && (
              <Button kind="secondary" aria-label={`Use ${line.label} again`} onClick={line.use} disabled={!!line.held} reason={line.held}>
                Use again
              </Button>
            )
          ) : (
            <span className="fls-aside">Not in the new draft</span>
          )}
        </FieldRow>
      ))}
    </>
  );
}
