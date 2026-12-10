class LocalIssueEscalationAdapter:
    """Exact local issue snapshot only; transport remains the controlled publication adapter."""
    def fields(self,request,template,audience):
        profile=request.profile;state=profile.state
        # 10 Dec 2026: the note is a short letter from the issue's own records, each fact said once: what the problem is, why it matters, what we
        # need from the client, when it was raised and where it stands, then the PM's sign-off. No reply date is recorded, so none is written.
        project=state.issue.case.title
        who=request.actor.get_full_name() or request.actor.username
        impact='We do not yet know whether this will move the timeline.' if profile.timeline_impact is None else 'This will affect the timeline.' if profile.timeline_impact else 'We do not expect this to move the timeline.'
        opening=('We are writing to you about one thing on '+project+': '+state.title+'.' if request.target=='Client'
            else 'We are raising one thing on '+project+' inside PSL ('+request.target+'): '+state.title+'.')
        values={'executive_summary':'Hello,\n\n'+opening,
            'scope':(state.description or state.title)+(' (in '+state.module+')' if state.module and state.description else ''),
            'risks':(state.severity+' severity. ' if state.severity else '')+impact,
            'dependencies':state.next_action or ('This depends on the client.' if profile.classification=='client_dependent' else 'This is being handled inside PSL.'),
            'timeline':'Raised on '+state.created_at.date().isoformat()+'.',
            'status':'It is '+state.status.lower()+'. '+('A fix is recorded.' if state.fix_id else 'No fix is recorded yet.'),
            'next_steps':'Please tell us when you have seen this so that we can plan around it.\n\nKind regards,\n'+who}
        citations=sorted({state.evidence_id,profile.evidence_id,request.evidence_id})
        allowed=template.definition['audience_fields'].get(audience,[])
        from apps.documents.pmo_sections import complete_native_client_sections
        fields = {key:{'text':value,'evidence_ids':citations} for key,value in values.items() if key in allowed}
        return complete_native_client_sections(fields, audience, citations)
