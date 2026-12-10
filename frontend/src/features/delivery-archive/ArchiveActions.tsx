'use client';

// F-116: the archive page's own controls (the adapter's `Actions` slot): start the archive from a reviewed source list, the files by group
// with "Look up" and "Copy again" on the files the read offers them for. 10 Dec 2026 (L17 boards): Project archive is two stations, one
// on screen at a time: Inventory (Tola's check of the project's sources) and Archive (the storage rule, files and recovery).
// Sending, locking and error words stay useWorkCommand's; the result is told from the re-read, never from the press answer.
import { useState, type ReactNode } from 'react';

import { AgentAvatar, Button, Callout, Checkbox, Disclosure, Tag, useIsPhone } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import type { CommandDescriptor, LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import {
  archiveSections,
  canLookup,
  canRetry,
  chosenSources,
  defaultSources,
  filesToCheck,
  groupsOf,
  receiptLabel,
  sourceLabel,
  startHeld,
  STATE_WORDS,
  stateOf,
  TEXT,
  type Archive,
  type ArchiveFile,
} from './archiveModel';

import '@/features/stations/stations.css';
import './archive.css';

type Station = 'inventory' | 'archive';
const PSL_TO_CONFIRM = 'PSL to confirm';

const who = (title: ReactNode) => (
  <span className="sl-work__who">
    <AgentAvatar agent="tola" size={32} />
    {title}
  </span>
);

function stationOf(a: Archive): Station {
  if (a.files.length > 0 || a.verified) return 'archive';
  return 'inventory';
}

export function ArchiveActions({ readback: a, ctx, commands, reload, onAccessLost }: LineActionsProps<Archive>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const station: Station = viewed === 'inventory' || viewed === 'archive' ? viewed : stationOf(a);
  const [picked, setPicked] = useState<number[] | null>(null);
  const [queued, setQueued] = useState(false);
  const byId = (id: string) => commands.find((c) => c.id === id);
  const sources = picked ?? defaultSources(a);
  // a write that may have happened locks every archive control until the page is re-read
  const locked = commands.some((c) => send.lockedReason(c.id) !== null);

  const reasonFor = (c: CommandDescriptor, held: string | null) => c.disabledReason ?? send.lockedReason(c.id) ?? (locked ? TEXT.locked : null) ?? held;
  const press = (c: CommandDescriptor, label: string, held: string | null, onPress: () => void, kind: 'primary' | 'secondary' = 'secondary') => {
    const reason = reasonFor(c, held);
    return (
      <Button key={c.id} kind={kind} size="sm" disabled={send.busy || reason !== null} busy={send.pending === c.id} busyLabel="Working…" reason={reason} onClick={onPress}>
        {label}
      </Button>
    );
  };

  const start = byId('archive.reserve');
  const startNow = async () => {
    if (!start) return;
    setQueued(false);
    if ((await send.run(start, { source_ids: chosenSources(a, sources) })) === 'sent') setQueued(true);
  };
  const toggle = (id: number) => setPicked(sources.includes(id) ? sources.filter((s) => s !== id) : [...sources, id]);

  const check = (f: ArchiveFile) => {
    if (f.job === null) return null;
    const lookup = canLookup(f) ? byId(`archive.lookup.${f.job.id}`) : undefined;
    const retry = canRetry(f) ? byId(`archive.retry.${f.job.id}`) : undefined;
    if (!lookup && !retry) return null;
    return (
      <div className="wr-buttons">
        {lookup && press(lookup, 'Look up', null, () => void send.run(lookup))}
        {retry && press(retry, 'Copy again', null, () => void send.run(retry))}
      </div>
    );
  };

  const allSections = archiveSections(a, ctx);
  const byKey = new Map(allSections.map((s) => [s.key, s]));
  const visibleKeys = station === 'inventory' ? new Set(['status', 'store']) : new Set(['status', 'archive-index', 'store', 'next']);
  const refSections = allSections.filter((s) => !visibleKeys.has(s.key));
  const reference = useReference(
    refSections.length > 0
      ? [
          {
            key: 'records',
            label: 'Archive records',
            body: (
              <>
                {refSections.map((section) => (
                  <SectionView key={section.key} section={section} level={3} />
                ))}
              </>
            ),
          },
        ]
      : [],
  );

  const toCheck = filesToCheck(a).length;
  const archivedCount = a.files.filter((f) => stateOf(f) === 'confirmed').length;
  const notice = send.notice;

  const inventoryLines: ReceiptLine[] = [
    { key: 'sources', label: 'Sources listed', value: a.sources.length },
    { key: 'selected', label: 'Selected to archive', value: chosenSources(a, sources).length },
    { key: 'files', label: 'Files recorded', value: a.files.length },
    { key: 'store', label: 'Archive store', value: a.store ?? PSL_TO_CONFIRM },
  ];

  const archiveLines: ReceiptLine[] = [
    { key: 'total', label: 'Files in archive', value: a.files.length },
    { key: 'copied', label: 'Copied', value: archivedCount },
    { key: 'check', label: 'Need checking', value: toCheck },
    { key: 'retention', label: 'Retention period', value: PSL_TO_CONFIRM },
    { key: 'verified', label: 'Status', value: a.verified ? 'Verified' : a.files.length > 0 ? 'In progress' : 'Not started' },
  ];

  const errorBanner = notice?.kind === 'error' && (
    <Callout kind="problem">
      {notice.text}
      {notice.detail && <> {notice.detail}</>}
    </Callout>
  );

  return (
    <ReceiptProblem.Provider value={null}>
      <div className="wr-actions">
        {errorBanner}
        {station === 'inventory' && (
          <StationLayout
            id="station-inventory"
            label="Project inventory"
            title={who(phone ? <span><strong>Tola’s inventory.</strong> {a.can_reserve ? 'Choose sources' : 'Read only'}</span> : `Tola’s inventory · ${a.can_reserve ? 'choose sources' : 'read only'}`)}
            badge={a.verified ? <Tag tone="done">ARCHIVED</Tag> : a.can_reserve ? <Tag tone="person">YOUR TURN</Tag> : undefined}
            work={
              <>
                {byKey.get('status') && <SectionView section={byKey.get('status')!} level={2} />}
                {a.can_reserve && start ? (
                  <section className="wr-block" aria-label="Start the archive">
                    <h3 className="wr-head">Start the archive</h3>
                    <p className="wr-line">{TEXT.review}</p>
                    {a.sources.map((s) => (
                      <Checkbox key={s.id} label={s.label} checked={sources.includes(s.id)} disabled={send.busy} onChange={() => toggle(s.id)} />
                    ))}
                    <div className="wr-buttons">{press(start, 'Start archive', startHeld(a, sources), () => void startNow(), 'primary')}</div>
                  </section>
                ) : (
                  a.sources.length > 0 && (
                    <>
                      <ColHead title="Project sources" note={`${a.sources.length} listed`} />
                      {a.sources.map((s) => (
                        <FieldRow key={s.id} label={s.label}>
                          <RowText label={s.label}>{a.required_source_ids.includes(s.id) ? 'Required' : 'Optional'}</RowText>
                        </FieldRow>
                      ))}
                    </>
                  )
                )}
                {queued && (
                  <p className="wr-line" role="status">
                    {TEXT.queued}
                  </p>
                )}
                {byKey.get('store') && <SectionView section={byKey.get('store')!} level={2} />}
                <p className="st-foot">Leaving a source out omits it from the archive copy; nothing on the project is erased.</p>
              </>
            }
            receipt={
              <Receipt
                title="Inventory · updates as you change"
                lines={inventoryLines}
                card={phone}
                note="Missing items stay recorded in the archive index so nobody thinks they were stored."
                reference={reference.links}
              />
            }
          />
        )}

        {station === 'archive' && (
          <StationLayout
            id="station-archive"
            label="Archive"
            title={phone ? <span><strong>Archive the project.</strong> Check the storage rule</span> : 'Archive the project · check the storage rule'}
            badge={a.verified ? <Tag tone="done">VERIFIED</Tag> : toCheck > 0 ? <Tag tone="person">{toCheck} TO CHECK</Tag> : <Tag tone="agent">IN PROGRESS</Tag>}
            work={
              <>
                {byKey.get('status') && <SectionView section={byKey.get('status')!} level={2} />}
                {byKey.get('archive-index') && <SectionView section={byKey.get('archive-index')!} level={2} />}
                <ColHead title="Storage rule" note={a.store ? 'Configured' : PSL_TO_CONFIRM} />
                <FieldRow label="Where it is kept" why="Confirmed copies are written to PSL’s configured archive store.">
                  <RowText label="Where it is kept">{a.store ?? PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                <FieldRow label="How long it is kept" why="Retention period is not configured in PSL’s rules yet, so it stays PSL to confirm.">
                  <RowText label="How long it is kept">{PSL_TO_CONFIRM}</RowText>
                </FieldRow>
                {byKey.get('store') && <SectionView section={byKey.get('store')!} level={2} />}
                {a.can_reserve && start && (
                  <section className="wr-block" aria-label="Start the archive">
                    <h3 className="wr-head">Start the archive</h3>
                    <p className="wr-line">{TEXT.review}</p>
                    {a.sources.map((s) => (
                      <Checkbox key={s.id} label={s.label} checked={sources.includes(s.id)} disabled={send.busy} onChange={() => toggle(s.id)} />
                    ))}
                    <div className="wr-buttons">{press(start, 'Start archive', startHeld(a, sources), () => void startNow(), 'primary')}</div>
                  </section>
                )}
                {queued && (
                  <p className="wr-line" role="status">
                    {TEXT.queued}
                  </p>
                )}
                {a.files.length > 0 && (
                  <section className="wr-block" aria-label="Archive files">
                    <h3 className="wr-head">Files</h3>
                    {toCheck > 0 && <p className="wr-line">{TEXT.checkIntro}</p>}
                    {groupsOf(a).map((g) => (
                      <Disclosure key={g.name} summary={`${g.name} · ${g.files.length} ${g.files.length === 1 ? 'file' : 'files'} · ${g.state}`} defaultOpen={g.files.some((f) => f.job?.state === 'unknown' || f.job?.state === 'missing')}>
                        {g.files.map((f) => (
                          <div key={f.id} className="wr-block">
                            <p className="wr-text">{f.name}</p>
                            <p className="wr-line">
                              {[f.status, STATE_WORDS[stateOf(f)], sourceLabel(f), receiptLabel(f)].filter((x) => x !== null && x !== '').join(' · ')}
                            </p>
                            {check(f)}
                          </div>
                        ))}
                      </Disclosure>
                    ))}
                  </section>
                )}
                {byKey.get('next') && <SectionView section={byKey.get('next')!} level={2} />}
                <p className="st-foot">Money records stay with Finance and are only linked. Closure reads from the verified archive.</p>
              </>
            }
            receipt={
              <Receipt
                title="Archive · updates as you change"
                lines={archiveLines}
                card={phone}
                note="After archiving is verified, the project folder stays read only and closure can proceed."
                reference={reference.links}
              />
            }
          />
        )}

        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}
