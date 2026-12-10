"""The ported benchmark rules: names, C1 identity filter, C9 genre guard, C6 developer channels, and the
comp scoring with C12, the audience floor, the franchise cap and the editor step. No network."""
import unittest
import tempfile

import helpers  # noqa: F401  (sets sys.path)
import world
from gamecrowds import c1, comps, devchan, genre
from gamecrowds.names import name_variants, names_game, query_name

ITEMS = {str(a): it for a, it in world.ITEMS.items()}
TN = {str(t): n for t, n in world.TAGS.items()}
TARGET = ['9100001', '9100002']


class Names(unittest.TestCase):
    def test_query_name_strips_marks(self):
        self.assertEqual(query_name('Night™  Shift®'), 'Night Shift')

    def test_variants_split_on_colon(self):
        self.assertEqual(name_variants('Five Nights: Into the Pit'), ['five nights', 'five nights into the pit', 'into the pit'])

    def test_names_game_needs_whole_words(self):
        self.assertTrue(names_game('LANTERN HOLLOW gameplay', ['lantern hollow']))
        self.assertFalse(names_game('Lanternhollow gameplay', ['lantern hollow']))


class C1(unittest.TestCase):
    def reason(self, title, name='Lantern Hollow', siblings=(), generic=False):
        return c1.c1_reason(title, name, name_variants(name), list(siblings), generic)

    def test_plain_gameplay_passes(self):
        self.assertIsNone(self.reason('Lantern Hollow Gameplay Walkthrough Part 1'))

    def test_sibling_rejected(self):
        self.assertTrue(self.reason('Lantern Hollow Tales - Full Game', siblings=['Lantern Hollow Tales']).startswith('S '))

    def test_comparison_rejected(self):
        self.assertTrue(self.reason('Top 5 games like Lantern Hollow').startswith('C '))

    def test_sequel_number_rejected(self):
        self.assertTrue(self.reason('Lantern Hollow 2 gameplay').startswith('N '))

    def test_subtitle_of_another_game_rejected(self):
        self.assertTrue(self.reason('The Conjuring: Lantern Hollow').startswith('P '))

    def test_non_gameplay_marker_rejected(self):
        self.assertTrue(self.reason('Lantern Hollow unboxing').startswith('G '))

    def test_generic_name_must_stand_alone(self):
        self.assertTrue(self.reason('Father of the year vlog special', name='FATHER', generic=True))
        self.assertIsNone(self.reason('FATHER - full game', name='FATHER', generic=True))

    def test_siblings_exclude_own_demo_and_soundtrack(self):
        known = {'9300001': ('Lantern Hollow Tales', 0, ''), '9300002': ('Lantern Hollow Soundtrack', 11, '9100001'),
                 '9100002': ('Lantern Hollow Demo', 1, '9100001'), '1': ('Bundle Lantern Hollow', None, '')}
        self.assertEqual(c1.sibling_names('9100001', ['lantern hollow'], known), ['Lantern Hollow Tales'])


class C9AndC6(unittest.TestCase):
    def test_horror_target_keys(self):
        self.assertEqual(genre.target_keys(ITEMS, TARGET), (True, {1667, 1721, 3978}))

    def test_shooter_fails_guard(self):
        keys = genre.target_keys(ITEMS, TARGET)[1]
        self.assertFalse(genre.matched(ITEMS, '9200008', keys))
        self.assertTrue(genre.matched(ITEMS, '9200001', keys))

    def test_developer_channel_rule_e(self):
        self.assertTrue(devchan.flag('Dimlight Games', '', [], [('Dimlight Games', 'Lantern Hollow')]).startswith('E '))
        self.assertIsNone(devchan.flag('Night Owl Plays', '', [], [('Dimlight Games', 'Lantern Hollow')]))


class Scoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from helpers import sample_idf
        folder = tempfile.TemporaryDirectory(prefix='gamecrowds-score-test-')
        cls.addClassCleanup(folder.cleanup)
        cls.weights, cls.maximum = comps.load_idf(sample_idf(folder.name))

    def pool(self, ids, source='tagsearch:1721,1664'):
        return [{'candidate_appid': a, 'source': source, 'position': i} for i, a in enumerate(ids, 1)]

    def run_score(self, ids, named=()):
        return comps.score(ITEMS, TN, TARGET, self.pool(ids), named, self.weights, self.maximum)

    def status(self, res, a):
        return next(c['status'] for c in res['candidates'] if c['candidate_appid'] == a)

    def test_exclusions(self):
        res = self.run_score(['9200008', '9200007', '9200009', '9100001', '9200011', 'bundle:55'])
        self.assertIn('genre guard (C9)', self.status(res, '9200008'))
        self.assertIn('audience floor', self.status(res, '9200007'))
        self.assertEqual(self.status(res, '9200009'), 'excluded: coming soon with no demo')
        self.assertEqual(self.status(res, '9100001'), 'excluded: the target itself')
        self.assertIn('genre guard (C9)', self.status(res, '9200011'))
        self.assertIn('(C12)', self.status(res, 'bundle:55'))
        self.assertEqual(res['served'], [])

    def test_demo_scored_as_parent(self):
        res = self.run_score(['9200012'])
        self.assertEqual(self.status(res, '9200012'), 'demo mapped to parent 9200010')
        self.assertEqual([r['appid'] for r in res['served']], ['9200010'])

    def test_franchise_cap_and_order(self):
        res = self.run_score(['9200001', '9200002', '9200003', '9200004', '9200005', '9200006', '9200010'])
        served = [r['appid'] for r in res['served']]
        self.assertNotIn('9200005', served)                       # third Fogbound game: franchise cap of 2
        self.assertEqual(served[:5], ['9200001', '9200010', '9200003', '9200004', '9200006'])
        scores = [float(r['score']) for r in res['served']]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_editor_step_promotes_named_game(self):
        res = self.run_score(['9200001', '9200003', '9200004', '9200006', '9200010'], named=[('9200002', 'The Quiet Ward')])
        top5 = res['served'][:5]
        self.assertEqual(top5[-1]['appid'], '9200002')
        self.assertEqual(top5[-1]['served_by'], 'editor: developer named The Quiet Ward')
        self.assertNotIn('9200006', [r['appid'] for r in top5])

    def test_named_game_failing_c9_is_not_promoted(self):
        res = self.run_score(['9200001'], named=[('9200008', 'Gunline Arena')])
        self.assertEqual([r['appid'] for r in res['served']], ['9200001'])

    def test_tag_search_plan(self):
        plan = comps.plan_tag_searches(ITEMS, TN, TARGET, ['9200001', '9200002', '9200010'])
        self.assertEqual(plan[0], (1721, 1664))            # Horror is inside "Psychological Horror", so it is dropped
        self.assertEqual(plan[1][0], 1721)
        self.assertNotIn(TN[str(plan[1][1])], comps.GENERIC)

    def test_edits(self):
        res = self.run_score(['9200001', '9200003', '9200010'])
        used = comps.apply_edits(res['served'], {'9200003': 'remove', '9200002': 'add'}, ITEMS)
        self.assertEqual([(c['appid'], c['by']) for c in used], [('9200001', 'tag score'), ('9200010', 'tag score'), ('9200002', 'added by you')])

    def test_invented_rarity_table(self):
        self.assertAlmostEqual(self.maximum, 2.079442, places=6)
        self.assertEqual(self.weights[1721], 2.079442)
        self.assertEqual(len(self.weights), 19)


if __name__ == '__main__':
    unittest.main()
