"""Our channel registry: data/channels.csv (one row per channel, our own ID) and data/external_ids.csv (the iptv-org
and Wikidata IDs of each channel). See roadmap/01-channel-registry.md.

- ID: `ch_` + 10 random Crockford base32 characters (no I, L, O, U), from `secrets`: like a UUID v4, shorter and
  readable. Random, never derived from the name, so a rename never changes it; never reused.
- slug: readable and unique (`france-3-alsace.fr`), derived from the name; it may change on a rename, so it is never
  used as a key by other files.
- iptv-org is a source: `init` gives an ID to each iptv-org channel and edition we need, and can be run again (it only
  adds what is missing); `fill` gives each row the time zone of its iptv-org feed and the category of its iptv-org
  channel (see "Time zones and categories" below).
"""
from __future__ import annotations

import datetime
import functools
import importlib.resources
import re
import secrets
import unicodedata
import zoneinfo

from worldwide_tv_logos.db import CHANNEL_RE, Channel, Database, ExternalId

ALPHABET = '0123456789abcdefghjkmnpqrstvwxyz'                  # Crockford base32, lowercase
ID_RE = re.compile(r'^ch_[0-9abcdefghjkmnpqrstvwxyz]{10}$')
SLUG_RE = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*\.[a-z]{2}$')
STATUSES = ('active', 'closed', 'merged')
FEED_ID_RE = re.compile(r'^[A-Za-z0-9]+\.[a-z]{2}@[A-Za-z0-9]+$')
SOURCES = {'iptv-org': CHANNEL_RE,
           'iptv-org-feed': FEED_ID_RE,
           'iptv-org-former': CHANNEL_RE,           # an ID iptv-org replaced by the current one (a rename)
           'iptv-org-feed-former': FEED_ID_RE,
           'wikidata': re.compile(r'^Q[1-9]\d*$')}
METHODS = ('import', 'match', 'review')
DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def today() -> str:
    return datetime.date.today().isoformat()


def new_id(taken) -> str:
    while True:
        cid = 'ch_' + ''.join(secrets.choice(ALPHABET) for _ in range(10))
        if cid not in taken:
            return cid


def slug_base(name: str) -> str:
    """`France 3 Alsace` -> `france-3-alsace`; `Canal+ Sport` -> `canal-plus-sport`; '' for a name without any
    Latin letter or digit."""
    text = unicodedata.normalize('NFKD', name.replace('+', ' plus ').replace('&', ' and '))
    text = text.encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')


def make_slug(name: str, country: str, taken, fallback: str = '') -> str:
    base = slug_base(name) or slug_base(fallback) or 'channel'
    slug, n = f'{base}.{country}', 2
    while slug in taken:
        slug, n = f'{base}-{n}.{country}', n + 1
    return slug


def by_external(db: Database, source: str, external_id: str) -> Channel | None:
    x = db.external_ids.get((source, external_id))
    return db.channels.get(x.channel_id) if x else None


def by_logo_id(db: Database, logo_id: str) -> Channel | None:
    """The registry channel of an iptv-org channel (`France3.fr`) or edition (`France3.fr@Alsace`)."""
    source = 'iptv-org-feed' if '@' in logo_id else 'iptv-org'
    return by_external(db, source, logo_id) or by_external(db, f'{source}-former', logo_id)


def resolve(db: Database, value: str) -> Channel | None:
    """A channel from our ID, its slug, or its iptv-org or Wikidata ID."""
    value = value.strip()
    if value in db.channels:
        return db.channels[value]
    for c in db.channels.values():
        if c.slug == value:
            return c
    for source in ('iptv-org', 'iptv-org-feed', 'wikidata', 'iptv-org-former', 'iptv-org-feed-former'):
        if (c := by_external(db, source, value)) is not None:
            return c
    return None


def iptv_id(db: Database, cid: str) -> str:
    """The iptv-org ID of a channel (`France3.fr`) or edition (`France3.fr@Alsace`), '' when it has none."""
    return next((x.external_id for x in _ids(db).get(cid, ()) if x.source in ('iptv-org', 'iptv-org-feed')), '')


def _ids(db: Database) -> dict[str, list]:
    """channel ID -> its external IDs, built once per state of the registry."""
    sig = (id(db.external_ids), len(db.external_ids))
    cache = db.__dict__.get('_ids_cache')
    if cache is None or cache[0] != sig:
        by: dict[str, list] = {}
        for x in db.external_ids.values():
            by.setdefault(x.channel_id, []).append(x)
        cache = (sig, by)
        db.__dict__['_ids_cache'] = cache
    return cache[1]


def family_name(db: Database, cid: str) -> str:
    """A name in the iptv-org form (`France3.fr`) used to tell brands and numbered sister channels apart
    (harvest.duplicates): the iptv-org channel ID, else one made from the slug; an edition takes its channel's."""
    ident = iptv_id(db, cid)
    if ident:
        return ident.split('@')[0]
    c = db.channels.get(cid)
    if c is None:
        return cid
    if c.parent and c.parent in db.channels and c.status != 'merged':
        return family_name(db, c.parent)
    base, _, cc = c.slug.rpartition('.')
    return f'{base.replace("-", "")}.{cc}'


def unit(db: Database, c: Channel) -> dict:
    """A channel or edition as the harvest and the sources see it: {id, name, alt_names, website, country, parent,
    iptv (its iptv-org ID or ''), channel (family name), feed (its iptv-org feed or '')}."""
    ident = iptv_id(db, c.id)
    return {'id': c.id, 'name': c.name, 'alt_names': c.alias_list, 'website': c.website, 'country': c.country,
            'parent': c.parent if c.status != 'merged' else '', 'iptv': ident, 'channel': family_name(db, c.id),
            'feed': ident.partition('@')[2]}


def units(db: Database, cc: str) -> list[dict]:
    """The active channels of a country, each followed by its editions (editions of a channel of another country
    broadcast here come last)."""
    here = [c for c in db.channels.values() if c.country == cc and c.status == 'active']
    mains = sorted((c for c in here if not c.parent), key=lambda c: c.name.lower())
    editions: dict[str, list[Channel]] = {}
    for c in here:
        if c.parent:
            editions.setdefault(c.parent, []).append(c)
    out = []
    for m in mains:
        out.append(unit(db, m))
        out += [unit(db, e) for e in sorted(editions.pop(m.id, []), key=lambda e: e.name.lower())]
    out += [unit(db, e) for es in editions.values() for e in sorted(es, key=lambda e: e.name.lower())]
    return out


def add_channel(db: Database, name: str, country: str, *, aliases=(), status: str = 'active', parent: str = '',
                website: str = '', fallback: str = '', timeshift: int | str = '', timezone: str = '',
                category: str = '') -> Channel:
    country = country.lower()
    c = Channel(new_id(db.channels), make_slug(name, country, {x.slug for x in db.channels.values()}, fallback),
                name, ';'.join(a for a in aliases if a and a != name), country, status, parent=parent,
                timeshift=str(timeshift or ''), timezone=timezone, category=category, website=website,
                added=today())
    db.channels[c.id] = c
    return c


def map_id(db: Database, channel: Channel, source: str, external_id: str, method: str) -> None:
    db.external_ids[(source, external_id)] = ExternalId(channel.id, source, external_id, method, today())
    db.__dict__.pop('_ids_cache', None)


QUALITY_FEED = re.compile(r'^(SD|HD|FHD|UHD|QHD|4K|8K|HDR|H265|HEVC|1080p?|720p?|Plus\d+)$', re.IGNORECASE)  # quality, +1


def iptv_units(iptv, cc: str) -> list[dict]:
    """The open iptv-org channels of a country and their editions (feeds other than the main one, quality and
    timeshift versions excepted), each as {id, channel, feed, name, alt_names, website}; an edition is named after
    its channel ("France 3 Alsace")."""
    out = []
    feeds: dict[str, list[dict]] = {}
    for (channel, fid), f in iptv.feeds.items():
        if not f.get('is_main') and not QUALITY_FEED.match(fid):     # TF1@HD uses the logo of TF1
            feeds.setdefault(channel, []).append(dict(f, id=fid))
    for c in sorted(iptv.country_channels(cc), key=lambda c: c['name'].lower()):
        out.append(dict(c, channel=c['id'], feed=''))
        for f in sorted(feeds.get(c['id'], []), key=lambda f: f['id']):
            name = f.get('name') or f['id']
            out.append({'id': f'{c["id"]}@{f["id"]}', 'channel': c['id'], 'feed': f['id'],
                        'name': name if name.lower().startswith(c['name'].lower()) else f'{c["name"]} {name}',
                        'alt_names': [], 'website': c.get('website') or ''})
    return out


def _iptv_country(record: dict, logo_id: str) -> str:
    return (record.get('country') or logo_id.split('@')[0].rsplit('.', 1)[-1]).lower()


def edition_country(feed: dict, default: str) -> str:
    """The country an edition is broadcast in: the only country of its iptv-org broadcast area (`c/BG`), else its
    channel's (a region `s/AU-QLD`, several countries or none)."""
    areas = {a[2:].lower() for a in feed.get('broadcast_area') or () if a.startswith('c/')}
    others = [a for a in feed.get('broadcast_area') or () if not a.startswith(('c/', 's/'))]
    if len(areas) == 1 and not others:
        cc = areas.pop()
        if re.match(r'^[a-z]{2}$', cc):
            return cc
    return default


def refresh_editions(db: Database, iptv) -> int:
    """Editions loaded from iptv-org and never edited here (`updated` empty) follow their iptv-org broadcast country;
    their slug follows. Returns the number changed."""
    changed = 0
    slugs = {c.slug for c in db.channels.values()}
    for x in [x for x in db.external_ids.values() if x.source == 'iptv-org-feed' and x.method == 'import']:
        c = db.channels.get(x.channel_id)
        channel, _, fid = x.external_id.partition('@')
        feed = iptv.feeds.get((channel, fid))
        if c is None or c.updated or feed is None:
            continue
        parent = db.channels.get(c.parent)
        cc = edition_country(feed, parent.country if parent else c.country)
        if cc != c.country:
            slugs.discard(c.slug)
            c.country, c.slug = cc, make_slug(c.name, cc, slugs, fallback=x.external_id.replace('@', ' '))
            slugs.add(c.slug)
            changed += 1
    return changed


def edition_twin(db: Database, parent: Channel, name: str) -> Channel | None:
    """The edition of `parent` that an iptv-org feed new to us already is: active, of this name as a slug, with no
    iptv-org ID. On 2026-12-10 the import registered 10 US station editions a second time (Fox KLJB, CBS WTVF...)
    that had been added here on 2026-11-27 (#408). None when there is none, or several."""
    key, ids = slug_base(name), _ids(db)
    hits = [c for c in db.channels.values()
            if c.parent == parent.id and c.status == 'active' and slug_base(c.name) == key
            and not any(x.source.startswith('iptv-org') for x in ids.get(c.id, ()))]
    return hits[0] if len(hits) == 1 else None


def unmapped_twin(db: Database, names, country: str) -> Channel | None:
    """The channel of the registry that an iptv-org channel new to us already is: active, not an edition, of this
    country, with no iptv-org ID (current or former), whose name or one of its aliases is one of `names` once
    written as a slug. None when there is none, or several (not guessed). On 2026-12-12 the import registered 22
    channels a second time (Ligue 1+, Canal+ Live 7 to 19, the RMC channels...) that had been added here from TV
    guides two weeks before iptv-org listed them."""
    keys = {slug_base(n) for n in names if n} - {''}
    if not keys:
        return None
    ids = _ids(db)
    hits = [c for c in db.channels.values()
            if c.country == country and c.status == 'active' and not c.parent
            and not any(x.source.startswith('iptv-org') for x in ids.get(c.id, ()))
            and keys & {slug_base(n) for n in [c.name, *c.alias_list]}]
    return hits[0] if len(hits) == 1 else None


def init(db: Database, iptv, countries) -> dict[str, int]:
    """Every iptv-org channel and edition we need gets a registry row and its iptv-org ID: the channels and editions
    of the followed countries, the main channel of each edition, and the channels they were replaced by (the first
    load, before step 2, also took every iptv-org channel that had a logo here). Rows already mapped are left as they are: running it again only adds what is missing."""
    wanted: dict[str, dict] = {}
    for cc in countries:
        for u in iptv_units(iptv, cc):
            wanted[u['id']] = u
    for u in list(wanted.values()):                            # the main channel of every edition
        if u['feed'] and u['channel'] not in wanted:
            wanted[u['channel']] = {'id': u['channel'], 'channel': u['channel'], 'feed': ''}
    for u in list(wanted.values()):                            # the channel a closed one was replaced by
        target = (iptv.channels.get(u['channel']) or {}).get('replaced_by') or ''
        target = target.split('@')[0]
        if target in iptv.channels and target not in wanted:
            wanted[target] = {'id': target, 'channel': target, 'feed': ''}
    stats = {'channels': 0, 'editions': 0, 'matched': 0, 'already': 0}
    for logo_id in sorted(wanted, key=lambda i: ('@' in i, i.lower())):   # channels first: editions need them
        u = wanted[logo_id]
        if by_logo_id(db, logo_id) is not None:
            stats['already'] += 1
            continue
        rec = iptv.channels.get(u['channel']) or {}
        country = _iptv_country(rec, logo_id)
        if u['feed']:
            parent = by_logo_id(db, u['channel'])
            feed = iptv.feeds.get((u['channel'], u['feed'])) or {}
            name = u.get('name') or feed.get('name') or u['feed']
            base = rec.get('name') or u['channel'].split('.')[0]
            if not name.lower().startswith(base.lower()):
                name = f'{base} {name}'
            twin = edition_twin(db, parent, name)
            if twin is not None:                                  # added here before iptv-org listed it
                map_id(db, twin, 'iptv-org-feed', logo_id, 'match')
                stats['matched'] += 1
                continue
            c = add_channel(db, name, edition_country(feed, parent.country),
                            status=parent.status if parent.status == 'closed' else 'active',
                            parent=parent.id, website=rec.get('website') or '', fallback=logo_id.replace('@', ' '))
            map_id(db, c, 'iptv-org-feed', logo_id, 'import')
            stats['editions'] += 1
        else:
            status = 'closed' if rec.get('closed') or rec.get('replaced_by') else 'active'
            twin = unmapped_twin(db, [rec.get('name') or '', *(rec.get('alt_names') or ())], country)
            if twin is not None and status == 'active':      # added here before iptv-org listed it: same channel
                map_id(db, twin, 'iptv-org', logo_id, 'match')
                stats['matched'] += 1
                continue
            c = add_channel(db, rec.get('name') or logo_id.split('.')[0], country, aliases=rec.get('alt_names') or (),
                            status=status, website=rec.get('website') or '', fallback=logo_id.split('.')[0])
            map_id(db, c, 'iptv-org', logo_id, 'import')
            stats['channels'] += 1
    for logo_id, u in wanted.items():                          # replaced channels: merged into their successor
        target = ((iptv.channels.get(u['channel']) or {}).get('replaced_by') or '').split('@')[0]
        c, new = by_logo_id(db, logo_id), by_logo_id(db, target) if target else None
        if not u['feed'] and c is not None and new is not None and c.status != 'merged' and new.id != c.id:
            c.status, c.parent = 'merged', new.id
    stats['country changed'] = refresh_editions(db, iptv)
    return stats


def twice(db: Database, warnings: list[str]) -> list[str]:
    """Channels registered twice: active rows of one country with the same name (as a slug), the same parent and
    the same timeshift. An error, so that no change adding one is merged (December 2026: 39 such pairs, made by the
    iptv-org import and by requests, each splitting a channel's guide in two); a warning only when every row of the
    group has an iptv-org ID of its own (iptv-org itself lists them apart, as LoveHipHop.us and LoveandHipHop.us)."""
    groups: dict[tuple, list[Channel]] = {}
    for c in db.channels.values():
        if c.status == 'active':
            groups.setdefault((slug_base(c.name), c.country, c.parent, c.timeshift), []).append(c)
    errors, ids = [], _ids(db)
    for (_, cc, _, _), rows in sorted(groups.items()):
        if len(rows) < 2:
            continue
        rows.sort(key=lambda c: (c.added, c.id))
        own = [next((x.external_id for x in ids.get(c.id, ()) if x.source in ('iptv-org', 'iptv-org-feed')), '')
               for c in rows]
        line = (f'data/channels.csv {", ".join(c.id for c in rows)}: "{rows[0].name}" ({cc}) is registered '
                f'{len(rows)} times')
        if all(own) and len(set(own)) == len(own):
            warnings.append(f'{line}, each with its own iptv-org ID ({", ".join(own)})')
        else:
            errors.append(f'{line}: keep one, `logos channel-delete <other> --into <kept>`')
    return errors


def delete_twin(db: Database, c: Channel, into: Channel) -> list[str]:
    """Delete `c`, a channel registered twice, into `into`, the row kept: its iptv-org and Wikidata IDs move to
    `into` (unless `into` has one of that source), its name and aliases become aliases of `into`, its website fills an
    empty one. Refused (the reasons returned, nothing changed) unless both are of one country, `into` is not merged,
    their names are the same as a slug (or one is an alias of the other), and `c` has no logo and no edition."""
    names = {slug_base(n) for n in [c.name, *c.alias_list]} - {''}
    problems = []
    if c.id == into.id:
        problems.append('the row kept is the row deleted')
    if c.country != into.country:
        problems.append(f'{c.id} is of {c.country}, {into.id} of {into.country}')
    if into.status == 'merged':
        problems.append(f'{into.id} is merged: give the channel it merged into')
    if not names & {slug_base(n) for n in [into.name, *into.alias_list]}:
        problems.append(f'"{c.name}" and "{into.name}" are not the same name: not a channel registered twice')
    if any(k[0] == c.id for k in db.logos):
        problems.append(f'{c.id} has a logo: `logos remove {c.id}` first, or keep the row that has it')
    if any(x.parent == c.id for x in db.channels.values()):
        problems.append(f'{c.id} has editions or rows merged into it: give them the row kept first')
    if problems:
        return problems
    held = {x.source for x in _ids(db).get(into.id, ())}
    for x in list(_ids(db).get(c.id, ())):
        del db.external_ids[(x.source, x.external_id)]
        if x.source not in held:
            map_id(db, into, x.source, x.external_id, 'review')
    db.__dict__.pop('_ids_cache', None)
    extra = [n for n in [c.name, *c.alias_list] if n and slug_base(n) != slug_base(into.name)
             and n not in into.alias_list]
    if extra:
        into.aliases = ';'.join([*into.alias_list, *extra])
    if c.website and not into.website:
        into.website = c.website
    into.updated = today()
    del db.channels[c.id]
    return []


TIMESHIFT_MAX = 48


def timeshift_problems(db: Database, c: Channel) -> list[str]:
    """A timeshift channel repeats its parent N hours later: N from 1 to 48, a parent that is an active channel
    and not a timeshift itself."""
    if not c.timeshift:
        return []
    if not c.timeshift.isdigit() or not 1 <= int(c.timeshift) <= TIMESHIFT_MAX:
        return [f'timeshift `{c.timeshift}` must be a whole number of hours from 1 to {TIMESHIFT_MAX}']
    if c.status == 'merged':
        return ['a merged channel has no timeshift']
    parent = db.channels.get(c.parent)
    if parent is None or parent.id == c.id:
        return ['a timeshift needs the channel it repeats (parent)']
    if parent.status != 'active':
        return [f'the channel it repeats ({parent.id}) is {parent.status}']
    if parent.timeshift:
        return [f'the channel it repeats ({parent.id}) is a timeshift itself: give its parent']
    return []


# Time zones and categories ----------------------------------------------------------------------------------------
#
# Every row has the IANA time zone it is broadcast in (an edition may be in another zone than its channel: US East
# and West feeds, Canal+ Antilles), and every channel one category of data/categories.csv (an edition with none takes
# its channel's). Both come from iptv-org (`fill`: `channels-init` fills the rows it registers, `channels-fill` every
# row): the zone of the channel's feed (feeds.json `timezones`), the category from iptv-org's categories mapped to
# ours; a channel edited here (`updated`) only gets what it lacks. What iptv-org does not give is set by the daily
# review (`channel-edit`), never guessed.

# iptv-org category -> ours (https://iptv-org.github.io/api/categories.json)
IPTV_CATEGORIES = {
    'general': 'general', 'public': 'general',
    'news': 'news', 'weather': 'news', 'business': 'news', 'legislative': 'news',
    'sports': 'sports', 'outdoor': 'sports',
    'movies': 'movies', 'series': 'movies', 'classic': 'movies',
    'entertainment': 'entertainment', 'comedy': 'entertainment', 'family': 'entertainment',
    'interactive': 'entertainment', 'relax': 'entertainment',
    'kids': 'kids', 'animation': 'kids',
    'documentary': 'knowledge', 'science': 'knowledge', 'education': 'knowledge', 'culture': 'knowledge',
    'travel': 'knowledge',
    'music': 'music',
    'lifestyle': 'lifestyle', 'cooking': 'lifestyle', 'auto': 'lifestyle', 'woman': 'lifestyle',
    'religious': 'religion',
    'shop': 'shopping',
    'xxx': 'adult',
}
# a channel with several iptv-org categories gets the most specific of ours (a kids' news channel is a kids' channel)
CATEGORY_PRIORITY = ('adult', 'shopping', 'religion', 'kids', 'news', 'sports', 'music', 'movies', 'knowledge',
                     'lifestyle', 'entertainment', 'general')
LANGUAGE_RE = re.compile(r'^[a-z]{2,3}(-[a-z]{2})?$')     # ISO 639-1, or with a region where names differ (`pt-br`)
TZ_COUNTRY = {'uk': 'GB'}                       # iptv-org's country code -> ISO 3166 (zone.tab)


def category_from_iptv(categories) -> str:
    """Our category for a list of iptv-org categories: the first of CATEGORY_PRIORITY among them, '' for none."""
    ours = {IPTV_CATEGORIES[x] for x in categories or () if x in IPTV_CATEGORIES}
    return next((x for x in CATEGORY_PRIORITY if x in ours), '')


@functools.cache
def time_zones() -> frozenset[str]:
    """Every IANA time zone (the `tzdata` package: Windows has no zone database of its own)."""
    return frozenset(zoneinfo.available_timezones())


@functools.cache
def country_zones() -> dict[str, tuple[str, ...]]:
    """ISO country code (lowercase) -> its time zones, from the zone.tab of the IANA database."""
    text = (importlib.resources.files('tzdata') / 'zoneinfo' / 'zone.tab').read_text(encoding='utf-8')
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        if line and not line.startswith('#'):
            cc, _, zone = line.split('\t')[:3]
            out.setdefault(cc.lower(), []).append(zone)
    return {k: tuple(v) for k, v in out.items()}


def zones_of(country: str) -> tuple[str, ...]:
    return country_zones().get(TZ_COUNTRY.get(country, country.upper()).lower(), ())


# The zone of a US station follows its city (iptv-org's feed `broadcast_area`, `ct/USLAX`, gives it; its
# `timezones` are often another continent's: America/Santiago for Los Angeles): its state's zone, or for a city of a
# state of two zones, the one of that city when it is not the state's main one.
_E, _C, _M, _P = 'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles'
US_STATE_ZONES = {
    'AL': _C, 'AK': 'America/Anchorage', 'AZ': 'America/Phoenix', 'AR': _C, 'CA': _P, 'CO': _M, 'CT': _E, 'DE': _E,
    'DC': _E, 'FL': _E, 'GA': _E, 'HI': 'Pacific/Honolulu', 'ID': 'America/Boise', 'IL': _C,
    'IN': 'America/Indiana/Indianapolis', 'IA': _C, 'KS': _C, 'KY': _E, 'LA': _C, 'ME': _E, 'MD': _E, 'MA': _E,
    'MI': 'America/Detroit', 'MN': _C, 'MS': _C, 'MO': _C, 'MT': _M, 'NE': _C, 'NV': _P, 'NH': _E, 'NJ': _E,
    'NM': _M, 'NY': _E, 'NC': _E, 'ND': _C, 'OH': _E, 'OK': _C, 'OR': _P, 'PA': _E, 'RI': _E, 'SC': _E, 'SD': _C,
    'TN': _C, 'TX': _C, 'UT': _M, 'VT': _E, 'VA': _E, 'WA': _P, 'WV': _E, 'WI': _C, 'WY': _M,
    'PR': 'America/Puerto_Rico', 'GU': 'Pacific/Guam', 'VI': 'America/St_Thomas', 'AS': 'Pacific/Pago_Pago',
    'MP': 'Pacific/Saipan'}
US_CITY_ZONES = {                     # (state, city as iptv-org names it) in the other zone of a state of two
    **{('FL', x): _C for x in ('Pensacola', 'Fort Walton Beach', 'Destin', 'Panama City', 'Panama City Beach',
                               'Marianna', 'Crestview', 'Niceville')},
    **{('ID', x): _P for x in ("Coeur d'Alene", 'Lewiston', 'Moscow', 'Sandpoint')},
    **{('IN', x): _C for x in ('Evansville', 'Gary', 'Hammond', 'Michigan City', 'Merrillville', 'Valparaiso')},
    **{('KS', x): _M for x in ('Goodland', 'Sharon Springs', 'Tribune', 'Syracuse')},
    **{('KY', x): _C for x in ('Bowling Green', 'Paducah', 'Owensboro', 'Madisonville', 'Murray', 'Hopkinsville',
                               'Henderson', 'Glasgow')},
    **{('MI', x): _C for x in ('Iron Mountain', 'Menominee', 'Ironwood')},
    **{('ND', x): _M for x in ('Dickinson', 'Bowman', 'Beach')},
    **{('NE', x): _M for x in ('Scottsbluff', 'Alliance', 'Sidney', 'Gering', 'Chadron', 'Ogallala')},
    **{('OR', x): 'America/Boise' for x in ('Ontario', 'Nyssa', 'Vale')},
    **{('SD', x): _M for x in ('Rapid City', 'Lead', 'Spearfish', 'Belle Fourche', 'Eagle Butte', 'Deadwood',
                               'Sturgis', 'Hot Springs')},
    **{('TN', x): _E for x in ('Chattanooga', 'Cleveland', 'Knoxville', 'Kingsport', 'Johnson City', 'Greeneville',
                               'Clinton', 'Jellico', 'Sneedville', 'Tazewell', 'Bristol', 'Oak Ridge', 'Morristown')},
    **{('TX', x): _M for x in ('El Paso',)},
}


# The zone a national channel's schedule is given in, for a country of several zones: when iptv-org gives a feed
# of that country alone a zone of another continent (Music Choice: Australia/Melbourne), it is a mistake of its data.
MAIN_ZONES = {
    'ar': 'America/Argentina/Buenos_Aires', 'au': 'Australia/Sydney', 'br': 'America/Sao_Paulo',
    'ca': 'America/Toronto', 'cd': 'Africa/Kinshasa', 'cl': 'America/Santiago', 'cn': 'Asia/Shanghai',
    'cy': 'Asia/Nicosia', 'de': 'Europe/Berlin', 'ec': 'America/Guayaquil', 'es': 'Europe/Madrid',
    'gl': 'America/Nuuk', 'id': 'Asia/Jakarta', 'kz': 'Asia/Almaty', 'mn': 'Asia/Ulaanbaatar',
    'mx': 'America/Mexico_City', 'my': 'Asia/Kuala_Lumpur', 'nz': 'Pacific/Auckland', 'pf': 'Pacific/Tahiti',
    'pg': 'Pacific/Port_Moresby', 'pt': 'Europe/Lisbon', 'ru': 'Europe/Moscow', 'ua': 'Europe/Kyiv',
    'us': 'America/New_York', 'uz': 'Asia/Tashkent'}


def area_zones(c: Channel, feed: dict, iptv) -> tuple[list[str], bool]:
    """The zones a channel may be in, from its feed's broadcast area: those of its US cities (True: exact), else
    those of its own country and of the countries of the area (False)."""
    areas = feed.get('broadcast_area') or ()
    cities = [iptv.cities.get(a[3:]) if a.startswith('ct/') else {'country': 'US', 'subdivision': a[2:], 'name': ''}
              for a in areas if a.startswith(('ct/', 's/US-'))]
    states = [((x or {}).get('subdivision') or '').removeprefix('US-') for x in cities]
    if cities and len(cities) == len(areas) and all(x and x.get('country') == 'US' and s in US_STATE_ZONES
                                                    for x, s in zip(cities, states)):
        out = []
        for x, s in zip(cities, states):
            z = US_CITY_ZONES.get((s, x['name']), US_STATE_ZONES[s])
            if z not in out:
                out.append(z)
        return out, True
    ccs = [c.country]
    for a in feed.get('broadcast_area') or ():
        if a.startswith(('c/', 's/', 'ct/')):
            ccs.append(a.split('/')[1][:2].lower())
        elif a.startswith('r/'):
            ccs += [x.lower() for x in (getattr(iptv, 'regions', {}).get(a[2:]) or {}).get('countries') or ()]
    out = []
    for cc in ccs:
        out += [z for z in zones_of('uk' if cc == 'gb' else cc) if z not in out]
    return out, False


def feed_of(db: Database, iptv, c: Channel, main_feeds: dict | None = None) -> dict:
    """The iptv-org feed of a row: its edition's, or its channel's main feed; {} when it has none."""
    channel, _, fid = iptv_id(db, c.id).partition('@')
    main_feeds = _main_feeds(iptv) if main_feeds is None else main_feeds
    return (iptv.feeds.get((channel, fid)) if fid else main_feeds.get(channel)) or {}


def category_of(db: Database, c: Channel) -> str:
    """The category shown for a channel: its own, else its channel's for an edition (followed up the parents)."""
    seen = set()
    while c is not None and c.id not in seen:
        if c.category:
            return c.category
        seen.add(c.id)
        c = db.channels.get(c.parent) if c.parent and c.status != 'merged' else None
    return ''


def _main_feeds(iptv) -> dict[str, dict]:
    return {channel: f for (channel, _), f in iptv.feeds.items() if f.get('is_main')}


def fill(db: Database, iptv, only=None) -> dict[str, int]:
    """Time zone and category from iptv-org (see above), for every row or the rows of `only` (IDs). A row not edited
    here (`updated` empty) follows iptv-org; an edited one only gets what it lacks; nothing is ever emptied.
    `updated` is never set here: it means edited by a person. Returns how many rows got or changed each field."""
    main_feeds = _main_feeds(iptv)
    stats = {'timezone': 0, 'category': 0}
    # parents first: an edition without a zone of its own takes its channel's
    for c in sorted(db.channels.values(), key=lambda c: (bool(c.parent), c.slug)):
        if c.status == 'merged' or (only is not None and c.id not in only):
            continue
        channel, _, fid = iptv_id(db, c.id).partition('@')
        feed = feed_of(db, iptv, c, main_feeds)
        zones, local = feed.get('timezones') or [], zones_of(c.country)
        allowed, exact = area_zones(c, feed, iptv)
        parent = db.channels[c.parent].timezone if c.parent in db.channels else ''
        if exact:                                        # a US station: its city's zone
            zone = next((z for z in zones if z in allowed), allowed[0])
        else:                                            # the feed's zone of the country, then of the area
            own = 'GB' if c.country == 'uk' else c.country.upper()
            national = all(a in (f'c/{own}', 'c/UK') if c.country == 'uk' else
                           a == f'c/{own}' or a.startswith((f's/{own}-', f'ct/{own}'))
                           for a in feed.get('broadcast_area') or ())
            zone = (next((z for z in zones if z in local), '') or next((z for z in zones if z in allowed), '')
                    or (local[0] if len(local) == 1 else '')
                    or (MAIN_ZONES.get(c.country, '') if zones and national else '') or parent
                    or (zones[0] if zones else ''))
        category = '' if fid else category_from_iptv((iptv.channels.get(channel) or {}).get('categories'))
        for name, value in (('timezone', zone), ('category', category)):
            if value and value != getattr(c, name) and (not c.updated or not getattr(c, name)):
                setattr(c, name, value)
                stats[name] += 1
    return stats


def labels_problems(db: Database) -> list[str]:
    """data/categories.csv, data/category_labels.csv and the languages of data/countries.csv: every category has an
    English name, and a name in every language of a followed country."""
    errors = []
    for cid in db.categories:
        if not re.match(r'^[a-z]+$', cid):
            errors.append(f'data/categories.csv: `{cid}` must be lowercase letters')
        if not db.category_labels.get((cid, 'en'), '').strip():
            errors.append(f'data/category_labels.csv: `{cid}` has no English name')
    for (cid, lang), label in sorted(db.category_labels.items()):
        if cid not in db.categories:
            errors.append(f'data/category_labels.csv: `{cid}` is not a category of data/categories.csv')
        if not LANGUAGE_RE.match(lang):
            errors.append(f'data/category_labels.csv: language `{lang}` must be an ISO 639-1 code (`fr`, `pt-br`)')
        if not label.strip():
            errors.append(f'data/category_labels.csv: `{cid}` has an empty name in `{lang}`')
    for cc, langs in sorted(db.languages.items()):
        for lang in langs:
            if not LANGUAGE_RE.match(lang):
                errors.append(f'data/countries.csv {cc}: language `{lang}` must be an ISO 639-1 code (`fr`, `pt-br`)')
                continue
            missing = [cid for cid in db.categories                     # `pt-br` may take the names of `pt`
                       if not any(db.category_labels.get((cid, x), '').strip() for x in {lang, lang.split('-')[0]})]
            if missing:
                errors.append(f'data/countries.csv {cc}: no name in `{lang}` for {", ".join(missing)} '
                              '(data/category_labels.csv)')
    return errors


def zone_problems(db: Database, c: Channel) -> list[str]:
    """Errors of a row's time zone and category: an IANA zone and a code of data/categories.csv."""
    out = []
    if c.timezone and c.timezone not in time_zones():
        out.append(f'time zone `{c.timezone}` is not an IANA time zone (`Europe/Paris`)')
    if c.category and db.categories and c.category not in db.categories:
        out.append(f'category `{c.category}` is not one of {", ".join(db.categories)}')
    return out


# Channels added here (by a request or `channel-add`, no iptv-org ID) since this day must come with their time zone
# and category (an edition: its channel's category); iptv-org's channels are completed by `fill` and the review.
STRICT_SINCE = '2026-12-18'


def strict_problems(db: Database, c: Channel) -> list[str]:
    """What an active channel added here since STRICT_SINCE lacks: its time zone, its category. Only once the
    registry has its categories (data/categories.csv)."""
    if (not db.categories or c.status != 'active' or c.added < STRICT_SINCE
            or any(x.source in ('iptv-org', 'iptv-org-feed') for x in _ids(db).get(c.id, ()))):
        return []
    out = []
    if not c.timezone:
        out.append('a channel added here needs its time zone (--timezone, `Europe/Paris`)')
    if not category_of(db, c):
        out.append(f'a channel added here needs its category (--category: {", ".join(db.categories)}), '
                   "unless it is an edition (its channel's)")
    return out


def zone_doubtful(db: Database, c: Channel, iptv=None, main_feeds=None) -> bool:
    """A zone that is neither one of the channel's country nor of its broadcast area (with iptv-org's data; without
    it, of its country), never confirmed here (`updated` empty)."""
    if not c.timezone or c.updated or not zones_of(c.country):
        return False
    if iptv is None:
        return c.timezone not in zones_of(c.country)
    return c.timezone not in area_zones(c, feed_of(db, iptv, c, main_feeds), iptv)[0]


def zone_warnings(db: Database, iptv=None) -> list[str]:
    """What the daily review completes: active rows without a time zone, active channels without a category (an
    edition takes its channel's), time zones outside the channel's country and broadcast area. One line each, with a
    few examples."""
    main_feeds = _main_feeds(iptv) if iptv is not None else None
    def line(rows: list[Channel], what: str) -> list[str]:
        if not rows:
            return []
        rows.sort(key=lambda c: c.slug)
        shown = ', '.join(f'{c.id} ({c.name}{", " + c.timezone if "outside" in what else ""})'
                          for c in rows[:5])
        return [f'data/channels.csv: {len(rows)} active channel(s) {what}, e.g. {shown}']
    active = [c for c in db.channels.values() if c.status == 'active']
    no_zone = [c for c in active if not c.timezone]
    no_category = [c for c in active if not category_of(db, c)] if db.categories else []
    outside = [c for c in active if zone_doubtful(db, c, iptv, main_feeds)]
    return (line(no_zone, 'without a time zone') + line(no_category, 'without a category')
            + line(outside, "with a time zone outside the channel's country"
                   + (' and broadcast area' if iptv is not None else '')))


def check(db: Database, warnings: list[str] | None = None, iptv=None) -> list[str]:
    """Errors of data/channels.csv and data/external_ids.csv, and logos of no registry channel."""
    errors = []
    warnings = [] if warnings is None else warnings
    slugs: dict[str, str] = {}
    for c in db.channels.values():
        where = f'data/channels.csv {c.id}'
        if not ID_RE.match(c.id):
            errors.append(f'{where}: malformed ID (ch_ + 10 characters of {ALPHABET})')
        if not SLUG_RE.match(c.slug):
            errors.append(f'{where}: malformed slug `{c.slug}`')
        elif c.slug in slugs:
            errors.append(f'{where}: slug `{c.slug}` already used by {slugs[c.slug]}')
        slugs[c.slug] = c.id
        if not c.name.strip():
            errors.append(f'{where}: name missing')
        if not re.match(r'^[a-z]{2}$', c.country) or not c.slug.endswith(f'.{c.country}'):
            errors.append(f'{where}: country `{c.country}` must be a two-letter code ending the slug')
        if c.status not in STATUSES:
            errors.append(f'{where}: unknown status `{c.status}` ({", ".join(STATUSES)})')
        if c.parent and (c.parent == c.id or c.parent not in db.channels):
            errors.append(f'{where}: parent `{c.parent}` is not another channel of the registry')
        if c.status == 'merged' and not c.parent:
            errors.append(f'{where}: a merged channel needs the channel it became (parent)')
        errors += [f'{where}: {e}' for e in timeshift_problems(db, c)]
        errors += [f'{where}: {e}' for e in zone_problems(db, c) + strict_problems(db, c)]
        if not DATE_RE.match(c.added) or (c.updated and not DATE_RE.match(c.updated)):
            errors.append(f'{where}: dates must be YYYY-MM-DD')
    errors += twice(db, warnings)
    errors += labels_problems(db)
    warnings += zone_warnings(db, iptv)
    for x in db.external_ids.values():
        where = f'data/external_ids.csv {x.source}:{x.external_id}'
        if x.channel_id not in db.channels:
            errors.append(f'{where}: unknown channel `{x.channel_id}`')
        if x.source not in SOURCES:
            errors.append(f'{where}: unknown source ({", ".join(SOURCES)}; guide IDs are not stored)')
        elif not SOURCES[x.source].match(x.external_id):
            errors.append(f'{where}: malformed ID')
        if x.method not in METHODS:
            errors.append(f'{where}: unknown method `{x.method}` ({", ".join(METHODS)})')
    for lg in db.logos.values():
        if lg.channel not in db.channels:
            errors.append(f'data/logos.csv {lg.stem}: not a channel of the registry (data/channels.csv)')
    return errors
