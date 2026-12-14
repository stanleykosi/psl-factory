"""Native PMO steps that cross a meeting, project, planning or release boundary."""
from django.core.exceptions import PermissionDenied

from apps.core.factory_api import commands, delivery, engagements, meeting_records, minutes, planning
from apps.documents.contracts import digest
from apps.pmo.meetings import MEETING_KINDS

from .chat_line_actions import MINUTES, VERDICTS, recorded
from .chat_line_inputs import date_input
from .chat_line_reviews import decision, evidence, show, versions
from .chat_line_tools import Unavailable, invoke, parse_when

ENGAGEMENT = 'engagement/v1'
PLAN = 'planning/v1'
RELEASE = 'delivery-release/v1'
SUPPORT = 'delivery-handover/v1'


def authored(f, key, label, prompt, suggestion, *, length):
    if suggestion:
        prompt += f'\nFrom the notes · {suggestion}\nSay “use suggestion” or give a correction.'
    return f.field(key, label, prompt, max_len=length, suggestions=['Use suggestion'] if suggestion else [],
                   parse=lambda text: suggestion if suggestion and len(suggestion) <= length and
                   text.strip().casefold() == 'use suggestion' else text)


def rows_of(text):
    rows = [row.strip() for row in text.splitlines() if row.strip()]
    if not rows or len(rows) > 50 or any(len(row) > 1000 for row in rows):
        raise ValueError
    return rows


def confirm_minutes(f):
    pk = f.state['work_id']
    panel = f.read(minutes.detail, pk)
    if panel['notes']['too_old']:
        from .chat_line_notes import summary
        return summary(f, panel)
    if not panel['can_confirm']:
        raise Unavailable(panel.get('next_step') or 'Confirmation is not open to you on these minutes.')
    options = f.read(meeting_records.options, f.state['case_id'])
    source = panel['notes_evidence_id']
    suggested = panel.get('tola') or {}
    kind = f.choose('kind', 'Meeting type', [(k, k.capitalize()) for k in MEETING_KINDS])
    when = f.field('held_at', 'Held at (WAT)', 'When was this meeting? Include the time, e.g. “yesterday at 10:00”.', parse=parse_when)
    purpose = authored(f, 'purpose', 'Purpose', 'What was the purpose of the meeting?', suggested.get('purpose'), length=240)
    summary = authored(f, 'summary', 'Meeting summary', 'What should go in the minutes?', suggested.get('summary'), length=4000)
    staff = f.several('participants', 'PSL participants', [(p['id'], p['label']) for p in options['participants']])
    contacts = f.several('contacts', 'Client participants', [(p['key'], p['name'], p['role']) for p in options.get('client_contacts', [])])
    inputs = dict(kind=kind, occurred_at=when, purpose=purpose, summary=summary,
                  participant_ids=staff, client_attendee_keys=contacts, decisions=[], actions=[])
    for field, title, kind in [('decisions', 'Decisions', 'decision'), ('followups', 'Action items', 'action')]:
        offered = [s['proposed_title'] for s in panel['suggestions'] if s['kind'] == kind]
        prompt = f'{title} · enter one per line or say “skip” for none.'
        if offered:
            prompt += '\nCheck these suggestions against the actual notes.\n' + '\n'.join('• ' + s for s in offered[:10])
        written = f.field(field, title, prompt, parse=rows_of, max_len=4000, skip=True, suggestions=['Skip'])
        if written:
            f.facts[-1] = (title, ' / '.join(written))
        for i, text in enumerate(written or [], 1):
            if field == 'decisions':
                inputs['decisions'].append(dict(text=text, evidence_id=source, change_evidence_id=None))
                continue
            owner = f.choose(f'owner_{i}', f'Action {i} owner', [(p['id'], p['label']) for p in options['owners']]
                             + [('client', 'Client owner')], optional=True,
                             prompt=f'Who owns “{text}”? Leave it unassigned by saying “skip”.')
            client = f.field(f'client_{i}', f'Client owner {i}', 'Who is responsible on the client side?', max_len=160) if owner == 'client' else ''
            due = f.field(f'due_{i}', f'Action {i} deadline', 'When is this due? Give a date and time, or say “skip”.',
                          parse=parse_when, skip=True, suggestions=['Skip'])
            inputs['actions'].append(dict(description=text, owner_id=owner if owner != 'client' else None,
                                          due_at=due, evidence_id=source))
            if client:
                inputs['actions'][-1]['client_owner'] = client
    body = dict(**versions(panel), extraction_id=panel['extraction_id'], minutes=inputs)
    f.confirm('Confirm meeting', body, 'Confirm only if the participants, decisions and commitments match the actual notes. '
              'I’ll record the minutes and create the listed actions.')
    invoke(f.actor, commands.confirm_minutes, pk, body=body)
    return recorded(f, 'I recorded the meeting and its confirmed commitments.', suggestions=['Show project actions'] if inputs['actions'] else [])


def engagement(f, action):
    pk = f.state['work_id']
    panel = f.read(engagements.detail, pk)
    source = panel['capture']
    if not source:
        raise Unavailable(panel['finding'] or 'The engagement source needs review before registration.')
    f.facts.append(('Engagement', source['reference']))
    if panel['pm']:
        f.facts.append(('Project manager', panel['pm']['name']))
    if panel['contract_total'] is not None:
        f.facts.append(('Signed total', f"{panel['contract_currency'] or ''} {panel['contract_total']}"))
    if action == 'preview':
        lines = [f'{key} · {value}' for key, value in f.facts]
        for key, label in [('assignment', 'Assigned'), ('details', 'Details recorded'), ('registration', 'Registered')]:
            entry = panel['steps'][key]
            if entry:
                lines.append(f"{label} by {entry['by']} on {entry['at'][:10]}")
        if panel['finding']:
            lines.append(panel['finding'])
        options = {'assign': 'Assign project manager', 'details': 'Save project details', 'register': 'Register project'}
        return show(f, '\n'.join(lines), suggestions=[v for k, v in options.items() if k in panel['actions']])
    if action not in panel['actions'] or action not in ('assign', 'details', 'register'):
        raise Unavailable(panel['finding'] or 'The current engagement requires an authorised project decision.')
    body = dict(**versions(panel), action=action, key=f.state['request_key'], evidence_id=source['evidence_id'])
    if action == 'assign':
        body.update(role=f.choose('role', 'Assignment role', [(r, r) for r in panel['assignment_roles']]),
                    pm_id=f.choose('owner_id', 'Project manager', [(p['id'], p['name']) for p in panel['managers']],
                                   auto=False, empty='I can’t see a currently appointed project manager here. Check the project appointments.'))
        phrase, effect = 'Confirm project manager', 'I’ll assign the selected manager against this engagement.'
    elif action == 'register':
        details = panel['details']
        if not details:
            return show(f, 'Confirm the project details before formal registration.', status='Details required',
                        suggestions=['Save project details'])
        role = f.choose('role', 'Registration role', [(r, r) for r in panel['registration_roles']])
        body.update(role=role, value=details['reference'], details_id=details['id'],
                    plan_id=details['plan_id'], evidence_id=details['evidence_id'])
        f.facts.extend([('Project reference', details['reference']), ('Planned start', details['planned_start'] or 'Unknown'),
                        ('Brief', details['brief'] or 'Not provided')])
        phrase, effect = 'Confirm registration', 'I’ll register this project identity and request the Planning handoff.'
    else:
        needs = panel['registration_needs']
        plans = [(p['id'], f"Plan v{p['version']}") for p in panel['source_proofs'] if p['kind'] == 'plan']
        if panel.get('request_source_id'):
            plans.insert(0, (panel['request_source_id'], 'Original project request'))
        plan_id = f.choose('plan_id', 'Planning source', plans)
        reference = f.field('reference', 'Project reference', 'What project reference appears on the source?', max_len=120)
        date = f.field('planned_start', 'Planned start', 'What start date is on the project plan?', parse=date_input,
                       skip=not needs['planned_start'], suggestions=[] if needs['planned_start'] else ['Skip'])
        brief = f.field('brief', 'Brief', 'What should the project deliver?', skip=not needs['brief'],
                        suggestions=[] if needs['brief'] else ['Skip'])
        person = panel['contact']
        if person:
            f.facts.append(('Client contact', f"{person['name']} · {person['client_name']} · {person['email']}"))
        elif needs['client_contact']:
            body['contact'] = dict(client_name=f.field('client_name', 'Client', 'Which client is this for?', max_len=160),
                name=f.field('contact_name', 'Client contact', 'Who is the named project contact?', max_len=160),
                email=f.field('email', 'Contact email', 'What email is recorded for that person?', max_len=254), role='')
        body.update(capture_id=source['id'], reference=reference, plan_id=plan_id, checked=True,
                    planned_start=date, contact_id=panel['project_contact_id'], brief=brief or '')
        phrase, effect = 'Confirm project details', 'Confirm only if these facts match the source document. I’ll save them for registration.'
    f.confirm(phrase, body, effect)
    invoke(f.actor, engagements.command, pk, body=body)
    return recorded(f, 'I recorded this step on the current engagement.', suggestions=['Show engagement details'])


def planning_step(f, action, work):
    from apps.pmo import planning as domain
    from . import chat_line_plan as plan
    cid = f.state['case_id']
    panel = f.read(planning.detail, cid)
    if not panel['packet_id'] or not panel['packet']:
        raise Unavailable(panel['finding'] or 'There’s no current planning packet for this project.')
    _, packet = domain.packet(f.case, panel['packet_id'])
    if packet['engagement_id'] != work.request['engagement']:
        raise Unavailable('This plan belongs to a different engagement. Select the current Planning work.')
    if action == 'save_plan':
        return plan.revise(f, panel)
    schedule = panel.get('schedule') or {}
    baseline = panel.get('baseline') or {}
    readiness = panel.get('readiness') or {}
    phases = plan.standing(schedule)
    lines = plan.schedule_lines(schedule, phases, reasons=action == 'preview')
    if not phases:
        for row in schedule.get('planned_milestones', []):
            lines.append(f"{row['phase']} · {row['name']} · weeks {row['start_week']}–{row['end_week']}")
    for row in baseline.get('steps', []):
        lines.append(row['detail'])
    if panel['finding']:
        lines.append(panel['finding'])
    body = dict(action=action, revision=panel['revision'], packet_id=panel['packet_id'])
    confirmation = panel.get('plan_confirmation') or {}
    if action == 'preview':
        options = []
        if confirmation.get('can_confirm') and phases and schedule.get('billing_stages'):
            options.append('Edit project plan')
            found = plan.plan_split.problems(phases, schedule['billing_stages'])
            if found:
                lines.extend(found)
                options.append('Move a billing stage')
            else:
                options.append('Confirm project plan')
        if panel.get('can_attach_plan'):
            options.append('Attach agreed plan')
        if baseline.get('can_agree'):
            options.append('Agree project baseline')
        options.append('Hand planning to delivery' if readiness else 'Prepare planning readiness')
        text = '\n'.join(lines) or 'A planning packet is available. Check the source records for the agreed milestones.'
        return show(f, text, suggestions=options, status='Planning')
    if action == 'attach_agreed_plan':
        if not panel.get('can_attach_plan'):
            raise PermissionDenied
        upload = f.uploaded('proof', 'Agreed plan', ('.pdf', '.docx', '.xlsx', '.txt', '.csv'),
                            'Attach the exact version of the plan agreed with the client.')
        body['upload_id'] = upload.pk
        phrase, effect = 'Confirm plan file', 'I’ll bind your file to the current planning packet for the next source check.'
    elif action == 'confirm_plan':
        if not confirmation.get('can_confirm'):
            raise Unavailable(panel['finding'] or 'The current plan is already confirmed or needs the assigned project manager.')
        plan.check(schedule, phases)
        f.facts.append(('Plan for Delivery and PMO', '\n' + '\n'.join(lines)))
        phrase, effect = ('Confirm plan', 'Confirm only after checking these milestones and billing stages against Costing. '
                          'I’ll record your confirmation and create the delivery milestones. Later edits require a change request.')
    elif action == 'agree_baseline':
        if not baseline.get('can_agree'):
            raise Unavailable(baseline.get('held') or 'Check the required approvals and the client’s signed response in Costing.')
        body.pop('packet_id')
        f.facts.append(('Named signer', baseline.get('signer') or 'Check the signed response'))
        body['method'] = f.choose('method', 'Signature method', [(m, m) for m in baseline['methods']], auto=False)
        body['sow_locator'] = f.field('sow_locator', 'Signed statement of work', 'Where is the signature on the statement of work?', max_len=500)
        body['prd_locator'] = f.field('prd_locator', 'Signed product requirements', 'Where is the signature on the requirements?', max_len=500)
        body['signer_name'] = f.field('signer_name', 'Actual signer', 'What exact name appears on the signed documents?', max_len=160)
        phrase, effect = 'Confirm signed baseline', 'Confirm only if you checked the existing client signatures and approved Costing records.'
    elif action == 'prepare_readiness':
        phrase, effect = 'Confirm readiness check', 'I’ll run the current Planning readiness checks.'
    elif action == 'handoff':
        if not readiness:
            raise Unavailable('Prepare Planning readiness first. No current readiness record is available.')
        body.pop('packet_id')
        body.update(readiness_id=readiness['evidence_id'], dossier_id=f.choose('dossier_id', 'Delivery record',
                    [(r['id'], r['label']) for r in readiness['delivery_dossiers']]))
        phrase, effect = 'Confirm handoff', 'I’ll link the exact readiness evidence to this Delivery record.'
    else:
        raise Unavailable('Check the current planning packet for its permitted next step.')
    f.confirm(phrase, [body, digest(panel)], effect, durable=action in ('attach_agreed_plan', 'agree_baseline'))
    invoke(f.actor, planning.command, cid, body=body)
    return recorded(f, 'I recorded this Planning step. Check the current plan for any remaining dependencies.',
                    suggestions=['Show project plan'])


def delivery_step(f, action, row):
    pk = f.state['work_id']
    if action in ('exit', 'workaround', *VERDICTS):
        panel = f.read(delivery.planning_exit, pk)
        steps = [(x['name'].replace('_', ' ').capitalize(), x['status']) for x in panel['checklist']]
        if action == 'exit':
            choices = [v.capitalize() + ' planning exit' for v in panel['verdicts'] if v in VERDICTS]
            if panel['workaround']:
                choices.append('Link client workaround')
            return show(f, '\n'.join(f'{key} · {value}' for key, value in steps) or 'No current checks are available.',
                        suggestions=choices)
        if action == 'workaround':
            if not panel['workaround']:
                raise Unavailable('The returned decision needs a current reviewed client workaround.')
            f.facts.extend((k.replace('_id', '').replace('_', ' ').title(), f'#{v}') for k, v in panel['workaround'].items())
            body = dict(**versions(panel), **panel['workaround'], note=f.field('note', 'Note', 'Why does this reviewed workaround apply?'))
            f.confirm('Confirm workaround', body, 'I’ll link this reviewed workaround to the returned Planning decision. Approval stays separate.')
            invoke(f.actor, delivery.link_workaround, pk, body=body)
            return recorded(f, 'I linked the reviewed workaround to the returned decision.', suggestions=['Show planning exit'])
        if not panel['packet'] or action not in panel['verdicts']:
            raise Unavailable('This Planning exit decision isn’t available to you on the current evidence.')
        f.facts.extend(steps)
        body = dict(**versions(panel), verdict=action, packet=panel['packet'])
        if not (panel['can_approve_directly'] and action == 'approve'):
            body['evidence_id'] = evidence(f, panel['proofs'])
        if action == 'return' and panel['blockers']:
            body['issue_id'] = f.choose('issue_id', 'Blocking issue',
                                       [(r['id'], r['reference']) for r in panel['blockers']], auto=False)
        body['note'] = f.field('note', 'Decision note', 'What is your reason for this Planning exit decision?')
        decision(f, action, body, panel['packet'])
        invoke(f.actor, delivery.decide_planning_exit, pk, body=body)
        return recorded(f, 'I recorded your decision against the current Planning exit checks.')
    from . import chat_line_release
    return chat_line_release.apply(f, action, row)


def handover(f, action):
    pk = f.state['work_id']
    if action == 'publish_support':
        panel = f.read(delivery.support_publication, pk)
        if not panel['can_publish']:
            raise Unavailable('The current handover isn’t ready for publication to Support.')
        body = dict(**versions(panel), version_id=panel['version_id'])
        f.facts.append(('Approved document', f"Version record #{panel['version_id']}"))
        f.confirm('Confirm support publication', body, 'I’ll queue this approved handover for the configured Support audience.')
        invoke(f.actor, delivery.publish_support, pk, body=body)
        return recorded(f, 'I requested the Support publication. Delivery still needs its receipt.')
    panel = f.read(delivery.support_receipt, pk)
    document = panel['document']
    if not document:
        raise Unavailable('No handover document has been delivered to you here.')
    if action != 'acknowledge_support':
        raise Unavailable('Use the current handover receipt to record your response.')
    receipt_id = f.choose('receipt', 'Receipt', [(r['id'], f"{document['title']} · v{document['version']}")
                                                for r in panel['receipts'] if r['can_acknowledge']])
    body = dict(**versions(panel), receipt_id=receipt_id, evidence_id=evidence(f, panel['proofs']),
                status=f.choose('status', 'Handover', [('received', 'Received'), ('gaps', 'Gaps remain')]),
                note=f.field('note', 'Note', 'What did you receive and what is still missing?'))
    f.confirm('Confirm handover receipt', body, 'I’ll record your response to this exact handover.')
    invoke(f.actor, delivery.acknowledge_support, pk, body=body)
    return recorded(f, 'I recorded your handover response.')
