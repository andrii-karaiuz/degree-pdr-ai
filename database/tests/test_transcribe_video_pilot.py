"""Synthetic timing tests for local ASR; never loads a model or contacts DB."""
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import transcribe_video_pilot as asr


class TimingTests(unittest.TestCase):
    def test_cores_cover_full_lecture_once_with_context_on_both_sides(self):
        spans = asr.windows(7_723_862)
        self.assertEqual(len(spans), 13)
        self.assertEqual(sum(w['core_end_ms'] - w['core_start_ms'] for w in spans), 7_723_862)
        self.assertEqual(spans[-1]['audio_end_ms'], 7_723_862)
        for previous, current in zip(spans, spans[1:]):
            self.assertEqual(previous['core_end_ms'], current['core_start_ms'])
            self.assertEqual(previous['audio_end_ms'] - current['audio_start_ms'], 6000)

    def test_a_word_at_the_core_boundary_is_owned_once(self):
        words = [{'start_ms': 599900, 'end_ms': 600100, 'word': 'synthetic'}]
        spans = asr.windows(1_200_000)
        self.assertEqual(asr.owned_words(words, spans[0]), [])
        self.assertEqual(asr.owned_words(words, spans[1]), words)

    def test_pcm_slicing_uses_exact_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / 'source.wav', Path(directory) / 'chunk.wav'
            samples = b''.join((i % 30000).to_bytes(2, 'little', signed=True) for i in range(32000))
            with wave.open(str(source), 'wb') as writer:
                writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(16000)
                writer.writeframes(samples)
            asr.split_audio(source, target, 110, 190)
            with wave.open(str(target), 'rb') as reader:
                self.assertEqual(reader.getnframes(), 1280)
                self.assertEqual(reader.readframes(1280), samples[3520:6080])

    def test_subtitle_clock_preserves_hours_and_milliseconds(self):
        self.assertEqual(asr.clock(4_810_235, subtitle=True), '01:20:10,235')
        self.assertEqual(asr.clock(4_810_235, subtitle=True, vtt=True), '01:20:10.235')

    def test_raw_word_times_stay_on_the_global_timeline(self):
        chunk = {'window': asr.windows(1_200_000)[1], 'raw_segments': [{
            'words': [{'start_ms': 600010, 'end_ms': 601000, 'word': ' Synthetic', 'probability': 0.2}],
            'avg_logprob': -0.9, 'no_speech_prob': 0.6, 'compression_ratio': 3.0}]}
        segments = asr.collect([chunk])
        self.assertEqual(segments[0]['start_ms'], 600010)
        self.assertEqual(segments[0]['text'], 'Synthetic')
        self.assertEqual(segments[0]['review_status'], 'needs_review')
        self.assertIn('low_word_probability', segments[0]['flags'])
        self.assertIn('possible_silence_hallucination', segments[0]['flags'])
        self.assertIn('review_chunk_boundary', segments[0]['flags'])

    def test_invalid_duration_is_rejected(self):
        with self.assertRaises(ValueError):
            asr.windows(0)


if __name__ == '__main__':
    unittest.main()
