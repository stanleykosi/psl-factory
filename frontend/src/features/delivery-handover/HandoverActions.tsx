'use client';

// F-117: the handover page's own controls (the adapter's `Actions` slot): Publish to Support, Record Support's reply and Support's own
// acknowledgement. 10 Dec 2026 (L16 boards): Support handover is four stations, one on screen at a time: Handover pack, Review, Send,
// and Support acknowledges. Which station is on screen comes from useViewedStation(), falling back to the live readback state.
// Sending, locking and error words stay useWorkCommand's; the result is told from the re-read, never from the press answer.
import { useState } from 'react';

import { Callout, Tag, useIsPhone } from '@/components';
import { ColHead, FieldRow, RowText } from '@/features/stations/rows';
import { useReference } from '@/features/stations/useReference';
import { useViewedStation } from '@/features/stations/viewing';
import { StaffRecordsBlock } from '@/features/staff-records/StaffRecordsBlock';
import type { LineActionsProps } from '@/features/workspace/adapter';
import { SectionView } from '@/features/workspace/Sections';
import { useWorkCommand } from '@/features/workspace/useWorkCommand';
import { Receipt, ReceiptProblem, StationLayout, type ReceiptLine } from '@/features/work-item/live/StationLayout';

import { AckForm, ReplyForm } from './HandoverForms';
import { handoverSections, TEXT, type Readback } from './handoverModel';
import { Press } from './Press';

import '@/features/stations/stations.css';
import './handover.css';

type Station = 'pack' | 'review' | 'send' | 'ack';
const STATIONS: Station[] = ['pack', 'review', 'send', 'ack'];
const PSL_TO_CONFIRM = 'PSL to confirm';

function stationOf(rb: Readback, canPublish: boolean, canRecord: boolean, canAck: boolean): Station {
  const hasReceipts = (rb.replies?.receipts.length ?? 0) > 0 || (rb.receipt?.receipts.length ?? 0) > 0;
  if (canRecord || canAck || hasReceipts) return 'ack';
  if (canPublish || rb.publication?.can_publish) return 'send';
  if (rb.receipt?.document || rb.publication?.version_id !== null) return 'review';
  return 'pack';
}

export function HandoverActions({ readback, ctx, commands, reload, onAccessLost }: LineActionsProps<Readback>) {
  const send = useWorkCommand({ item: ctx, reload, onAccessLost });
  const viewed = useViewedStation();
  const phone = useIsPhone();
  const publish = commands.find((c) => c.id === 'handover.publish');
  const record = commands.find((c) => c.id === 'handover.record_reply');
  const acknowledge = commands.find((c) => c.id === 'handover.acknowledge');
  const [closed, setClosed] = useState(false);
  const notice = send.notice;

  const station: Station = STATIONS.find((s) => s === viewed) ?? stationOf(readback, Boolean(publish), Boolean(record), Boolean(acknowledge));
  const allSections = handoverSections(readback, ctx);
  const byKey = new Map(allSections.map((s) => [s.key, s]));
  const visibleKeys =
    station === 'pack'
      ? new Set(['state', 'document'])
      : station === 'review'
        ? new Set(['state', 'document'])
        : station === 'send'
          ? new Set(['state'])
          : new Set(['state', 'replies', 'gaps', 'receipt']);
  const refSections = allSections.filter((s) => !visibleKeys.has(s.key));
  const reference = useReference(
    refSections.length > 0
      ? [
          {
            key: 'records',
            label: 'Handover records',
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

  const doc = readback.receipt?.document ?? null;
  const replyRows = readback.replies?.receipts ?? [];
  const ackRows = readback.receipt?.receipts ?? [];
  const totalReceivers = Math.max(replyRows.length, ackRows.length);
  const receivedCount =
    replyRows.length > 0
      ? replyRows.filter((r) => r.status === 'received').length
      : ackRows.filter((r) => r.status === 'received').length;
  const latestWithGaps = replyRows.find((r) => r.status === 'gaps');
  const gapCount = latestWithGaps?.reply?.gaps.length ?? 0;

  const packLines: ReceiptLine[] = [
    { key: 'sections', label: 'Pack sections', value: doc ? doc.sections.length : PSL_TO_CONFIRM },
    { key: 'records', label: 'Supporting records', value: doc ? doc.supporting_records.length : PSL_TO_CONFIRM },
    { key: 'contacts', label: 'Support contacts', value: PSL_TO_CONFIRM },
    { key: 'next', label: 'Next step', value: doc ? 'Review and send' : 'Drafting pack' },
  ];

  const reviewLines: ReceiptLine[] = [
    { key: 'doc', label: 'Handover pack', value: doc ? `${doc.title} · v${doc.version}` : readback.publication?.version_id ? `Version #${readback.publication.version_id}` : 'Not drafted yet' },
    { key: 'next', label: 'Next step', value: publish ? 'Send to support' : totalReceivers > 0 ? 'Support acknowledges' : 'Waiting' },
  ];

  const sendLines: ReceiptLine[] = [
    { key: 'doc', label: 'Handover pack', value: doc ? `${doc.title} · v${doc.version}` : readback.publication?.version_id ? `Version #${readback.publication.version_id}` : 'Not drafted yet' },
    { key: 'receivers', label: 'Recipients recorded', value: totalReceivers > 0 ? totalReceivers : 'Not sent yet' },
    { key: 'next', label: 'Next step', value: totalReceivers > 0 ? 'Support acknowledges' : 'Publish to Support' },
  ];

  const ackLines: ReceiptLine[] = [
    { key: 'ack', label: 'Acknowledged', value: totalReceivers > 0 ? `${receivedCount} of ${totalReceivers}` : '0' },
    { key: 'gaps', label: 'Gaps listed', value: gapCount },
    { key: 'status', label: 'Support owns it', value: totalReceivers > 0 && receivedCount === totalReceivers ? 'Yes' : 'Not yet' },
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
        {station === 'pack' && (
          <StationLayout
            id="station-pack"
            label="Handover pack"
            title={phone ? <span><strong>Handover pack.</strong> Read only</span> : 'Handover pack · read only'}
            badge={doc ? <Tag tone="done">VERSION {doc.version}</Tag> : undefined}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {byKey.get('document') ? (
                  <SectionView section={byKey.get('document')!} level={2} />
                ) : (
                  <>
                    <ColHead title="Handover pack" note="Contents" />
                    <FieldRow label="Runbooks">
                      <RowText label="Runbooks">{PSL_TO_CONFIRM}</RowText>
                    </FieldRow>
                    <FieldRow label="Who to call">
                      <RowText label="Who to call">{PSL_TO_CONFIRM}</RowText>
                    </FieldRow>
                    <FieldRow label="Where things live">
                      <RowText label="Where things live">{PSL_TO_CONFIRM}</RowText>
                    </FieldRow>
                  </>
                )}
                <p className="st-foot">The handover pack collects runbooks, contacts and environment notes from the project’s records.</p>
              </>
            }
            receipt={<Receipt title="Pack · updates as you change" lines={packLines} card={phone} note="Gaps stay visible on the pack until confirmed." reference={reference.links} />}
          />
        )}

        {station === 'review' && (
          <StationLayout
            id="station-review"
            label="Handover review"
            title={phone ? <span><strong>What goes to support.</strong> Read only</span> : 'What goes to support · read only'}
            badge={doc ? <Tag tone="done">VERSION {doc.version}</Tag> : undefined}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {byKey.get('document') && <SectionView section={byKey.get('document')!} level={2} />}
                <StaffRecordsBlock staff={readback.staff} />
                <p className="st-foot">The handover pack is reviewed before it is published to Support.</p>
              </>
            }
            receipt={<Receipt title="Review · read only" lines={reviewLines} card={phone} note="Once approved, the pack moves to Send." reference={reference.links} />}
          />
        )}

        {station === 'send' && (
          <StationLayout
            id="station-send"
            label="Send to support"
            title={phone ? <span><strong>Send to support.</strong> {publish ? 'Your turn' : 'Read only'}</span> : `Send to support · ${publish ? 'your turn' : 'read only'}`}
            badge={publish ? <Tag tone="person">YOUR TURN</Tag> : totalReceivers > 0 ? <Tag tone="done">SENT</Tag> : undefined}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                <StaffRecordsBlock staff={readback.staff} />
                {publish && (
                  <section className="wr-block" aria-label="Publish to Support">
                    <h3 className="wr-head">Next</h3>
                    <p className="wr-line">{TEXT.consequence}</p>
                    <div className="wr-buttons">
                      <Press send={send} command={publish} label="Publish to Support" held={null} onPress={() => void send.run(publish)} />
                    </div>
                  </section>
                )}
                <p className="st-foot">After publishing, Support replies on the next station to confirm receipt or list gaps.</p>
              </>
            }
            receipt={<Receipt title="Send · updates as you change" lines={sendLines} card={phone} note="Handover completes once every named receiver acknowledges receipt." reference={reference.links} />}
          />
        )}

        {station === 'ack' && (
          <StationLayout
            id="station-ack"
            label="Support acknowledges"
            title={phone ? <span><strong>Support acknowledgement.</strong> {totalReceivers > 0 && receivedCount === totalReceivers ? 'Received' : 'Waiting'}</span> : `Support acknowledgement · ${totalReceivers > 0 && receivedCount === totalReceivers ? 'received' : 'waiting'}`}
            badge={totalReceivers > 0 && receivedCount === totalReceivers ? <Tag tone="done">RECEIVED</Tag> : <Tag tone="person">{receivedCount} OF {totalReceivers} REPLIED</Tag>}
            work={
              <>
                {byKey.get('state') && <SectionView section={byKey.get('state')!} level={2} />}
                {byKey.get('replies') && <SectionView section={byKey.get('replies')!} level={2} />}
                {byKey.get('gaps') && <SectionView section={byKey.get('gaps')!} level={2} />}
                {byKey.get('receipt') && <SectionView section={byKey.get('receipt')!} level={2} />}
                <StaffRecordsBlock staff={readback.staff} />
                {record && readback.replies && <ReplyForm replies={readback.replies} send={send} command={record} closed={closed} onClosed={setClosed} />}
                {acknowledge && readback.receipt && <AckForm receipt={readback.receipt} send={send} command={acknowledge} />}
                <p className="st-foot">Handover is complete when every named receiver has acknowledged receipt.</p>
              </>
            }
            receipt={<Receipt title="Acknowledgement · updates as you change" lines={ackLines} card={phone} note="Full handover pack details sit behind Reference." reference={reference.links} />}
          />
        )}

        {reference.drawer}
      </div>
    </ReceiptProblem.Provider>
  );
}
