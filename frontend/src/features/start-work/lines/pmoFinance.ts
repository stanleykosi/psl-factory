// The served schema determines which routes are available and whether a due date is required.
// All amounts come from underlying records, including for accepted service usage.
import { engineForm } from '../engine/engine';

export const pmoFinance = engineForm({
  key: 'pmo-finance/v1',
  drawerTitle: 'Prepare an invoice',
  startLabel: 'Start invoice',
  projectBound: ['due_date'],
  labels: {
    mode: { label: 'Start from', valueLabels: { signing: 'An amount due on signing', completion: 'A completed milestone', preparation: 'An existing preparation', usage: 'Accepted service usage' } },
    coverage_id: { label: 'Billing coverage', emptyLink: {
      text: 'No billing coverage is available. Ask Finance to confirm the services and dates covered by the agreement.',
      label: 'Review project billing', path: '/money',
    } },
    handoff_id: { label: 'Milestone handoff', emptyLink: {
      text: 'Ask the project lead to mark the milestone complete and send it to Finance for billing.',
      label: 'Open the project', path: '',
    } },
    preparation_id: { label: 'Billing preparation', empty: 'No preparation is available. Choose the original billing source under Start from, or check the project for an invoice already in progress.' },
    usage_id: { label: 'Accepted usage report', emptyLink: {
      text: 'No unbilled usage report is ready. Ask the service team for the reviewed usage and Finance to confirm billing coverage and prices. A recorded fee alone cannot be invoiced.',
      label: 'Review project billing', path: '/money',
    } },
    invoice_id: { label: 'Invoice', empty: 'There is no existing invoice to select. Leave this field blank to start a new one.' },
    due_date: { label: 'Due date' },
  },
  parents: { invoice_id: 'preparation_id' },
  sources: {
    coverage_id: { kind: 'sources', field: 'coverage_id' },
    handoff_id: { kind: 'sources', field: 'handoff_id' },
    preparation_id: { kind: 'sources', field: 'preparation_id' },
    usage_id: { kind: 'sources', field: 'usage_id' },
    invoice_id: { kind: 'sources', field: 'invoice_id' },
  },
  needs: ['mode'],
});
