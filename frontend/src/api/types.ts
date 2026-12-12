import type { paths as livePaths } from './live-schema';
import type { paths } from './schema';

// The frame reads the live contract (D-172); the rest of the types stay on v7.
export type Me = livePaths['/api/v1/me']['get']['responses'][200]['content']['application/json'];
export type DestinationKey = 'my_work' | 'projects' | 'overview' | 'setup' | 'clients' | 'assistant' | 'finance_reports' | 'revenue';

// E-WORK-ITEM is the same type as features/work-item's WorkItem (both derive from the schema).
export type WorkItem = paths['/api/v1/work/{work_id}']['get']['responses'][200]['content']['application/json'];
export type WorkTask = WorkItem['tasks'][number];
export type TaskDecision = NonNullable<WorkTask['decision']>;
export type ClaimResult = paths['/api/v1/tasks/{task_id}/claim']['post']['responses'][200]['content']['application/json'];
export type DecideBody = paths['/api/v1/tasks/{task_id}/decision']['post']['requestBody']['content']['application/json'];
export type DecideResult = paths['/api/v1/tasks/{task_id}/decision']['post']['responses'][200]['content']['application/json'];

// Project retrospective (F-119): the live project-meetings operations and the closure checklist.
export type MeetingList = livePaths['/api/v1/projects/{case_id}/meetings']['get']['responses'][200]['content']['application/json'];
export type MeetingOptions = livePaths['/api/v1/projects/{case_id}/meetings/options']['get']['responses'][200]['content']['application/json'];
export type MeetingDetail = livePaths['/api/v1/projects/{case_id}/meetings/{meeting_id}']['get']['responses'][200]['content']['application/json'];
export type MeetingSaveBody = livePaths['/api/v1/projects/{case_id}/meetings']['post']['requestBody']['content']['application/json'];
export type MeetingSaved = livePaths['/api/v1/projects/{case_id}/meetings']['post']['responses'][201]['content']['application/json'];
export type ActionCreateBody = livePaths['/api/v1/projects/{case_id}/actions/create']['post']['requestBody']['content']['application/json'];
export type ClosureChecklist = livePaths['/api/v1/projects/{case_id}/delivery/{dossier_id}/closure-checklist']['get']['responses'][200]['content']['application/json'];
// SCR-03 on the live contract (F-64): the work read, the task read, the decision and the decision history.
export type LiveWork = livePaths['/api/v1/work/{work_id}']['get']['responses'][200]['content']['application/json'];
export type LiveTask = LiveWork['tasks'][number];
export type LiveTaskRead = livePaths['/api/v1/tasks/{task_id}']['get']['responses'][200]['content']['application/json'];
export type LiveDecisionBody = livePaths['/api/v1/tasks/{task_id}/decision']['post']['requestBody']['content']['application/json'];
export type LiveDecisionResult = livePaths['/api/v1/tasks/{task_id}/decision']['post']['responses'][200]['content']['application/json'];
export type LiveHistoryItem = livePaths['/api/v1/work/{work_id}/history']['get']['responses'][200]['content']['application/json']['items'][number];

// F-85: the live work item (contract 1.22.0). The work item page and the line adapters read these, not the v7 WorkItem above.
type LiveGet<P extends keyof livePaths> = livePaths[P] extends { get: { responses: { 200: { content: { 'application/json': infer B } } } } } ? B : never;
export type LiveWorkItem = LiveGet<'/api/v1/work/{work_id}'>;
export type LiveWorkTask = LiveWorkItem['tasks'][number];
export type LiveWorkHistory = LiveGet<'/api/v1/work/{work_id}/history'>;
export type LiveHistoryRow = LiveWorkHistory['items'][number];
export type LiveTracking = LiveGet<'/api/v1/work/{work_id}/tracking'>;
export type LiveStation = LiveTracking['stations'][number];
export type LiveWeeklyReport = LiveGet<'/api/v1/work/{work_id}/weekly-report'>;
// F-122: the leadership report readback and the intake read that starts it.
export type LiveLeadershipReport = LiveGet<'/api/v1/work/{work_id}/leadership-report'>;
export type LeadershipIntakeOptions = LiveGet<'/api/v1/projects/{case_id}/leadership-report-intake'>;
export type LiveBidAnswers = LiveGet<'/api/v1/work/{work_id}/bid-answers'>;
export type LiveBidAnswerRow = LiveBidAnswers['rows'][number];
// F-98: the bid pack, its submission and the send/review writes (contract 1.26.0).
export type LiveBidPack = LiveGet<'/api/v1/work/{work_id}/bid-pack'>;
export type LiveBidSubmission = LiveGet<'/api/v1/work/{work_id}/bid-submission'>;
export type LiveSchedule = LiveGet<'/api/v1/work/{work_id}/finance-schedule'>; // F-101
export type LiveAdjustment = LiveGet<'/api/v1/projects/{case_id}/accounting-adjustments/{adjustment_id}'>; // F-101B
export type ScheduleWriteBody = livePaths['/api/v1/work/{work_id}/finance-schedule']['post']['requestBody']['content']['application/json']; // F-101B

// F-103: the cash forecast reads (contract 1.25.0). The four result arrays and the disclosure arrays are untyped in the contract.
export type LiveInvoice = LiveGet<'/api/v1/projects/{case_id}/billing-invoices/{invoice_id}'>; // F-90
export type LiveForecast = LiveGet<'/api/v1/work/{work_id}/forecast'>;
export type LiveAssets = LiveGet<'/api/v1/work/{work_id}/assets'>; // F-102: the fixed asset schedule
export type LiveForecastMonth = LiveGet<'/api/v1/work/{work_id}/forecast/actuals/{month}'>;

/** F-104: the ledger source's own read, and the three bodies the page sends. */
export type LiveIncumbentReference = LiveGet<'/api/v1/work/{work_id}/incumbent-reference'>;
type LedgerCommandBody = livePaths['/api/v1/work/{work_id}/incumbent-reference']['post']['requestBody']['content']['application/json'];
export type LedgerReviewBody = Extract<LedgerCommandBody, { action: 'review' }>;
type EvidenceBody = livePaths['/api/v1/projects/{case_id}/incumbent-evidence']['post']['requestBody']['content']['application/json'];
export type LedgerVerificationBody = Extract<EvidenceBody, { kind: 'quickbooks_verification' }>;
export type LedgerSourceBody = Extract<EvidenceBody, { kind: 'ledger_source' }>;
export type LedgerStartBody = Extract<livePaths['/api/v1/work']['post']['requestBody']['content']['application/json'], { line: 'finance-ledger/v1' }>;

/** F-104B: the duplicate claims and resolution packets, and the bodies of the resolution, its evidence and the re-check or restart. */
export type LiveResolutions = LiveGet<'/api/v1/projects/{case_id}/incumbent-resolutions'>;
type ResolveBody = livePaths['/api/v1/projects/{case_id}/incumbent-resolutions']['post']['requestBody']['content']['application/json'];
export type ResolutionProposeBody = Extract<ResolveBody, { action: 'propose' }>;
export type ResolutionReviewBody = Extract<ResolveBody, { action: 'review' }>;
export type ResolutionEvidenceBody = Exclude<EvidenceBody, { kind: 'ledger_source' | 'quickbooks_verification' }>;
export type LedgerRecheckBody = Exclude<LedgerCommandBody, { action: 'observe' | 'review' }>;
// F-108: restricted payroll inputs, matching, reports and questions (contract 1.24+). Shapes come from the live schema only.
export type PayrollRequests = LiveGet<'/api/v1/projects/{case_id}/payroll/requests'>;
export type PayrollRequest = PayrollRequests['items'][number];
export type PayrollInputs = LiveGet<'/api/v1/projects/{case_id}/payroll/requests/{request_id}/inputs'>;
export type PayrollInput = PayrollInputs['inputs'][number];
export type PayrollProviderOption = PayrollInputs['provider_options'][number];
export type PayrollStartChoices = LiveGet<'/api/v1/projects/{case_id}/payroll/requests/{request_id}/start-choices'>;
export type PayrollWorkingRows = LiveGet<'/api/v1/projects/{case_id}/payroll/{kind}/{record_id}/working-rows'>;
export type PayrollRow = PayrollWorkingRows['rows'][number];
export type PayrollOperations = LiveGet<'/api/v1/work/{work_id}/payroll-operations'>;
export type PayrollReport = LiveGet<'/api/v1/projects/{case_id}/payroll/reports/{publication_id}'>;
export type PayrollQuestions = LiveGet<'/api/v1/projects/{case_id}/payroll/questions'>;
export type PayrollQuestion = PayrollQuestions['items'][number];
export type PayrollNameChecks = LiveGet<'/api/v1/projects/{case_id}/payroll/name-checks'>;
export type PayrollCreateBody = livePaths['/api/v1/projects/{case_id}/payroll/requests']['post']['requestBody']['content']['application/json'];
