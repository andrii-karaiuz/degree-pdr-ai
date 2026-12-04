from datetime import date, timedelta
import unittest

from backend.app.adaptive_review import adapt_stages, assess, build_stages


DAY = date(2026, 11, 23)


def candidate(block, ids, history='medium'):
    rows = []
    for index, key in enumerate(ids):
        correct = 2 if history == 'high' else int(index == 0)
        wrong = 3 if history == 'low' and index < 2 else 0
        rows.append({
            'id': key, 'attempt_count': correct + wrong, 'correct_count': correct, 'mistake_count': wrong,
            'latest_correct': False if wrong else True if correct else None,
            'latest_study_day': DAY - timedelta(days=1) if correct or wrong else None,
        })
    decision = assess(rows, DAY, False, None, [], {'accuracy': None}, {'completed': 0, 'passed': 0})
    return {'block_id': block, 'rows': rows, 'decision': decision, 'due_on': DAY}


class Planner(unittest.TestCase):
    def setUp(self):
        self.candidates = [
            candidate(1, range(1, 8)), candidate(2, range(8, 15)), candidate(3, range(15, 22), 'high'),
        ]

    def test_rule_evidence_requires_breadth_and_uses_current_repeated_errors(self):
        single = candidate(1, [1], 'high')['decision']
        strong = candidate(2, range(1, 8), 'high')['decision']
        weak = candidate(3, range(1, 8), 'low')['decision']
        self.assertEqual((single['level'], strong['level'], weak['level']), ('medium', 'high', 'low'))
        self.assertEqual((strong['theory'], weak['theory']), ('brief', 'full'))
        self.assertEqual(weak['evidence']['repeated_errors'], 2)
        self.assertEqual(weak['reason'], 'repeated_errors')
        self.assertEqual(build_stages([]), [])

    def test_twenty_questions_are_unique_and_partitioned_by_rule(self):
        stages = build_stages(self.candidates)
        keys = [key for stage in stages for key in stage.question_ids]
        self.assertEqual(len(keys), 20)
        self.assertEqual(len(set(keys)), 20)
        self.assertGreater(len({len(stage.question_ids) for stage in stages}), 1)
        for stage in stages:
            pool = {row['id'] for row in self.candidates[stage.block_id - 1]['rows']}
            self.assertTrue(set(stage.question_ids) <= pool)
        before, future = stages[0], stages[1:]
        self.assertEqual(len(before.question_ids), 4)
        for wrong, expected, reason in [(0, 5, 'strong_stage'), (2, 3, 'difficult_stage'), (4, 3, 'difficult_stage')]:
            changed = adapt_stages(future, before.block_id, 4, wrong)
            updated = [key for stage in [before, *changed] for key in stage.question_ids]
            self.assertCountEqual(keys, updated)
            self.assertEqual(changed[0].decision['adaptation']['reason'], reason)
            # Strong results can keep the same short remainder. Poor results
            # deliberately keep it first before moving to the next rule.
            if wrong:
                self.assertEqual(len(changed[0].question_ids), expected)
                self.assertEqual(changed[0].decision['theory'], 'full')
        boundary = [stage for stage in future if stage.block_id != before.block_id]
        self.assertEqual(len(adapt_stages(boundary, before.block_id, 4, 0)[0].question_ids), 5)
        self.assertEqual(len(adapt_stages(boundary, before.block_id, 4, 2)[0].question_ids), 2)

    def test_no_duplicate_question_with_two_verified_links(self):
        stages = build_stages([candidate(1, [1, 2, 3]), candidate(2, [1, 3, 4])])
        self.assertCountEqual([key for stage in stages for key in stage.question_ids], [1, 2, 3, 4])

    def test_timing_cannot_promote_an_unseen_question_or_change_assessment(self):
        weak = candidate(1, range(1, 8), 'low')
        plain, timed = build_stages([weak]), build_stages([weak], {2, 7})
        self.assertEqual(plain[0].decision, timed[0].decision)
        self.assertEqual(plain[0].question_ids[:2], [1, 2])
        self.assertEqual(timed[0].question_ids[:2], [2, 1])
