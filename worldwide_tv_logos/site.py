"""Data of the website (published to Cloudflare R2, read by worldwide-tv-logos/website): the channels of our registry (data/channels.csv), with their editions and
the logos of this repository.

    countries.json            [{code, name, flag, channels, logos}]   countries with at least one channel
    countries/<cc>.json       {code, name, flag, languages, channels} channels of a country, their editions and logos
    search.json               [[id, name, cc, logos, other IDs]]      every channel, for the global search
    channels.json             {version, channels: [...]}              every channel of the registry (public API)
    categories.json           {version, categories: [...]}            the categories and their names in each language

A channel is listed in its country with its editions (`feeds`: our IDs of its regional or market versions, wherever
they are broadcast). NSFW channels of iptv-org are left out. The website itself (site/, Nuxt) reads these files; it
is built by `npm run generate`.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from worldwide_tv_logos import registry
from worldwide_tv_logos.db import Database
from worldwide_tv_logos.iptvorg import IptvOrg

IPTV_KEYS = ('network', 'categories', 'launched')


def _dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8', newline='\n')


def duplicate_of(db: Database, c) -> str:
    """The channel a merged row is a duplicate of (the same channel registered twice: same name, or one's name is an
    alias of the other), '' for any other row. A duplicate is not a channel of its own: its ID still resolves
    (channels.json, status merged, its parent), but it is never listed as a closed channel next to the one kept
    (in December 2026 the country page of France showed a closed "Ligue 1+" beside Ligue 1+). A channel replaced
    by another one (another name: Syfy replaced by SciFi) stays listed, closed, as history."""
    main = db.channels.get(c.parent) if c.status == 'merged' and c.parent else None
    if main is None:
        return ''
    ours = {registry.slug_base(n) for n in [c.name, *c.alias_list]} - {''}
    theirs = {registry.slug_base(n) for n in [main.name, *main.alias_list]} - {''}
    return main.id if ours & theirs else ''


def channels_json(db: Database) -> dict:
    """Every channel with its IDs and logo; an edition without a logo of its own gives its channel's (`logo_from`)."""
    def logo(cid: str, variant: str = '') -> str | None:
        x = db.logos.get((cid, variant))
        return x.url if x else None

    ids: dict[str, dict[str, str]] = {}
    iptv_ids: dict[str, set[str]] = {}          # every iptv-org ID of a channel, former ones too (guides still use them)
    for x in db.external_ids.values():
        if x.source in ('iptv-org', 'iptv-org-feed', 'wikidata'):
            ids.setdefault(x.channel_id, {})['wikidata' if x.source == 'wikidata' else 'iptv'] = x.external_id
        if x.source in ('iptv-org', 'iptv-org-feed', 'iptv-org-former', 'iptv-org-feed-former'):
            iptv_ids.setdefault(x.channel_id, set()).add(x.external_id)
    out = []
    for c in sorted(db.channels.values(), key=lambda c: (c.country, c.slug)):
        source = c.id
        if logo(c.id) is None and c.parent and c.status != 'merged' and logo(c.parent):
            source = c.parent
        if duplicate_of(db, c) and logo(c.parent):              # a duplicate shows the logo of the channel kept
            source = c.parent
        out.append({'id': c.id, 'slug': c.slug, 'name': c.name, 'aliases': c.alias_list, 'country': c.country,
                    'status': c.status, 'parent': c.parent or None,
                    'timeshift': int(c.timeshift) if c.timeshift.isdigit() else None,
                    'timezone': c.timezone or None, 'category': registry.category_of(db, c) or None,
                    'website': c.website or None,
                    'iptv': ids.get(c.id, {}).get('iptv'), 'iptv_ids': sorted(iptv_ids.get(c.id, ())),
                    'wikidata': ids.get(c.id, {}).get('wikidata'),
                    'logo': logo(source), 'logo_white': logo(source, 'white'),
                    'logo_from': source if source != c.id else None})
    return {'version': 1, 'channels': out}


def categories_json(db: Database) -> dict:
    """The categories in display order, each with what it holds and its name in each language: every language of
    data/category_labels.csv and of a followed country, written out (`pt-br` with the names of `pt` it does not
    change). A language not listed shows the English name."""
    languages = sorted({lang for _, lang in db.category_labels} | {x for langs in db.languages.values() for x in langs})
    return {'version': 1, 'categories': [
        {'id': cid, 'description': description, 'labels': {lang: db.label(cid, lang) for lang in languages}}
        for cid, description in db.categories.items()]}


def build(db: Database, iptv: IptvOrg, countries: list[dict], out: Path) -> dict[str, int]:
    def logos_of(cid: str, feed: str | None) -> list[dict]:
        return [{'feed': feed, 'variant': x.variant or None, 'url': x.url, 'width': x.width, 'height': x.height,
                 'updated': x.updated or x.added}
                for x in (db.logos.get((cid, v)) for v in ('', 'white')) if x is not None]

    editions = defaultdict(list)
    for c in db.channels.values():
        if c.parent and c.status != 'merged':
            editions[c.parent].append(c)
    by_country = defaultdict(list)
    for c in db.channels.values():
        main = db.channels.get(c.parent) if c.parent and c.status != 'merged' else None
        if c.parent and c.status != 'merged' and (main is None or main.country == c.country):
            continue                                               # listed with its channel
        if duplicate_of(db, c):
            continue                                               # the channel kept is listed, found by this ID
        # an edition of another country's channel (beIN Sports 1 France of beIN Sports 1, Qatar) is also listed on
        # its own country's page, so that each country page lists every channel of that country
        ident = registry.iptv_id(db, c.id)
        rec = iptv.channels.get(ident.split('@')[0]) or {} if ident else {}
        if rec.get('is_nsfw'):
            continue
        merged = db.channels.get(c.parent) if c.status == 'merged' else None
        record = {'id': c.id, 'slug': c.slug, 'iptv': ident or None, 'country': c.country, 'name': c.name,
                  'alt_names': c.alias_list,
                  **{k: rec.get(k) for k in IPTV_KEYS}, 'category': registry.category_of(db, c) or None,
                  'timezone': c.timezone or None, 'website': c.website or None,
                  'closed': (rec.get('closed') or 'yes') if c.status in ('closed', 'merged') else None,
                  'replaced_by': merged.id if merged else None,
                  'replaced_by_country': merged.country if merged else None,
                  'feeds': [], 'logos': logos_of(c.id, None),
                  'parent': main.id if main else None, 'parent_country': main.country if main else None}
        if main and not record['logos']:
            record['logos'] = logos_of(main.id, None)              # its channel's logo, as in channels.json
        for e in sorted(editions.get(c.id, []), key=lambda e: e.name.lower()):
            record['feeds'].append({'id': e.id, 'slug': e.slug, 'name': e.name, 'is_main': False, 'format': None,
                                    'country': e.country, 'closed': e.status == 'closed',
                                    'timeshift': int(e.timeshift) if e.timeshift.isdigit() else None,
                                    'timezone': e.timezone or None})
            record['logos'] += logos_of(e.id, e.id)
        by_country[c.country].append(record)
    other_ids: dict[str, set[str]] = defaultdict(set)      # what the global search also finds a channel by
    for x in db.external_ids.values():
        if x.source in ('iptv-org', 'iptv-org-feed', 'wikidata'):
            other_ids[x.channel_id].add(x.external_id)
    for c in db.channels.values():                           # an edition is found under its channel's card
        main = db.channels.get(c.parent) if c.parent and c.status != 'merged' else None
        if main and (c.id in other_ids or main.country == c.country):   # its ID too, even without others
            other_ids[c.parent] |= other_ids.get(c.id, set()) | {c.id}
        if duplicate_of(db, c):                                    # a duplicate's ID finds the channel kept
            other_ids[c.parent] |= other_ids.get(c.id, set()) | {c.id}
    names = {x['code'].lower(): x for x in countries}
    index, search = [], []
    for cc, channels in sorted(by_country.items()):
        if not cc:
            continue
        info = names.get(cc, {'name': cc.upper(), 'flag': ''})
        channels.sort(key=lambda c: c['name'].lower())
        _dump(out / 'countries' / f'{cc}.json',
              {'code': cc, 'name': info['name'], 'flag': info.get('flag', ''),
               'languages': db.languages.get(cc) or [], 'channels': channels})
        on_air = [c for c in channels if not c['closed']]          # counts: open channels, as in missing/
        index.append({'code': cc, 'name': info['name'], 'flag': info.get('flag', ''), 'channels': len(on_air),
                      'logos': sum(1 for c in on_air if c['logos'])})
        search += [[c['id'], c['name'], cc, len(c['logos']), ' '.join(sorted(other_ids.get(c['id'], ())))]
                   for c in channels]
    index.sort(key=lambda x: x['name'].lower())
    _dump(out / 'countries.json', index)
    _dump(out / 'search.json', search)
    _dump(out / 'channels.json', channels_json(db))
    _dump(out / 'categories.json', categories_json(db))
    return {'countries': len(index), 'channels': sum(x['channels'] for x in index),
            'with_logo': sum(x['logos'] for x in index)}
