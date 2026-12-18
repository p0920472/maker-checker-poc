"""Opt-in real MySQL integration tests. Creates and removes only its own rows.

Run against a disposable database initialized with schema.sql.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase, skipUnless

from app import app
from fastapi.testclient import TestClient
from db import engine
from sqlalchemy import text

URL = "/api/v1/applications"
MAKER = {"X-User-Role": "MAKER"}
CHECKER = {"X-User-Role": "CHECKER"}
FORM = {"application_name": "Integration test", "applicant_name": "Test",
        "description": "Temporary integration test application."}


@skipUnless(os.getenv("RUN_MYSQL_TESTS") == "1", "Set RUN_MYSQL_TESTS=1 to test real MySQL")
class MySQLIntegrationTests(TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def create(self, data):
        result = self.client.post(URL, json=data, headers=MAKER)
        self.assertEqual(result.status_code, 201, result.json())
        self.addCleanup(self.delete, result.json()["id"])
        return result.json()["id"]

    @staticmethod
    def delete(application_id):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM applications WHERE id = :id"), {"id": application_id})

    def test_persist_edit_submit_reject_approve(self):
        i = self.create({})
        path = f"{URL}/{i}"
        self.assertEqual(self.client.put(path, json=FORM, headers=MAKER).json()["id"], i)
        self.assertEqual(self.client.post(path + "/submit", headers=MAKER).json()["status"], "PENDING_CHECKER")
        before = self.client.get(path, headers=CHECKER).json()
        self.assertTrue(before["submitted_date"])
        self.assertEqual(self.client.post(path + "/reject", headers=CHECKER).status_code, 200)
        self.assertEqual(self.client.get(path, headers=CHECKER).json(), before)
        self.assertEqual(self.client.post(path + "/approve", headers=CHECKER).status_code, 200)
        # A new client uses a new DB connection, proving DB persistence.
        after = TestClient(app).get(path, headers=MAKER).json()
        self.assertEqual(after["status"], "CLOSED")
        self.assertEqual(after["approved_by"], "CHECKER")
        self.assertTrue(after["approved_date"])
        print(f"Result: {after["approved_date"]}")

    def test_concurrent_approvals(self):
        i = self.create(dict(FORM, status="PENDING_CHECKER"))

        def approve(_):
            with TestClient(app) as client:
                return client.post(f"{URL}/{i}/approve", headers=CHECKER).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(approve, range(2))), [200, 409])
