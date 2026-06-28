import json
import os
import tempfile
import unittest

import app as app_module


class AppealEndpointTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_log = os.path.join(self.temp_dir.name, "audit_log.json")
        self.original_log_file = app_module.LOG_FILE
        app_module.LOG_FILE = self.temp_log

    def tearDown(self):
        app_module.LOG_FILE = self.original_log_file
        self.temp_dir.cleanup()

    def test_missing_fields_return_400(self):
        client = app_module.app.test_client()

        response = client.post(
            "/appeal",
            json={"content_id": "abc"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("creator_reasoning", response.get_json()["error"])

    def test_unknown_content_id_returns_404(self):
        client = app_module.app.test_client()

        response = client.post(
            "/appeal",
            json={
                "content_id": "missing",
                "creator_reasoning": "This seems wrong.",
            },
        )

        self.assertEqual(response.status_code, 404)

    def test_valid_appeal_writes_log_entry(self):
        with open(self.temp_log, "w", encoding="utf-8") as f:
            json.dump(
                [
                    {
                        "content_id": "content-123",
                        "creator_id": "creator-1",
                        "attribution": "likely_ai",
                        "confidence": 0.81,
                        "status": "classified",
                    }
                ],
                f,
            )

        client = app_module.app.test_client()
        response = client.post(
            "/appeal",
            json={
                "content_id": "content-123",
                "creator_reasoning": "I believe this was misclassified.",
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["content_id"], "content-123")
        self.assertEqual(payload["status"], "under_review")
        self.assertEqual(payload["message"], "Appeal submitted successfully.")

        with open(self.temp_log, "r", encoding="utf-8") as f:
            entries = json.load(f)

        self.assertEqual(len(entries), 2)
        appeal_entry = entries[1]
        self.assertEqual(appeal_entry["event_type"], "appeal")
        self.assertEqual(appeal_entry["content_id"], "content-123")
        self.assertEqual(appeal_entry["creator_id"], "creator-1")
        self.assertEqual(appeal_entry["appeal_reasoning"], "I believe this was misclassified.")
        self.assertEqual(appeal_entry["previous_attribution"], "likely_ai")
        self.assertEqual(appeal_entry["previous_confidence"], 0.81)
        self.assertEqual(appeal_entry["status"], "under_review")


if __name__ == "__main__":
    unittest.main()
