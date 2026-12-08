// 8 Dec 2026: Request a change. One step records the change and starts its work: add a module to the project's agreed scope, or change one
// that is already there. The server numbers the change (CR-001, CR-002 ...), so no reference is asked for; only a change that is closed with
// signatures and verified alters the project's module list.
import { engineForm } from '../engine/engine';

export const pmoChange = engineForm({
  key: 'pmo-change/v1',
  drawerTitle: 'Request a change',
  startLabel: 'Start change',
  labels: {
    mode: { label: 'What is changing?', valueLabels: { add: 'Add a module', change: 'Change a module' } },
    module_type: { label: 'Type of module', valueLabels: { design: 'Design deliverable', development: 'Development deliverable', core: 'Core functional module' } },
    module_id: { label: 'Module to change', empty: 'This project has no modules listed yet. They come from the scope agreed on the Costing line.' },
    name: { label: 'Module name' },
    description: { label: 'What it should do', multiline: true },
    reason: { label: 'Why it is needed', multiline: true },
    requested_by: { label: 'Who asked for it', valueLabels: { Client: 'Client', Internal: 'Internal' } },
    evidence_id: { label: 'Supporting file', empty: 'No files on this project to attach.' },
  },
  sources: {
    module_id: { kind: 'sources', field: 'module_id' },
    evidence_id: { kind: 'sources', field: 'evidence_id' },
  },
  needs: ['mode'],
});
