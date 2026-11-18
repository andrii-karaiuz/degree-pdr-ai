"""Synthetic offline preflight tests. No real MP4, model, DB or ASR execution."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import prepare_video_pilot as pilot


class PilotPreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.lecture = {'id': 14, 'youtube_id': pilot.PILOT, 'duration_seconds': 100,
            'original_path': 'database/local-media/video-lectures/originals/01-C2BBKodAOFw.mp4'}

    def check(self, probe=None, *, original=False):
        if original:
            path = self.root / self.lecture['original_path']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'SYNTHETIC: not actual video')
        with patch.object(pilot.shutil, 'which', return_value='synthetic-tool' if probe else None), \
             patch.object(pilot.importlib.util, 'find_spec', return_value=None), \
             patch.object(pilot.subprocess, 'run') as run:
            if probe:
                run.return_value.stdout = json.dumps(probe)
            result = pilot.preflight(self.lecture, root=self.root, model=self.root / 'model')
            return result, run.call_count

    def test_missing_original_never_invokes_a_decoder_or_claims_quality(self):
        result, calls = self.check()
        self.assertEqual(calls, 0)
        self.assertIn('missing_original_mp4', result['blockers'])
        self.assertIsNone(result['actual_duration_seconds'])
        self.assertFalse(result['preflight_passed'])
        self.assertFalse(result['transcription_executed'])

    def test_local_original_is_hashed_even_when_tools_missing(self):
        result, calls = self.check(original=True)
        self.assertEqual(calls, 0)
        self.assertEqual(len(result['source_sha256']), 64)
        self.assertIn('missing_ffprobe', result['blockers'])

    def test_edited_original_requires_identity_review(self):
        result, calls = self.check({'format': {'duration': '95.5'},
            'streams': [{'codec_type': 'audio', 'start_time': '1.2'}]}, original=True)
        self.assertEqual(calls, 1)
        self.assertEqual(result['actual_duration_seconds'], 95.5)
        self.assertIn('source_duration_differs_review_identity_and_timeline', result['blockers'])
        self.assertEqual(result['source_identity_and_av_sync_review'], 'pending')

    def test_video_without_audio_is_not_ready(self):
        result, _ = self.check({'format': {'duration': '100'},
            'streams': [{'codec_type': 'video'}]}, original=True)
        self.assertIn('missing_audio_stream', result['blockers'])

    def test_invalid_probe_does_not_produce_a_fake_duration(self):
        result, _ = self.check({'format': {}, 'streams': []}, original=True)
        self.assertIn('ffprobe_failed_or_invalid_media', result['blockers'])
        self.assertIsNone(result['actual_duration_seconds'])

    def test_original_path_cannot_escape_private_storage(self):
        self.lecture['original_path'] = 'frontend/public/private.mp4'
        with self.assertRaisesRegex(ValueError, 'private originals'):
            self.check()

    def test_resume_preserves_transcript_and_human_review(self):
        catalogue = {'lectures': [self.lecture], 'revision': {'id': 2}}
        out = self.root / 'output'
        draft = pilot.prepare(catalogue, [], {}, output=out)
        existing = draft / 'transcript.json'
        existing.write_text('{"preserve": "human work"}', encoding='utf8')
        review = draft / 'review.json'
        review.write_text('{"preserve": "review notes"}', encoding='utf8')
        pilot.prepare(catalogue, [], {'new_check': True}, output=out)
        self.assertEqual(json.loads(existing.read_text())['preserve'], 'human work')
        self.assertEqual(json.loads(review.read_text())['preserve'], 'review notes')
        self.assertTrue(json.loads((out / 'preflight.json').read_text())['new_check'])

    def test_other_lectures_cannot_be_scaffolded_as_the_pilot(self):
        other = copy.deepcopy(self.lecture)
        other['youtube_id'] = 'nzcp6-asEsE'
        with self.assertRaisesRegex(ValueError, 'first lecture'):
            pilot.prepare({'lectures': [other]}, [], {}, output=self.root / 'out')
        self.assertFalse((self.root / 'out').exists())


if __name__ == '__main__':
    unittest.main()
