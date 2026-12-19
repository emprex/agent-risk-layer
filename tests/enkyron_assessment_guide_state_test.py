import unittest
from desktop.enkyron_assessment_guide_state import intake_step, after_crm, scope_step


class AssessmentGuideStateTests(unittest.TestCase):
    def setUp(self):
        self.ticket = {"id":"t", "status":"scoping", "assigned_to":"operator",
                       "linked_project_id":"p", "linked_assessment_id":"a",
                       "target_kind":"git"}
        self.triage = {"id":"review", "request_type":"assessment_request"}
        self.scope = {"available":True, "ticket_id":"t", "project_id":"p",
                      "assessment_id":"a", "snapshot_id":"s", "target_sha":"sha",
                      "tests_authorised":False, "current_revision_binding":True,
                      "latest":{"decision":"read_only_scope_reviewed"}}

    def test_intake_and_assignment(self):
        self.assertEqual(intake_step(self.ticket, self.triage, "operator"), "check")
        self.assertEqual(intake_step(dict(self.ticket, assigned_to=None), {}, "operator"), "assign")
        self.assertEqual(intake_step(self.ticket, {}, "operator"), "qualify")
        self.assertEqual(intake_step(self.ticket, self.triage, "someone_else"), "other_operator")
        self.assertEqual(intake_step(dict(self.ticket,status="closed"), self.triage, "operator"), "manual_status")
        self.assertEqual(intake_step(self.ticket,{"id":"x","request_type":"support_request"},"operator"),"not_assessment")

    def test_exact_binding_and_state(self):
        self.assertEqual(after_crm(dict(self.ticket,status="new")), "scoping")
        self.assertEqual(after_crm(dict(self.ticket,linked_project_id=None,linked_assessment_id=None)), "target")
        self.assertEqual(after_crm(dict(self.ticket,linked_project_id=None)), "binding_error")
        self.assertEqual(after_crm(self.ticket), "scope")
        self.assertEqual(scope_step(self.ticket,self.scope), "start")
        self.assertEqual(scope_step(dict(self.ticket,status="in_progress"),self.scope), "master")
        self.assertEqual(scope_step(self.ticket,dict(self.scope,current_revision_binding=False)), "review_scope")
        self.assertEqual(scope_step(self.ticket,dict(self.scope,latest=None)), "review_scope")
        self.assertEqual(scope_step(self.ticket,dict(self.scope,project_id="wrong")), "binding_error")
        self.assertEqual(scope_step(self.ticket,dict(self.scope,tests_authorised=True)), "binding_error")
        self.assertEqual(scope_step(self.ticket,dict(self.scope,latest={"decision":"scope_draft"})), "review_scope")


if __name__ == "__main__":
    unittest.main()
