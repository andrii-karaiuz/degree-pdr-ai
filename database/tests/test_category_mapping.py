import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from category_mapping import classify


class HeadingCategoryTests(unittest.TestCase):
    def test_shared_bank_structure_includes_subsections(self):
        for code in ['1','8.1','8.2','16.1','16.2','39']:
            self.assertEqual(classify(code,'ЗАГАЛЬНІ ПОЛОЖЕННЯ'),('common',[]))
    def test_explicit_latin_and_cyrillic_category_codes(self):
        self.assertEqual(classify('40','ДОДАТКОВІ ПИТАННЯ ЩОДО КАТЕГОРІЙ А1, А (ЗАГАЛЬНІ)'),('specific',['A1','A']))
        self.assertEqual(classify('53','ДОДАТКОВІ ПИТАННЯ ЩОДОКАТЕГОРІЙD1, D (БУДОВА І ТЕРМІНИ)'),('specific',['D1','D']))
        self.assertEqual(classify('60','ДОДАТКОВІ ПИТАННЯ ЩОДО КАТЕГОРІЇ Т (ЗАГАЛЬНІ)'),('specific',['T']))
    def test_trailer_group_does_not_inherit_base_categories(self):
        scope,codes=classify('56','ДОДАТКОВІ ПИТАННЯ ЩОДО КАТЕГОРІЙ BE, C1E, CE, D1E, DE (ЗАГАЛЬНІ)')
        self.assertEqual(scope,'specific');self.assertEqual(set(codes),{'BE','C1E','CE','D1E','DE'})
        self.assertFalse(set(codes)&{'B','C','C1','D','D1'})
    def test_unknown_or_ambiguous_heading_never_becomes_common(self):
        for code,title in [('64','ІНША ТЕМА'),('40','ДОДАТКОВІ ПИТАННЯ ЩОДО КАТЕГОРІЙ A2 (ЗАГАЛЬНІ)'),('40','ДОДАТКОВІ ПИТАННЯ ЩОДО КАТЕГОРІЙ A, A (ЗАГАЛЬНІ)'),('1','КАТЕГОРІЯ НЕВІДОМА')]:
            self.assertEqual(classify(code,title),('needs_review',[]))


if __name__=='__main__':unittest.main()
