"""The gamecrowds command-line tool. Run `gamecrowds --help`."""
import argparse
import json
import sqlite3
import sys

from . import __version__, bluesky, dataforseo, dossier_service, idf, service, steam, youtube, youtube_rss
from .store import Store


def _print_json(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def _show_comps(r):
    g = r['game']
    print('Comps for %s (app %s). %s' % (g['name'], g['appid'], r['note']))
    if r.get('scoring_note'):
        print(r['scoring_note'])
    print('Key tags: %s' % ', '.join(r['key_tags']))
    if r['weak_comp_set']:
        print('Few close matches for this game: add games you know with --named or --candidates.')
    print()
    print('  #  app id    score   name  [how it was picked]')
    for c in r['served'][:10]:
        mark = '*' if c['served_rank'] <= 5 else ' '
        print('%s%2d  %-8s  %s  %s  [%s]' % (mark, c['served_rank'], c['appid'], c['score'], c['name'], c['served_by']))
    print()
    print('* = the 5 comps used for leads. In use now, after your edits:')
    for c in r['comps_in_use']:
        print('   %s  %s  (%s)' % (c['appid'], c['name'], c['by']))
    print()
    print('Add games from Steam\'s own list with --candidates: %s' % r['more_like_this'])
    print('Edit the comps in use: gamecrowds edit-comps %s --add <app id> --remove <app id>' % g['appid'])


def _show_coverage(r):
    vids = r['videos']
    if not vids:
        print('No videos in this view.')
        return
    for v in vids:
        print('%s  %s  %s' % ((v['published_at'] or '')[:10], v['status'], v['url']))
        print('    %s | %s' % (v['title'], v['channel']))
        print('    matched on: %s (%s)' % (v['matched_on'], v['detail']))
        if v['flag']:
            print('    check: %s' % v['flag'])
        if v['status'] == 'confirmed':
            print('    yours: %s, %s, %s' % (v['stage'], v['format'], v['language']))
    print()
    print(r['note'])
    if r.get('refresh_due'):
        print('Note: ' + r['refresh_due'])


def _show_leads(r):
    print('Creators who covered your comps.')
    print(r['note'])
    name = {c['appid']: c['name'] for c in r['comps']}
    resumed = set(r.get('comps_resumed') or ())
    searched = r.get('comps_searched', list(name))
    print('Comps searched: %s' % (', '.join(name.get(a, a) + (' (found by an earlier search, read now)' if a in resumed else '')
                                            for a in searched) or 'none'))
    if r.get('comp_stopped'):
        print('Stopped at: %s' % name.get(r['comp_stopped'], r['comp_stopped']))
    if r.get('comps_not_reached'):
        print('Not reached: %s' % ', '.join(name.get(a, a) for a in r['comps_not_reached']))
    print()
    if r.get('refresh_due'):
        print('Note: ' + r['refresh_due'])
    if not r['leads']:
        print('No leads found.')
    for l in r['leads']:
        print('%s  %s' % (l['creator'], l['channel_url']))
        print('    covered: %s. Latest video %s' % (', '.join(l['comps_covered']), l['latest_proof_date']))
        for p in l['proofs'][:3]:
            print('    %s  %s  %s' % (p['published_at'][:10], p['url'], p['title']))
            print('        matched on: %s' % p['matched_on'])


def build_parser():
    p = argparse.ArgumentParser(prog='gamecrowds', description='Find games like yours on Steam, track YouTube videos of your own game, '
                                'and list the creators who covered games like yours. Runs on your computer with your own free YouTube key.')
    p.add_argument('--version', action='version', version='gamecrowds ' + __version__)
    p.add_argument('--json', action='store_true', help='print JSON instead of text')
    sub = p.add_subparsers(dest='cmd', required=True)

    s = sub.add_parser('idf-build', help='build local tag weights from your own JSON corpus')
    s.add_argument('corpus', metavar='CORPUS_JSON')
    s.add_argument('output', metavar='OUTPUT_TSV')
    s = sub.add_parser('comps', help='suggest comps from shared Steam tags (set GAMECROWDS_IDF_PATH for weighted scoring)')
    s.add_argument('steam_url')
    s.add_argument('--candidates', nargs='*', default=[], help='extra app IDs or URLs to consider, such as the games in Steam\'s More Like This row')
    s.add_argument('--named', nargs='*', default=[], help='app IDs of games you compare your game to. The best match moves into the top 5')

    s = sub.add_parser('edit-comps', help='add or remove comps used for leads')
    s.add_argument('steam_url')
    s.add_argument('--add', nargs='*', default=[])
    s.add_argument('--remove', nargs='*', default=[])
    s.add_argument('--reset', nargs='*', default=[], help='undo your edit for these app IDs')

    s = sub.add_parser('track', help='search YouTube for videos of your game (1 search and 1 unit a page)')
    s.add_argument('steam_url')
    s.add_argument('--pages', type=int, default=1, help='search pages of 50 videos (default 1)')
    s.add_argument('--budget', type=int, help='most units this command may spend (default: 1 per page). Searches are counted apart, 1 per page')
    s.add_argument('--order', choices=['date', 'relevance'], default='date')

    s = sub.add_parser('coverage', help='list the tracker\'s videos for your game')
    s.add_argument('steam_url')
    s.add_argument('--status', choices=['unconfirmed', 'confirmed', 'rejected', 'filtered', 'all'], default='unconfirmed')

    s = sub.add_parser('confirm', help='confirm a video is coverage of your game, with your labels')
    s.add_argument('steam_url')
    s.add_argument('video_id', help="the video's YouTube link, or its id (the part after v= in the link)")
    s.add_argument('--stage', required=True, choices=service.STAGES)
    s.add_argument('--format', required=True, choices=service.FORMATS)
    s.add_argument('--language', required=True, help='language of the video, for example en')
    s.add_argument('--note')

    s = sub.add_parser('reject', help='mark a video as not coverage of your game')
    s.add_argument('steam_url')
    s.add_argument('video_id', help="the video's YouTube link, or its id (the part after v= in the link)")
    s.add_argument('--note')

    s = sub.add_parser('leads', help='creators who covered your comps, a starting list to check before you pitch '
                                     '(for five comps, 5 searches and up to 5 video-detail read units, plus 1 optional '
                                     'channel-detail read unit when channels are uncached)')
    s.add_argument('steam_url')
    s.add_argument('--comps', nargs='*', help='app IDs to search instead of the saved comps')
    s.add_argument('--budget', type=int, help='maximum units to spend, capping optional channel-detail enrichment')

    s = sub.add_parser('export', help='write a leads or coverage CSV, or export a local game report')
    s.add_argument('steam_url', metavar='GAME_OR_RUN', help='Steam URL or app ID for leads and coverage, run ID for a local report')
    s.add_argument('kind', choices=['leads', 'coverage', 'dossier'])
    s.add_argument('--out', help='where to save the file. Leads and coverage CSVs go to the exports folder by default. A local report prints to the terminal unless you set a path')
    s.add_argument('--force', action='store_true', help='overwrite an existing output file when using --out')
    s.add_argument('--format', choices=['json', 'csv', 'markdown'])
    s.add_argument('--as-of', help='report view time as YYYY-MM-DDTHH:MM:SSZ, current permissions still apply')

    s = sub.add_parser('doctor', help='check local report setup and estimated request limits without calling providers')
    s.add_argument('target', nargs='?')

    s = sub.add_parser('scan', help='prepare or run a local game report with three to five reviewed comps')
    s.add_argument('target')
    s.add_argument('--comps', nargs='+')
    s.add_argument('--title')
    s.add_argument('--run')
    s.add_argument('--live', action='store_true')
    s.add_argument('--providers', nargs='+', choices=['youtube', 'twitch', 'igdb'])

    s = sub.add_parser('dedupe', help='review current evidence and coverage status in a local game report')
    s.add_argument('run')

    s = sub.add_parser('capture-dossier', help='record a source you inspected for local review')
    s.add_argument('run')
    s.add_argument('url')
    s.add_argument('--app', required=True)
    s.add_argument('--kind', default='steam_app', choices=[
        'steam_app', 'identity', 'youtube_video', 'twitch_video', 'twitch_clip', 'twitch_category',
        'outlet_article', 'steam_quote', 'creator_about', 'submissions', 'community_thread',
        'community_rules', 'title_check', 'official_quote_check',
    ])
    s.add_argument('--title')
    s.add_argument('--locale')
    s.add_argument('--subject', help='exact reviewed native identity, for example youtube:CHANNEL_ID')
    s.add_argument('--published', help='publication date as YYYY-MM-DD or UTC seconds')
    s.add_argument('--pages', type=int, help='number of pages inspected within this exact title-check scope')
    s.add_argument('--aliases', nargs='+', default=[], help='titles actually checked within this scope')
    s.add_argument('--result', choices=['clear', 'covered', 'incomplete'])
    s.add_argument('--category', help='verified numeric Twitch category ID')
    s.add_argument('--query', help='exact search performed within the reviewed identity')
    s.add_argument('--exhausted', action=argparse.BooleanOptionalAction, help='whether the search reached its last page')
    s.add_argument('--checked-on', help='date the source was actually inspected, as YYYY-MM-DD')
    s.add_argument('--visibility', choices=['visible', 'maturity_limited', 'region_limited', 'unknown'])
    s.add_argument('--accolades', action=argparse.BooleanOptionalAction, help='whether Steam Accolades was inspected')

    s = sub.add_parser('review-dossier', help='confirm or reject an exact inspected report observation')
    s.add_argument('run')
    s.add_argument('observation')
    s.add_argument('decision', choices=['confirmed', 'rejected'])
    s.add_argument('--app', help='the app ID the video or article covers, when you confirm one')

    s = sub.add_parser('vet-community', help='vet a reviewed community, thread and rules for the exact local report')
    s.add_argument('run')
    s.add_argument('identity')
    s.add_argument('thread')
    s.add_argument('rules')

    sub.add_parser('purge-expired', help='clear up to 500 expired cached report items, without going online')

    s = sub.add_parser('suppress-dossier', help='hide a creator, channel, game or link from all future local report results and exports')
    s.add_argument('source', choices=['owner', 'steam', 'youtube', 'twitch', 'igdb'])
    s.add_argument('identity', help='exact subject or proof identity from the report review output')

    s = sub.add_parser('reviews', help='Steam player reviews of a comp, for your own AI to turn into pitch angles')
    s.add_argument('app')
    s.add_argument('--count', type=int, default=50)
    s.add_argument('--type', dest='review_type', choices=['all', 'positive', 'negative'], default='all')

    s = sub.add_parser('refresh', help='reread saved YouTube videos and stale channels so their data stays current (1 unit per 50)')
    s.add_argument('--budget', type=int)

    s = sub.add_parser('outlet-sample', help='read a local DataForSEO Content Analysis sample without an API call')
    s.add_argument('file')

    s = sub.add_parser('outlet-search', help='report that the former live Content Analysis search is retired')
    s.add_argument('keyword')
    s.add_argument('--limit', type=int, default=dataforseo.DEFAULT_LIMIT, help='former result limit, ignored')
    s.add_argument('--live', action='store_true', help='former live flag, now refused')
    s.add_argument('--allow-paid', action='store_true', help='former paid flag, now refused')

    sub.add_parser('status', help='data folder, quota used today, and saved data due for a refresh')
    sub.add_parser('mcp', help='run the MCP server on stdin and stdout (for Claude Code, Codex and other agent tools)')

    s = sub.add_parser('news', help='recent official Steam news posts for a game (no API key needed)')
    s.add_argument('app', help='Steam store URL or app ID')
    s.add_argument('--count', type=int, default=10, help='number of items to fetch (1 to 25, default 10)')

    s = sub.add_parser('top-played', help='Steam top played games right now, excluding non-game utilities (no API key needed)')
    s.add_argument('--limit', type=int, default=10, help='number of games to return (1 to 25, default 10)')

    s = sub.add_parser('bluesky', help='search public Bluesky posts mentioning a game or genre (no API key needed)')
    s.add_argument('query', help='search query')
    s.add_argument('--limit', type=int, default=15, help='number of posts to return (1 to 25, default 15)')

    s = sub.add_parser('channel-feed', help='recent uploads from a YouTube channel via its public RSS feed (zero quota cost)')
    s.add_argument('channel_id', help='YouTube channel ID starting with UC')
    s.add_argument('--limit', type=int, default=15, help='number of videos to return (1 to 25, default 15)')

    s = sub.add_parser('search-volume', help='Google Ads search volume for keywords (requires DataForSEO credentials and --live --allow-paid)')
    s.add_argument('keywords', nargs='+', help='one or more keywords to look up')
    s.add_argument('--live', action='store_true', help='make a live DataForSEO call (requires --allow-paid)')
    s.add_argument('--allow-paid', action='store_true', help='authorize a paid DataForSEO call')

    s = sub.add_parser('serp-youtube', help='YouTube SERP results for a query via DataForSEO (requires --live --allow-paid)')
    s.add_argument('query', help='search query')
    s.add_argument('--game-title', help='game title for relevance filtering')
    s.add_argument('--limit', type=int, default=10, help='number of results to return (1 to 25, default 10)')
    s.add_argument('--live', action='store_true', help='make a live DataForSEO call (requires --allow-paid)')
    s.add_argument('--allow-paid', action='store_true', help='authorize a paid DataForSEO call')

    s = sub.add_parser('serp-google', help='Google organic SERP results for a query via DataForSEO (requires --live --allow-paid)')
    s.add_argument('query', help='search query')
    s.add_argument('--limit', type=int, default=10, help='number of results to return (1 to 10, default 10)')
    s.add_argument('--live', action='store_true', help='make a live DataForSEO call (requires --allow-paid)')
    s.add_argument('--allow-paid', action='store_true', help='authorize a paid DataForSEO call')

    return p


def _dossier_command(args):
    try:
        if args.cmd == 'doctor':
            _print_json(dossier_service.doctor(args.target))
        elif args.cmd == 'purge-expired':
            _print_json(dossier_service.purge_expired())
        elif args.cmd == 'scan':
            if args.run is None and not args.live and not args.providers:
                run = dossier_service.prepare(args.target, args.comps, title=args.title)
                _print_json({'run': run, 'discovery_ran': False, 'note': 'Local run prepared for evidence review.'})
            elif args.run and args.live and args.providers and not args.comps and args.title is None:
                dossier_service.check_target(args.run, args.target)
                _print_json(dossier_service.scan(args.run, args.providers))
            else:
                raise dossier_service.DossierError('Prepare with --comps first. To scan, supply --run, --live and --providers.')
        elif args.cmd == 'dedupe':
            _print_json(dossier_service.dedupe(args.run))
        elif args.cmd == 'capture-dossier':
            captured = dossier_service.capture_manual(
                args.run, args.kind, args.url, app_id=args.app, title=args.title, locale=args.locale,
                subject=args.subject, published=args.published, pages=args.pages, aliases=args.aliases,
                result=args.result, category=args.category,
                query=args.query, exhausted=args.exhausted, checked_on=args.checked_on,
                visibility=args.visibility, accolades=args.accolades,
            )
            _print_json({'observation': captured, 'state': 'pending_review'})
        elif args.cmd == 'review-dossier':
            dossier_service.review(args.run, args.observation, decision=args.decision, app_id=args.app)
            _print_json({'observation': args.observation, 'state': args.decision})
        elif args.cmd == 'vet-community':
            dossier_service.vet_community(args.run, args.identity, args.thread, args.rules)
            _print_json({'state': 'vetted'})
        elif args.cmd == 'suppress-dossier':
            dossier_service.suppress(args.source, args.identity)
            _print_json({'state': 'withheld'})
        else:
            output = dossier_service.export(args.steam_url, args.format or 'json', args.out, as_of=args.as_of)
            if output is not None:
                buffer = getattr(sys.stdout, 'buffer', None)
                if buffer is None:
                    sys.stdout.write(output)
                else:
                    buffer.write(output.encode('utf-8'))
        return 0
    except (dossier_service.DossierError, dossier_service.store.DossierStoreError, idf.IDFError) as error:
        print('gamecrowds: %s' % error, file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as error:
        print('gamecrowds: local storage error (%s)' % type(error).__name__, file=sys.stderr)
        return 1


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    if (args.cmd in ('doctor', 'scan', 'dedupe', 'capture-dossier', 'review-dossier', 'suppress-dossier',
                    'purge-expired', 'vet-community')
            or args.cmd == 'export' and args.kind == 'dossier'):
        if args.cmd == 'export' and args.force:
            print('gamecrowds: --force applies only to leads and coverage exports.', file=sys.stderr)
            return 1
        return _dossier_command(args)
    if args.cmd == 'export' and (args.format or args.as_of):
        print('gamecrowds: --format and --as-of apply only to local report exports.', file=sys.stderr)
        return 1
    if args.cmd == 'mcp':
        from . import mcp_server
        return mcp_server.serve()
    if args.cmd in ('outlet-sample', 'outlet-search'):
        try:
            if args.cmd == 'outlet-sample':
                result = dataforseo.read_sample(args.file)
            else:
                result = dataforseo.search(args.keyword, args.limit, allowed=args.live and args.allow_paid)
        except dataforseo.DataForSEOError as error:
            print('gamecrowds: %s' % error, file=sys.stderr)
            return 1
        if args.json:
            _print_json(result)
        else:
            print('Local sample, no request sent.')
            print(result['note'])
            for outlet in result['outlets']:
                print('%s %s' % (outlet['published_at'] or 'Date unavailable', outlet['url']))
                print('    %s (%s)' % (outlet['title'], outlet['domain']))
            print('%d outlets, %d skipped, %d duplicate links' %
                  (len(result['outlets']), result['skipped'], result['duplicates']))
            if result['has_more']:
                print('The provider reported more results. This command reads one response.')
            if result['reported_cost_usd'] is not None:
                print('Provider-reported cost in USD: %s' % result['reported_cost_usd'])
        return 0
    if args.cmd in ('news', 'top-played', 'bluesky', 'channel-feed',
                    'search-volume', 'serp-youtube', 'serp-google'):
        try:
            if args.cmd == 'news':
                appid = steam.parse_app_id(args.app)
                r = steam.app_news(appid, args.count)
                if args.json:
                    _print_json(r)
                else:
                    print('Steam news for app %s (%d items):' % (r['appid'], len(r['items'])))
                    for item in r['items']:
                        print('%s  %s' % (item['date'], item['title']))
                        print('    %s' % item['url'])
            elif args.cmd == 'top-played':
                r = steam.most_played(getattr(args, 'limit', 10))
                if args.json:
                    _print_json(r)
                else:
                    print('Steam top played games:')
                    for g in r['games']:
                        print('%2d. %s  %s  (peak %d)' % (g['rank'], g['appid'], g['name'], g['peak_in_game']))
            elif args.cmd == 'bluesky':
                r = bluesky.search_posts(args.query, args.limit)
                if args.json:
                    _print_json(r)
                else:
                    print('Bluesky posts for %r (%d results):' % (r['query'], len(r['posts'])))
                    for p in r['posts']:
                        print('%s  @%s  %s' % (p['created_at'][:10], p['author_handle'], p['url']))
                        print('    %s' % p['text'][:120])
            elif args.cmd == 'channel-feed':
                r = youtube_rss.channel_feed(args.channel_id, args.limit)
                if args.json:
                    _print_json(r)
                else:
                    print('YouTube channel %s (%s):' % (r['channel_id'], r['channel_name']))
                    for v in r['videos']:
                        print('%s  %s' % (v['published'][:10], v['title']))
                        print('    %s' % v['url'])
            elif args.cmd == 'search-volume':
                allowed = getattr(args, 'live', False) and getattr(args, 'allow_paid', False)
                r = dataforseo.search_volume(args.keywords, allowed=allowed)
                if args.json:
                    _print_json(r)
                else:
                    for item in r['items']:
                        print('%s: %d/mo (%s)' % (item['keyword'], item['monthly_searches'], item['competition']))
            elif args.cmd == 'serp-youtube':
                allowed = getattr(args, 'live', False) and getattr(args, 'allow_paid', False)
                r = dataforseo.youtube_serp(args.query, game_title=getattr(args, 'game_title', None),
                                            limit=args.limit, allowed=allowed)
                if args.json:
                    _print_json(r)
                else:
                    print('YouTube SERP for %r (%d results):' % (args.query, len(r['videos'])))
                    for v in r['videos']:
                        print('%s' % v['title'])
                        print('    %s' % v['url'])
            elif args.cmd == 'serp-google':
                allowed = getattr(args, 'live', False) and getattr(args, 'allow_paid', False)
                r = dataforseo.google_serp(args.query, limit=args.limit, allowed=allowed)
                if args.json:
                    _print_json(r)
                else:
                    print('Google SERP for %r (%d results):' % (args.query, len(r['results'])))
                    for item in r['results']:
                        print('%s' % item['title'])
                        print('    %s' % item['url'])
        except (steam.SteamError, bluesky.BlueskyError, youtube_rss.YouTubeRSSError,
                dataforseo.DataForSEOError, ValueError) as e:
            print('gamecrowds: %s' % e, file=sys.stderr)
            return 1
        except (OSError, sqlite3.Error) as e:
            print('gamecrowds: local storage error (%s)' % type(e).__name__, file=sys.stderr)
            return 1
        return 0

    if args.cmd == 'reviews':
        try:
            r = service.reviews(args.app, args.count, args.review_type)
        except steam.SteamError as e:
            print('gamecrowds: %s' % e, file=sys.stderr)
            return 1
        if args.json:
            _print_json(r)
        else:
            s = r['summary']
            print('%s reviews, %s positive, %s negative (%s). %s' % (s.get('total_reviews'), s.get('total_positive'),
                  s.get('total_negative'), s.get('review_score_desc'), r['note']))
            for rv in r['reviews']:
                print('\n[%s, %s, %d helpful] %s' % ('up' if rv['voted_up'] else 'down', rv['created'], rv['votes_up'], rv['review']))
        return 0
    if args.cmd == 'idf-build':
        try:
            documents, tags = idf.build_idf(args.corpus, args.output)
        except idf.IDFError as error:
            print('gamecrowds: %s' % error, file=sys.stderr)
            return 1
        if args.json:
            _print_json({'documents': documents, 'tags': tags})
        else:
            print('Wrote weights for %d tags from %d documents. Set GAMECROWDS_IDF_PATH to the output file.'
                  % (tags, documents))
        return 0
    try:
        scoring = None
        if args.cmd == 'comps':
            steam.parse_app_id(args.steam_url)
            scoring = idf.load_scoring()
        prepared = service.prepare_leads(args.steam_url, args.comps) if args.cmd == 'leads' else None
    except (steam.SteamError, ValueError) as error:
        print('gamecrowds: %s' % error, file=sys.stderr)
        return 1

    store = None
    try:
        store = Store()
        if args.cmd == 'comps':
            r = service.find_comps(store, args.steam_url, args.candidates, args.named, scoring=scoring)
            _print_json(r) if args.json else _show_comps(r)
        elif args.cmd == 'edit-comps':
            r = service.edit_comps(store, args.steam_url, args.add, args.remove, args.reset)
            if args.json:
                _print_json(r)
            elif r is None:
                print('No saved comps yet: run gamecrowds comps %s first. Your edits are saved.' % args.steam_url)
            else:
                for c in r:
                    print('%s  %s  (%s)' % (c['appid'], c['name'], c['by']))
        elif args.cmd == 'track':
            r = service.track(store, args.steam_url, args.pages, args.budget, args.order)
            if args.json:
                _print_json(r)
            else:
                c = r['counts']
                what = ('Read the videos an earlier search for %s found' if r.get('resumed') else 'Searched YouTube for %s') % r['query']
                print('%s: %d videos returned, %d to check, %d filtered out with a reason, %d not about it. '
                      '%s spent.' % (what, c['returned'], c['candidate'], c['filtered'], c['skipped'],
                                     service.spent_text(r['searches_spent'], r['units_spent'])))
                if r.get('resumed'):
                    print(r['resumed'])
                print()
                _show_coverage({'videos': r['unconfirmed'], 'note': service.DATA_NOTE})
                print(r['next'])
            if r.get('error'):
                print('gamecrowds: ' + service.stopped_message(r), file=sys.stderr)
                return 1
        elif args.cmd == 'coverage':
            st = None if args.status == 'all' else (args.status,)
            r = service.list_coverage(store, args.steam_url, st)
            _print_json(r) if args.json else _show_coverage(r)
        elif args.cmd in ('confirm', 'reject'):
            if args.cmd == 'confirm':
                r = service.decide(store, args.steam_url, args.video_id, 'confirmed', args.stage, args.format, args.language, args.note)
            else:
                r = service.decide(store, args.steam_url, args.video_id, 'rejected', note=args.note)
            _print_json(r) if args.json else print('Saved: %s is %s.' % (service.parse_video_id(args.video_id), 'confirmed' if args.cmd == 'confirm' else 'rejected'))
        elif args.cmd == 'leads':
            r = service.leads(store, args.steam_url, args.comps, args.budget, prepared=prepared)
            _print_json(r) if args.json else _show_leads(r)
            if not args.json:
                print('\n%s spent. Export them: gamecrowds export %s leads'
                      % (service.spent_text(r['searches_spent'], r['units_spent']), args.steam_url))
            if r.get('error'):
                print('gamecrowds: ' + service.stopped_message(r), file=sys.stderr)
                return 1
        elif args.cmd == 'export':
            r = service.export(store, args.steam_url, args.kind, args.out, force=args.force)
            _print_json(r) if args.json else print('Wrote %d rows to %s\n%s' % (r['rows'], r['path'], r['note']))
        elif args.cmd == 'refresh':
            r = service.refresh(store, args.budget)
            if not args.json:
                gone = len(r['not_returned'])
                ch = r.get('channels_reread', 0)
                ch_msg = (' and %d %s' % (ch, 'channel' if ch == 1 else 'channels')) if ch else ''
                print('Reread %d videos%s (%s).%s' % (r['videos_reread'], ch_msg, service.spent_text(r['searches_spent'], r['units_spent']),
                                                     ' YouTube no longer returns %d of them.' % gone if gone else ''))
            else:
                _print_json(r)
            if r.get('error'):
                print('gamecrowds: ' + service.stopped_message(r), file=sys.stderr)
                return 1
        elif args.cmd == 'status':
            r = service.status(store)
            if args.json:
                _print_json(r)
            else:
                print('Data folder: %s' % r['data_folder'])
                print('YouTube key set: %s' % ('yes' if r['key_set'] else 'no'))
                print('Searches used today: %d of %d' % (r['searches_today'], r['daily_searches']))
                print('Units used today: %d of %d' % (r['units_today'], r['daily_units']))
                print('Videos stored: %d. %s' % (r['videos_stored'], r['advice']))
                print('Channels stored: %d.' % r.get('channels_stored', 0))
        return 0
    except (steam.SteamError, youtube.YouTubeError, ValueError) as e:
        print('gamecrowds: %s' % e, file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as e:
        print('gamecrowds: local storage error (%s)' % type(e).__name__, file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()


if __name__ == '__main__':
    sys.exit(main())
