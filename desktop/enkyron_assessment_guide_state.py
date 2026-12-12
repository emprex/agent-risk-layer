"""Presentation-only decisions for the guided assessment entrypoint.

The existing ENKYRON/ARL backend remains the authority for every operation.
"""


def intake_step(ticket, triage, operator):
    if not ticket or ticket.get("archived_at"):
        return "unavailable"
    if ticket.get("status") not in ("new", "scoping", "in_progress"):
        return "manual_status"
    if not operator:
        return "unavailable"
    if ticket.get("assigned_to") is None or ticket.get("assigned_to") == "":
        return "assign"
    if ticket.get("assigned_to") != operator:
        return "other_operator"
    if not triage.get("id"):
        return "qualify"
    if triage.get("request_type") != "assessment_request":
        return "not_assessment"
    return "check"


def after_crm(ticket):
    if ticket.get("status") == "new":
        return "scoping"
    project, assessment = ticket.get("linked_project_id"), ticket.get("linked_assessment_id")
    if not project and not assessment:
        return "target"
    if not project or not assessment or ticket.get("target_kind") != "git":
        return "binding_error"
    return "scope"


def scope_step(ticket, context):
    if (
        not isinstance(context, dict)
        or context.get("available") is not True
        or context.get("ticket_id") != ticket.get("id")
        or context.get("project_id") != ticket.get("linked_project_id")
        or context.get("assessment_id") != ticket.get("linked_assessment_id")
        or context.get("tests_authorised") is not False
        or not context.get("snapshot_id")
        or not context.get("target_sha")
    ):
        return "binding_error"
    latest = context.get("latest")
    if (
        not isinstance(latest, dict)
        or context.get("current_revision_binding") is not True
        or latest.get("decision") not in (
            "read_only_scope_reviewed", "active_test_authorisation_pending"
        )
    ):
        return "review_scope"
    return "start" if ticket.get("status") == "scoping" else "master"
