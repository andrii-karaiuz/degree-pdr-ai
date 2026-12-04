"""Participant-level estimates and conservative, exploratory complete-block tests."""
from collections import Counter, defaultdict
from itertools import combinations, product
from statistics import mean, median, quantiles, stdev

from scipy.stats import rankdata, t

from analysis import ALGORITHMS


METRICS={'baseline_pct':'Початкова успішність, %','paired_before_pct':'Початкова на зіставних, %',
    'paired_after_pct':'Повторення на зіставних, %','delta_pp':'Зміна на зіставних, в. п.',
    'correction_pct':'Виправлені помилки, %','repeated_error_pct':'Повторні помилки, %',
    'repeat_pct':'Правильні у повторенні, %','planned':'Запитання у плані','unique_planned':'Унікальні запитання',
    'stage_count':'Етапи повторення','theory_stages':'Етапи з теорією','video_fragments':'Відеофрагменти',
    'baseline_active_s':'Початковий активний час, с','repeat_active_s':'Активний час повторення, с',
    'baseline_duration_s':'Тривалість початкового тесту, с','repeat_duration_s':'Сума тривалостей тестів повторення, с',
    'repeat_span_s':'Час від першого тесту до завершення повторення, с','paired_n':'Кількість зіставних запитань',
    'initial_errors_planned':'Початкові помилки в плані','initial_errors_retested':'Початкові помилки, перевірені повторно'}


def describe(values, *, independent=True):
    values=[v for v in values if v is not None];n=len(values)
    if not n:return dict(n=0,mean=None,median=None,sd=None,q1=None,q3=None,iqr=None,ci_low=None,ci_high=None)
    q1,_,q3=quantiles(values,n=4,method='inclusive') if n>1 else (None,None,None)
    sd=stdev(values) if n>1 else None
    # Approximate t interval for participant-level mean with a minimally informative sample.
    half=float(t.ppf(.975,n-1))*sd/n**.5 if independent and n>=8 and sd else None
    center=mean(values)
    return dict(n=n,mean=center,median=median(values),sd=sd,q1=q1,q3=q3,iqr=q3-q1 if n>1 else None,
        ci_low=center-half if half is not None else None,ci_high=center+half if half is not None else None)


def sign_flip(diff,signed_rank=False):
    nonzero=[d for d in diff if abs(d)>1e-10]
    if not nonzero:return None,None
    weight=list(rankdata([abs(d) for d in nonzero])) if signed_rank else [abs(d) for d in nonzero]
    observed=sum(w*(1 if d>0 else -1) for d,w in zip(nonzero,weight))
    total=2**len(weight)
    p=sum(abs(sum(s*w for s,w in zip(sign,weight)))>=abs(observed)-1e-10
          for sign in product((-1,1),repeat=len(weight)))/total
    return p,observed/sum(weight) if signed_rank else None


def holm(pvalues):
    good=sorted((p,i) for i,p in enumerate(pvalues) if p is not None)
    result=[None]*len(pvalues); ceiling=0
    for rank,(p,i) in enumerate(good):
        ceiling=max(ceiling,min(1,p*(len(good)-rank)));result[i]=ceiling
    return result


def comparisons(rows):
    # One participant is a block. No tests on individual questions or partially completed blocks.
    block=defaultdict(dict)
    for row in rows:
        if row['delta_pp'] is not None:block[row['participant']][row['assigned']]=row
    full=[group for group in block.values() if all(a in group for a in ALGORITHMS)]
    topics={a:Counter(row[a]['topic'] for row in full) for a in ALGORITHMS}
    order={a:Counter(row[a]['observed_order'] for row in full) for a in ALGORITHMS}
    balanced=topics['A']==topics['B']==topics['C'] and order['A']==order['B']==order['C'] and None not in order['A']
    exchangeable=len(full)>=6 and balanced
    ranks=[rankdata([round(r[a]['delta_pp'],10) for a in ALGORITHMS]) for r in full]
    n=len(ranks);tie_sum=0
    for row in full:
        tie_sum+=sum(c**3-c for c in Counter(round(row[a]['delta_pp'],10) for a in ALGORITHMS).values())
    correction=1-tie_sum/(24*n) if n else 0
    q=(sum(sum(v)**2 for v in zip(*ranks))/n-12*n)/correction if n>=3 and correction else None
    output=[dict(method='Фрідман, описова Q та W',contrast='A/B/C',n=n,statistic=q,effect=q/(2*n) if q is not None else None,
                 p=None,note='Асимптотичне p не використовується для трьох повторних вимірювань.')]
    for a,b in combinations(ALGORITHMS,2):
        diffs=[round(row[a]['delta_pp']-row[b]['delta_pp'],10) for row in full]
        stats=describe(diffs)
        if exchangeable and 6<=sum(abs(d)>1e-10 for d in diffs)<=18:
            p,effect=sign_flip(diffs,True);p_perm,_=sign_flip(diffs)
            note='Дослідницька перевірка симетрії парних різниць. Рандомізацію не припускаємо.'
        else:
            p=p_perm=None
            nonzero=[d for d in diffs if abs(d)>1e-10]
            weights=rankdata([abs(d) for d in nonzero])
            effect=float(sum(w*(1 if d>0 else -1) for d,w in zip(nonzero,weights))/sum(weights)) if nonzero else None
            note='Потрібні щонайменше 6 ненульових пар і збалансовані теми та фактичний порядок.'
        output.append(dict(method='Вілкоксон, точна зміна знаків',contrast=f'{a} − {b}',effect=effect,p=p,
            sign_flip_p=p_perm,note=note,**stats))
    for record,adjusted in zip(output[1:],holm([r['p'] for r in output[1:]])):
        record['holm_p']=adjusted
    return output


def summarize(rows):
    output=[]
    for mode in ('assigned','actual','topic'):
        groups=('1','2','33.2') if mode=='topic' else ALGORITHMS
        for value in groups:
            group=[r for r in rows if r[mode]==value and r['baseline_in_analysis']]
            for metric,label in METRICS.items():
                denom=[r for r in group if metric.startswith('baseline') or r['review_in_analysis']]
                observed=[r for r in denom if r[metric] is not None]
                output.append(dict(group_by=mode,group=value,metric=label,eligible=len(denom),
                                   **describe([r[metric] for r in observed],independent=len({r['participant'] for r in observed})==len(observed))))
    return output


def sensitivity(rows):
    complete=[r for r in rows if r['review_in_analysis']]
    groups={'Усі придатні':complete,
            'Лише завершені учасники': [r for r in complete if sum(x['participant']==r['participant'] for x in complete)==3],
            'Без переходу C → B':[r for r in complete if r['assigned']==r['actual']],
            'Є перевірена початкова помилка':[r for r in complete if r['initial_errors_retested']],
            'Телеметрія 1':[r for r in complete if r['telemetry_versions']==[1]],
            'Телеметрія 2':[r for r in complete if r['telemetry_versions']==[2]],
            'Телеметрія змішана':[r for r in complete if r['mixed_telemetry']]}
    for version,key in (('Контекст','normative_context_version'),('Навігація','navigation_version')):
        for val in (0,1,None):groups[f'{version} {val if val is not None else "невідомий"}']=[r for r in complete if r[key]==val]
    for label in ('before','after','spans_deployment'):
        groups[f'Вебповторення · {label}']=[r for r in complete if r['review_period']==label]
        groups[f'Телеметрія · {label}']=[r for r in complete if r['review_telemetry_period']==label]
    for topic in ('1','2','33.2'):
        groups[f'Тема {topic}']=[r for r in complete if r['topic']==topic]
    for order in (1,2,3):
        groups[f'Фактичний порядок {order}']=[r for r in complete if r['observed_order']==order]
    measures=('delta_pp','correction_pct','repeat_active_s','repeat_duration_s','repeat_span_s')
    return [dict(scenario=key,assigned=a,metric=METRICS[measure],people=len({r['participant'] for r in group if r['assigned']==a}),
                  **describe([r[measure] for r in group if r['assigned']==a]))
            for key,group in groups.items() for a in ALGORITHMS for measure in measures]
