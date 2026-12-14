"""Process-scoped fan-out and evidence-bound join at O01's native command boundary."""

import json
import os
from functools import lru_cache

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.documents.contracts import digest
from apps.identity.services import require
from apps.policy.services import resolve
from apps.workflows import factory
from apps.workflows.factory_progress import wake_waiting
from apps.workflows.models import FactoryProgress, FactoryWork
from . import reply_allowance, specialist_coordination, specialist_memory as memory
from .specialist_models import SpecialistCoordination, SpecialistPacket, SpecialistReading
from .specialists import routes


INDEPENDENT = {"ACT04", "ACT05", "ACT12"}
# The weekly report keeps its source checks (the PMO Lead accepts them on the visible review station, weekly_draft_checks).
# 13 Dec 2026 (design engineer): invoice preparation from a completed milestone (P34) no longer waits for an "information reviewer"
# decision that has no screen; the Finance Lead's own approval of the invoice stays the check.
KEEPS_SOURCE_REVIEW = {"P41"}


@lru_cache(maxsize=1)
def no_source_review():
    """PMO- and Finance-department processes whose work runs without an in-work specialist source review.

    12 Dec 2026 (production, Ogun minutes): the review waited for an "information reviewer" decision that has no screen, so the
    minutes never drafted. Same decision as the hidden department reviews (native_stations.no_handoff_processes): PM lines carry
    on without them, whatever the specialist-source policy lists. 13 Dec 2026 (design engineer, "Yes, all Finance"): Finance steps
    too; Finance people's own visible decisions stay the check. BaaS keeps its reviews.
    """
    rows = json.loads((settings.BASE_DIR / "contracts/process-map.json").read_text(encoding="utf-8"))["rows"]
    return frozenset(row["id"] for row in rows if row["department"] in ("PMO", "Finance")) - KEEPS_SOURCE_REVIEW


def skipped_reviews(work):
    # One visible price review for accepted usage. Milestones and the remaining
    # Finance steps continue without extra source-review decisions.
    if memory.usage_invoice_review.applies(work):
        return (no_source_review() | {"P34", "F30"}) - memory.usage_invoice_review.PROCESSES
    return no_source_review()


def schedule(work, child, process, sources, profile, *, weekly_content_only=False):
    """Called with the work lock held. Reserve the complete group or none of it."""
    model = os.environ.get("OPENROUTER_MODEL")
    if process in skipped_reviews(work):
        return None
    if not FactoryProgress.objects.filter(work=work, status__in=("running", "queued", "waiting")).exists():
        return None
    try:
        require(work.execution_actor, work.case, "agent.extract")
    except PermissionDenied:
        return None
    if not work.case.synthetic:
        resolution = resolve(memory.COMPONENT, work.case)
        if resolution.status != "ACTIVE":
            return None
        rule = resolution.configuration.envelope["value"]
        if process not in rule["processes"]:
            return None
        model = rule["model"]
    if not model or len(model) > 160:
        return None
    coordinator_model = specialist_coordination.enabled_model(work, model)
    # The invoice snapshot can see other records in the project. Select only
    # configured inputs and the source attached to this native intake.
    assignments = []
    for source, purpose, lines in memory.inputs_for(work, sources, profile, work.execution_actor, process):
        if weekly_content_only and purpose != 'weekly_client_sections':
            continue
        for responsibility in routes()[process]["specialist_roles"]:
            role = responsibility["id"]
            try:
                grant = memory.permission(work, role, process, purpose, model)
            except PermissionDenied:
                continue
            identity = [
                    memory.PROTOCOL,
                    work.pk,
                    work.execution_actor_id,
                    process,
                    role,
                    responsibility["process_responsibility"],
                    work.source_head_id,
                    source.pk,
                    source.sha256,
                    digest(lines),
                    model,
                    work.policy_id,
                    grant,
            ]
            if coordinator_model:
                identity.append("openrouter-coordination/v2")
            key = digest(identity)
            assignments.append((key, role, source, grant, digest(lines)))
    if not assignments:
        return None
    keys = [key for key, *_ in assignments]
    if process == "P41":
        from .weekly_draft_checks import written_source
        source_id = written_source(work)
        if source_id and all(source.pk == source_id for _, _, source, _, _ in assignments):
            candidates = SpecialistPacket.objects.filter(work=work, process=process, coordinator_model=coordinator_model,
                                                        superseded_by=None, members__identity=keys[0])
            for prior in candidates:
                if set(prior.members.values_list("identity", flat=True)) == set(keys):
                    return prior
    packet_key = digest([work.pk, child.pk, process, keys])
    packet = SpecialistPacket.objects.filter(identity=packet_key).first()
    if packet:
        return packet
    existing = SpecialistReading.objects.in_bulk(keys, field_name="identity")
    count = len(assignments) - len(existing)
    coordinator_calls = 2 if coordinator_model else 0
    call_limit = reply_allowance.per_call(work.case, profile["tokens_per_call"])
    reserve = (count + coordinator_calls) * call_limit
    if work.budget_used + reserve > min(work.budget_limit, profile["max_tokens"]):
        raise ValidationError("The work allowance cannot cover its complete source review.")
    if task_count(work) + count + coordinator_calls > profile["max_children"]:
        raise ValidationError("The work reached its specialist task limit.")
    for key, role, source, grant, projection in assignments:
        if key not in existing:
            existing[key] = SpecialistReading.objects.create(
                work=work,
                child=child,
                actor=work.execution_actor,
                process=process,
                role=role,
                source=source,
                source_hash=source.sha256,
                projection_sha256=projection,
                policy_id=work.policy_id,
                permission_id=grant,
                identity=key,
                model=model,
                token_limit=call_limit,
                status="awaiting_route" if coordinator_model else "queued",
            )
    packet = SpecialistPacket.objects.create(work=work, child=child, identity=packet_key, process=process,
                                              coordinator_model=coordinator_model, coordinator_token_limit=call_limit)
    packet.members.add(*existing.values())
    if coordinator_model:
        SpecialistCoordination.objects.create(packet=packet, phase="route",
            input_sha256=specialist_coordination.roster_pin(packet, existing.values()))
    work.budget_used += reserve
    return packet


def task_count(work):
    return (work.activities.count() + SpecialistReading.objects.filter(work=work).count()
            + 2 * SpecialistPacket.objects.filter(work=work).exclude(coordinator_model="").count())


def inspect(packet, actor, *, include_coordination=True, include_citations=False):
    """Only checked excerpts are joined. A material objection always reaches a person."""
    members = list(packet.members.select_related("source", "work__case", "actor").order_by("role", "source_id"))
    if not members:
        raise ValidationError("This source review is incomplete.")
    required = {role["id"] for role in routes()[packet.process]["specialist_roles"]}
    by_source = {}
    for member in members:
        by_source.setdefault(member.source_id, set()).add(member.role)
    if any(roles != required for roles in by_source.values()):
        raise PermissionDenied("The source review needs the remaining assigned specialists.")
    pins = []
    citations = {}
    pending = False
    unavailable = False
    attention = False
    values_by_field = {}
    disagreements = []
    context = memory.read_context(packet.work, actor, packet.process)
    for reading in members:
        if reading.work_id != packet.work_id or reading.process != packet.process:
            raise ValidationError("The source task is outside this handoff.")
        lines = memory.current(reading, actor, context=context)
        if include_citations:
            citations[reading.pk] = {key: lines[key] for key in reading.citation_lines}
        if reading.status in ("awaiting_route", "queued", "reading", "storing"):
            pending = True
        elif reading.status != "ready" or not reading.sha256 or not reading.size:
            unavailable = True
        elif reading.disposition != "supported":
            attention = True
        for anchor in reading.anchors:
            field = anchor["field"]
            key = (reading.source_id, field)
            value = lines[anchor["line"]][anchor["start"] : anchor["end"]]
            previous = values_by_field.setdefault(key, value)
            if previous != value and key not in disagreements:
                disagreements.append(key)
                attention = True
        pins.append(
            {
                "task": reading.pk,
                "role": reading.role,
                "source": reading.source_id,
                "source_hash": reading.source_hash,
                "artifact": reading.sha256,
                "lines": reading.citation_lines,
                "status": reading.status,
                "assessment": reading.disposition,
                "anchors": reading.anchors,
            }
        )
    fingerprint = digest([packet.identity, pins])
    coordinator_findings = []
    review_input = None
    if include_coordination and packet.coordinator_model:
        coordination = {entry.phase: entry for entry in packet.coordination.all()}
        route = coordination.get("route")
        review = coordination.get("review")
        if route is None or route.status in {"held", "uncertain"}:
            unavailable = True
        elif route.status != "ready":
            pending = True
        elif not unavailable and not pending:
            if review is None:
                review_input = fingerprint
                pending = True
            elif review.input_sha256 != fingerprint or review.status in {"held", "uncertain"}:
                unavailable = True
            elif review.status != "ready":
                pending = True
            else:
                coordinator_findings = review.result["findings"]
                attention = attention or bool(coordinator_findings)
                fingerprint = digest([fingerprint, route.output_sha256, review.output_sha256])
    reviewed = packet.reviewed_hash == fingerprint and packet.reviewer_id is not None
    if unavailable:
        state = "unavailable"
    elif pending:
        state = "waiting"
    elif attention and not reviewed:
        state = "review"
    else:
        state = "ready"
    return {
        "packet": packet.pk,
        "process": packet.process,
        "state": state,
        "digest": fingerprint,
        "contributions": pins,
        **({"citations": citations} if include_citations else {}),
        "disagreements": [{"source": source, "field": field} for source, field in disagreements],
        "reviewer": packet.reviewer_id if reviewed else None,
        "coordinator_findings": coordinator_findings,
        "review_input": review_input,
    }


def join(work, actor, sources, profile, *, assembling_weekly=False):
    from . import weekly_draft_checks
    results = []
    outstanding = SpecialistPacket.objects.filter(work=work, consumed_at=None, superseded_by=None).exclude(process__in=skipped_reviews(work))
    draft_source = weekly_draft_checks.written_source(work) if work.definition == "pmo-weekly-report/v1" and outstanding.exists() else None
    for packet in list(outstanding.select_related("child").order_by("pk")):
        draft_check = weekly_draft_checks.matches(packet, draft_source)
        if assembling_weekly and draft_check:
            continue
        try:
            result = inspect(packet, actor)
        except (PermissionDenied, ValidationError):
            replacement = schedule(work, packet.child, packet.process, sources, profile)
            if not replacement or replacement.pk == packet.pk:
                return "source_changed", []
            old_roles = set(packet.members.values_list("role", flat=True))
            if old_roles - set(replacement.members.values_list("role", flat=True)):
                return "source_changed", []
            packet.superseded_by = replacement
            packet.save(update_fields=["superseded_by"])
            return "waiting", []
        if result["state"] != "ready":
            reviewer = weekly_draft_checks.accepted(work, packet, result) if draft_check else None
            if reviewer:
                results.append(dict(result, reviewer=reviewer, state="reviewed_by_pmo"))
                continue
            if result["review_input"]:
                SpecialistCoordination.objects.get_or_create(packet=packet, phase="review",
                    defaults={"input_sha256": result["review_input"]})
            return result["state"], []
        results.append(result)
    return "ready", results


def source_reviewer(work, actor):
    """Keep an explicit resolver. Otherwise only the scoped Finance Lead can settle invoice findings."""
    _, profile = factory.profile(work)
    resolver = profile['information_resolver_id']
    if work.definition == 'pmo-finance/v1' and resolver is None:
        from apps.identity.factory_access import finance_lead_membership
        factory.access(actor, work.case, 'factory.read', work.definition)
        return bool(finance_lead_membership(actor, work.case))
    factory.access(actor, work.case, 'factory.information', work.definition)
    return resolver == actor.pk


def review_for(work, actor):
    if work.cancel_requested or work.status in factory.TERMINAL:
        return None
    packet = (
        SpecialistPacket.objects.filter(work=work, consumed_at=None, superseded_by=None, reviewed_at=None)
        .order_by("pk")
        .first()
    )
    if not packet:
        return None
    try:
        from apps.workflows.native_station_access import review_scope
        with review_scope(work, actor):
            result = inspect(packet, actor)
            if result["state"] != "review":
                return None
            if source_reviewer(work, actor):
                return result
    except (PermissionDenied, ValidationError):
        pass
    return None


@transaction.atomic
def acknowledge(actor, work_id, packet_id, expected, reason):
    work = FactoryWork.objects.select_for_update(of=("self",)).get(pk=work_id)
    from apps.workflows.native_station_access import review_scope
    with review_scope(work, actor):
        return _acknowledge(actor, work, packet_id, expected, reason)


def _acknowledge(actor, work, packet_id, expected, reason):
    if (
        not source_reviewer(work, actor)
        or work.cancel_requested
        or work.status in factory.TERMINAL
    ):
        raise PermissionDenied("The current information reviewer is required.")
    packet = SpecialistPacket.objects.select_for_update().get(
        pk=packet_id, work=work, consumed_at=None, superseded_by=None, reviewed_at=None
    )
    result = inspect(packet, actor)
    if result["state"] != "review" or expected != result["digest"]:
        raise ValidationError("The source review changed. Open it again.")
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 2000:
        raise ValidationError("Record the evidence and how you resolved the findings.")
    packet.reviewed_hash = expected
    packet.review_reason = reason.strip()
    packet.reviewer = actor
    packet.reviewed_at = timezone.now()
    packet.save(update_fields=["reviewed_hash", "review_reason", "reviewer", "reviewed_at"])
    wake_waiting(work.pk)
