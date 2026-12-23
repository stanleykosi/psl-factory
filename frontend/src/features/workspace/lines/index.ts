// Literal imports keep unrelated workflows out of the initial work-item graph.
// For layered panels select the final station adapter, independent of import order.
import { adapterFor, registerLineAdapter, type LineAdapter } from '../adapter';

const loaders: Record<string, () => Promise<LineAdapter | undefined>> = {
  'bid-answers': () => import('../bidAnswersAdapter').then(m => m.bidAnswersAdapter as LineAdapter),
  'bid-submission': () => import('../bidSubmissionAdapter').then(m => m.bidSubmissionAdapter as LineAdapter),
  'support-contract': () => import('@/features/projects/SupportContract').then(m => m.contractAdapter as LineAdapter),
  'bid-review': () => import('../BidReviewActions').then(m => m.bidReviewAdapter as LineAdapter),
  'weekly-report': () => import('../weeklyReportAdapter').then(m => m.weeklyReportAdapter as LineAdapter),
  'issue-followup': () => import('@/features/issue-followup/issueFollowupAdapter').then(m => m.issueFollowupAdapter as LineAdapter),
  'forecast': () => import('@/features/forecast/forecastAdapter').then(m => m.forecastAdapter as LineAdapter),
  'engagement': () => import('@/features/engagement/engagementAdapter').then(m => m.engagementAdapter as LineAdapter),
  'planning-owner-requests': () => import('@/features/engagement/planningAdapter').then(m => m.planningAdapter as LineAdapter),
  'commercial-response': () => import('@/features/response/commercialAdapter').then(m => m.commercialAdapter as LineAdapter),
  'bid-pricing': () => import('@/features/costing/costingAdapter').then(m => m.costingAdapter as LineAdapter),
  'commercial-decisions': () => import('@/features/costing/commercialDecisionsAdapter').then(m => m.commercialDecisionsAdapter as LineAdapter),
  'project-rates': () => import('@/features/costing/projectRatesAdapter').then(m => m.projectRatesAdapter as LineAdapter),
  'proposal-discount': () => import('@/features/costing/proposalDiscountAdapter').then(m => m.proposalDiscountAdapter as LineAdapter),
  'sow': () => import('@/features/costing/sowAdapter').then(m => m.sowAdapter as LineAdapter),
  'assets': () => import('@/features/fixed-assets/assetsAdapter').then(m => m.assetsAdapter as LineAdapter),
  'invoice': () => import('../invoiceAdapter').then(m => m.invoiceAdapter as LineAdapter),
  'finance-schedule': () => import('../incomeSchedulesAdapter').then(m => m.incomeSchedulesAdapter as LineAdapter),
  'release-register': () => import('@/features/delivery-release/releaseAdapter').then(m => m.releaseAdapter as LineAdapter),
  'go-live-signoff': () => import('@/features/go-live/goLiveAdapter').then(m => m.goLiveAdapter as LineAdapter),
  'stability': () => import('@/features/hypercare/hypercareAdapter').then(m => m.stabilityAdapter as LineAdapter),
  'stability/events': () => import('@/features/hypercare/hypercareAdapter').then(m => m.eventsAdapter as LineAdapter),
  'support-replies': () => import('@/features/delivery-handover/handoverAdapter').then(m => m.handoverAdapter as LineAdapter),
  'archive-files': () => import('@/features/delivery-archive/archiveAdapter').then(m => m.archiveAdapter as LineAdapter),
  'closure-checklist': () => import('@/features/delivery-closure/closureAdapter').then(m => m.closureAdapter as LineAdapter),
  'change': () => import('@/features/change-request/changeAdapter').then(m => m.changeAdapter as LineAdapter),
  'business-units': () => import('@/features/finance/business-units/businessUnitsAdapter').then(m => m.businessUnitsAdapter as LineAdapter),
  'leadership-report': () => import('@/features/leadership-report/leadershipAdapter').then(m => m.leadershipAdapter as LineAdapter),
  'escalation': () => import('@/features/escalation/escalationAdapter').then(m => m.escalationAdapter as LineAdapter),
  'emergency': () => import('@/features/emergency/emergencyAdapter').then(m => m.emergencyAdapter as LineAdapter),
  'payroll-operations': () => import('@/features/payroll-run/payrollRunAdapter').then(m => m.payrollRunAdapter as LineAdapter),
  'payroll-recovery': () => import('@/features/payroll-run/payrollRunAdapter').then(m => m.payrollRecoveryAdapter as LineAdapter),
  'minutes': () => import('@/features/minutes/minutesAdapter').then(m => m.minutesAdapter as LineAdapter),
  'incumbent-reference': () => import('@/features/finance/ledger-stations/ledgerStationsAdapter').then(m => m.ledgerStationsAdapter as LineAdapter),
  'ledger-stations': () => import('@/features/finance/ledger-stations/laterAdapter').then(m => m.laterStationsAdapter as LineAdapter),
  'accounting': () => import('@/features/finance/accounts-stations/accountsStationsAdapter').then(m => m.accountsStationsAdapter as LineAdapter),
  'invoice-stations': () => import('@/features/finance/invoice-stations/invoiceStationsAdapter').then(m => m.invoiceStationsAdapter as LineAdapter),
  'ppe-stations': () => import('@/features/finance/ppe-stations/ppeStationsAdapter').then(m => m.ppeStationsAdapter as LineAdapter),
  'schedules-stations': () => import('@/features/finance/schedules-stations/schedulesStationsAdapter').then(m => m.schedulesStationsAdapter as LineAdapter),
  'forecast-stations': () => import('@/features/finance/forecast-stations/forecastStationsAdapter').then(m => m.forecastStationsAdapter as LineAdapter),
  'payroll-stations': () => import('@/features/finance/stations/payroll/payrollStationsAdapter').then(m => m.payrollStationsAdapter as LineAdapter),
  'bu-stations': () => import('@/features/finance/stations/bu/buStationsAdapter').then(m => m.buStationsAdapter as LineAdapter),
  'invoice-milestone-proof': () => import('./stationReadbacks').then(() => adapterFor('invoice-milestone-proof')),
  'invoice-draft-stop': () => import('./stationReadbacks').then(() => adapterFor('invoice-draft-stop')),
  'bid-outcomes': () => import('./stationReadbacks').then(() => adapterFor('bid-outcomes')),
  'security-estimate': () => import('./stationReadbacks').then(() => adapterFor('security-estimate')),
  'client-testing-pack': () => import('./stationReadbacks').then(() => adapterFor('client-testing-pack')),
};

export function hasAdapter(key: string) {
  return Object.hasOwn(loaders, key) || !!adapterFor(key);
}

export async function loadAdapter(key: string): Promise<LineAdapter | undefined> {
  if (!Object.hasOwn(loaders, key)) return adapterFor(key);
  const adapter = await loaders[key]();
  if (adapter && adapter.key === key) registerLineAdapter(adapter);
  return adapter;
}
