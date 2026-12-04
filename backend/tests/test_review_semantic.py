"""Regression for the actual 20-question, 19/20 section-one lesson."""
from datetime import timedelta
import os
import unittest
from uuid import uuid4

from backend.app.adaptive_review import Stage, block_knowledge
from backend.app.personal_review import study_day
from backend.app.review_blocks import SEMANTIC_POLICY, coaching_decision, compose_blocks, curriculum, revise_unstarted, rule_workload, semantic_blocks
from backend.app.review_evidence import verified_links
from backend.app.review_semantic import semantic_families
from backend.tests import test_accounts as accounts, test_personal_review as shared


# Anonymized reconstruction of the actual stored lesson. The one missed answer
# was question 57. Each question retains the confirmed rule from that lesson.
ORIGINAL = (
    (1693, (25, 58)), (1704, (23,)), (1599, (44, 57)), (1611, (46, 47, 48)), (1613, (24,)),
    (1649, (31,)), (1650, (95,)), (1670, (45,)), (1675, (67, 97)), (1674, (42, 61)),
    (1684, (29, 36, 37)), (1705, (53,)),
)
ASSIGNMENTS={key:rule for rule,ids in ORIGINAL for key in ids}
EXPECTED=(
    ('Елементи дороги', {23,25,44,57,58}, [1599,1693,1704]),
    ('Велосипедна інфраструктура', {24,46,47,48}, [1611,1613]),
    ('Колони учасників дорожнього руху', {31,95}, [1649,1650]),
    ('Видимість та оглядовість', {42,45,61,67,97}, [1675,1674,1670]),
    ('Пішоходи та тротуари', {29,36,37,53}, [1684,1705]),
)
EDITOR='/review/mapping/semantic-groups'


@unittest.skipUnless(os.environ.get('PDR_TEST_ACCOUNTS')=='1','Named isolated PostgreSQL only')
class ActualSemanticReview(unittest.TestCase):
    setUpClass=classmethod(accounts.AccountTests.setUpClass.__func__)
    setUp=accounts.AccountTests.setUp
    register=accounts.AccountTests.register_research
    for _name in ('deliver','client','csrf','call','good','start_otp','verify',
                  'login','info','admin','confirm'):
        locals()[_name]=getattr(accounts.AccountTests,_name)
    for _name in ('start','answer','finish','position','existing'):
        locals()[_name]=getattr(shared.PersonalReview,_name)

    def seed(self, client, repeated=False):
        owner=self.info(client)['id']
        if repeated:
            self.existing(client,[25,58],False)
        self.existing(client,list(ASSIGNMENTS),False)
        with accounts.connect(write=True) as conn,conn.transaction():
            conn.execute("UPDATE learning_attempt SET answered_at=answered_at-interval '2 days' WHERE profile_id=%s",(owner,))
            conn.execute("INSERT INTO user_preference(profile_id,categories) VALUES(%s,ARRAY['B']) ON CONFLICT DO NOTHING",(owner,))

    def start_lesson(self, client):
        identity=self.good(self.call(client,'/review/lessons/1/start?categories=B'))['id']
        return identity,'/api/account/review/lessons/'+identity

    def plans(self, identity):
        with accounts.connect() as conn:
            return conn.execute('SELECT * FROM review_plan WHERE lesson_id=%s ORDER BY lesson_position',(identity,)).fetchall()

    def test_live_api_forms_five_stages_and_preserves_outcome_and_schedule(self):
        email=self.register(self.owner)
        self.seed(self.owner)
        owner=self.info(self.owner)['id']
        identity,path=self.start_lesson(self.owner)
        plans=self.plans(identity)
        self.assertEqual(len(plans),5)
        self.assertEqual(set(self.good(self.owner.get(path))['question_budget']),set(ASSIGNMENTS))
        self.assertEqual({int(key):rule for plan in plans for key,rule in plan['decision']['curriculum']['question_rules'].items()},ASSIGNMENTS)
        seen=set()
        for position,(title,ids,rules) in enumerate(EXPECTED):
            response=self.good(self.owner.get(path))
            current=response['current']
            self.assertEqual((current['title'],response['progress']['stages']), (title,5))
            self.assertEqual([value['block_id'] for value in current['rule_refs']],rules)
            self.assertEqual([value['id'] for value in current['material']['rules']],rules)
            self.assertEqual(set(current['plan']['question_ids']),ids)
            self.assertEqual(current['decision'],{'theory':'full','coaching':{'state':'neutral'}})
            persisted=plans[position]['decision']
            self.assertEqual((persisted['planner_policy'],persisted['strategy_reason']),(SEMANTIC_POLICY,'limited_history'))
            self.assertFalse(persisted['coaching']['timing']['collection_allowed'])
            run=self.good(self.start(self.owner,current['plan']))
            for index,question in enumerate(run['questions']):
                key=question['id']
                self.assertNotIn(key,seen)
                seen.add(key)
                self.answer(self.owner,run,key,key!=57)
                if position==index==0:
                    self.good(self.position(self.owner,current['plan'],1))
                    self.good(self.call(self.owner,'/logout'))
                    self.good(self.login(self.owner,email))
                    self.assertEqual(self.start_lesson(self.owner)[0],identity)
                    restored=self.good(self.start(self.owner,current['plan']))
                    self.assertEqual((restored['review_position'],len(restored['answers'])),(1,1))
            self.finish(self.owner,run)
            self.assertEqual([row['id'] for row in self.plans(identity)],[row['id'] for row in plans])
        result=self.good(self.owner.get(path))['result']
        self.assertEqual((result['correct'],result['incorrect'],len(result['stages'])), (19,1,5))
        self.assertEqual(seen,set(ASSIGNMENTS))
        with accounts.connect() as conn:
            next_day=study_day(conn)+timedelta(days=1)
            schedules=conn.execute('SELECT question_id,step,due_on FROM review_question_schedule WHERE account_id=%s',(owner,)).fetchall()
            self.assertEqual({row['question_id'] for row in schedules},seen)
            self.assertTrue(all(row['due_on']==next_day and row['step']==(-1 if row['question_id']==57 else 0) for row in schedules))
        admin=self.admin()
        diagnostics=self.good(admin.get('/api/account/review/preview/'+owner))
        current=next(lesson for lesson in diagnostics['saved_lessons'] if lesson['id']==identity)
        self.assertEqual(current['policy_version'],SEMANTIC_POLICY)
        self.assertEqual([len(row['question_ids']) for row in current['stages']],[5,4,2,5,4])
        self.assertEqual(self.owner.get('/api/account/review/preview/'+owner).status_code,403)

    def test_repeated_errors_isolate_only_the_problem_rule(self):
        self.register(self.owner)
        self.seed(self.owner,repeated=True)
        identity,path=self.start_lesson(self.owner)
        plans=self.plans(identity)
        self.assertEqual(len(plans),6)
        road=[row for row in plans if row['decision']['curriculum']['family']['slug']=='road-elements']
        self.assertEqual([set(row['question_ids']) for row in road],[{25,58},{23,44,57}])
        self.assertEqual([row['decision']['curriculum']['separation'] for row in road],['separate_repeated_errors']*2)
        self.assertEqual(self.good(self.owner.get(path))['current']['decision']['coaching']['state'],'difficult')
        self.assertTrue(all(len(row['question_ids'])>=2 for row in plans))

    def test_real_links_legacy_reproduction_and_new_order_independence(self):
        with accounts.connect() as conn:
            primary={}
            for link in verified_links(conn,questions=ASSIGNMENTS):
                primary.setdefault(link['question_id'],link['block_id'])
            self.assertEqual(primary,ASSIGNMENTS)
            facts=rule_workload(conn,set(ASSIGNMENTS.values()))
            families=semantic_families(conn)
        def stage(rule,ids,hard=False):
            state=block_knowledge([],[])
            if hard:
                state.update(state='difficult',reason='repeated_rule_errors',repeated=2)
            key=str(rule)
            detail=coaching_decision({'level':'medium','evidence':{'repeated_errors':0}}, {key:state},{key:state},
                                     {'status':'not_authorized','collection_allowed':False})
            return Stage(rule,list(ids),list(ids) if hard else [],detail)
        ordered=[stage(rule,ids,rule==1693) for rule,ids in ORIGINAL]
        legacy=compose_blocks(ordered,facts,strategy='adaptive',reason='enough_history')
        self.assertEqual([len(value.question_ids) for value in legacy],[2,1,2,3,1,2,1,4,3,1])
        neutral=[stage(rule,ids) for rule,ids in ORIGINAL]
        combined=semantic_blocks(list(reversed(neutral)),facts,families,strategy='adaptive',reason='limited_history')
        self.assertEqual({curriculum(value)['title']:set(value.question_ids) for value in combined},
                         {title:ids for title,ids,_ in EXPECTED})
        one_error={'1693':[{'answered':2,'wrong':1,'repeated':0,'pair_error':False}]}
        self.assertEqual(revise_unstarted(combined,one_error,{'1693'},facts),combined)
        road_family=next(group for group in families if group['slug']=='road-elements')
        road=[item for item in ordered if item.block_id in road_family['rules']]
        separated=semantic_blocks(road,facts,[road_family],strategy='adaptive',reason='enough_history')
        correct={'answered':2,'wrong':0,'repeated':0,'pair_error':False}
        # Slow correct answers are still correct learning observations.
        recovered=revise_unstarted(separated,{'1693':[{**correct,'active_answer_ms':96000}]*2},{'1693'},facts)
        self.assertEqual([len(item.question_ids) for item in separated],[2,3])
        self.assertEqual([len(item.question_ids) for item in recovered],[3,2])
        self.assertEqual({key for item in recovered for key in item.question_ids},EXPECTED[0][1])
        self.assertTrue(recovered[0].decision['volume_change']['gradual'])
        self.assertEqual(revise_unstarted(separated,{'1693':[correct]*2},{'1693'},{}),separated)

    def test_editor_draft_has_no_effect_until_reviewed_and_is_admin_only(self):
        self.register(self.owner)
        self.assertEqual(self.owner.get('/api/account'+EDITOR).status_code,403)
        admin=self.admin()
        self.confirm(admin)
        slug='test-'+uuid4().hex
        payload={'slug':slug,'title':'Дорога та колони','relation':'related_situations',
                 'rationale':'Перевірка захисту редакційного рішення','rule_ids':[1599,1649]}
        self.good(self.call(admin,EDITOR,payload))
        groups=self.good(admin.get('/api/account'+EDITOR))['groups']
        row=next(group for group in groups if group['slug']==slug)
        self.assertTrue(row['current'])
        self.assertEqual(row['status'],'draft')
        change={'revision':1,'status':'reviewed','content_checked':True,'reason':payload['rationale']}
        # These already belong to verified groups. A conflicting draft is inactive.
        self.assertEqual(self.call(admin,EDITOR+'/'+slug,change,'PUT').status_code,409)
        with accounts.connect() as conn:
            self.assertNotIn(slug,{group['slug'] for group in semantic_families(conn)})
