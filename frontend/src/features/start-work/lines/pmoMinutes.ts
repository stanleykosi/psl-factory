// F-92 / 9 Dec 2026: Minutes after a meeting. The meeting reference (MTG-001) and the project's minutes template are chosen by the server; the PM gives the notes and who the minutes are for.
// F-92: The served schema is the JSON route's (`intake.data`); the notes file route takes the same
// template, meeting and audience as its own parts, so those leaves are read from `data` and the rest of `data` (the protocol, the
// evidence id, the publish flag) is left out. The notes file goes with the start to the project's minutes route.
import { engineForm } from '../engine/engine';

export const pmoMinutes = engineForm({
  key: 'pmo-minutes/v1',
  drawerTitle: 'Minutes after a meeting',
  startLabel: 'Start minutes',
  strip: 'data.',
  derivedReference: true,
  skip: ['data.protocol', 'data.evidence_id', 'data.publish', 'data.template_id'],
  labels: { meeting_version_id: { label: 'Updates earlier minutes (leave empty for a new meeting)', empty: 'No earlier minutes on this project. Leave this empty to record a new meeting.' }, audience: { label: 'Who the minutes are for' } },
  sources: { meeting_version_id: { kind: 'sources', field: 'data.meeting_version_id' } },
  needs: ['audience'],
  upload: { name: 'notes_file', label: 'Notes file' },
});
