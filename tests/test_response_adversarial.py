"""Independent adversarial tests for authority response interpretation (Phase 2)."""
import unittest

from backend.ai_provider import interpret_authority_response_text


class AdversarialResponseTests(unittest.TestCase):
    def _classify(self, text, issuing="utilities_water", active_rev="REV-07", target="utilities_water"):
        return interpret_authority_response_text(text, issuing, active_rev, target)

    def test_negation_not_approved(self):
        r = self._classify("Not approved.")
        self.assertIn(r["classification"], ("negative_response", "rejected_response"))
        self.assertNotEqual(r["recommended_state"], "awaiting_engineer_confirmation")

    def test_unacceptable(self):
        r = self._classify("This is unacceptable.")
        self.assertIn(r["classification"], ("negative_response", "rejected_response"))

    def test_mailing_address_updated_is_irrelevant_or_insufficient(self):
        r = self._classify("We updated the mailing address.")
        self.assertIn(r["classification"], ("irrelevant_response", "insufficient_response"))

    def test_approved_only_if_survey_submitted(self):
        r = self._classify("Drawing A-101 revision REV-07 approved only if a survey is submitted.")
        self.assertEqual(r["classification"], "conditional_response")
        self.assertTrue(len(r["extracted_conditions"]) >= 1)

    def test_unseen_negation_and_pending_formulations(self):
        negative_cases = [
            "Approval has not been granted.",
            "We cannot approve the proposed access.",
            "The arrangement is unacceptable in its current form.",
            "The previous correspondence is withdrawn.",
        ]
        for text in negative_cases:
            with self.subTest(text=text):
                r = self._classify(text)
                self.assertEqual(r["classification"], "negative_response", f"Got {r['classification']} for: {text}")
                self.assertNotEqual(r["recommended_state"], "awaiting_engineer_confirmation")

    def test_unseen_pending_and_administrative_formulations(self):
        non_complete = [
            ("The drawing has been updated but is still under review.", ("insufficient_response", "manual_review_required")),
            ("The request remains pending.", ("insufficient_response", "manual_review_required")),
            ("The email address has been updated.", ("irrelevant_response", "insufficient_response")),
            ("Received and acknowledged.", ("insufficient_response", "manual_review_required")),
            ("Please provide additional information before assessment.", ("insufficient_response", "manual_review_required")),
        ]
        for text, allowed in non_complete:
            with self.subTest(text=text):
                r = self._classify(text)
                self.assertIn(r["classification"], allowed, f"Got {r['classification']} for: {text}")
                self.assertNotEqual(r["recommended_state"], "awaiting_engineer_confirmation")

    def test_unseen_conditional_formulations(self):
        conditional_cases = [
            "Approved only after the revised utility drawing is received.",
            "Approval is contingent upon submission of a revised access plan.",
            "No objection in principle, pending further coordination.",
        ]
        for text in conditional_cases:
            with self.subTest(text=text):
                r = self._classify(text)
                self.assertEqual(r["classification"], "conditional_response", f"Got {r['classification']} for: {text}")

    def test_contradictory_and_partial_exclusion(self):
        cases = [
            ("The architectural layout is acceptable. Water infrastructure remains unresolved.", ("contradictory_response", "conditional_response")),
            ("The attached submission is approved except for the driveway crossing.", ("contradictory_response", "conditional_response")),
        ]
        for text, allowed in cases:
            with self.subTest(text=text):
                r = self._classify(text)
                self.assertIn(r["classification"], allowed, f"Got {r['classification']} for: {text}")
                self.assertNotEqual(r["recommended_state"], "awaiting_engineer_confirmation")

    def test_exclusive_revision_06_superseded(self):
        r = self._classify("Approval applies exclusively to Revision 06.")
        self.assertEqual(r["classification"], "superseded_evidence")

    def test_structured_fields_present(self):
        r = self._classify("Drawing A-101 revision REV-07 approved only if a survey is submitted.")
        for field in (
            "classification", "explicit_decision", "referenced_drawing", "referenced_revision",
            "issuing_discipline", "applicable_scope", "outstanding_conditions", "requested_documents",
            "negative_statements", "contradictory_statements", "supporting_quotations",
            "evidence_sufficiency", "recommended_next_action", "inference_mode", "verification_status",
        ):
            self.assertIn(field, r, f"Missing required structured field: {field}")


if __name__ == "__main__":
    unittest.main()
