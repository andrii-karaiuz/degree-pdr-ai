"""Create the human-readable workbook, methods, and thesis-ready DOCX."""
from collections import Counter, defaultdict
from statistics import median
import json

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from statistics_pilot import METRICS

DEFINITIONS={
    'baseline_pct':'100 × правильні відповіді / 15. Застосовується до завершеного тесту.',
    'repeat_pct':'100 × правильні відповіді / фактичні відповіді повторення. Вибірки завдань можуть відрізнятися.',
    'delta_pp':'100 × (правильні після − правильні до) / кількість пар. Пари утворено за тим самим ID і першою відповіддю повторення.',
    'correction_pct':'100 × виправлені / початкові помилки, перевірені повторно. Якщо знаменник 0, поле порожнє.',
    'repeated_error_pct':'100 × повторені помилки / початкові помилки, перевірені повторно.',
    'mapped_questions':'Кількість позицій із призначеним нормативним зв’язком. Може перетинатися з помилковими або контрольними.',
    'control_questions':'Лише джерело добору control у збереженому плані. Для неповних історичних позначок значення невідоме.',
    'theory_stages':'Кількість етапів із збереженим рішенням brief/full і визначеним правилом або тематичним матеріалом. Показник доступності, а не читання.',
    'video_fragments':'Потрібен збережений перелік призначених фрагментів. Перегляд відео в пілотній телеметрії не вимірюється.',
    'baseline_active_s':'Сума вимірів pre_answer_active_ms / 1000 за повного покриття відповідей.',
    'repeat_active_s':'Те саме для повторення. Вкладки без фокуса та відкриті накладки не входять до активного часу на запитанні.',
    'repeat_duration_s':'Сума інтервалів між серверним стартом і завершенням кожного тесту повторення.',
    'repeat_span_s':'Від першого тесту повторення до завершення плану. Може включати перерви та час між блоками, але не вступну теорію до першого тесту.',
    'mixed_telemetry':'Підтверджено більше однієї версії подій у наборі тестів початку і повторення.',
    'provenance':'Службовий is_test спільний для пілота. roster_unverified — аналітика попередня до підтвердження фактичного походження.',
    'paired_n':'Кількість ID, для яких є початкова та перша відповідь повторення.',
    'behavior_thresholds':'Пороги збережено окремо від сирих вимірів. C використовує час за фільтрами якості, повторні пропуски й відкриття пояснень після помилок.',
}
LABELS={**METRICS,'participant':'Учасник','topic':'Тема','group':'Група','assigned':'Призначено','actual':'Застосовано',
    'status':'Статус','provenance':'Походження','position':'Позиція','admission':'Допуск','reason':'Причина','run':'Проходження',
    'question_id':'ID запитання','before':'До','after':'Після','mean':'Середнє','median':'Медіана','sd':'Стандартне відхилення',
    'q1':'Q1','q3':'Q3','iqr':'IQR','ci_low':'ДІ 95% нижня','ci_high':'ДІ 95% верхня','n':'n','metric':'Показник',
    'method':'Метод','contrast':'Порівняння','effect':'Розмір ефекту','note':'Пояснення','scenario':'Сценарій'}


def scalar(value):
    if isinstance(value,(dict,list,tuple)):
        return json.dumps(value,ensure_ascii=False,separators=(',',':'))
    if isinstance(value,str) and value.startswith(('=','+','-','@')):
        return "'"+value
    return value


def sheet(workbook,title,rows,columns=None):
    page=workbook.create_sheet(title)
    keys=columns or list(dict.fromkeys(k for row in rows for k in row))
    if not keys:keys=['note'];rows=[{'note':'Немає спостережень у цьому зрізі.'}]
    page.append([LABELS.get(key,key) for key in keys])
    for row in rows:page.append([scalar(row.get(key)) for key in keys])
    for cell in page[1]:
        cell.fill=PatternFill('solid',fgColor='24455B');cell.font=Font(bold=True,color='FFFFFF')
        cell.alignment=Alignment(wrap_text=True,vertical='center')
    for column,key in enumerate(keys,1):
        values=[str(row.get(key,'') or '') for row in rows]
        page.column_dimensions[get_column_letter(column)].width=min(48,max(14,len(str(page.cell(1,column).value))+2,
            max((min(len(value),44) for value in values),default=0)+2))
    for row in page.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value,float):cell.number_format='0.000'
            elif isinstance(cell.value,str) and len(cell.value)>45:cell.alignment=Alignment(wrap_text=True,vertical='top')
    page.freeze_panes='A2';page.auto_filter.ref=page.dimensions;page.row_dimensions[1].height=31


def workbook(path, analysis, manifest, summaries, contrasts, sensitivity):
    book=Workbook();book.remove(book.active)
    results=analysis['results']
    sheet(book,'Загальна інформація',[{'metric':key,'value':value} for key,value in manifest.items()])
    sheet(book,'Учасники',analysis['people'])
    baseline_keys=[k for k in results[0] if k.startswith('baseline_')]
    sheet(book,'Початкові результати',results,['participant','topic','assigned','assigned_order','observed_order',*baseline_keys])
    sheet(book,'Повторення',results)
    for a in 'ABC':sheet(book,f'Алгоритм {a}',[r for r in results if r['assigned']==a])
    sheet(book,'Зіставні запитання',analysis['pairs'])
    sheet(book,'Виправлення помилок',results,['participant','topic','assigned','actual','review_in_analysis','baseline_errors',
        'initial_errors_planned','initial_errors_retested','errors_corrected','errors_repeated','correction_pct','repeated_error_pct',
        'unpaired_review_n','unpaired_review_correct'])
    sheet(book,'Поведінкові показники',analysis['behavior'])
    sheet(book,'Вхідні ознаки C',analysis['behavior_evidence'])
    sheet(book,'Плани повторення',analysis['stages'])
    sheet(book,'Статистичний аналіз',contrasts)
    sheet(book,'Версії телеметрії та інтерфейсу',analysis['releases'])
    sheet(book,'Повнота даних',analysis['quality']+[r for r in results if r['baseline_in_analysis'] or r['review_in_analysis']],
        ['participant','topic','reason','run','baseline_answered','baseline_active_n','repeat_answered','repeat_active_n',
         'baseline_complete','review_complete','telemetry_versions','review_period','mixed_telemetry'])
    sheet(book,'Виключені спостереження',analysis['exclusions'])
    sheet(book,'Опис показників',[{'metric':LABELS.get(k,k),'note':v} for k,v in DEFINITIONS.items()])
    sheet(book,'Описова статистика',summaries)
    sheet(book,'Аналіз чутливості',sensitivity)
    sheet(book,'Баланс тем і порядку',analysis['balance'])
    distribution=[]
    for field,rows in (('topic',analysis['balance']),('position',analysis['balance']),('observed_order',
                      [r for r in results if r['baseline_in_analysis']])):
        counts=Counter((r['group'],r[field],r['assigned']) for r in rows)
        for group,value in sorted({(group,value) for group,value,_ in counts}):
            distribution.append(dict(distribution=field,group=group,value=value,
                **{key:counts[group,value,key] for key in 'ABC'}))
    sheet(book,'Зведення розподілу',distribution)
    sheet(book,'Зведення призначень',[dict(dimension=field,algorithm=a,
        records=sum(r[field]==a for r in results),completed=sum(r[field]==a and r['review_complete'] for r in results),
        analyzed=sum(r[field]==a and r['review_in_analysis'] for r in results))
        for field in ('assigned','actual') for a in 'ABC'])
    book.save(path)


def format_value(value,digits=2):return '—' if value is None else f'{value:.{digits}f}'.replace('.',',')


def report(path, figure_dir, figures, analysis, manifest, summaries, tests, sensitivity):
    source=analysis['results']; baseline=[r for r in source if r['baseline_in_analysis']]
    complete=[r for r in source if r['review_in_analysis']];n=len({r['participant'] for r in complete})
    groups=Counter(p['group'] for p in analysis['people'])
    doc=Document(); section=doc.sections[0];section.page_width=Cm(21);section.page_height=Cm(29.7)
    section.top_margin=section.bottom_margin=Cm(2);section.left_margin=Cm(3);section.right_margin=Cm(1)
    for name in ('Normal','Title','Heading 1','Heading 2','Caption'):
        style=doc.styles[name];style.font.name='Times New Roman';style.font.size=Pt(14)
        style.font.bold=False;style.font.italic=False;style.font.color.rgb=RGBColor(0,0,0)
        style.paragraph_format.line_spacing=1.5
        style.paragraph_format.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
    def para(value):return doc.add_paragraph(value)
    def header(value):doc.add_heading(value,level=1)
    def tab(headers,rows):
        table=doc.add_table(rows=1,cols=len(headers));table.style='Table Grid'
        flag=OxmlElement('w:tblHeader');table.rows[0]._tr.get_or_add_trPr().append(flag)
        for i,value in enumerate(headers):table.rows[0].cells[i].text=str(value)
        for values in rows:
            row=table.add_row();row._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
            for cell,value in zip(row.cells,values):cell.text=str(value)
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.line_spacing=1.5
                    for run in p.runs:run.bold=False;run.font.name='Times New Roman';run.font.size=Pt(14)
    doc.add_heading('Аналіз результатів дипломного експерименту',0)
    para(f"{manifest['status']}. Протокол pilot-18-v3. Зріз даних {manifest['source_timestamp']}. Версія модуля {manifest['analysis_version']}.")
    header('1. Вибірка та підготовка даних')
    para(f"У реєстрі {groups['main']} основних і {groups['reserve']} резервних профілів. Придатні початкові результати мають "
         f"{len({r['participant'] for r in baseline})} учасники. До порівняння увійшли {len(complete)} завершених повторень від {n} "
         f"учасників. Зіставлено {len(analysis['pairs'])} відповідей на тих самих запитаннях. Виявлено {len(analysis['quality'])} "
         'структурних або часових зауважень. Кожне виключення має причину в окремому аркуші.')
    para('Пілотний прапорець is_test є службовим. Перед остаточним включенням організатор має підтвердити походження проходжень. '
         'У проміжному зрізі допустимі профілі підготовленої групи розглядаються як кандидати на наукову вибірку.')
    distribution=defaultdict(Counter)
    for row in analysis['balance']:
        if row['group'] in ('main','reserve'):
            distribution[row['group'],row['topic']][row['assigned']]+=1
    tab(('Група','Тема','A','B','C'),[(('Основна' if g=='main' else 'Резерв'),t,*(c[a] for a in 'ABC'))
          for (g,t),c in sorted(distribution.items())])
    header('2. Показники та статистична методика')
    for key in ('baseline_pct','delta_pp','correction_pct','repeated_error_pct','baseline_active_s','repeat_duration_s','repeat_span_s'):
        para(f'{METRICS.get(key,key)}. {DEFINITIONS[key]}')
    para('Одиниця аналізу — учасник. Опис груп формується з показників рівня учасник × тема. '
         'Основне порівняння використовує призначений алгоритм. Опис за фактичним алгоритмом може зміщуватися '
         'через причини переходу C → B. Формального аналізу на рівні незалежних відповідей не проводиться. '
         'Для трьох повторних вимірювань використовуються описова Q Фрідмана й W Кендалла. '
         'Парні перевірки зі зміною знаків і поправкою Холма можливі лише для достатньої кількості пар '
         'за збалансованих тем і фактичного порядку. Довірчий інтервал середнього подається як наближена описова оцінка '
         'за достатнього обсягу на рівні учасника.')
    header('3. Проміжні результати' if not manifest['final'] else '3. Результати підтвердженої вибірки')
    tab(('Алгоритм','Повторень','Медіана Δ, в. п.','Медіана обсягу','Медіана виправлення, %'),[
        (a,len(g),format_value(median(v) if (v:=[r['delta_pp'] for r in g if r['delta_pp'] is not None]) else None),
         format_value(median([r['planned'] for r in g]) if g else None),
         format_value(median(p) if (p:=[r['correction_pct'] for r in g if r['correction_pct'] is not None]) else None))
        for a in 'ABC' if (g:=[r for r in complete if r['assigned']==a]) or a not in {r['assigned'] for r in complete}])
    tab(('Показник','A, n / медіана','B, n / медіана','C, n / медіана'),[
        (METRICS[k],*(f"{r['n']} / {format_value(r['median'])}" for a in 'ABC' for r in summaries
            if r['group_by']=='assigned' and r['group']==a and r['metric']==METRICS[k]))
        for k in ('baseline_pct','paired_before_pct','paired_after_pct','repeated_error_pct','repeat_active_s','theory_stages')])
    enabled=sum(row.get('p') is not None for row in tests)
    para(f'Виконано {enabled} із трьох парних перевірок. Кількість повних блоків A/B/C — {tests[0]["n"]}. '
         'Подробиці знаменників, квартилів, ефектів і перевірок чутливості наведено у книзі Excel.')
    c=[r for r in analysis['behavior'] if r['eligible'] and r['plan_available'] and r['assigned']=='C']
    para(f'Планів із призначенням C — {len(c)}. Переходів C → B — {sum(r["actual"]=="B" for r in c)}. '
         f'У {sum(bool(r["c_observed"]) for r in c)} планах доступні збережені поведінкові ознаки. '
         f'У {sum(r["priority_changed"] is True or r["guided_theory"] is True for r in c)} планах є зафіксована зміна порядку або подачі. '
         'Реконструкція показує поведінковий крок на збережених даних. Історично відсутні альтернативні плани не домислюються.')
    active_n=sum(r['baseline_active_n'] for r in baseline)+sum(r['repeat_active_n'] for r in complete)
    answers_n=sum(r['baseline_answered'] for r in baseline)+sum(r['repeat_answered'] for r in complete)
    para(f'Активний час доступний для {active_n} із {answers_n} оцінених відповідей. '
         f'Змішані версії телеметрії підтверджено в {sum(r["mixed_telemetry"] for r in complete)} спостереженнях рівня учасник × тема. '
         f'До оновлення нормативного контексту й навігації завершено {sum(r["review_period"]=="before" for r in complete)} повторень.')
    header('4. Межі інтерпретації')
    para('Малі групи, різний базовий рівень та адаптивний добір завдань обмежують порівняння. Зміна на зіставних '
         'запитаннях характеризує тільки їхній короткостроковий результат. Навчальний протокол не містить відкладеного '
         'контрольного тесту. Дані не дають оцінити довготривале запам’ятовування або довести рівноцінність алгоритмів.')
    para('Виправлення телеметрії о 14:03:13 та зміна нормативного контексту й навігації о 14:43:36,5545531 за Києвом '
         '1 грудня 2026 року враховуються окремо. Аналіз чутливості порівнює версії, періоди й проходження через межу. '
         'Порожні клітинки означають відсутні або незастосовні виміри. Видимий теоретичний матеріал, клік на теорію '
         'та факт її прочитання — різні показники. Вимірювання тривалості відео відсутнє.')
    header('5. Графічні матеріали')
    para('На рисунках n відповідає кількості доступних вимірювань для конкретного показника. За відсутності '
         'даних діаграма містить відповідну позначку. Детальні значення збережені в таблицях аналізу.')
    for index,(key,title) in enumerate(figures,1):
        paragraph=doc.add_paragraph();paragraph.alignment=WD_ALIGN_PARAGRAPH.CENTER
        inline=paragraph.add_run().add_picture(str(figure_dir/f'{key}.png'),width=Cm(16.5))
        properties=inline._inline.graphic.graphicData.pic.spPr
        line=OxmlElement('a:ln');line.set('w','10000');fill=OxmlElement('a:solidFill');color=OxmlElement('a:srgbClr');color.set('val','000000')
        fill.append(color);line.append(fill);properties.append(line)
        caption=doc.add_paragraph(f'Рисунок {index} – {title}',style='Caption');caption.alignment=WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.keep_with_next=True
    doc.save(path)
