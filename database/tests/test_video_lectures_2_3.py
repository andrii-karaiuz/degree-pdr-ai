"""Scope isolation and honest quality diagnostics; no ASR, network or DB writes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import video_lectures_2_3 as batch
import transcribe_video_pilot as original
import build_video_pilot_analysis as analysis


class LectureBatchTests(unittest.TestCase):
    def test_scope_refuses_first_and_remaining_lectures(self):
        for number in [0,1,4,13,14,-1]:
            with self.subTest(number=number),self.assertRaises(ValueError):
                batch.identity(number)

    def test_two_and_three_use_the_actual_catalogue_ids(self):
        self.assertEqual(batch.identity(2),'nzcp6-asEsE')
        self.assertEqual(batch.identity(3),'1HfA9xoKsVE')

    def test_adapter_restores_first_lecture_scope_after_success(self):
        pilot,source=original.PILOT,original.SOURCE
        with batch.scoped_pipeline(2) as (asr,review):
            self.assertEqual(asr.PILOT,'nzcp6-asEsE')
            self.assertEqual(review.PILOT,'nzcp6-asEsE')
            self.assertEqual(asr.SOURCE.name,'02-nzcp6-asEsE.mp4')
        self.assertEqual((original.PILOT,original.SOURCE),(pilot,source))
        self.assertEqual(analysis.PILOT,pilot)

    def test_adapter_restores_scope_even_if_a_job_fails(self):
        with self.assertRaises(RuntimeError):
            with batch.scoped_pipeline(3):
                raise RuntimeError('synthetic failure')
        self.assertEqual(original.PILOT,'C2BBKodAOFw')
        self.assertEqual(analysis.PILOT,'C2BBKodAOFw')

    def test_transcription_reuses_the_existing_pipeline_and_local_configuration(self):
        before=sys.argv
        def check():
            self.assertEqual(original.PILOT,'1HfA9xoKsVE')
            self.assertEqual(original.SOURCE.name,'03-1HfA9xoKsVE.mp4')
            self.assertIn('full',sys.argv)
            self.assertIn('int8_float16',sys.argv)
            self.assertIn('large-v3',sys.argv)
            self.assertNotIn('http', ' '.join(sys.argv))
        with patch.object(original,'main',side_effect=check) as main:
            batch.transcribe(3)
        main.assert_called_once()
        self.assertIs(sys.argv,before)
        self.assertEqual(original.PILOT,'C2BBKodAOFw')

    def test_quality_flags_actual_gaps_without_claiming_measured_accuracy(self):
        with tempfile.TemporaryDirectory() as tmp:
            job=Path(tmp)
            with wave.open(str(job/'audio.wav'),'wb') as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
                w.writeframes(b'\0\0' * 16000 * 10)
            segments=[{'id':1,'start_ms':4000,'end_ms':5000,'text':'synthetic','flags':[],
                       'words':[{'start_ms':4000,'end_ms':4000,'word':'synthetic','probability':.9}]}]
            (job/'source.json').write_text(json.dumps({'duration_ms':10000}))
            (job/'transcript.json').write_text(json.dumps({'segments':segments}))
            q=batch.quality(job)
            self.assertEqual(q['segments'],1)
            self.assertEqual(q['words'],1)
            self.assertEqual(q['zero_duration_words'],1)
            self.assertEqual(q['audio_duration_delta_ms'],0)
            self.assertEqual(len(q['gaps_over_3_seconds']),2)
            self.assertFalse(q['wer_measured'])
            self.assertFalse(q['full_manual_listening'])
            self.assertEqual(q['gaps_over_3_seconds'][0]['status'],'low_energy_gap_not_proven_missing_speech')

    def test_new_verified_clip_requires_intact_real_audio_crosscheck_and_explicit_expert_limit(self):
        from transcribe_video_pilot import atomic_json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);output=root/'transcripts';folder=output/batch.identity(2)
            proof=folder/'review-evidence/acoustic/1-3.json'
            proof.parent.mkdir(parents=True)
            audio=proof.with_suffix('.wav')
            with wave.open(str(audio),'wb') as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b'\0\0'*32000)
            acoustic={'youtube_id':batch.identity(2),'source_sha256':'a'*64,'start_seconds':1,'end_seconds':3,
                      'audio_sha256':batch.digest(audio),'segments':[{'text':'Synthetic, not a publication'}]}
            atomic_json(proof,acoustic)
            fragment={'id':'synthetic','status':'verified','start_ms':1200,'end_ms':2800,
                      'review':{'independent_expert_confirmation':False,
                      'acoustic_crosscheck':{'path':proof.relative_to(root).as_posix(),'sha256':batch.digest(proof)}}}
            annotations={'source_sha256':'a'*64,'fragments':[fragment]}
            with patch.object(batch,'ROOT',root),patch.object(batch,'OUTPUT',output):
                batch.validate_acoustic_reviews(2,annotations)
                fragment['review']['independent_expert_confirmation']=True
                with self.assertRaisesRegex(ValueError,'expert confirmation'):
                    batch.validate_acoustic_reviews(2,annotations)
                fragment['review']['independent_expert_confirmation']=False
                audio.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'audio changed'):
                    batch.validate_acoustic_reviews(2,annotations)

    def test_unreviewed_clip_does_not_gain_approval_by_having_an_asr_result(self):
        batch.validate_acoustic_reviews(2,{'fragments':[{'status':'candidate'}]})

    def test_gap_recovery_keeps_primary_immutable_and_includes_only_owned_audio_words(self):
        from transcribe_video_pilot import atomic_json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);output=root/'transcripts';folder=output/batch.identity(2);job=folder/'job'
            job.mkdir(parents=True)
            primary={'segments':[{'id':1,'start_ms':0,'end_ms':1000,'text':'Original','words':[]}]}
            atomic_json(job/'transcript.json',primary)
            original_sha=batch.digest(job/'transcript.json')
            atomic_json(folder/'analysis-manifest.json',{'canonical_job':job.relative_to(root).as_posix(),'source_sha256':'a'*64})
            evidence=folder/'evidence.json'
            atomic_json(evidence,{'source_sha256':'a'*64,'segments':[{'words':[
                {'start_seconds':.8,'end_seconds':1.0,'word':' outside','probability':.9},
                {'start_seconds':1.2,'end_seconds':1.8,'word':' recovered','probability':.8},
                {'start_seconds':2.1,'end_seconds':2.3,'word':' beyond','probability':.9}]}]})
            atomic_json(folder/'gap-recovery-plan.json',{'intervals':[{'start_ms':1000,'end_ms':2000,
                'evidence_path':evidence.relative_to(root).as_posix(),'evidence_sha256':batch.digest(evidence)}]})
            with patch.object(batch,'ROOT',root),patch.object(batch,'OUTPUT',output):
                batch.compile_recovery(2)
            self.assertEqual(batch.digest(job/'transcript.json'),original_sha)
            compiled=json.loads((job/'transcript-with-recovery.json').read_text(encoding='utf8'))
            self.assertEqual(compiled['compilation']['recovered_words'],1)
            self.assertEqual(compiled['segments'][1]['text'],'recovered')
            self.assertFalse(compiled['compilation']['independent_expert_confirmation'])

    def test_recovery_rejects_an_interval_that_overwrites_primary_text(self):
        from transcribe_video_pilot import atomic_json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);output=root/'transcripts';folder=output/batch.identity(2);job=folder/'job'
            job.mkdir(parents=True)
            atomic_json(job/'transcript.json',{'segments':[{'start_ms':0,'end_ms':2000}]})
            atomic_json(folder/'analysis-manifest.json',{'canonical_job':job.relative_to(root).as_posix(),'source_sha256':'a'*64})
            evidence=folder/'evidence.json';atomic_json(evidence,{'source_sha256':'a'*64,'segments':[]})
            atomic_json(folder/'gap-recovery-plan.json',{'intervals':[{'start_ms':1000,'end_ms':2000,
                'evidence_path':evidence.relative_to(root).as_posix(),'evidence_sha256':batch.digest(evidence)}]})
            with patch.object(batch,'ROOT',root),patch.object(batch,'OUTPUT',output),self.assertRaisesRegex(ValueError,'overlaps'):
                batch.compile_recovery(2)


if __name__=='__main__':
    unittest.main()
