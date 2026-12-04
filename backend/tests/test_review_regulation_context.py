from unittest import TestCase

from backend.app.review_regulation_context import contexts


def block(identity,number,body,kind='clause',section=2,group=None,locator=None):
    return {'id':identity,'number':number,'body':body,'kind':kind,'section_number':section,
            'group_code':group,'locator':locator or f'p{identity}'}


class ReviewRegulationContext(TestCase):
    def test_definition_with_list_does_not_absorb_next_definition(self):
        rows=[block(1,'1.10','1.10. Терміни:',section=1),
              block(2,None,'автомагістраль - дорога, що:','paragraph',1),
              block(3,None,'- має окремі проїзні частини;','paragraph',1),
              block(4,None,'автомобільна дорога - частина території.','paragraph',1)]
        selected,labels=contexts(rows,[2])
        self.assertEqual(selected,rows[:3])
        self.assertEqual(labels[2]['title'],'автомагістраль')
        self.assertEqual(contexts(rows,[4])[0],[rows[0],rows[3]])

    def test_full_parent_and_lettered_subpoint_use_original_children(self):
        rows=[block(1,'2.9','2.9. Водієві забороняється:'),block(2,'а)','а) Перше;', 'paragraph'),
              block(3,None,'{Редакційна примітка}', 'editorial'),block(4,'б)','б) Умови:', 'paragraph'),
              block(5,None,'Складова переліку;', 'paragraph'),block(6,'в)','в) Окреме положення.', 'paragraph'),
              block(7,'2.10','2.10. У разі ДТП:')]
        full,labels=contexts(rows,[1])
        self.assertEqual(full,[rows[i] for i in (0,1,3,4,5)])
        self.assertEqual(labels[1]['title'],'Заборони для водія')
        selected,labels=contexts(rows,[4])
        self.assertEqual(selected,[rows[i] for i in (0,3,4)])
        self.assertEqual(labels[4]['number'],'2.9 «б»')
        self.assertEqual(contexts(rows,[4,1])[0],full)
        links=[{'question_id':21,'block_id':4}]
        self.assertEqual(contexts(rows,[1],question_rules={'21':{'block_id':1}},verified=links)[0],selected)
        self.assertEqual(contexts(rows,[1],question_rules={'21':{'block_id':1},'22':{'block_id':1}},verified=links)[0],full)

    def test_inserted_number_and_nested_clauses_obey_exact_boundaries(self):
        rows=[block(1,'2.4','2.4. Початковий пункт:'),block(2,'в)','в) Підпункт.', 'paragraph'),
              block(3,'2.4','2.4 - 1 . Вставлений пункт:'),block(4,'а)','а) Інший підпункт.', 'paragraph'),
              block(5,'31.4','31.4. Несправності:',section=31),block(6,'31.4.1','31.4.1. Системи:',section=31),
              block(7,'а)','а) Несправність.', 'paragraph',section=31),block(8,'31.5','31.5. Інший пункт.',section=31)]
        self.assertEqual(contexts(rows,[1])[0],rows[:2])
        result,labels=contexts(rows,[4])
        self.assertEqual(result,rows[2:4])
        self.assertEqual(labels[4]['number'],'2.4-1 «а»')
        self.assertEqual(contexts(rows,[5])[0],rows[4:7])
        self.assertEqual(contexts(rows,[7])[0],rows[4:7])

    def test_appendix_headings_and_shared_sign_text(self):
        rows=[block(1,'1.1','1.1 “Небезпечний поворот праворуч”.',section=33,group='33.1',locator='n1973'),
              block(2,'1.2','1.2 “Небезпечний поворот ліворуч”.',section=33,group='33.1',locator='n1974'),
              block(3,None,'Знаки 1.1 і 1.2 попереджають…','paragraph',33,'33.1','n1975'),
              block(4,None,'Горизонтальна розмітка має таке значення:','paragraph',34,'34.1'),
              block(5,'1.1','1.1 — Суцільна лінія.',section=34,group='34.1'),
              block(6,None,'Вертикальна розмітка позначає:','paragraph',34,'34.2'),
              block(7,'2.1','2.1 — Вертикальна розмітка.',section=34,group='34.2')]
        sign,labels=contexts(rows,[1])
        self.assertEqual(sign,[rows[0],rows[2]])
        self.assertEqual(labels[1]['title'],'Небезпечний поворот праворуч')
        self.assertEqual(contexts(rows,[4])[0],rows[3:5])

    def test_non_pilot_table_is_nested_under_its_actual_lettered_introduction(self):
        rows=[block(1,'22.5','22.5. Граничні параметри:',section=22),
              block(2,'а)','а) зовнішні габарити:', 'paragraph',22,locator='n2450'),
              {**block(3,None,'Таблиця габаритів','table',22,locator='n2451'),
               'cells':[[{'text':'2,6','colspan':1,'rowspan':1}]]},
              block(4,'б)','б) маса:', 'paragraph',22,locator='n2452')]
        displayed,labels=contexts(rows,[2],source_lists=True)
        self.assertEqual(displayed,rows[:3])
        self.assertEqual(labels[2]['title'],'Зовнішні габарити транспортних засобів')
        self.assertEqual(labels[2]['number'],'22.5 «а»')
        self.assertEqual(contexts(rows,[2])[0],rows[:2])

    def test_appendix_exception_list_does_not_turn_ranges_into_sign_headings(self):
        rows=[block(1,None,'Не поширюється дія знаків:', 'paragraph',33,'33.3','n2093'),
              block(2,'3.1','3.1, 3.2 — на транспорт за маршрутом;',section=33,group='33.3',locator='n2094'),
              block(3,'3.35','3.35–3.38 — на таксі.',section=33,group='33.3',locator='n2098'),
              block(4,None,'Самостійне положення про зону.','paragraph',33,'33.3','n2099')]
        displayed,labels=contexts(rows,[1,2],source_lists=True)
        self.assertEqual(displayed,rows[:3])
        self.assertIsNone(labels[2]['number'])
        self.assertEqual(labels[1]['title'],'Винятки з дії заборонних знаків')
