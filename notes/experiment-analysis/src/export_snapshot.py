"""Remote portion of the snapshot. Identifiers are replaced before leaving Azure."""
import base64
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import gzip
import re
from secrets import SystemRandom
from statistics import quantiles
from types import SimpleNamespace

VERSION='pilot-18-v1'
FULL_VERSION='pilot-18-v2'
FIXED_VERSION='pilot-18-v3'
WEB_VERSIONS=(FULL_VERSION,FIXED_VERSION)
TERM='pilot-18-combined-v3-uk'


class Rows(list):
    def fetchall(self):return self
    def fetchone(self):return self[0] if self else None


class Connection:
    def execute(self,sql,params=()):
        for n,value in enumerate(params,1):
            kind=('timestamptz' if isinstance(value,datetime) else 'uuid' if re.fullmatch(
                r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',str(value)) else 'text')
            sql=sql.replace('%s',f'${n}::{kind}',1)
        result=json.loads(db.query("SELECT coalesce(json_agg(x),'[]') FROM ("+sql+") x",*params)[0])
        return Rows({key:datetime.fromisoformat(value) if isinstance(value,str) and (key.endswith('_at') or key=='now') else value
                     for key,value in row.items()} for row in result)


def behavior_policy(settings):return {'version':settings.pilot_terms_version}


def anonymize(data):
    aliases=sorted({row['alias'] for row in data['items']})
    SystemRandom().shuffle(aliases)
    people={key:f'P{index:02d}' for index,key in enumerate(aliases,1)}
    identities={}

    def walk(value):
        if isinstance(value,list):return [walk(item) for item in value]
        if isinstance(value,dict):
            return {key:(item if key=='deployment_id' else walk(item)) for key,item in value.items() if key not in (
                'account_id','questionnaire','minor','first_login_at','email','login','phone','name')}
        if isinstance(value,str):
            if value in people:return people[value]
            if re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',value):
                return identities.setdefault(value,f'ID{len(identities)+1:05d}')
        return value

    safe=json.dumps(walk(data),default=lambda value:value.isoformat(),ensure_ascii=False,separators=(',',':'))
    assert not re.search(r'\btest[0-9]+\b',safe)
    return safe.encode()


db=Database()
try:
    db.query('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
    db.query("SET LOCAL statement_timeout='25s'")
    db.query("SET LOCAL TIME ZONE 'UTC'")
    conn=Connection()
    snapshot=conn.execute("""SELECT now() AS captured_at,current_database() AS name,
            current_setting('transaction_read_only') AS read_only,(SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls,
            (SELECT max(name) FROM bank_schema_migration) AS migration""").fetchone()
    assert snapshot.pop('name')=='degree_pdr_ai' and snapshot['read_only']=='on' and snapshot['tls']
    assert os.environ['PDR_PILOT_TERMS_VERSION']==TERM
    settings=SimpleNamespace(pilot_terms_version=TERM)
    items=conn.execute('''SELECT p.alias,p.admission,a.topic_code AS topic,a."position",a.assigned,p.accepted_at,p.withdrawn_at,
        (p.questionnaire IS NOT NULL) AS questionnaire_saved,p.participation_version,
        (p.participation_version=%s AND p.withdrawn_at IS NULL AND c.granted AND c.policy_version=%s) IS TRUE AS participation_current,
        a.account_id IS NOT NULL AND u.is_test AS service_test_flag
        FROM study_pilot_participant p JOIN study_pilot_fixed_assignment a ON a.account_id=p.account_id
        JOIN learner_account u ON u.id=p.account_id LEFT JOIN analytics_consent c ON p.account_id=c.account_id
        ORDER BY p.alias,a.position''',(TERM,TERM)).fetchall()
    for row in items:
        alias=row['alias']
        row.update(protocol_version=FIXED_VERSION,roster_group=('reserve' if int(alias[4:])>=16 else 'main') if alias in EXPECTED else 'technical',
                   provenance='roster_unverified' if alias in EXPECTED else 'technical',
                   expected_assignment=EXPECTED.get(alias,{}).get(row['topic']))
    all_answers=conn.execute(ANSWERS_SQL).fetchall()
    behavior=behavior_data(conn,settings,detail=True)
    data={'protocol':FIXED_VERSION,'items':items,'snapshot':snapshot,'source_projection':'admin_export_read_only_v2',
          'fixed_sets':conn.execute('SELECT code,question_ids FROM study_pilot_fixed_topic ORDER BY code').fetchall(),
          'answers':[row for row in all_answers if row['protocol_version']==FIXED_VERSION],
          'historical_answers':[row for row in all_answers if row['protocol_version']!=FIXED_VERSION],
          'consent_events':consent_events(conn),
          'behavior':[row for row in behavior if row['learning_stage']=='in_test'],
          'completed_review_behavior':[row for row in behavior if row['learning_stage']=='completed_review'],
          **research_export(conn,settings,behavior_policy(settings),all_answers,behavior)}
    db.query('ROLLBACK')
    print(json.dumps(base64.b64encode(gzip.compress(anonymize(data),compresslevel=8)).decode()))
finally:
    db.close()
