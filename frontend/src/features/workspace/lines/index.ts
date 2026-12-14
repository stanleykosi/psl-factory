// The one place line adapters are registered. The work item page imports only this file; a line adds one import (or one
// registerLineAdapter call) here, in its own commit.
import { registerLineAdapter, type LineAdapter } from '../adapter';
import { bidAnswersAdapter } from '../bidAnswersAdapter';
import { bidSubmissionAdapter } from '../bidSubmissionAdapter';
import { contractAdapter } from '@/features/projects/SupportContract';
import { bidReviewAdapter } from '../BidReviewActions';
import { weeklyReportAdapter } from '../weeklyReportAdapter';
import '@/features/issue-followup/issueFollowupAdapter'; // F-111 (lane D): self-registers on import
import '@/features/forecast/forecastAdapter'; // F-103 (lane D): self-registers on import
import '@/features/engagement/engagementAdapter'; // F-97: self-registers on import
import '@/features/engagement/planningAdapter'; // F-97: self-registers on import
import '@/features/response/commercialAdapter'; // F-136: self-registers on import
import '@/features/costing/costingAdapter'; // F-99: self-registers on import
import '@/features/costing/commercialDecisionsAdapter'; // 3 Dec 2026: commercial approvals, self-registers on import
import '@/features/costing/projectRatesAdapter'; // 4 Dec 2026: a different rate for one role on one project, self-registers on import
import '@/features/costing/proposalDiscountAdapter'; // 4 Dec 2026: discount agreed with the client, self-registers on import
import '@/features/costing/sowAdapter'; // 5 Dec 2026: the client SOW in PSL's layout, self-registers on import
import '@/features/fixed-assets/assetsAdapter'; // F-102: self-registers on import
import '../invoiceAdapter'; // F-90: self-registers on import
import '../incomeSchedulesAdapter'; // F-101: self-registers on import
import '@/features/delivery-release/releaseAdapter'; // F-113B: self-registers on import
import '@/features/go-live/goLiveAdapter'; // F-114: self-registers on import
import '@/features/hypercare/hypercareAdapter'; // F-115: self-registers on import
import '@/features/delivery-handover/handoverAdapter'; // F-117: self-registers on import
import '@/features/delivery-archive/archiveAdapter'; // F-116: self-registers on import
import '@/features/delivery-closure/closureAdapter'; // F-118: self-registers on import
import '@/features/change-request/changeAdapter'; // F-112: self-registers on import
import '@/features/finance/business-units/businessUnitsAdapter'; // F-107: self-registers on import
import '@/features/accounts-intake/accountingAdapter'; // F-105: self-registers on import
import '@/features/leadership-report/leadershipAdapter'; // F-122: self-registers on import
import '@/features/escalation/escalationAdapter'; // F-121: self-registers on import
import '@/features/ledger-source/ledgerSourceAdapter'; // F-104: self-registers on import
import '@/features/emergency/emergencyAdapter'; // F-69: self-registers on import
import '@/features/payroll-run/payrollRunAdapter'; // F-110: self-registers on import
import '@/features/ledger-source-resolution/ledgerResolutionAdapter'; // F-104B: replaces F-104's Actions, self-registers on import
import '@/features/minutes/minutesAdapter'; // line 8: minutes confirm, review, send record; self-registers on import
import '@/features/finance/ledger-stations/ledgerStationsAdapter'; // 14 Dec 2026: the ledger line's two stations (FL2), replaces F-104B's Actions on a station page, self-registers on import
import '@/features/finance/ledger-stations/laterAdapter'; // 14 Dec 2026: the ledger line's Trial balance, Business units and Review unit totals stations (FL2), self-registers on import
import '@/features/finance/accounts-stations/accountsStationsAdapter'; // 14 Dec 2026: the accounts line's three stations (FL3), replaces F-105's Actions on a station page, self-registers on import
import '@/features/finance/invoice-stations/invoiceStationsAdapter'; // 14 Dec 2026: the invoice line's three stations, self-registers on import
import '@/features/finance/ppe-stations/ppeStationsAdapter'; // 14 Dec 2026: the fixed asset line's five stations (FL4), self-registers on import
import '@/features/finance/schedules-stations/schedulesStationsAdapter'; // 14 Dec 2026: the schedules line's stations (FL5), self-registers on import
import '@/features/finance/forecast-stations/forecastStationsAdapter'; // 14 Dec 2026: the cash forecast line's stations (FL8), self-registers on import
import '@/features/finance/stations/payroll/payrollStationsAdapter'; // 14 Dec 2026: the payroll line's seven stations, self-registers on import
import '@/features/finance/stations/bu/buStationsAdapter'; // 14 Dec 2026: the business-unit report's eight stations, self-registers on import
import './stationReadbacks'; // Readback panels for minutes, bid outcomes, security estimate & client testing pack

registerLineAdapter(weeklyReportAdapter as LineAdapter);
registerLineAdapter(bidAnswersAdapter as LineAdapter);
registerLineAdapter(bidSubmissionAdapter as LineAdapter);
registerLineAdapter(bidReviewAdapter as LineAdapter);
registerLineAdapter(contractAdapter as LineAdapter);
