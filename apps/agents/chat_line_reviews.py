"""Exact evidence, reviewer and decision steps. A conversation never grants a role."""
from django.core.exceptions import PermissionDenied

from apps.core.factory_api import (
    accounting_work, commands, escalations, invoice_recovery, invoice_stations, issues, leadership_reports,
    minutes, reviews, weekly_reports, work, work_information,
)
from apps.documents.contracts import digest

from .chat_line_actions import ACCOUNTING, INFORMATION, MINUTES, VERDICTS, recorded
from .chat_line_inputs import INVOICE, LEADERSHIP, WEEKLY, date_input
from .chat_line_tools import Unavailable, attachment, display, invoke
from .chat_types import Reply, link, metric

ESCALATION = 'pmo-escalation/v1'
DECISIONS = {'approve': ('Confirm approval', 'approval'), 'return': ('Confirm return', 'return for changes'),
             'reject': ('Confirm rejection', 'rejection'), 'revoke': ('Confirm revocation', 'revocation')}
PANELS = {WEEKLY: weekly_reports.detail, LEADERSHIP: leadership_reports.detail,
          ESCALATION: escalations.detail, MINUTES: minutes.detail}


def versions(panel):
    return {key: panel[key] for key in ('expected_revision', 'case_revision')}


def show(f, message, *, suggestions=(), status='Review', metrics=()):
    return Reply(message, title=f.title, state=f.state, work_id=f.state['work_id'], status=status,
                 links=f.links, suggestions=list(suggestions) + ['Check progress'], metrics=list(metrics))


def decision(f, action, body, subject):
    phrase, name = DECISIONS[action]
    f.facts.append(('Decision', name.title()))
    f.confirm(phrase, [subject, body], f'I’ll record your {name} for this exact version under your name.')


def finance_action(f, action, row):
    if action == 'proof' and row.definition == INVOICE:
        return milestone_proof(f)
    if action in ('invoice_findings', 'invoice_recheck') and row.definition == INVOICE:
        return specialist(f, row)
    if (row.definition == INVOICE and row.invoice_id and f.conversation.persona == 'chidi'
            and action in ('stations', 'invoice_history')):
        from .chat_line_actions import track_bound
        return track_bound(f.conversation, f.state, row, history=action == 'invoice_history')
    detail = invoke(f.actor, work.detail, row.pk)
    if action in INFORMATION and row.definition == INVOICE:
        return invoice_information(f, action, detail)
    tasks = [r for r in detail['tasks'] if r['status'] == 'open']
    panel = None
    if row.definition == INVOICE:
        from . import chat_line_invoice_state as invoice
        if f.conversation.persona != 'chidi':
            raise Unavailable('Open this work with Chidi in Finance for invoice review, issue and client delivery.')
        if not row.invoice_id:
            from .chat_line_actions import track
            return track(f.conversation, f.state)
        panel = f.read(invoice_stations.read, row.pk)
        f.state['invoice_target'] = invoice.target(panel)
        if not panel['invoice']:
            raise Unavailable(invoice.CHANGED)
        if panel['prepare']['replacement'] or panel['invoice']['issue_id']:
            return invoice.card(f.conversation, row, panel, detail=detail)
        if action == 'release_invoice':
            if 'release_invoice' not in detail['actions']:
                return invoice.card(f.conversation, row, panel, detail=detail)
            return invoice.release(f, row, detail, panel)
        if not tasks and action == 'preview':
            return invoice.card(f.conversation, row, panel, detail=detail)
    if not tasks:
        raise Unavailable(detail['blocker'] or detail['next_step'])
    offers = [(r['id'], f"{r['role']} · {r['status']} · review #{r['id']}") for r in tasks]
    selected = f.choose('task', 'Review', offers, prompt='Which review do you want to work on?')
    context = f.read(work.task, selected)
    info = context['task']
    if context['work_id'] != row.pk:
        raise PermissionDenied
    packet = context['invoice_packet']
    supporting = context['review_evidence']
    if row.definition == ACCOUNTING:
        panel = f.read(accounting_work.detail, row.pk)
        supporting = panel['review_evidence']
        f.facts.append(('Accounting', panel['state']))
        for station in panel['review_stations']:
            f.facts.append((station['label'], ', '.join(x['status'] for x in station['subjects']) or 'Awaiting records'))
    else:
        if not packet or packet['invoice_id'] != row.invoice_id:
            raise Unavailable('I can’t verify the current invoice packet for this item. Check its preparation and review routing.')
        f.facts.extend([('Invoice', f"{packet['reference']} · v{packet['version']}"),
                        ('Amount', f"{packet['currency']} {packet['amount']} · {packet['basis'].replace('_', ' ')}"),
                        ('Prepared by', packet['prepared_by']), ('Internal recipient', packet['recipient'] or 'Not visible to you')])
        f.facts.extend(invoice.review_facts(packet, panel))
        if packet.get('billing_reference'):
            f.facts.append(('Billing reference', packet['billing_reference']))
        if context.get('recipient_change'):
            changes = context['recipient_change']
            f.facts.append(('Recipient changed', f"{changes['earlier'] or 'Unknown'} → {changes['current'] or 'Unknown'}"))
        if context['changes_from_previous']:
            for change in context['changes_from_previous']['changes']:
                f.facts.append((change['field'].replace('_', ' ').title(), f"{change['before'] or 'Unknown'} → {change['after'] or 'Unknown'}"))
    if action == 'preview':
        suggestions = []
        if info['can_claim']:
            suggestions.append('Claim this review')
        if packet and packet.get('identity_state') == 'needs_reference' and packet.get('can_review_by_note'):
            suggestions.append('Set billing reference')
        if info['can_decide']:
            suggestions.extend(verdict.capitalize() for verdict in info['verdicts'] if verdict in VERDICTS)
        if 'release_invoice' in detail['actions'] and packet and detail.get('invoice_release'):
            suggestions.append('Issue this invoice')
        lines = [f'{label} · {value}' for label, value in f.facts]
        lines.append(detail['blocker'] or detail['next_step'])
        return show(f, '\n'.join(lines), suggestions=suggestions)
    body = dict(expected_revision=info['revision'])
    if action == 'claim':
        if not info['can_claim']:
            raise Unavailable('This review is already assigned or requires another authorised reviewer. ' + detail['next_step'])
        f.confirm('Confirm claim', [body, selected, digest(context)], 'I’ll claim the selected review for you. The decision stays open.')
        invoke(f.actor, work.claim, selected, body=body)
        return recorded(f, 'The review is assigned to you.', suggestions=['Show the review packet'])
    if action == 'reference' and packet and packet.get('identity_state') == 'needs_reference':
        body['reference'] = f.field('reference', 'Billing reference', 'What unique reference belongs to this invoice?', max_len=100)
        f.confirm('Confirm reference', [body, selected, packet], 'I’ll bind this billing reference and refresh the review.')
        invoke(f.actor, work.invoice_identity, selected, body=body)
        return recorded(f, 'I recorded the billing reference. Check the refreshed invoice before deciding.', suggestions=['Show the review packet'])
    if action not in VERDICTS or not info['can_decide'] or action not in info['verdicts']:
        if info['can_claim']:
            return show(f, 'Claim your assigned review first. You can then inspect and decide on the exact packet.',
                        suggestions=['Claim this review'], status='Claim needed')
        raise Unavailable('This decision isn’t available to you on the current version. ' + detail['next_step'])
    body.update(verdict=action, evidence_id=None)
    if not packet or not packet.get('can_review_by_note'):
        body['evidence_id'] = f.choose('evidence_id', 'Review evidence', [
            (r['id'], f"{r.get('source') or r.get('kind')} · v{r['version']} · #{r['id']}") for r in supporting],
            auto=False, empty='Your decision requires supporting review evidence. Add it to this project before continuing.')
    body['note'] = f.field('note', 'Decision note', 'What have you checked, and why are you choosing this decision?')
    decision(f, action, body, digest(context))
    invoke(f.actor, work.decision, selected, body=body)
    return recorded(f, f'I recorded your {DECISIONS[action][1]}. The next step uses that exact decision.')


def milestone_proof(f):
    pk = f.state['work_id']
    panel = f.read(invoice_recovery.milestone_proof, pk)
    task = panel['request']
    if not task:
        raise Unavailable('I can’t see a pending proof request assigned to you on this invoice.')
    f.facts.append(('Milestone', task['milestone']))
    if task['can_claim']:
        body = dict(expected_revision=task['revision'])
        f.confirm('Confirm claim', [body, task['id']], 'I’ll claim this proof request for you before attaching a file.')
        invoke(f.actor, invoice_recovery.claim_proof, pk, task['id'], body=body)
        return recorded(f, 'You now own the proof request. Attach the milestone PDF next.', suggestions=['Supply milestone proof'])
    if not task['can_supply']:
        raise PermissionDenied
    if f.state.get('attachments'):
        file = f.uploaded('proof', 'Milestone proof', ('.pdf',), 'Attach your original PDF for this milestone.')
    else:
        key = f.choose('proof', 'Milestone proof', [(v['id'], v['name']) for v in task['files']],
                       auto=False, prompt='Attach the milestone PDF, or choose one of your current project files.',
                       empty='Attach the original PDF that supports this milestone.', upload=True)
        file = attachment(f.actor, f.case, key)
        f.state['attachments'] = [key]
        f.state['files'] = {'proof': [key, file.sha256]}
    body = dict(task_id=task['id'], task_revision=task['revision'], case_revision=panel['revision'],
                upload_id=file.pk, operation=f.state['request_key'], previous_id=(panel['proof'] or {}).get('id'))
    if panel['proof']:
        f.facts.append(('Replaces', panel['proof']['filename']))
        body['note'] = f.field('note', 'Correction', 'Why is this proof replacing the earlier one?')
    f.confirm('Confirm proof', body, 'I’ll attach this file to the current milestone evidence request.', durable=True)
    invoke(f.actor, invoice_recovery.attach_proof, pk, body=body)
    return recorded(f, 'I attached the milestone proof for the next invoice check.')


def specialist(f, row):
    """Private findings are never repackaged as model context or a decision."""
    pk = f.state['work_id']
    data = invoke(f.actor, invoice_recovery.source_findings, pk)
    review = data['review']
    if not review:
        retry = data.get('coordinator_retry')
        if retry:
            from .chat_line_recovery import retry as request_retry
            return request_retry(f, row, retry)
        raise Unavailable('There are no current source questions for you on this invoice.')
    if f.state.get('action') == 'invoice_recheck' or f.state.get('invoice_retry'):
        raise Unavailable('A fresh check isn’t available. The current source findings need a human review.')
    f.state['specialist'] = [review['packet_id'], review['digest']]
    for r in review['reports']:
        f.facts.append((r['assessment'], display(r['text'])[:1500]))
    for problem in review['questions']:
        f.facts.append(('Question', display(problem)))
    reason = f.field('reason', 'Your resolution', '\n'.join([f'{k} · {v}' for k, v in f.facts] +
                     ['How did you resolve these questions? Say “cancel” to leave them open.']))
    body = dict(packet_id=review['packet_id'], digest=review['digest'], reason=reason)
    f.confirm('Confirm resolution', body, 'I’ll record your evidence review. Invoice approval and sending remain separate.')
    invoke(f.actor, invoice_recovery.resolve_findings, pk, body=body)
    return recorded(f, 'I recorded your resolution of the specialist source questions.')


def prepare_weekly(f, panel):
    if not panel['can_correct'] or not panel.get('template_options'):
        raise Unavailable(panel['next_action'])
    template = f.choose('template_id', 'Weekly report template', [
        (row['id'], f"{row['name']} · v{row['version']}") for row in panel['template_options']])
    objective = f.field('objective', 'Objective', 'What project objective should Tola emphasise? Say “skip” to rely on the records.',
                        skip=True, suggestions=['Skip'])
    dependencies = f.field('dependencies', 'Dependencies', 'Which dependencies or blockers should she check? Say “skip” if none.',
                           skip=True, suggestions=['Skip'])
    body = dict(**versions(panel), template_id=template, objective=objective or '', dependencies=dependencies or '')
    f.confirm('Confirm draft', body, 'Tola will prepare the weekly update from the dated project sources for review.')
    invoke(f.actor, weekly_reports.prepare, f.state['work_id'], body=body)
    return recorded(f, 'I requested a fresh weekly draft. You can open the draft here when it is ready.',
                    status='Draft requested', suggestions=['Show the draft'])


def document_action(f, action):
    line = f.state['line']
    pk = f.state['work_id']
    panel = f.read(PANELS[line], pk)
    steps = []
    if line == ESCALATION:
        from . import chat_line_escalations as requests
        if action in requests.ACTIONS and action not in (*VERDICTS, 'preview', 'rewrite_escalation'):
            return requests.decision(f, action, panel)
        if not panel.get('communication') and action in ('preview', *VERDICTS):
            return requests.decision(f, 'escalation_details', panel)
        steps.append(requests.SHOW)
        if (panel.get('rework') or {}).get('can_write_again') and panel.get('communication'):
            steps.append(requests.REWRITE)
    if line in (WEEKLY, LEADERSHIP):
        from . import chat_line_reports
        if action in chat_line_reports.STEPS:
            return chat_line_reports.correct(f, action, panel)
        steps = chat_line_reports.options(panel, line == WEEKLY)
        steps.append('Show weekly sources' if line == WEEKLY else 'Show leadership coverage')
    if line == WEEKLY and action == 'prepare_weekly':
        return prepare_weekly(f, panel)
    if action in ('record_sent', 'answer_client'):
        return client_record(f, action, panel)
    document = (panel.get('preview') or panel.get('document') or panel.get('communication') or {})
    version = panel.get('document_version_id') or document.get('version_id')
    verdicts = panel.get('review_verdicts') or panel.get('review', {}).get('verdicts', [])
    if not version or not document:
        if line == MINUTES:
            from .chat_line_notes import summary
            return summary(f, panel)
        suggestions = steps
        return show(f, panel.get('next_action') or panel.get('next_step') or
                    'No draft is available for your review yet.', suggestions=suggestions, status='Awaiting draft')
    if panel.get('deck_url'):
        f.links.append(link('Download approved PowerPoint', panel['deck_url'], True))
    parts = document.get('sections') or document.get('preview') or []
    copy = []
    for section in parts:
        label = section.get('key') or section.get('heading') or 'Section'
        coverage = section.get('coverage')
        if coverage:
            label += f' ({coverage})'
        copy.append(label.replace('_', ' ').capitalize() + '\n' + section['text'])
    checks = panel.get('source_checks') or {}
    warnings = [x['text'] for x in panel.get('review_notes', [])] + list(checks.get('details', []))
    if line == ESCALATION:
        recipients = document['recipients']
        audience = ('Recipients unavailable' if recipients is None else
                    ', '.join(recipients) if recipients else 'No recipients configured')
        copy.insert(0, f"Message for request #{panel['id']} · {panel['target']} · version {document['version']}\n"
                       f"Recipients · {audience}")
        if returned := panel.get('rework'):
            warnings.append(f"Returned by {returned['by']} · {returned['note']}")
        if action in VERDICTS and (not parts or sum(map(len, copy)) + 2 * len(parts) > 16000):
            raise Unavailable('I can’t show the full message here. Review the complete version in the linked work item.')
    if panel.get('return_note'):
        warnings.insert(0, panel['return_note'])
    if f.state.get('export') and not panel.get('deck_url'):
        warnings.insert(0, 'This version has no approved PowerPoint available. You can copy the review text here.'
                        if line == WEEKLY else 'This report has no downloadable file here. You can copy the review text.')
    if line == WEEKLY and 'approve' in verdicts and (
            document.get('id') != version or not parts or panel.get('source_checks') is not None and not checks.get('token')):
        verdicts = [item for item in verdicts if item != 'approve']
        warnings.append('The complete report and source checks are needed before approval.')
    warnings.extend(x['message'] for x in panel.get('final_checks', []) if x['state'] != 'complete')
    if panel.get('sources_changed'):
        warnings.insert(0, 'Sources have changed since this report was prepared.')
    available = [v.capitalize() for v in verdicts if v in VERDICTS] + steps
    if document.get('can_request_review') or panel.get('can_request_communication_review'):
        available.append('Request a review')
    if panel.get('sending', {}).get('can_record_sent'):
        available.append('Record client delivery')
    if panel.get('sending', {}).get('can_record_answer'):
        available.append('Record client answer')
    if action == 'preview':
        text = '\n\n'.join(copy)
        if len(text) > 18000:
            text = text[:18000] + '\n\nThis is an excerpt. Open the work item for the complete version.'
        if warnings:
            text += '\n\nChecks\n' + '\n'.join('• ' + display(w) for w in warnings)
        return show(f, text or 'Open the linked item for the current version.', suggestions=available,
                    metrics=[metric('Sections', len(parts)), metric('Checks to review', len(warnings))])
    f.facts.append(('Document', f"{document.get('title') or 'Current draft'} · version #{version}"))
    if copy:
        text = '\n\n'.join(copy)
        if len(text) > 16000:
            text = text[:16000] + '\n\nThis is an excerpt. Check the complete linked version before deciding.'
        f.facts.append(('Review text', text))
    if line == ESCALATION and action == 'rewrite_escalation':
        for warning in warnings:
            f.facts.append(('Check', display(warning)))
        return requests.rewrite(f, panel)
    if action == 'request_review':
        body = dict(**versions(panel), version_id=version)
        if line == MINUTES and document.get('can_request_review'):
            operation = commands.request_minutes_review
        elif line == ESCALATION and panel.get('can_request_communication_review'):
            operation = escalations.command
            body['action'] = 'request_communication_review'
        else:
            raise Unavailable('This draft isn’t ready for a new review request.')
        f.confirm('Confirm review request', body, 'I’ll submit this version for independent review.')
        invoke(f.actor, operation, pk, body=body)
        return recorded(f, 'The current version was submitted for independent review.')
    if action not in VERDICTS or action not in verdicts:
        raise Unavailable('This decision isn’t open to you on the current version. Check progress for the next station.')
    body = dict(kind='document', **versions(panel), version_id=version, verdict=action)
    if action == 'approve' and checks.get('token'):
        body['source_check'] = checks['token']
    if action == 'approve' and line in (WEEKLY, LEADERSHIP):
        if panel.get('sending', {}).get('mode') == 'record':
            f.facts.append(('After approval', 'The project manager must still record the actual client delivery.'))
        else:
            audience = panel.get('audience') or 'client'
            f.facts.append(('After approval', f'The workflow can continue to the configured {audience} recipients.'))
    for warning in warnings:
        f.facts.append(('Check', display(warning)))
    body['note'] = f.field('note', 'Review note', 'What did you check in this version? Give the reason for your decision.',
                           max_len=4000)
    decision(f, action, body, digest(document))
    invoke(f.actor, reviews.review, pk, body=body)
    return recorded(f, f'Your {DECISIONS[action][1]} is recorded for this version.')


def client_record(f, action, panel):
    sending = panel.get('sending') or {}
    line = f.state['line']
    body = versions(panel)
    if action == 'record_sent':
        if not sending.get('can_record_sent'):
            raise Unavailable(sending.get('record_reason') or 'Delivery recording isn’t open here.')
        operation = {WEEKLY: weekly_reports.record_sent, MINUTES: commands.record_minutes_sent,
                     ESCALATION: escalations.command}[line]
        modes = {WEEKLY: weekly_reports.sent.WeeklySentRecord.HOW, MINUTES: commands.factory_minutes.MinutesSentRecord.HOW,
                 ESCALATION: escalations.sent.EscalationSentRecord.HOW}[line]
        body.update(sent_to=f.field('sent_to', 'Sent to', 'Who received it?', max_len=160),
                    how=f.choose('how', 'Channel', modes, auto=False),
                    where=f.field('where', 'Where', 'Where was it sent? Give the address or delivery reference.', max_len=300),
                    sent_on=f.field('sent_on', 'Sent on', 'On which day did you send it?', parse=date_input),
                    operation_key=f.state['request_key'])
        phrase, effect = 'Confirm delivery record', 'I’ll record the delivery you already made. This step sends no message.'
    else:
        if not sending.get('can_record_answer'):
            raise Unavailable('The client reply can be recorded only on an eligible delivery.')
        operation = {WEEKLY: weekly_reports.record_answer, MINUTES: commands.record_minutes_answer,
                     ESCALATION: escalations.command}[line]
        body.update(answer=f.field('answer', 'Client reply', 'What did the client say?'),
                    answered_on=f.field('answered_on', 'Replied on', 'When did the client reply?', parse=date_input))
        phrase, effect = 'Confirm client reply', 'I’ll record the client’s answer against this delivery.'
    if line == ESCALATION:
        body['action'] = 'record_sent' if action == 'record_sent' else 'record_answer'
    f.confirm(phrase, body, effect)
    invoke(f.actor, operation, f.state['work_id'], body=body)
    return recorded(f, 'I recorded the client correspondence against this item.')


def evidence(f, items, key='evidence_id', label='Evidence', kind=''):
    return f.choose(key, label, [(p['id'], f"{p['kind'].replace('_', ' ')} · v{p['version']} · #{p['id']}")
                                for p in items if not kind or p['kind'] == kind], auto=False)


def assign(f, panel, row):
    register = f.read(issues.register, f.state['case_id'])
    choices = panel.get('assignment') or {}
    team = f.choose('mode', 'Owner type', [('internal', 'Internal'), ('team', 'External team')]) if choices.get('teams') else 'internal'
    responsible = f.choose('owner_id', 'Responsible person', [(p['id'], p['name']) for p in register['owners']], auto=False)
    body = dict(case_revision=panel['case_revision'], state_id=row['state_id'], mode=team, recorder_id=responsible,
                team_key='', recorder_role='', work_id=f.state['work_id'], source_id=panel['source_id'])
    if team == 'team':
        body.update(team_key=f.choose('team_key', 'Team', [(r['key'], r['label']) for r in choices['teams']], auto=False),
                    recorder_role=f.choose('role', 'Recorder role', [(r, r) for r in choices['recorder_roles']]),
                    evidence_id=evidence(f, register['proofs']))
    body['reason'] = f.field('reason', 'Reason', 'Why are you assigning this owner?')
    f.confirm('Confirm assignment', body, 'I’ll change the current responsible owner on this exact investigation.')
    invoke(f.actor, issues.assign, f.state['case_id'], row['id'], body=body)
    return recorded(f, 'I recorded the assignment against this issue. Check the owner follow-up for the next step.')


def issue_action(f, action):
    from . import chat_line_issue_register as register_steps
    pk = f.state['work_id']
    panel = f.read(issues.work_detail, pk)
    row = panel['issue']
    f.facts.extend([('Issue', f"{row['reference']} · {row['title']}"), ('State', row['status'])])
    if action == 'message_reply':
        if not panel['team']['can_record'] or row['status'] not in ('Open', 'In Progress'):
            raise Unavailable('Only the authorised recorder may record this team’s response on an open issue.')
        action = 'progress' if row['acknowledged_at'] else 'acknowledge'
    if action == 'message_chase' and panel['team']['mode'] != 'team':
        action = 'request_update'
    if action.startswith('message_'):
        from . import chat_line_chasing
        return chat_line_chasing.apply(f, panel, action)
    if action in register_steps.ACTIONS:
        return register_steps.register_decision(f, panel, action)
    if action == 'resolve' and (panel['team']['mode'] == 'team' or row['severity'] == 'Critical'
                                or 'root_cause_id' in f.raw or 'root_cause_id' in f.values):
        return register_steps.resolution(f, panel)
    body = versions(panel)
    if action == 'request_update':
        if not panel['can_request_update']:
            raise Unavailable(panel['finding'] or panel['next_action'])
        body.update(action='request_update', background=True)
        effect = 'I’ll request an update from the assigned owner through this investigation.'
    elif action == 'restart':
        body.update(action='restart', reason=f.field('reason', 'Reason', 'Why should I restart this investigation?'))
        effect = 'I’ll restart the investigation using the current issue record. Pending requests may be superseded.'
    elif action == 'assign':
        return assign(f, panel, row)
    elif action in ('acknowledge', 'progress', 'resolve'):
        task = panel.get('response_task') or {}
        if not task and panel['team']['mode'] == 'team':
            return register_steps.team_reply(f, panel, action)
        if not task and not panel['can_report']:
            raise Unavailable('The named owner needs to answer this request. ' + panel['next_action'])
        body.update(action='respond', task_id=task.get('id'), task_revision=task.get('revision'),
                    operation=action, team_reply=None, evidence_id=None, fix_id=None)
        if panel['team']['mode'] == 'team':
            register = f.read(issues.register, f.state['case_id'])
            body['evidence_id'] = evidence(f, register['proofs'])
            body['team_reply'] = register_steps.reply_facts(f, panel)
        if action == 'resolve':
            register = f.read(issues.register, f.state['case_id'])
            body['fix_id'] = evidence(f, register['proofs'], 'fix_id', 'Resolution proof', 'resolution')
        body['note'] = f.field('note', 'Owner update', 'What have you checked and what is the current position?', max_len=4000)
        body['next_action'] = f.field('next_action', 'Next action', 'What happens next?', max_len=1000)
        labels = {'acknowledge': 'acknowledgement', 'progress': 'progress update', 'resolve': 'resolution'}
        effect = f'I’ll record your {labels[action]} on the current owner request. QA and PM closure remain separate.'
    else:
        return register_steps.overview(f, panel)
    f.confirm('Confirm issue update', body, effect)
    invoke(f.actor, issues.work_command, pk, body=body)
    return recorded(f, 'I recorded the update request.' if action == 'request_update'
                    else 'The investigation now has your update. Check progress for the next station.')


def invoice_information(f, action, detail):
    """The resolver may fill one requested gap, with ownership and version checks."""
    key = f.state['work_id']
    requests = {}
    rows = []
    for ref in detail['information']:
        item = f.read(work_information.detail, key, ref['task_id'])
        if item['status'] != 'open':
            continue
        names = [kind.replace('_', ' ') for kind in item['requested_kinds']]
        if item['private_file_url']:
            names.append('milestone PDF')
        if item['kind'] == 'factory_governance':
            names.append('invoice responsibility')
        summary = ', '.join(names) or 'finance information'
        rows.append((item['task_id'], f"{summary} · request #{item['task_id']}", *names))
        requests[item['task_id']] = item
    if not rows:
        return show(f, 'I found no open information request for this invoice. ' +
                    (detail['blocker'] or detail['next_step']), status='Current check')
    task = f.choose('request', 'Requested', rows, prompt='Which invoice request should we look at?')
    item = requests[task]
    suggestions = []
    if item['can_claim']:
        suggestions.append('Claim invoice request')
    if item['can_provide'] and item['requested_kinds']:
        suggestions.append('Supply invoice information')
    if item['can_provide'] and item['private_file_url']:
        suggestions.append('Supply milestone proof')
    if item['can_recheck']:
        suggestions.append('Recheck invoice routing')
    if item['can_release']:
        suggestions.append('Release invoice claim')
    op = action.removeprefix('info_')
    if not (item.get('can_' + op) and (op != 'provide' or item['requested_kinds'])):
        message = f"I’m waiting for {f.facts[-1][1]}."
        if detail['blocker']:
            message += '\n' + detail['blocker']
        if not suggestions:
            message += '\nThe assigned resolver needs to act on this one.'
        elif op != 'preview':
            message += '\nThat step isn’t available to you yet. Check the available actions below.'
        return show(f, message, status='Information needed', suggestions=suggestions)
    body = dict(action=op, task_revision=item['task_revision'])
    if op == 'claim':
        phrase = 'Confirm claim'
        effect = 'I’ll claim this invoice request for you. The invoice still needs its own review.'
        success = 'I’ve assigned this request to you.'
    elif op == 'provide':
        phrase = 'Confirm evidence'
        effect = 'I’ll record your source and statement as evidence for this invoice. The coordinator still needs to check it.'
        success = 'Your evidence is recorded for checking.'
        kind = f.choose('kind', 'Information', [(k, k.replace('_', ' ')) for k in item['requested_kinds']])
        content = f.field('content', 'Information supplied', 'What does your source confirm about the requested information?', max_len=4000)
        source = f.field('source', 'Source', 'Which document, statement or other record is this based on?', max_len=200)
        body.update(case_revision=item['case_revision'], kind=kind, content=content, source=source)
    else:
        releasing = op == 'release'
        phrase = 'Confirm release' if releasing else 'Confirm recheck'
        effect = ('I’ll relinquish your claim on this information request.' if releasing else
                  'I’ll recheck the invoice responsibility against the current routing rules.')
        success = 'I released your claim.' if releasing else 'I ran the responsibility check. The invoice decision stays separate.'
        body['reason'] = f.field('reason', 'Reason', 'What changed, and why should I do this?')
    f.confirm(phrase, [body, item], effect)
    result = invoke(f.actor, work_information.command, key, task, body=body)
    if result['evidence_id']:
        success += f" Evidence #{result['evidence_id']}."
    return recorded(f, success, suggestions=['Check missing invoice information'] if op == 'claim' else [])
