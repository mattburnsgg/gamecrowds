"""Offline tests for Track 131: percent-encoded email filtering, 28-day channel TTL/refresh, and unified suppression."""
import contextlib
import csv
import datetime
import io
import json
import os
from pathlib import Path
import sqlite3
import unittest
from unittest import mock

import helpers
import world
from gamecrowds import (
    cli,
    config,
    dossier_service,
    dossier_sources,
    dossier_store,
    mcp_server,
    service,
    youtube,
)

URL = 'https://store.steampowered.com/app/9100001/Lantern_Hollow/'


class PercentEncodedEmailFilterTests(helpers.StandinCase):
    def test_youtube_extract_public_contact_rejects_percent_encoded_emails(self):
        cases = (
            'https://linktr.ee/creator%40example.com',
            'https://linktr.ee/creator%2540example.com',
            'https://linktr.ee/creator%252540example.com',
            'https://example.com/contact?email=user%40example.com',
            'https://example.com/contact?email=user%2540example.com',
            'https://example.com/contact/team%40studio.dev',
            'https://user%40evil.com/contact',
            'https://linktr.ee/name%40domain',
        )
        for bad_url in cases:
            with self.subTest(bad_url=bad_url):
                self.assertEqual(
                    youtube.extract_public_contact('@GoodCreator', f'Reach me: {bad_url}'),
                    'https://www.youtube.com/@GoodCreator/about',
                )
                self.assertIsNone(youtube.extract_public_contact('', f'Reach me: {bad_url}'))

    def test_youtube_allows_valid_handles_and_social_hubs(self):
        self.assertEqual(
            youtube.extract_public_contact('@NightOwlPlays', ''),
            'https://www.youtube.com/@NightOwlPlays/about',
        )
        self.assertEqual(
            youtube.extract_public_contact('@creator.gg', ''),
            'https://www.youtube.com/@creator.gg/about',
        )
        self.assertEqual(
            youtube.extract_public_contact('@NightOwlPlays', 'Links: https://linktr.ee/nightowlplays'),
            'https://linktr.ee/nightowlplays',
        )
        self.assertFalse(youtube.url_hides_email('https://www.youtube.com/@creator/about'))
        self.assertFalse(youtube.url_hides_email('https://www.youtube.com/@creator.gg/about'))
        self.assertTrue(youtube.url_hides_email('https://www.youtube.com/@user%40evil.com/about'))

    def test_twitch_bio_rejects_percent_encoded_emails_and_keeps_valid_urls(self):
        for bad_url in (
            'https://linktr.ee/streamer%40example.com',
            'https://linktr.ee/streamer%2540example.com',
            'https://example.com/business?mail=bob%40studio.dev',
            'https://example.com/press/bob%2540studio.dev',
        ):
            with self.subTest(bad_url=bad_url):
                bio = dossier_sources.scan_twitch_bio(f'Contact: {bad_url}')
                self.assertIsNone(bio['public_contact_url'])

        bad_yt = dossier_sources.scan_twitch_bio(
            'https://www.youtube.com/@foo%40evil.com/about https://www.youtube.com/@good?e=a%2540b.com'
        )
        self.assertIsNone(bad_yt['youtube_about_url'])

        good = dossier_sources.scan_twitch_bio(
            'YT: https://www.youtube.com/@creator.gg/about Hub: https://linktr.ee/streamer_ok'
        )
        self.assertEqual(good['youtube_about_url'], 'https://www.youtube.com/@creator.gg/about')
        self.assertEqual(good['public_contact_url'], 'https://linktr.ee/streamer_ok')

    def test_leads_table_and_csv_strip_stored_percent_encoded_contact_urls(self):
        service.leads(self.store, URL, comp_ids=['9200001', '9200002', '9200010'])
        fresh = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        self.store.put_channels([
            {
                'channel_id': world.C['aaaa'],
                'handle': '@NightOwlPlays',
                'subscriber_count': 42000,
                'channel_avg_views': 12000,
                'public_contact_url': 'https://linktr.ee/nightowl%40example.com',
                'has_public_email': True,
                'fetched_at': fresh,
            },
            {
                'channel_id': world.C['bbbb'],
                'handle': '@GrimGamer',
                'subscriber_count': 15000,
                'channel_avg_views': 9000,
                'public_contact_url': 'https://beacons.ai/grim%2540example.com',
                'has_public_email': False,
                'fetched_at': fresh,
            },
            {
                'channel_id': world.C['eeee'],
                'handle': '@MixedBag',
                'subscriber_count': 8500,
                'channel_avg_views': 3000,
                'public_contact_url': 'https://www.youtube.com/@MixedBag/about',
                'has_public_email': False,
                'fetched_at': fresh,
            },
        ])
        table = service.leads_table(self.store, '9100001')
        by_creator = {lead['creator']: lead for lead in table['leads']}
        self.assertIsNone(by_creator['Night Owl Plays']['public_contact_url'])
        self.assertIsNone(by_creator['Grim Gamer']['public_contact_url'])
        self.assertEqual(by_creator['Mixed Bag']['public_contact_url'], 'https://www.youtube.com/@MixedBag/about')

        exported = service.export(self.store, URL, 'leads', os.path.join(self.home, 'leads-sanitized.csv'))
        with open(exported['path'], encoding='utf-8-sig', newline='') as fh:
            rows = {row['creator']: row for row in csv.DictReader(fh)}
        self.assertEqual(rows['Night Owl Plays']['public_contact_url'], '')
        self.assertEqual(rows['Grim Gamer']['public_contact_url'], '')
        self.assertEqual(rows['Mixed Bag']['public_contact_url'], 'https://www.youtube.com/@MixedBag/about')

    def test_malformed_port_urls_skipped_without_value_error(self):
        for bad_url in (
            'https://example.com:invalid/contact',
            'https://example.com:99999/contact',
        ):
            with self.subTest(bad_url=bad_url):
                self.assertIsNone(youtube.sanitize_public_contact_url(bad_url))
                self.assertEqual(
                    youtube.extract_public_contact('@GoodCreator', f'Contact: {bad_url}'),
                    'https://www.youtube.com/@GoodCreator/about',
                )
                self.assertEqual(
                    youtube.extract_public_contact('', f'Bad: {bad_url} Good: https://linktr.ee/good_creator'),
                    'https://linktr.ee/good_creator',
                )
                bio = dossier_sources.scan_twitch_bio(f'Bad: {bad_url} Good: https://linktr.ee/good_streamer')
                self.assertEqual(bio['public_contact_url'], 'https://linktr.ee/good_streamer')
                self.assertIsNone(dossier_sources.scan_twitch_bio(f'Only bad: {bad_url}')['public_contact_url'])

        self.assertEqual(
            dossier_sources._valid_clip_url('https://clips.twitch.tv:invalid/ClipOne', 'ClipOne'),
            'https://clips.twitch.tv/ClipOne',
        )
        self.assertEqual(
            dossier_sources._valid_clip_url('https://clips.twitch.tv:8443/ClipOne', 'ClipOne'),
            'https://clips.twitch.tv/ClipOne',
        )

    def test_four_layer_encoding_rejected_and_google_forms_parity(self):
        four_layer_cases = (
            'https://linktr.ee/creator%25252540example.com',
            'https://example.com/contact?email=user%25252540example.com',
            'https://linktr.ee/creator%25252520name',
        )
        for bad_url in four_layer_cases:
            with self.subTest(bad_url=bad_url):
                self.assertTrue(youtube.url_hides_email(bad_url))
                self.assertIsNone(youtube.sanitize_public_contact_url(bad_url))
                self.assertEqual(
                    youtube.extract_public_contact('@GoodCreator', f'Reach me: {bad_url}'),
                    'https://www.youtube.com/@GoodCreator/about',
                )
                self.assertIsNone(youtube.extract_public_contact('', f'Reach me: {bad_url}'))
                self.assertIsNone(dossier_sources.scan_twitch_bio(f'Contact: {bad_url}')['public_contact_url'])

        self.assertTrue(youtube.url_hides_email('https://www.youtube.com/@good?e=a%25252540b.com'))
        self.assertIsNone(
            dossier_sources.scan_twitch_bio('https://www.youtube.com/@good?e=a%25252540b.com')['youtube_about_url']
        )

        allowed_forms = (
            (
                'https://docs.google.com/forms/d/e/1FAIpQLScExample/viewform?usp=sf_link#top',
                'https://docs.google.com/forms/d/e/1FAIpQLScExample/viewform',
            ),
            (
                'https://docs.google.com/forms/u/0/d/1FAIpQLScExample/prefill?entry=1',
                'https://docs.google.com/forms/u/0/d/1FAIpQLScExample/prefill',
            ),
            (
                'https://docs.google.com/forms/d/1FAIpQLScExample',
                'https://docs.google.com/forms/d/1FAIpQLScExample',
            ),
            (
                'https://forms.gle/abc123?usp=sf_link#frag',
                'https://forms.gle/abc123',
            ),
        )
        for raw_form, expected in allowed_forms:
            with self.subTest(raw_form=raw_form):
                self.assertEqual(youtube.sanitize_public_contact_url(raw_form), expected)
                self.assertEqual(youtube.extract_public_contact('@GoodCreator', f'Submit: {raw_form}'), expected)
                self.assertEqual(dossier_sources.scan_twitch_bio(f'Submit: {raw_form}')['public_contact_url'], expected)

        disallowed_forms = (
            'https://docs.google.com/forms/create',
            'https://docs.google.com/forms//',
            'https://docs.google.com/forms/document/d/12345678',
            'https://docs.google.com/document/d/12345678/contact',
            'https://docs.google.com/forms/d/e/1FAIpQLScExample/edit',
            'https://forms.gle/a/b',
            'https://forms.gle/contact/sub',
            'https://forms.gle/',
        )
        for bad_form in disallowed_forms:
            with self.subTest(bad_form=bad_form):
                self.assertIsNone(youtube.sanitize_public_contact_url(bad_form))
                self.assertIsNone(youtube.extract_public_contact('', f'Submit: {bad_form}'))
                self.assertIsNone(dossier_sources.scan_twitch_bio(f'Submit: {bad_form}')['public_contact_url'])


class ChannelTTLExpiryAndRefreshTests(helpers.StandinCase):
    def test_expired_channel_metadata_withheld_from_leads_and_csv_while_videos_and_decisions_stay(self):
        service.track(self.store, URL)
        service.decide(self.store, URL, 'vidLH00001', 'confirmed', 'full release', 'first look', 'en', 'keep decision')
        service.leads(self.store, URL, comp_ids=['9200001', '9200002'])

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        expired_ts = (now_utc - datetime.timedelta(days=29)).strftime('%Y-%m-%dT%H:%M:%SZ')
        valid_ts = (now_utc - datetime.timedelta(days=27)).strftime('%Y-%m-%dT%H:%M:%SZ')
        self.store.db.execute('UPDATE channels SET fetched_at = ? WHERE channel_id = ?', (expired_ts, world.C['aaaa']))
        self.store.db.execute('UPDATE channels SET fetched_at = ? WHERE channel_id = ?', (valid_ts, world.C['bbbb']))
        self.store.db.commit()

        leads = {lead['creator']: lead for lead in service.leads_table(self.store, '9100001')['leads']}
        expired_lead = leads['Night Owl Plays']
        self.assertIsNone(expired_lead['handle'])
        self.assertIsNone(expired_lead['subscriber_count'])
        self.assertIsNone(expired_lead['channel_avg_views'])
        self.assertIsNone(expired_lead['public_contact_url'])
        self.assertFalse(expired_lead['has_public_email'])
        self.assertEqual(expired_lead['comps_covered'], ['Cellar Door', 'The Quiet Ward'])
        self.assertTrue(expired_lead['proofs'])

        valid_lead = leads['Grim Gamer']
        self.assertEqual(valid_lead['handle'], '@GrimGamer')
        self.assertEqual(valid_lead['subscriber_count'], 15000)
        self.assertEqual(valid_lead['public_contact_url'], 'https://linktr.ee/grimgamer')

        exported = service.export(self.store, URL, 'leads', os.path.join(self.home, 'ttl-leads.csv'))
        with open(exported['path'], encoding='utf-8-sig', newline='') as fh:
            rows = {row['creator']: row for row in csv.DictReader(fh)}
        self.assertEqual(rows['Night Owl Plays']['handle'], '')
        self.assertEqual(rows['Night Owl Plays']['subscriber_count'], '')
        self.assertEqual(rows['Night Owl Plays']['channel_avg_views'], '')
        self.assertEqual(rows['Night Owl Plays']['public_contact_url'], '')
        self.assertEqual(rows['Night Owl Plays']['has_public_email'], 'no')
        self.assertEqual(rows['Grim Gamer']['handle'], "'@GrimGamer")

        confirmed = service.list_coverage(self.store, URL, ('confirmed',))['videos']
        self.assertEqual([v['video_id'] for v in confirmed], ['vidLH00001'])
        self.assertEqual(confirmed[0]['note'], 'keep decision')

    def test_stale_channels_detected_when_videos_are_current_and_refreshed_within_budget(self):
        service.track(self.store, URL)
        service.leads(self.store, URL, comp_ids=['9200001', '9200002'])
        stale_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=29)).strftime('%Y-%m-%dT%H:%M:%SZ')
        self.store.db.execute('UPDATE channels SET fetched_at = ?', (stale_ts,))
        self.store.db.commit()

        st = service.status(self.store)
        self.assertEqual(st['videos_due_refresh'], 0)
        self.assertEqual(st['channels_due_refresh'], 2)
        self.assertEqual(st['oldest_fetch'], stale_ts)
        self.assertIn('2 stored channels were fetched over 23 days ago', st['advice'])
        self.assertIn('run gamecrowds refresh', service.list_coverage(self.store, URL)['refresh_due'])
        self.assertIn('run gamecrowds refresh', service.leads_table(self.store, '9100001')['refresh_due'])

        self.srv.requests.clear()
        with self.assertRaises(youtube.YouTubeError):
            service.refresh(self.store, budget=1)
        self.assertEqual(self.youtube_requests(), [])

        refreshed = service.refresh(self.store)
        self.assertIsNone(refreshed['error'])
        self.assertEqual(refreshed['videos_reread'], 14)
        self.assertEqual(refreshed['channels_reread'], 2)
        self.assertEqual((refreshed['searches_spent'], refreshed['units_spent']), (0, 2))
        self.assertEqual(service.status(self.store)['channels_due_refresh'], 0)
        self.assertEqual(service.status(self.store)['advice'], 'Stored data is current.')
        self.assertIsNone(service.list_coverage(self.store, URL)['refresh_due'])

        leads = {lead['creator']: lead for lead in service.leads_table(self.store, '9100001')['leads']}
        self.assertEqual(leads['Night Owl Plays']['handle'], '@NightOwlPlays')
        self.assertTrue(leads['Night Owl Plays']['has_public_email'])

    def test_refresh_batches_over_50_stale_channels(self):
        stale_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=25)).strftime('%Y-%m-%dT%H:%M:%SZ')
        extra_ids = ['UCbatch%04d' % i for i in range(55)]
        extra_channels = {
            cid: world.channel(cid, f'Creator {i}', f'@Creator{i}', 1000 + i, 50000, 10, '')
            for i, cid in enumerate(extra_ids)
        }
        world.CHANNELS.update(extra_channels)
        try:
            self.store.put_channels([
                {
                    'channel_id': cid,
                    'handle': f'@Creator{i}',
                    'subscriber_count': 1000 + i,
                    'channel_avg_views': 5000,
                    'public_contact_url': None,
                    'has_public_email': False,
                    'fetched_at': stale_ts,
                }
                for i, cid in enumerate(extra_ids)
            ])
            self.srv.requests.clear()
            refreshed = service.refresh(self.store)
        finally:
            for cid in extra_ids:
                world.CHANNELS.pop(cid, None)
        self.assertEqual(refreshed['channels_reread'], 55)
        self.assertEqual(refreshed['units_spent'], 2)
        channel_calls = [q for p, q in self.youtube_requests() if p.endswith('/channels')]
        self.assertEqual(len(channel_calls), 2)
        self.assertEqual(service.status(self.store)['channels_due_refresh'], 0)

    def test_deleted_stale_channel_tombstone_prevents_repeated_refresh_spend(self):
        stale_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=29)).strftime('%Y-%m-%dT%H:%M:%SZ')
        dead_cid = 'UCdead0001'
        self.store.put_channels([
            {
                'channel_id': dead_cid,
                'handle': '@DeadChannel',
                'subscriber_count': 12000,
                'channel_avg_views': 5000,
                'public_contact_url': 'https://linktr.ee/deadchannel',
                'has_public_email': True,
                'fetched_at': stale_ts,
            },
        ])
        self.assertEqual(len(self.store.stale_channels(config.REFRESH_AFTER_DAYS)), 1)
        self.assertEqual(service.status(self.store)['channels_due_refresh'], 1)

        self.srv.requests.clear()
        first = service.refresh(self.store)
        self.assertIsNone(first['error'])
        self.assertEqual(first['channels_reread'], 1)
        self.assertEqual((first['searches_spent'], first['units_spent']), (0, 1))
        self.assertEqual(self.store.stale_channels(config.REFRESH_AFTER_DAYS), [])
        self.assertEqual(service.status(self.store)['channels_due_refresh'], 0)

        stored = self.store.channels([dead_cid])[dead_cid]
        self.assertIsNone(stored['handle'])
        self.assertIsNone(stored['subscriber_count'])
        self.assertIsNone(stored['channel_avg_views'])
        self.assertIsNone(stored['public_contact_url'])
        self.assertFalse(stored['has_public_email'])
        self.assertNotEqual(stored['fetched_at'], stale_ts)

        self.srv.requests.clear()
        second = service.refresh(self.store)
        self.assertIsNone(second['error'])
        self.assertEqual(second['channels_reread'], 0)
        self.assertEqual((second['searches_spent'], second['units_spent']), (0, 0))
        self.assertEqual(self.youtube_requests(), [])

    def test_leads_table_and_csv_handle_tombstoned_deleted_channel(self):
        service.leads(self.store, URL, comp_ids=['9200010'])
        stale_ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=29)).strftime('%Y-%m-%dT%H:%M:%SZ')
        self.store.db.execute('UPDATE channels SET fetched_at = ? WHERE channel_id = ?', (stale_ts, world.C['eeee']))
        self.store.db.commit()

        gone = world.CHANNELS.pop(world.C['eeee'])
        try:
            refreshed = service.refresh(self.store)
        finally:
            world.CHANNELS[world.C['eeee']] = gone
        self.assertIsNone(refreshed['error'])
        self.assertEqual(self.store.stale_channels(config.REFRESH_AFTER_DAYS), [])

        leads = service.leads_table(self.store, '9100001')['leads']
        self.assertEqual(len(leads), 1)
        lead = leads[0]
        self.assertEqual(lead['creator'], 'Mixed Bag')
        self.assertIsNone(lead['handle'])
        self.assertIsNone(lead['subscriber_count'])
        self.assertIsNone(lead['channel_avg_views'])
        self.assertIsNone(lead['public_contact_url'])
        self.assertFalse(lead['has_public_email'])

        exported = service.export(self.store, URL, 'leads', os.path.join(self.home, 'tombstone-leads.csv'))
        with open(exported['path'], encoding='utf-8-sig', newline='') as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['handle'], '')
        self.assertEqual(rows[0]['public_contact_url'], '')
        self.assertEqual(rows[0]['has_public_email'], 'no')


class UnifiedSuppressionTests(helpers.StandinCase):
    def test_missing_dossier_db_never_fails_or_creates_file(self):
        service.track(self.store, URL)
        service.leads(self.store, URL, comp_ids=['9200001'])
        dossier_path = Path(self.home) / dossier_store.NAME
        self.assertFalse(dossier_path.exists())
        self.assertTrue(service.leads_table(self.store, '9100001')['leads'])
        self.assertTrue(service.list_coverage(self.store, URL)['videos'])
        self.assertFalse(dossier_path.exists())

    def test_suppress_dossier_excludes_channel_and_video_across_leads_coverage_and_csv(self):
        extra_vid_comp = 'vidSUPP0001'
        extra_vid_cov = 'vidSUPP0002'
        before_cd_search = world.SEARCH['"Cellar Door"']
        before_lh_search = world.SEARCH['"Lantern Hollow"']
        world.VIDEOS[extra_vid_comp] = world.video(
            extra_vid_comp, 'Cellar Door full run', world.C['bbbb'], 'Grim Gamer', '2026-06-20T12:00:00Z',
            'https://store.steampowered.com/app/9200001/',
        )
        world.VIDEOS[extra_vid_cov] = world.video(
            extra_vid_cov, 'Lantern Hollow showcase', world.C['bbbb'], 'Grim Gamer', '2026-10-08T12:00:00Z',
            'https://store.steampowered.com/app/9100001/',
        )
        world.SEARCH['"Cellar Door"'] = [before_cd_search[0] + [extra_vid_comp]]
        world.SEARCH['"Lantern Hollow"'] = [before_lh_search[0], before_lh_search[1] + [extra_vid_cov]]
        try:
            service.track(self.store, URL, pages=2)
            service.decide(self.store, URL, 'vidLH00001', 'confirmed', 'full release', 'first look', 'en')
            service.decide(self.store, URL, extra_vid_cov, 'confirmed', 'full release', 'full playthrough', 'en')
            service.leads(self.store, URL, comp_ids=['9200001', '9200002', '9200010'])
        finally:
            world.SEARCH['"Cellar Door"'] = before_cd_search
            world.SEARCH['"Lantern Hollow"'] = before_lh_search
            world.VIDEOS.pop(extra_vid_comp, None)
            world.VIDEOS.pop(extra_vid_cov, None)

        run = dossier_service.prepare('9100001', ['9200001', '9200002', '9200010'], home=self.home, now='2026-12-06T10:00:00Z')
        with mock.patch.dict(os.environ, {'GAMECROWDS_DOSSIER_REVIEW_LINKS': '1', 'GAMECROWDS_DOSSIER_YOUTUBE': '1'}):
            dossier_service.capture_manual(
                run, 'identity', f'https://www.youtube.com/channel/{world.C["aaaa"]}',
                app_id='9100001', subject=f'youtube:{world.C["aaaa"]}', title='Night Owl Plays',
                home=self.home, now='2026-12-06T10:01:00Z',
            )
            dossier_service.capture_manual(
                run, 'youtube_video', f'https://www.youtube.com/watch?v={extra_vid_comp}',
                app_id='9200001', source='youtube', subject=f'youtube:{world.C["bbbb"]}',
                published='2026-06-20T12:00:00Z', home=self.home, now='2026-12-06T10:01:00Z',
            )
            dossier_service.capture_manual(
                run, 'youtube_video', f'https://www.youtube.com/watch?v={extra_vid_cov}',
                app_id='9100001', source='youtube', subject=f'youtube:{world.C["bbbb"]}',
                published='2026-10-08T12:00:00Z', home=self.home, now='2026-12-06T10:01:00Z',
            )

        # Suppress Night Owl Plays by youtube:<channel_id> and Grim Gamer's videos by ID and URL.
        dossier_service.suppress('owner', f'youtube:{world.C["aaaa"]}', home=self.home)
        dossier_service.suppress('youtube', extra_vid_comp, home=self.home)
        dossier_service.suppress('youtube', extra_vid_cov, home=self.home)
        with dossier_store.connect(self.home, write=True) as db:
            dossier_store.suppress(db, 'youtube', 'https://www.youtube.com/watch?v=vidQW00002')
            dossier_store.suppress(db, 'youtube', 'https://www.youtube.com/watch?v=vidLH00002')

        leads = service.leads_table(self.store, '9100001')['leads']
        self.assertEqual([lead['creator'] for lead in leads], ['Mixed Bag'])

        cov_all = service.list_coverage(self.store, URL)['videos']
        cov_confirmed = service.list_coverage(self.store, URL, ('confirmed',))['videos']
        self.assertEqual(cov_confirmed, [])
        self.assertNotIn(world.C['aaaa'], [v['channel_url'].rsplit('/', 1)[-1] for v in cov_all])
        for vid in ('vidLH00001', 'vidLH00002', 'vidLH00010', extra_vid_cov):
            self.assertNotIn(vid, [v['video_id'] for v in cov_all])

        leads_csv = service.export(self.store, URL, 'leads', os.path.join(self.home, 'suppressed-leads.csv'))
        with open(leads_csv['path'], encoding='utf-8-sig', newline='') as fh:
            lead_rows = list(csv.DictReader(fh))
        self.assertEqual([r['creator'] for r in lead_rows], ['Mixed Bag'])

        cov_csv = service.export(self.store, URL, 'coverage', os.path.join(self.home, 'suppressed-cov.csv'))
        with open(cov_csv['path'], encoding='utf-8-sig', newline='') as fh:
            cov_rows = list(csv.DictReader(fh))
        exported_urls = {r['video_url'] for r in cov_rows}
        for vid in ('vidLH00001', 'vidLH00002', 'vidLH00010', extra_vid_cov):
            self.assertNotIn(f'https://www.youtube.com/watch?v={vid}', exported_urls)

    def test_existing_dossier_db_lock_or_corruption_fails_closed(self):
        service.track(self.store, URL)
        service.leads(self.store, URL, comp_ids=['9200001'])
        run = dossier_service.prepare('9100001', ['9200001', '9200002', '9200010'], home=self.home, now='2026-12-06T10:00:00Z')
        with mock.patch.dict(os.environ, {'GAMECROWDS_DOSSIER_REVIEW_LINKS': '1'}):
            dossier_service.capture_manual(
                run, 'identity', f'https://www.youtube.com/channel/{world.C["aaaa"]}',
                app_id='9100001', subject=f'youtube:{world.C["aaaa"]}', title='Night Owl Plays',
                home=self.home, now='2026-12-06T10:01:00Z',
            )
        dossier_service.suppress('owner', f'youtube:{world.C["aaaa"]}', home=self.home)
        dossier_path = Path(self.home) / dossier_store.NAME
        self.assertTrue(dossier_path.exists())

        with mock.patch.object(service.time, 'sleep') as sleep_mock, mock.patch.object(
            dossier_store, 'suppressed', side_effect=sqlite3.OperationalError('database is locked')
        ) as sup_mock:
            with self.assertRaises(service.SuppressionReadError) as ctx:
                service._suppressed_youtube(self.store)
            self.assertIsInstance(ctx.exception, RuntimeError)
            self.assertIn('dossiers-v1.sqlite3', str(ctx.exception))
            self.assertEqual(sup_mock.call_count, service.SUPPRESSION_READ_ATTEMPTS)
            self.assertEqual(sleep_mock.call_count, service.SUPPRESSION_READ_ATTEMPTS - 1)

            with self.assertRaises(service.SuppressionReadError):
                service.leads_table(self.store, '9100001')
            with self.assertRaises(service.SuppressionReadError):
                service.list_coverage(self.store, URL)

        with mock.patch.object(service.time, 'sleep') as sleep_mock, mock.patch.object(
            dossier_store, 'connect', side_effect=sqlite3.OperationalError('database is locked')
        ) as conn_mock:
            with self.assertRaises(service.SuppressionReadError):
                service._suppressed_youtube(self.store)
            self.assertEqual(conn_mock.call_count, service.SUPPRESSION_READ_ATTEMPTS)
            self.assertEqual(sleep_mock.call_count, service.SUPPRESSION_READ_ATTEMPTS - 1)

        with mock.patch.object(service.time, 'sleep') as sleep_mock, mock.patch.object(
            dossier_store,
            'suppressed',
            side_effect=[
                sqlite3.OperationalError('database is locked'),
                sqlite3.OperationalError('database is locked'),
                {('owner', f'youtube:{world.C["aaaa"]}')},
            ],
        ) as sup_mock:
            channels, videos = service._suppressed_youtube(self.store)
        self.assertEqual(channels, {world.C['aaaa']})
        self.assertEqual(videos, set())
        self.assertEqual(sup_mock.call_count, 3)
        self.assertEqual(sleep_mock.call_count, 2)

        dossier_path.write_bytes(b'corrupted sqlite payload')
        with self.assertRaises(service.SuppressionReadError):
            service._suppressed_youtube(self.store)


class QuotaMathAndDocsParityTests(unittest.TestCase):
    def test_quota_math_text_across_mcp_cli_and_skill(self):
        tools = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})['result']['tools']
        self.assertEqual(len(tools), 17)
        find_leads_desc = next(t['description'] for t in tools if t['name'] == 'find_leads')
        self.assertIn('5 searches and up to 5 video-detail read units', find_leads_desc)
        self.assertIn('1 optional channel-detail read unit when channels are uncached', find_leads_desc)

        help_out = io.StringIO()
        with contextlib.redirect_stdout(help_out), self.assertRaises(SystemExit):
            cli.main(['--help'])
        flat_help = ' '.join(help_out.getvalue().split())
        self.assertIn('5 searches and up to 5 video-detail read units', flat_help)
        self.assertIn('1 optional channel-detail read unit when channels are uncached', flat_help)

        root = Path(__file__).resolve().parents[1]
        skill_text = (root / 'integrations' / 'claude-code' / 'skills' / 'find-indie-creators' / 'SKILL.md').read_text(
            encoding='utf-8'
        )
        self.assertIn('5 searches and up to 5 video-detail read units', skill_text)
        self.assertIn('1 optional channel-detail read unit when channels are uncached', skill_text)


if __name__ == '__main__':
    unittest.main()
