"""Known synthetic controls. No application imports or database connection."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

from analysis import analyze, period, SETS, TERMS, V3
from run import unique_object
from statistics_pilot import comparisons, describe, holm, sign_flip


START=datetime(2026,12,1,12,0,tzinfo=timezone.utc)


def at(seconds):return (START+timedelta(seconds=seconds)).isoformat()


def answer_rows(topic,rid,phase,questions,correct,second):
    return [dict(alias='P01',topic_code=topic,run_id=rid,protocol_version=V3,phase=phase,
        review_stage=1 if phase=='review' else None,position=i,question_id=q,selected_ordinal=1 if ok else 2,
        correct_ordinal=1,is_correct=ok,answered_at=at(second+i),started_at=at(second),finished_at=at(second+18),
        elapsed_ms=None,pre_answer_active_ms=380,pre_answer_observed_wall_ms=600)
        for i,(q,ok) in enumerate(zip(questions,correct),1)]


def snapshot():
    release={'azure_completed_at':at(94),'normative_context_version':1,'navigation_version':1}
    data=dict(protocol=V3,export_schema_version=2,items=[],answers=[],review_plans=[],behavior=[],telemetry_coverage=[],
        consent_events=[dict(alias='P01',scope=scope,version=TERMS,granted=True,recorded_at=at(-10))
                        for scope in ('participation','behavior')],web_telemetry_release=release,web_review_release=release)
    for i,(topic,qs) in enumerate(SETS.items(),1):
        assigned='ABC'[i-1];actual='B' if assigned=='C' else assigned
        data['items'].append(dict(alias='P01',topic=topic,assigned=assigned,position=i,roster_group='main',
            admission='active',accepted_at=at(-10),participation_version=TERMS,participation_current=True,
            questionnaire_saved=True,expected_assignment=[i,assigned],service_test_flag=True))
        original=[True]*15
        if i==1:original[:2]=[False,False]
        review=qs[:i+1]
        data['answers'].extend(answer_rows(topic,f'b{i}','baseline',qs,original,20*(i-1)))
        data['answers'].extend(answer_rows(topic,f'r{i}','review',review,[True]*(i+1),70+20*i))
        data['review_plans'].append(dict(alias='P01',topic_code=topic,protocol_version=V3,assigned=assigned,actual=actual,
            fallback_reason='insufficient_signals' if actual!=assigned else None,completed_at=at(88+20*i),
            web_review_presentation=dict(period='spans_deployment' if i==1 else 'after',first_compact_navigation_at=at(95)),
            stages=[dict(position=1,question_ids=review,mistake_ids=review if i==1 else [],run_id=f'r{i}',
                         stage_completed_at=at(88+20*i))]))
    return data


class AnalysisTests(unittest.TestCase):
    def test_paired_normalization_and_unique_counts(self):
        rows=analyze(snapshot())['results']
        bad,all_correct,fallback=rows
        self.assertEqual((bad['baseline_correct'],bad['planned'],bad['unique_planned']), (13,2,2))
        self.assertEqual((bad['correction_pct'],bad['delta_pp'],bad['repeated_error_pct']), (100,100,0))
        self.assertEqual([row['paired_n'] for row in rows],[2,3,4])
        self.assertEqual(all_correct['delta_pp'],0)
        self.assertIsNone(all_correct['correction_pct'])
        self.assertIsNone(all_correct['repeated_error_pct'])
        self.assertEqual((fallback['assigned'],fallback['actual'],fallback['fallback']),('C','B','insufficient_signals'))
        self.assertTrue(all(row['review_in_analysis'] for row in rows))

    def test_incomplete_review_excluded(self):
        data=snapshot();plan=data['review_plans'][0];plan['completed_at']=None
        plan['stages'][0]['stage_completed_at']=None
        for row in data['answers']:
            if row['run_id']=='r1':row['finished_at']=None
        result=analyze(data)
        self.assertFalse(result['results'][0]['review_in_analysis'])
        self.assertEqual(len(result['pairs']),7)

    def test_missing_behavior_and_active_are_not_zero(self):
        data=snapshot();data['answers'][0]['pre_answer_active_ms']=None
        result=analyze(data)
        self.assertIsNone(result['results'][0]['baseline_active_s'])
        self.assertEqual(result['results'][0]['baseline_active_n'],14)
        self.assertIsNone(result['behavior'][0]['explanation'])
        self.assertIsNone(result['results'][0]['video_fragments'])

    def test_technical_registry_and_final_gate(self):
        data=snapshot()
        self.assertFalse(any(r['baseline_in_analysis'] for r in analyze(data,final=True)['results']))
        proven={'participants':{'P01':{'status':'confirmed'}},'technical_runs':['r1']}
        result=analyze(data,proven,final=True)
        self.assertTrue(result['results'][0]['baseline_in_analysis'])
        self.assertFalse(result['results'][0]['review_in_analysis'])
        self.assertEqual(len(result['pairs']),7)
        self.assertFalse(any(r['baseline_in_analysis'] for r in analyze(data,{'P01':{'status':'technical'}})['results']))

    def test_no_current_consent_and_inactive_reserve(self):
        data=snapshot();data['consent_events'].append(dict(data['consent_events'][0],granted=False,recorded_at=at(30)))
        self.assertFalse(any(r['baseline_in_analysis'] for r in analyze(data)['results']))
        data=snapshot()
        for row in data['items']:row.update(roster_group='reserve',admission='pending')
        self.assertFalse(any(r['baseline_in_analysis'] for r in analyze(data)['results']))

    def test_duplicate_and_frozen_set_mismatch(self):
        data=snapshot();data['answers'].append(deepcopy(data['answers'][0]))
        result=analyze(data);self.assertTrue(result['quality']);self.assertFalse(result['results'][0]['baseline_in_analysis'])
        data=snapshot();data['answers'][0]['question_id']=11111
        self.assertFalse(analyze(data)['results'][0]['baseline_in_analysis'])
        with self.assertRaises(ValueError):unique_object([('key',1),('key',2)])

    def test_consistency_of_time_and_export_version(self):
        data=snapshot();data['answers'][0]['answered_at']=at(-100)
        self.assertFalse(analyze(data)['results'][0]['baseline_in_analysis'])
        data['export_schema_version']=1
        with self.assertRaises(ValueError):analyze(data)

    def test_historical_protocol_kept_out(self):
        data=snapshot()
        data['historical_answers']=[dict(r,run_id='old1',protocol_version='pilot-18-v1') for r in data['answers'][:15]]
        result=analyze(data)
        self.assertEqual(len(result['pairs']),9)
        self.assertEqual(sum(r.get('protocol')=='pilot-18-v1' for r in result['exclusions']),1)

    def test_mixed_versions_and_cutover(self):
        data=snapshot()
        for version,second in ((1,92),(2,97)):
            data['behavior'].append(dict(alias='P01',topic_code='1',run_id='r1',event_id=f'e{version}',kind='image',
                question_id=SETS['1'][0],observed_at=at(second),received_at=at(second+1),wall_ms=900,active_ms=20,
                learning_stage='in_test',telemetry_version=version))
        result=analyze(data)
        self.assertEqual(result['results'][0]['telemetry_versions'],[1,2])
        self.assertTrue(result['results'][0]['mixed_telemetry'])
        self.assertEqual(result['results'][0]['review_telemetry_period'],'spans_deployment')
        self.assertEqual(result['results'][0]['review_period'],'spans_deployment')
        self.assertEqual(period(at(94),at(95),data['web_telemetry_release']),'after')

    def test_statistical_controls(self):
        stats=describe([1,2,3,None])
        self.assertEqual((stats['n'],stats['mean'],stats['median'],stats['sd'],stats['iqr']),(3,2,2,1,1))
        self.assertIsNone(stats['ci_low'])
        self.assertEqual(sign_flip([1]*6,True),(2/64,1))
        self.assertEqual(holm([.02,.01,None,.20]),[.04,.03,None,.20])
        self.assertTrue(all(r['p'] is None for r in comparisons(analyze(snapshot())['results'])))


if __name__=='__main__':unittest.main()
