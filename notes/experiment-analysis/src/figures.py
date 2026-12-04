"""Publication-ready graphics from accepted data; unavailable series stay empty."""
from collections import Counter

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from analysis import ALGORITHMS

PALETTE={'A':'#1f5078','B':'#99703d','C':'#326a59'}
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.spines.top':False,'axes.spines.right':False,
    'figure.facecolor':'white','axes.facecolor':'white','svg.fonttype':'path','axes.titleweight':'normal'})


def render_figures(out, data, *, status):
    out.mkdir(parents=True,exist_ok=False)
    usable=[r for r in data['results'] if r['baseline_in_analysis']]
    complete=[r for r in usable if r['review_in_analysis']]
    behavior=[r for r in data['behavior'] if r['eligible'] and r['plan_available']]
    index=[]

    def start(title):
        fig,ax=plt.subplots(figsize=(8,4.55),layout='constrained')
        fig.suptitle(status,fontsize=9,x=.99,ha='right',color='#45545d')
        ax.set_title(title,loc='left',pad=15);ax.grid(axis='y',alpha=.19);ax.set_axisbelow(True)
        return fig,ax

    def save(fig,key,title):
        for ext in ('png','svg'):fig.savefig(out/f'{key}.{ext}',dpi=320,facecolor='white')
        plt.close(fig);index.append((key,title))

    def empty(ax):
        ax.text(.5,.5,'Немає придатних вимірювань',ha='center',va='center',transform=ax.transAxes)

    def scatter(key,title,rows,metric,y,group='assigned',groups=ALGORITHMS):
        fig,ax=start(title);counts=[]
        for i,g in enumerate(groups):
            values=[r[metric] for r in rows if r[group]==g and r[metric] is not None];counts.append(len(values))
            ax.scatter([i+(j-(len(values)-1)/2)*min(.07,.55/max(1,len(values))) for j in range(len(values))],values,
                       color=PALETTE.get(g,'#1f5078'),s=29,alpha=.83,zorder=3)
        if not any(counts):empty(ax)
        ax.set_xticks(range(len(groups)),[f'{g}\n(n={n})' for g,n in zip(groups,counts)]);ax.set_ylabel(y)
        if y=='%':ax.set_ylim(-5,105)
        save(fig,key,title)

    scatter('01-baseline','Початкова успішність за призначеним алгоритмом',usable,'baseline_pct','%')
    title='Успішність на тих самих запитаннях до та після повторення';fig,ax=start(title)
    matched=[r for r in complete if r['paired_n']]
    for r in matched:ax.plot((0,1),(r['paired_before_pct'],r['paired_after_pct']),'.-',color=PALETTE[r['assigned']],alpha=.6)
    for a in ALGORITHMS:
        ax.plot([],[],'.-',color=PALETTE[a],label=f'{a} (n={sum(r["assigned"]==a for r in matched)})')
    if not matched:empty(ax)
    ax.set_xticks([0,1],['До','Після']);ax.set_ylabel('%');ax.set_ylim(-5,105);ax.legend(loc='lower right')
    save(fig,'02-paired',title)
    for key,title,metric,y in [('03-corrected','Частка виправлених початкових помилок','correction_pct','%'),
        ('04-repeated-errors','Частка повторних помилок','repeated_error_pct','%'),
        ('05-review-size','Обсяг призначеного повторення','planned','Запитання'),
        ('07-theory','Етапи повторення з нормативним матеріалом','theory_stages','Етапи'),
        ('08-stages','Кількість етапів повторення','stage_count','Етапи')]:
        scatter(key,title,complete,metric,y)
    title='Активний час початкового тесту й повторення';fig,ax=start(title);labels=[]
    for i,a in enumerate(ALGORITHMS):
        for j,(source,metric,phase) in enumerate(((usable,'baseline_active_s','Початок'),(complete,'repeat_active_s','Повторення'))):
            values=[r[metric] for r in source if r['assigned']==a and r[metric] is not None];x=2*i+j
            labels.append(f'{a} · {phase}\n(n={len(values)})')
            ax.scatter([x+(k-(len(values)-1)/2)*.05 for k in range(len(values))],values,
                marker='o' if j==0 else 's',color=PALETTE[a],s=25)
    ax.set_xticks(range(6),labels,fontsize=8);ax.set_ylabel('с');save(fig,'06-active-time',title)
    title='Індивідуальні результати на зіставних запитаннях';fig,ax=start(title)
    people=sorted({r['participant'] for r in matched})
    for a in ALGORITHMS:
        relevant=[r for r in matched if r['assigned']==a]; offset=(ALGORITHMS.index(a)-1)*.1
        ax.scatter([people.index(r['participant'])+offset for r in relevant],[r['delta_pp'] for r in relevant],
            color=PALETTE[a],label=f'{a} (n={len(relevant)})')
    ax.axhline(0,color='#9ca6ac',lw=.8);ax.set_xticks(range(len(people)),people);ax.set_ylabel('Зміна, в. п.');ax.legend()
    if not people:empty(ax)
    save(fig,'09-individual',title)
    scatter('10-topics','Результати на зіставних запитаннях за темами',complete,'delta_pp','Зміна, в. п.','topic',('1','2','33.2'))
    c=[r for r in behavior if r['assigned']=='C']; used=[r for r in c if r['c_observed']]
    title=f'Спрацьовування поведінкових критеріїв C · n={len(used)}';fig,ax=start(title)
    keys=['slow_wrong','repeated_skips','explanations_after_errors']
    if used:ax.bar(range(3),[sum(k in (r['flags'] or {}) for r in used) for k in keys],color=PALETTE['C'])
    else:empty(ax)
    ax.set_xticks(range(3),['Повільні помилки','Повторні пропуски','Пояснення після помилок']);ax.set_ylabel('Плани');ax.set_ylim(0,max(1,len(used)))
    save(fig,'11-behavior-flags',title)
    title=f'Поведінкова відмінність C від базового кроку B · n={len(c)}';fig,ax=start(title)
    groups=[sum(r['actual']=='B' for r in c),sum(r['priority_changed'] is True or r['guided_theory'] is True for r in c),
            sum(r['c_observed'] and r['priority_changed'] is False and r['guided_theory'] is False for r in c),
            sum(r['actual']=='C' and not r['c_observed'] for r in c)]
    if c:ax.bar(range(4),groups,color=PALETTE['C'])
    else:empty(ax)
    ax.set_xticks(range(4),['Перехід C → B','Зміна порядку\nабо подачі','Без зміни порядку\nй подачі','Немає доказів'],fontsize=9);ax.set_ylabel('Плани')
    save(fig,'12-decisions-b-c',title)
    title='Повнота активного часу у придатних проходженнях';fig,ax=start(title)
    for i,a in enumerate(ALGORITHMS):
        for j,(source,phase) in enumerate(((usable,'baseline'),(complete,'repeat'))):
            selected=[r for r in source if r['assigned']==a];den=sum(r[phase+'_answered'] for r in selected)
            num=sum(r[phase+'_active_n'] for r in selected);x=2*i+j
            if den:ax.bar(x,100*num/den,color=PALETTE[a],alpha=.7 if not j else 1)
            ax.text(x,2,f'{num}/{den}',ha='center',bbox=dict(facecolor='white',alpha=.8,edgecolor='none'))
    ax.set_xticks(range(6),[f'{a} · {p}' for a in ALGORITHMS for p in ('Початок','Повтор')],fontsize=9);ax.set_ylabel('% відповідей')
    ax.set_ylim(0,105);save(fig,'13-coverage',title)
    title='Результати за версіями телеметрії, теорії та навігації';fig,ax=start(title)
    dimensions=[('telemetry_versions','Телеметрія'),('normative_context_version','Контекст'),('navigation_version','Навігація')]
    groups=[]
    for key,label in dimensions:
        index_by=Counter(' + '.join(map(str,r[key])) if isinstance(r[key],list) else str(r[key]) if r[key] is not None else '?' for r in complete)
        for value,count in sorted(index_by.items()):groups.append((key,label,value,count))
    for i,(key,_,value,_) in enumerate(groups):
        rows=[r for r in complete if (' + '.join(map(str,r[key])) if isinstance(r[key],list) else str(r[key]) if r[key] is not None else '?')==value]
        for j,r in enumerate(rows):
            if r['delta_pp'] is not None:ax.scatter(i+(j-(len(rows)-1)/2)*.06,r['delta_pp'],color=PALETTE[r['assigned']])
    if not groups:empty(ax)
    ax.set_xticks(range(len(groups)),[f'{label} {value}\n(n={n})' for _,label,value,n in groups],fontsize=8)
    ax.axhline(0,color='#9ca6ac',lw=.8);ax.set_ylabel('Зміна, в. п.');save(fig,'14-versions',title)
    return sorted(index)
