from datetime import date, datetime, timedelta, timezone
import os
import unittest
from uuid import uuid4

from backend.app.adaptive_review import BLOCK_POLICY, Stage, block_knowledge, question_order, update_knowledge
from backend.app.personal_review import save_stages, study_day
from backend.app.review_blocks import (CONCEPT_REVISION, SEMANTIC_POLICY, adapt_blocks, coaching_decision, compose_blocks, curriculum,
                                       prediction_hints, revise_unstarted, strategy_for)
from backend.tests import test_accounts as accounts, test_personal_review as shared


# The earlier eight-rule fixture covers compatibility of the saved v2 plans.
# The actual 19/20 lesson is captured separately in test_review_semantic.
LINEUP=(
    (1599,'n1288','автомобільна дорога, вулиця (дорога)',[44,53,57],481,3),
    (1611,'n1298','велосипедна доріжка',[48,46,47],265,4),
    (1649,'n1322','колона пішоходів',[31],97,1),
    (1650,'n1323','колона транспортних засобів',[95],195,2),
    (1674,'n1338','обмежена оглядовість',[61,42,45],205,6),
    (1675,'n1339','оглядовість',[97,67],76,1),
    (1684,'n1346','пішохід',[36,29,37],294,1),
    (1693,'n1352','проїзна частина',[25,58,23,24],165,3),
)


def example():
    work={identity:{'locator':locator,'term':name,'section':1,'text_length':length,'images':images,
                    'source_sha256':CONCEPT_REVISION}
          for identity,locator,name,_,length,images in LINEUP}
    stages=[Stage(identity,ids,[ids[0]],{'level':'medium','target':4,'theory':'full','history_queue':True,
                'evidence':{'repeated_errors':0}}) for identity,_,_,ids,_,_ in LINEUP]
    return stages,work


def coached(stage, state=None):
    identity=str(stage.block_id) if stage.block_id is not None else 'none'
    initial=state or block_knowledge([],[])
    return Stage(stage.block_id,stage.question_ids,stage.mistake_ids,coaching_decision(
        stage.decision,{identity:initial},{identity:initial},{'status':'not_authorized','collection_allowed':False},
    ))


def observed(answered, wrong=0, repeated=0, pair=False):
    return {'answered':answered,'wrong':wrong,'repeated':repeated,'pair_error':pair}


def history(results, repeated=()):
    return [{'id':index,'latest_correct':correct,'latest_attempt_row':index,
             'latest_answered_at':datetime(2026,11,10+index//3,tzinfo=timezone.utc)+timedelta(seconds=index),
             'latest_study_day':date(2026,11,10+index//3),'mistake_count':0 if correct else 2 if index in repeated else 1,
             'active_answer_ms':96000}
            for index,correct in enumerate(results)]


class LearningBlocks(unittest.TestCase):
    def test_neutral_v2_keeps_verified_pairs_and_exact_twenty(self):
        stages,work=example()
        revised=compose_blocks([coached(stage) for stage in stages],work,strategy='adaptive',reason='limited_history')
        self.assertEqual([len(stage.question_ids) for stage in revised],[7,3,2,5,3])
        self.assertEqual([state['state'] for stage in revised for state in stage.decision['coaching']['rules'].values()],
                         ['neutral']*8)
        self.assertEqual(sorted(key for s in revised for key in s.question_ids),
                         sorted(key for s in stages for key in s.question_ids))
        self.assertEqual(revised,compose_blocks([coached(stage) for stage in stages],work,strategy='adaptive',reason='limited_history'))

    def test_accurate_slow_answers_and_repeated_errors(self):
        self.assertEqual(block_knowledge(history([True]),[])['state'],'neutral')
        self.assertEqual(block_knowledge(history([True]*6),[])['state'],'confident')
        self.assertEqual(block_knowledge(history([True,False,True,False],repeated=(1,)),[])['state'],'difficult')
        self.assertEqual(block_knowledge(history([True,True,False]),[observed(3,2)])['reason'],'rule_review_errors')
        strong=block_knowledge(history([True]*6),[])
        self.assertEqual(update_knowledge(strong,[observed(3,2)])['state'],'neutral')
        self.assertEqual(update_knowledge(strong,[observed(3,2),observed(4,2)])['state'],'difficult')
        self.assertEqual(update_knowledge(strong,[observed(3,1)])['state'],'confident')
        correct={'id':1,'latest_correct':True,'mistake_count':0,'attempt_count':1}
        first={'id':2,'latest_correct':False,'mistake_count':2,'attempt_count':2}
        slow={**first,'id':3}
        self.assertEqual(question_order(correct,{1}),question_order(correct,set()))
        self.assertLess(question_order(slow,{3}),question_order(first,{3}))

    def test_stable_success_grows_future_and_recovery_is_gradual(self):
        stages,work=example()
        rule=1599
        baseline=coached(stages[0]).decision
        chunks=[Stage(rule,ids,[],baseline) for ids in ([44,53,57],[101,102,103],[104,105])]
        future=compose_blocks(chunks,work,strategy='adaptive',reason='limited_history')
        one={'1599':[observed(3)]}
        self.assertEqual(revise_unstarted(future,one,{'1599'},work),future)
        many={'1599':[observed(3),observed(3)]}
        grown=revise_unstarted(future,many,{'1599'},work)
        self.assertEqual(grown[0].decision['coaching']['state'],'confident')
        self.assertEqual(grown[0].decision['theory'],'brief')
        self.assertGreater(len(grown[0].question_ids),3)
        self.assertLessEqual(len(grown[0].question_ids),5)
        self.assertEqual(grown,revise_unstarted(future,many,{'1599'},work))
        hard=block_knowledge(history([True,False,False,True],repeated=(1,)),[])
        phases=[observed(3),observed(3)]
        self.assertEqual(update_knowledge(hard,phases[:1])['state'],'difficult')
        self.assertEqual(update_knowledge(hard,phases)['state'],'neutral')
        self.assertEqual(update_knowledge(hard,phases*2)['state'],'confident')

    def test_repeated_pair_errors_split_unstarted_material_within_two_questions(self):
        stages,work=example()
        future=compose_blocks([coached(stage) for stage in stages],work,strategy='adaptive',reason='limited_history')
        observations={'1599':[observed(2,1,1,True)],'1693':[observed(2,1,1,True)]}
        changed=revise_unstarted(future,observations,set(observations),work)
        self.assertEqual(len(changed[0].question_ids),5)
        self.assertTrue(changed[0].decision['volume_change']['gradual'])
        self.assertEqual(changed[0].decision['coaching']['state'],'difficult')
        self.assertEqual(changed[0].decision['theory'],'full')
        self.assertEqual(len(curriculum(changed[1])['rules']),1)
        self.assertEqual(changed[-4:],future[-4:])
        self.assertEqual({key:rule for stage in changed for key,rule in curriculum(stage)['question_rules'].items()},
                         {key:rule for stage in future for key,rule in curriculum(stage)['question_rules'].items()})

    def test_earlier_eight_rule_fixture_forms_five_blocks_with_per_question_sources(self):
        stages,work=example()
        expected={key:stage.block_id for stage in stages for key in stage.question_ids}
        revised=compose_blocks(stages,work,strategy='adaptive',reason='enough_history')
        self.assertEqual([len(stage.question_ids) for stage in revised],[7,3,2,5,3])
        self.assertCountEqual([key for stage in revised for key in stage.question_ids],expected)
        self.assertEqual({int(key):rule for stage in revised for key,rule in curriculum(stage)['question_rules'].items()},expected)
        self.assertEqual([curriculum(stage)['rules'] for stage in revised],[
            [1599,1693],[1611],[1649,1650],[1675,1674],[1684],
        ])
        self.assertTrue(all(stage.decision['strategy']=='adaptive' for stage in revised))

    def test_revision_mismatch_or_heavy_load_keeps_rules_separate(self):
        stages,work=example()
        work[1650]['term']='Інше визначення'
        work[1674]['images']=12
        for index in (0,7):
            stage=stages[index]
            stages[index]=Stage(stage.block_id,stage.question_ids,stage.mistake_ids,
                {**stage.decision,'evidence':{'repeated_errors':2}})
        separate=compose_blocks(stages,work,strategy='analytical',reason='limited_history')
        self.assertEqual(len(separate),8)
        reasons={stage.block_id:curriculum(stage)['reason'] for stage in separate}
        self.assertEqual(reasons[1650],'single_rule')
        self.assertEqual(reasons[1674],'separate_workload')
        self.assertEqual(reasons[1599],'separate_repeated_errors')

    def test_weak_and_strong_outcomes_change_only_unstarted_partitions(self):
        stages,work=example()
        revised=compose_blocks(stages,work,strategy='adaptive',reason='enough_history')
        road=revised[0]
        after=adapt_blocks(revised,road.block_id,4,2)
        self.assertEqual(len(after[0].question_ids),2)
        self.assertEqual(after[0].decision['adaptation']['reason'],'difficult_stage')
        self.assertEqual(after[0].decision['volume_change'],{'previous_size':7,'next_size':2})
        self.assertCountEqual((key for stage in after for key in stage.question_ids),
                              (key for stage in revised for key in stage.question_ids))
        self.assertEqual({key:rule for stage in after for key,rule in curriculum(stage)['question_rules'].items()},
                         {key:rule for stage in revised for key,rule in curriculum(stage)['question_rules'].items()})
        strong=adapt_blocks(after,road.block_id,4,0)
        self.assertGreater(len(strong[0].question_ids),len(after[0].question_ids))
        self.assertEqual(strong[0].decision['volume_change']['previous_size'],2)
        self.assertEqual(road.question_ids,[44,53,57,25,58,23,24])

    def test_strategy_needs_distinct_learning_and_failed_prediction_is_skipped(self):
        self.assertEqual(strategy_for(2,90),('analytical','limited_history'))
        self.assertEqual(strategy_for(12,1),('analytical','limited_history'))
        self.assertEqual(strategy_for(12,2),('adaptive','enough_history'))
        self.assertEqual(strategy_for(79,1),('adaptive','enough_history'))

        class Predictor:
            validated=True
            def predict(self,eligible):
                return {1:.96,2:.45,3:1.01,500:.99}
        self.assertEqual(prediction_hints(None,{1}),frozenset())
        self.assertEqual(prediction_hints(Predictor(),{1,2,3}),{1})
        class Broken(Predictor):
            def predict(self,eligible):
                raise RuntimeError('Unavailable')
        self.assertEqual(prediction_hints(Broken(),{1}),frozenset())


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class SavedLearningBlocks(unittest.TestCase):
    setUpClass=classmethod(accounts.AccountTests.setUpClass.__func__)
    setUp=accounts.AccountTests.setUp
    register=accounts.AccountTests.register_research
    for _helper in ('deliver','client','csrf','call','good','start_otp','verify','login','info'):
        locals()[_helper]=getattr(accounts.AccountTests,_helper)
    for _helper in ('answer','start','finish','existing'):
        locals()[_helper]=getattr(shared.PersonalReview,_helper)

    def test_sparse_account_uses_interval_strategy_despite_requested_mode(self):
        self.register(self.owner)
        owner=self.info(self.owner)['id']
        self.existing(self.owner,[25,31],False)
        with accounts.connect(write=True) as conn:
            conn.execute("UPDATE learning_attempt SET answered_at=answered_at-interval '2 days' WHERE profile_id=%s",(owner,))
        started=self.good(self.call(self.owner,'/review/lessons/1/start?categories=B&algorithm=adaptive'))
        lesson=self.good(self.owner.get('/api/account/review/lessons/'+started['id']))
        self.assertEqual(lesson['algorithm_version'],'adaptive-v1')
        self.assertEqual(lesson['current']['decision']['coaching'],{'state':'neutral'})
        with accounts.connect() as conn:
            decision=conn.execute('SELECT decision FROM review_plan WHERE id=%s',(lesson['current']['plan']['id'],)).fetchone()['decision']
        self.assertEqual(decision['strategy_reason'],'limited_history')
        coach=decision['coaching']
        self.assertEqual((coach['version'],coach['state']),(SEMANTIC_POLICY,'neutral'))
        self.assertFalse(coach['timing']['collection_allowed'])

    def test_combined_stage_keeps_all_three_missed_questions_in_summary_and_schedule(self):
        self.register(self.owner)
        owner=self.info(self.owner)['id']
        lesson=uuid4()
        old,work=example()
        stages=compose_blocks([coached(stage) for stage in old],work,strategy='adaptive',reason='limited_history')
        budget=[key for stage in stages for key in stage.question_ids]
        with accounts.connect(write=True) as conn,conn.transaction():
            day=study_day(conn)
            conn.execute('''INSERT INTO review_lesson(id,account_id,section_number,section_title,study_day,algorithm_version,question_budget)
                VALUES(%s,%s,1,'Загальні положення',%s,'adaptive-v1',%s)''',(lesson,owner,day,budget))
            save_stages(conn,lesson,owner,day,['B'],stages)
        path=f'/api/account/review/lessons/{lesson}'
        missed={25,58,23}
        actual=[]
        for index in range(5):
            detail=self.good(self.owner.get(path))
            current=detail['current']
            self.assertEqual(detail['progress']['answered'],len(actual))
            self.assertEqual(detail['progress']['total'],20)
            if not index:
                self.assertEqual([ref['block_id'] for ref in current['rule_refs']],[1599,1693])
                self.assertEqual(sum(len(row['illustrations']) for row in current['material']['rules']),6)
            run=self.good(self.start(self.owner,current['plan']))
            for question in run['questions']:
                identity=question['id']
                self.answer(self.owner,run,identity,identity not in missed)
                actual.append(identity)
                if len(actual)==1:
                    resumed=self.good(self.owner.get(path))
                    again=self.good(self.start(self.owner,resumed['current']['plan']))
                    self.assertEqual(again['id'],run['id'])
                    self.assertEqual(resumed['question_budget'],budget)
                    self.assertEqual(resumed['current']['plan']['question_ids'],current['plan']['question_ids'])
                    self.assertEqual([a['question_id'] for a in again['answers']],[identity])
            self.finish(self.owner,run)
        with accounts.connect() as conn:
            rating_before=conn.execute('SELECT count(*) AS count,sum(points) AS points FROM account_rating_event WHERE account_id=%s',
                                       (owner,)).fetchone()
        self.finish(self.owner,run)
        result=self.good(self.owner.get(path))['result']
        self.assertEqual((result['correct'],result['incorrect']),(17,3))
        self.assertEqual(len(result['needs_review']),1)
        self.assertEqual({row['id'] for row in result['needs_review'][0]['questions']},missed)
        self.assertEqual(len(result['stages']),5)
        with accounts.connect() as conn:
            due=conn.execute('''SELECT s.question_id,s.due_on FROM review_question_schedule s
                JOIN learning_attempt a ON a.id=s.attempt_row WHERE s.account_id=%s AND NOT a.is_correct''',(owner,)).fetchall()
            self.assertEqual(conn.execute('SELECT count(*) AS count,sum(points) AS points FROM account_rating_event WHERE account_id=%s',
                                          (owner,)).fetchone(),rating_before)
        self.assertEqual({row['question_id'] for row in due},missed)
        self.assertTrue(all(row['due_on']==day+timedelta(days=1) for row in due))

    def test_finishing_difficult_block_repartitions_real_unstarted_questions(self):
        self.register(self.owner)
        owner=self.info(self.owner)['id']
        lesson=uuid4()
        with accounts.connect(write=True) as conn,conn.transaction():
            rule=conn.execute("""SELECT b.id FROM regulation_block b JOIN regulation_revision r ON r.id=b.revision_id
                AND r.is_current WHERE b.locator='n500'""").fetchone()['id']
            ids=[row['question_id'] for row in conn.execute("""SELECT q.question_id FROM regulation_question q
                WHERE q.block_id=%s AND q.review_status='verified' AND question_matches_categories(q.question_id,ARRAY['B'])
                ORDER BY q.question_id LIMIT 11""",(rule,))]
            self.assertEqual(len(ids),11)
            seed=[coached(Stage(rule,questions,[],{'history_queue':True,'evidence':{'repeated_errors':0}}))
                  for questions in (ids[:4],ids[4:])]
            stages=compose_blocks(seed,{},strategy='adaptive',reason='limited_history')
            day=study_day(conn)
            conn.execute('''INSERT INTO review_lesson(id,account_id,section_number,section_title,study_day,
                algorithm_version,question_budget,material_revision_id)
                VALUES(%s,%s,12,'Швидкість руху',%s,'adaptive-v1',%s,(SELECT id FROM regulation_revision WHERE is_current))''',
                (lesson,owner,day,ids))
            save_stages(conn,lesson,owner,day,['B'],stages)
        path=f'/api/account/review/lessons/{lesson}'
        first=self.good(self.owner.get(path))['current']['plan']
        run=self.good(self.start(self.owner,first))
        for index,question in enumerate(run['questions']):
            self.answer(self.owner,run,question['id'],index>=2)
        self.finish(self.owner,run)
        next_lesson=self.good(self.owner.get(path))
        self.assertEqual(next_lesson['question_budget'],ids)
        current=next_lesson['current']
        self.assertEqual(current['decision']['coaching']['state'],'difficult')
        self.assertEqual(current['decision']['volume_change'],{'previous_size':7,'next_size':5,'gradual':True})
        self.assertEqual(next_lesson['progress']['answered'],4)
        with accounts.connect() as conn:
            plans=conn.execute('SELECT * FROM review_plan WHERE lesson_id=%s ORDER BY lesson_position',(lesson,)).fetchall()
        self.assertEqual(plans[0]['question_ids'],ids[:4])
        self.assertEqual(str(plans[0]['run_id']),run['id'])
        self.assertEqual(sorted(key for plan in plans for key in plan['question_ids']),sorted(ids))
        self.assertEqual([plan['run_id'] for plan in plans[1:]],[None,None])
