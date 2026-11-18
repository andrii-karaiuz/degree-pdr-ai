"""Dedicated reference-only database, reusing the existing isolation mechanism."""
import video_lectures_7_10_isolated as base
from video_lectures_11_13 import BATCH
from unittest.mock import patch

DATABASE='degree_pdr_video_11_13_test'
PERSONAL=base.PERSONAL
REFERENCE=base.REFERENCE

def connect():
    with patch.object(base,'DATABASE',DATABASE),patch.object(base,'BATCH',BATCH):
        return base.connect()

class IsolatedPostgres:
    def connect(self):return connect()

def prepare():
    with patch.object(base,'DATABASE',DATABASE),patch.object(base,'BATCH',BATCH):
        base.prepare()

if __name__=='__main__':prepare()
