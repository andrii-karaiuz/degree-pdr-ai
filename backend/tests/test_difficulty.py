"""Synthetic analytics exist only in temporary SQL tables and a rollback transaction."""
import os,unittest
from contextlib import contextmanager
from uuid import uuid4
from fastapi.testclient import TestClient
from pydantic import ValidationError
import psycopg
from psycopg.rows import dict_row
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.learning import LearningStore
from backend.app.models import RunRequest


class BorrowedPool:
    def __init__(self,conn):self.conn=conn
    @contextmanager
    def connection(self):yield self.conn


class OriginValidationTests(unittest.TestCase):
    def test_origin_defaults_to_unknown_and_cannot_be_submitted_by_a_browser(self):
        self.assertEqual(Settings(_env_file=None).analytics_origin,'unclassified')
        body=dict(request_id=str(uuid4()),categories=['B'],size=1,analytics_origin='learner')
        with self.assertRaises(ValidationError):RunRequest.model_validate(body)
        with self.assertRaises(ValidationError):Settings(_env_file=None,analytics_origin='invented')


# The former five-profile raw-error ranking is superseded by migration 034.
# Integration coverage now lives in the explicitly disposable database suite;
# it must never start a real-profile production application during a test.

if __name__=='__main__':unittest.main()
