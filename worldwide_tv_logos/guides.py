"""Finding our channels from what a user holds (`logos lookup`): our ID, a slug, an iptv-org or Wikidata ID, a TV
guide channel ID, or a channel name.

TV guides are mapped to our channels by worldwide-tv-logos/epg (its `mapping/aliases.csv`, iptv-org IDs and names),
which publishes the result in `mapping.json`: a guide channel ID is looked up there (read once a day). The same file
gives the harvests the iptv-epg guide channel of a channel (`epg_aliases`), to find its logo.

Score of a name:
    0.9   one channel of the country only has this main name (its name, or its iptv-org ID)
    0.7   by another name only (iptv-org's other names are sometimes loose), or one channel of another country only
    0.5   ambiguous: several channels have it (each listed, at most three)
Quality and timeshift versions (`TF1 HD`, `TF1 +1`) are matched with their channel, whose logo they show.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from worldwide_tv_logos import net, registry
from worldwide_tv_logos.db import Database
from worldwide_tv_logos.sources.names import key

SURE = 0.9
EPG_MAPPING_URL = 'https://worldwide-tv-logos.github.io/epg/mapping.json'
EPG_MAPPING_MAX_AGE = 86400
EPG_SCORES = {'alias': 1.0, 'iptv-org ID': 0.95, 'name': 0.9}

VERSION_RE = re.compile(r'(?:\s*(?:\+\s*1|\bHD\b|\bFHD\b|\bUHD\b|\b4K\b|\bSD\b|\bTV\b))+\s*$', re.IGNORECASE)


def _keys(name: str) -> set[str]:
    return {k for k in (key(name), key(name.replace('+', 'plus'))) if k}


def name_keys(name: str) -> set[str]:
    """Keys of a guide channel name, and of the name without a quality or timeshift mark or a final "TV"."""
    bare = VERSION_RE.sub('', name)
    return _keys(name) | (_keys(bare) if bare.strip() else set())


def _names_index(db: Database) -> dict:
    """{'main': {(country, key): ids}, 'other': {(country, key): ids}, 'any': {key: ids}, 'any other': {key: ids}}
    for every channel not merged: main = its name and iptv-org ID, other = its other names."""
    main: dict = {}
    other: dict = {}
    anywhere: dict = {}
    other_anywhere: dict = {}
    for c in db.channels.values():
        if c.status == 'merged':
            continue
        ident = registry.iptv_id(db, c.id)
        mk = _keys(c.name) | ({key(ident.split('.')[0])} if ident and '@' not in ident else set())
        for k in mk - {''}:
            main.setdefault((c.country, k), set()).add(c.id)
            anywhere.setdefault(k, set()).add(c.id)
        for a in c.alias_list:
            for k in _keys(a):
                other.setdefault((c.country, k), set()).add(c.id)
                other_anywhere.setdefault(k, set()).add(c.id)
    return {'main': main, 'other': other, 'any': anywhere, 'any other': other_anywhere}


def _found(index: dict, part: str, cc: str, keys: set[str]) -> set[str]:
    table = index[part]
    hits = [table.get((cc, k) if cc else k, set()) for k in keys]
    return set().union(*hits) if hits else set()


def match_name(db: Database, name: str, cc: str, index=None) -> list[dict]:
    """[{channel, score, how}] for a channel name in country `cc`; [] when found nowhere."""
    index = _names_index(db) if index is None else index
    keys = name_keys(name) - {''}
    for part, where, score, how in (('main', cc, SURE, 'name'), ('other', cc, 0.7, 'other name'),
                                    ('any', '', 0.7, 'name, another country')):
        found = _found(index, part, where, keys)
        if len(found) == 1:
            return [{'channel': found.pop(), 'score': score, 'how': how}]
        if 1 < len(found) <= 3:
            return [{'channel': c, 'score': 0.5, 'how': f'{how}, ambiguous'} for c in sorted(found)]
        if found:                                            # more than three: too common a name
            return []
    return []


def epg_mapping(root: Path, downloader=None, log=print) -> dict:
    """mapping.json of worldwide-tv-logos/epg ({feeds: {source: {mapped: {guide ID: [channel, how]}}}}), cached one
    day in .cache/epg/; {} when it cannot be read (never blocking)."""
    return epg_file(root, 'mapping.json', downloader, log)


def epg_file(root: Path, name: str, downloader=None, log=print) -> dict:
    """A JSON file published by worldwide-tv-logos/epg (mapping.json, missing.json), cached one day in .cache/epg/;
    {} when it cannot be read (never blocking)."""
    path = Path(root) / '.cache' / 'epg' / name
    if not path.is_file() or time.time() - path.stat().st_mtime > EPG_MAPPING_MAX_AGE:
        try:
            data = (downloader or net.download)(EPG_MAPPING_URL.replace('mapping.json', name),
                                                accept='application/json')
            json.loads(data)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except Exception as exc:  # noqa: BLE001 - the copy of the day before serves, else nothing
            log(f'{name} of epg unavailable ({exc})')
            if not path.is_file():
                return {}
    return json.loads(path.read_text(encoding='utf-8'))


def epg_aliases(root: Path, cc: str, downloader=None, log=print) -> dict[str, str]:
    """{our channel: guide ID} of the reviewed aliases of the iptv-epg guide of a country, in epg's mapping."""
    mapped = epg_mapping(root, downloader, log).get('feeds', {}).get(f'iptv-epg-{cc}', {}).get('mapped', {})
    return {cid: gid for gid, (cid, how) in mapped.items() if how == 'alias'}


def lookup(db: Database, text: str, cc: str = '', mapping: dict | None = None) -> list[dict]:
    """Channels for what a user holds: our ID, a slug, an iptv-org or Wikidata ID, a guide channel ID (in epg's
    mapping), or a channel name (in country `cc`, or anywhere): [{channel, score, how}]."""
    c = registry.resolve(db, text.strip()) or registry.resolve(db, text.strip().lower())
    if c is None:                                            # another project's ID, case aside
        low = text.strip().lower()
        c = next((db.channels.get(x.channel_id) for x in db.external_ids.values()
                  if x.external_id.lower() == low and x.channel_id in db.channels), None)
    if c is not None:
        return [{'channel': c.id, 'score': 1.0, 'how': 'ID'}]
    mapping = epg_mapping(db.root) if mapping is None else mapping
    found = [{'channel': cid, 'score': EPG_SCORES.get(how, 0.5), 'how': f'{how} ({source})'}
             for source, feed in mapping.get('feeds', {}).items()
             for cid, how in [feed.get('mapped', {}).get(text, (None, None))] if cid in db.channels]
    if found:
        return sorted(found, key=lambda m: -m['score'])
    index = _names_index(db)
    if cc and (found := match_name(db, text, cc, index)):
        return found
    for part, score, how in (('any', SURE, 'name'), ('any other', 0.7, 'other name')):   # anywhere: at most ten
        hits = sorted(_found(index, part, '', name_keys(text)))
        if hits:
            return [{'channel': h, 'score': score if len(hits) == 1 else 0.5, 'how': how} for h in hits[:10]]
    return []
