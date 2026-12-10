class LocalIssueEscalationAdapter:
    """Exact local issue snapshot only; transport remains the controlled publication adapter."""
    def fields(self,request,template,audience):
        profile=request.profile;state=profile.state
        values={'executive_summary':'Issue '+state.issue.reference+', '+state.title+': '+('de-escalation' if request.direction=='de_escalate' else 'escalation')+(' to the client' if request.target=='Client' else ' inside PSL ('+request.target+')')+' is requested.',
            'status':state.status,'issue_status':state.status+'; severity '+(state.severity or 'unknown'),
            'issue_impact':'Timeline impact '+('unknown' if profile.timeline_impact is None else 'yes' if profile.timeline_impact else 'no')+'. '+{'client_dependent':'Depends on the client.','internal':'Handled inside PSL.'}.get(profile.classification,'Not yet classified.'),
            'issue_resolution':'Fix reference #'+str(state.fix_id) if state.fix_id else 'Resolution not recorded',
            'next_steps':request.note,'actions':state.next_action,
            # 9 Dec 2026: the client note says what the issue record says instead of "Unknown" where the record has it.
            'scope':'Issue '+state.issue.reference+(' in '+state.module if state.module else '')+': '+(state.description or state.title),
            'timeline':'Timeline impact '+('is not yet known' if profile.timeline_impact is None else 'confirmed' if profile.timeline_impact else 'not expected')+'. Raised '+state.created_at.date().isoformat()+'.',
            'risks':(state.severity or 'Unrated')+' severity issue, currently '+state.status.lower()+'.',
            'dependencies':'This depends on the client.' if profile.classification=='client_dependent' else 'This is being handled inside PSL.'}
        citations=sorted({state.evidence_id,profile.evidence_id,request.evidence_id})
        allowed=template.definition['audience_fields'].get(audience,[])
        from apps.documents.pmo_sections import complete_native_client_sections
        fields = {key:{'text':value,'evidence_ids':citations} for key,value in values.items() if key in allowed}
        return complete_native_client_sections(fields, audience, citations)
