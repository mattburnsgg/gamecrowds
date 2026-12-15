"""The step-1 operations against the stand-in: comp finder, coverage tracker, leads, CSV export, reviews,
refresh and status."""
import csv
import re
import unittest

import helpers
from gamecrowds import service, steam
from gamecrowds.store import Store

URL = 'https://store.steampowered.com/app/9100001/Lantern_Hollow/'


class CompFinder(helpers.StandinCase):
    def test_find_comps_from_url(self):
        r = service.find_comps(self.store, URL, candidates=['9200011', '9200012'])
        self.assertEqual(r['game']['app_ids'], ['9100001', '9100002'])
        self.assertEqual(r['label'], 'edit before use')
        self.assertEqual([c['appid'] for c in r['served'][:5]], ['9200001', '9200010', '9200003', '9200004', '9200006'])
        self.assertEqual(r['tag_searches'][0]['tags'], ['Psychological Horror', 'Puzzle'])
        excluded = {c['candidate_appid']: c['status'] for c in r['excluded']}
        self.assertIn('genre guard (C9)', excluded['9200011'])
        self.assertIn('genre guard (C9)', excluded['9200008'])
        self.assertFalse(r['weak_comp_set'])
        # Keyless: no YouTube call, only api.steampowered.com paths on the stand-in.
        self.assertEqual(self.youtube_requests(), [])
        self.assertTrue(all(p.startswith('/steam/') for p, _ in self.srv.requests))

    def test_demo_url_resolves_to_game(self):
        r = service.find_comps(self.store, 'https://store.steampowered.com/app/9100002/')
        self.assertEqual(r['game']['appid'], '9100001')

    def test_edits_are_kept(self):
        service.find_comps(self.store, URL)
        used = service.edit_comps(self.store, URL, add=['9200002'], remove=['9200006'])
        self.assertEqual([c['appid'] for c in used], ['9200001', '9200010', '9200003', '9200004', '9200002'])
        self.assertEqual(used[-1]['by'], 'added by you')
        again = service.find_comps(self.store, URL)
        self.assertEqual([c['appid'] for c in again['comps_in_use']], ['9200001', '9200010', '9200003', '9200004', '9200002'])
        used = service.edit_comps(self.store, URL, reset=['9200006'])
        self.assertIn('9200006', [c['appid'] for c in used])

    def test_not_a_steam_url(self):
        with self.assertRaises(steam.SteamError):
            service.find_comps(self.store, 'https://example.com/game')


class Tracker(helpers.StandinCase):
    def test_track_matches_by_app_id_then_name(self):
        r = service.track(self.store, URL, pages=2)
        self.assertEqual((r['searches_spent'], r['units_spent']), (2, 1))   # two search pages, one videos.list for 10 ids
        self.assertEqual(r['counts'], {'returned': 10, 'candidate': 5, 'filtered': 3, 'skipped': 2})
        allv = {v['video_id']: v for v in service.list_coverage(self.store, URL, ('unconfirmed',))['videos']}
        self.assertEqual(set(allv), {'vidLH00001', 'vidLH00002', 'vidLH00004', 'vidLH00007', 'vidLH00010'})
        self.assertEqual(allv['vidLH00001']['rule'], 'steam link')          # title does not name it; the Steam link does
        self.assertEqual(allv['vidLH00004']['rule'], 'steam link')          # links the demo's app id
        self.assertIn('dated before', allv['vidLH00004']['flag'])
        self.assertIn('developer or publisher', allv['vidLH00007']['flag'])
        filt = {v['video_id']: v for v in service.list_coverage(self.store, URL, ('filtered',))['videos']}
        self.assertEqual(filt['vidLH00003']['rule'], 'C1')                  # sibling "Lantern Hollow Tales"
        self.assertEqual(filt['vidLH00005']['rule'], 'another game')        # links a different Steam app
        self.assertEqual(filt['vidLH00009']['rule'], 'C1')                  # "games like ..."

    def test_confirm_and_reject_survive_a_new_search(self):
        service.track(self.store, URL)
        with self.assertRaises(ValueError):
            service.decide(self.store, URL, 'vidLH00002', 'confirmed', 'full release', 'not a format', 'en')
        service.decide(self.store, URL, 'vidLH00002', 'confirmed', 'full release', 'full playthrough', 'en', 'part 1 of 4')
        service.decide(self.store, URL, 'vidLH00007', 'rejected', note='our own channel')
        service.track(self.store, URL)
        done = {v['video_id']: v for v in service.list_coverage(self.store, URL, ('confirmed', 'rejected'))['videos']}
        self.assertEqual(done['vidLH00002']['status'], 'confirmed')
        self.assertEqual((done['vidLH00002']['stage'], done['vidLH00002']['format'], done['vidLH00002']['language']),
                         ('full release', 'full playthrough', 'en'))
        self.assertEqual(done['vidLH00007']['status'], 'rejected')
        with self.assertRaises(ValueError):
            service.decide(self.store, URL, 'notavideo', 'rejected')


class LeadsAndExport(helpers.StandinCase):
    def test_leads_exclude_developer_and_target_videos(self):
        service.find_comps(self.store, URL)
        service.edit_comps(self.store, URL, add=['9200002'])
        r = service.leads(self.store, URL)
        self.assertEqual(r['label'], 'leads')
        self.assertEqual(r['note'], service.LEADS_NOTE)
        self.assertIn('BENCHMARK.md', r['note'])
        self.assertEqual((r['searches_spent'], r['units_spent']), (6, 4))   # six searches; videos.list where a search returned ids + 1 channels.list hydration
        by = {l['creator']: l for l in r['leads']}
        self.assertEqual(list(by), ['Night Owl Plays', 'Grim Gamer', 'Mixed Bag'])   # most comps first, then newest proof
        self.assertEqual(by['Night Owl Plays']['comps_covered'], ['Cellar Door', 'The Quiet Ward'])
        self.assertNotIn('Basement Works', by)                     # Cellar Door's developer channel (C6, rule E)
        self.assertNotIn('Early Access Eric', by)                  # its only video names the target
        self.assertEqual(r['filtered_videos'], 2)

    def test_leads_with_given_comps(self):
        r = service.leads(self.store, URL, comp_ids=['9200010'])
        self.assertEqual([l['creator'] for l in r['leads']], ['Mixed Bag'])
        self.assertEqual((r['searches_spent'], r['units_spent']), (1, 2))

    def test_export_leads_csv(self):
        service.leads(self.store, URL, comp_ids=['9200001', '9200002'])
        out = service.export(self.store, URL, 'leads', self.home + '/leads.csv')
        with open(out['path'], encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
            f.seek(0)
            text = f.read()
        self.assertEqual(out['rows'], 2)
        self.assertEqual(list(rows[0]), service.LEAD_COLUMNS)
        self.assertEqual(rows[0]['creator'], 'Night Owl Plays')
        self.assertEqual(rows[0]['status'], 'lead')
        self.assertTrue(rows[0]['fetched_at'].endswith('Z'))
        self.assertIsNone(re.search(r'[\w.+-]+@[\w-]+\.\w+', text))

    def test_export_coverage_csv_escapes_formulas(self):
        service.track(self.store, URL)
        self.store.db.execute("UPDATE videos SET title = '=HYPERLINK(\"x\")' WHERE video_id = 'vidLH00002'")
        self.store.db.commit()
        out = service.export(self.store, URL, 'coverage', self.home + '/cov.csv')
        with open(out['path'], encoding='utf-8-sig', newline='') as f:
            rows = {r['video_url']: r for r in csv.DictReader(f)}
        self.assertEqual(rows['https://www.youtube.com/watch?v=vidLH00002']['title'], "'=HYPERLINK(\"x\")")
        self.assertEqual(out['columns'], service.COVERAGE_COLUMNS)


class ReviewsRefreshStatus(helpers.StandinCase):
    def test_reviews_drop_authors_and_mask_emails(self):
        r = service.reviews('9200001', 10)
        self.assertEqual(len(r['reviews']), 2)
        self.assertNotIn('author', r['reviews'][0])
        self.assertIn('[email removed]', r['reviews'][1]['review'])
        self.assertIn('GameCrowds makes no AI call', r['note'])

    def test_refresh_rereads_every_stored_video(self):
        service.track(self.store, URL)
        self.store.db.execute("UPDATE videos SET fetched_at = '2026-01-01T00:00:00Z'")
        self.store.db.commit()
        st = service.status(self.store)
        # 9 stored; vidLH00008 was never returned, so it keeps its last-known values and is not due (R-OSS-5).
        self.assertEqual(st['videos_due_refresh'], 8)
        self.assertIn('run gamecrowds refresh', service.list_coverage(self.store, URL)['refresh_due'])
        r = service.refresh(self.store)
        self.assertEqual(r['videos_reread'], 9)
        self.assertEqual((r['searches_spent'], r['units_spent']), (0, 1))
        self.assertEqual(r['not_returned'], ['vidLH00008'])
        self.assertEqual(service.status(self.store)['videos_due_refresh'], 0)
        self.assertIsNone(service.list_coverage(self.store, URL)['refresh_due'])

    def test_status_without_key(self):
        import os
        os.environ.pop('GAMECROWDS_YOUTUBE_API_KEY')
        self.assertFalse(service.status(self.store)['key_set'])


if __name__ == '__main__':
    unittest.main()
