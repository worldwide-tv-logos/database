"""DataForSEO (https://dataforseo.com, paid, pay as you go): Google's results, read through its API.

- `find`: Google Images for `"<brand>" channel logo` (live mode, one SERP of up to 100 images per channel, about
  0.002 USD), in the country's location and language. The brand is the name without the edition's country or
  quality ("BBC Four Ireland HD" -> "BBC Four"), in quotes so that Google keeps it whole (unquoted, "W Ireland" gave
  the logo of the WEEE Forum and "Kingdom TV" the one of a series). Results ordered: the images that name the brand (each
  of its words in their address or title), then the channel's website, then the files that say they are a logo (SVG,
  "logo" in their address), then Google's order (logos first alone put on 2026-12-08 the logos of other companies of
  the same pages first: Sky Group for Sky Nature, a garage for Dave, the platform Saorview for Near TV); JPEG files that do not say so
  are left out (on the hunt of Ireland of 2026-12-07 they were photos: BBC programmes, Sky Sports racing, imgur and
  reddit captures), and so are the old versions of Wikimedia files (/archive/). Asked before DuckDuckGo, which is then asked only when this
  source gives nothing (no key, an error, no result): Google's images are better ranked than DuckDuckGo's, which on
  the hunt of Ireland of 2026-12-07 gave photos, memes and posters for 12 of its 16 candidates. Results without
  their size (the API gives none): the harvest checks it when it downloads them.
- `reverse`: Google's search by image (tasks posted with high priority, then read when ready, about 0.0012 USD
  each, usually ready within a minute) gives the pages that show an image. A candidate shown on a page of the channel's own website is a proof that
  it is on air there, even when the website cannot be read by us (harvest/proofs.py).

Credentials: DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD (the API's login and password, not the account's); without
them the source answers nothing and DuckDuckGo is asked as before. Answers cached thirty days (.cache/dataforseo).
Requests go through DataForSEO's official client (`dataforseo-client`, github.com/dataforseo/PythonClient, generated
from the API's specification); its answers are read as dictionaries (`to_dict()`).
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse

from worldwide_tv_logos import net
from worldwide_tv_logos.sources import duckduckgo, names

MAX_AGE = 30 * 86400
KEEP = 6                        # candidates returned
OK, NO_RESULT = 20000, 40102    # status codes of the API: done, "No Search Results"
TASK_DONE = 20000
# refusals of the account itself, given per task with HTTP 200: every call would get them, so the source is off for
# the run. 40207: "Access denied. Your IP is not whitelisted" (an IP whitelist set in the account's API access
# panel: GitHub's runners change IP at every run, the whitelist must be off); 40200: payment required.
ACCOUNT_REFUSED = {40200, 40207}
FALLBACK_LOCATION = 'United States'
REVERSE_WAIT = 300.0            # seconds to wait for the searches by image of one harvest
REVERSE_POLL = 10.0
HIGH_PRIORITY = 2               # the API's high priority: twice the price, ready in about a minute instead of several
RETRY = {40101, 50000}          # "Internal SE Server Error", "Internal Error": asked again once
RETRY_AFTER = 5.0
pause = time.sleep              # replaced in tests
BATCH = 100                     # tasks per request (the API's limit)
TIMEOUT = 120.0


def credentials() -> tuple[str, str] | None:
    login, password = os.environ.get('DATAFORSEO_LOGIN', ''), os.environ.get('DATAFORSEO_PASSWORD', '')
    return (login, password) if login and password else None


_refused = [False]              # the credentials were refused once: not asked again in this run


def enabled() -> bool:
    return credentials() is not None and not _refused[0]


def _serp():
    """The client's SERP API, logged in."""
    from dataforseo_client import api_client, configuration
    from dataforseo_client.api.serp_api import SerpApi
    creds = credentials()
    if creds is None:
        raise net.DownloadError('DataForSEO: no credentials (DATAFORSEO_LOGIN, DATAFORSEO_PASSWORD)')
    return SerpApi(api_client.ApiClient(configuration.Configuration(username=creds[0], password=creds[1])))


serp = _serp                    # replaced in tests


def _message(body) -> str:
    """The API's own message in an error body ({"status_code": ..., "status_message": ...}), on one line."""
    import json
    try:
        data = json.loads(body or '{}')
        return f'{data.get("status_code")} {data.get("status_message")}'
    except (ValueError, TypeError, AttributeError):
        return ''


def _answer(method: str, *args) -> dict:
    """One call of the client (a method of SerpApi), its answer as a dictionary; any failure is a DownloadError."""
    from dataforseo_client.exceptions import ApiException, OpenApiException
    try:
        data = getattr(serp(), method)(*args, _request_timeout=TIMEOUT).to_dict()
    except ApiException as exc:
        if exc.status == 401:
            # wrong login or password (the account's instead of the API's): said once, then the source is off
            _refused[0] = True
            raise net.DownloadError('DataForSEO refused the credentials (401): DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD '
                                    'must be the API login and password of https://app.dataforseo.com/api-access, '
                                    "not the account's; DataForSEO is not asked again in this run") from exc
        raise net.DownloadError(f'DataForSEO: HTTP {exc.status} {_message(exc.body) or exc.reason}') from exc
    except (OpenApiException, OSError, ValueError) as exc:
        raise net.DownloadError(f'DataForSEO: {type(exc).__name__}: {str(exc).splitlines()[0]}') from exc
    if data.get('status_code') != OK:
        raise net.DownloadError(f'DataForSEO: {data.get("status_code")} {data.get("status_message")}')
    task = (data.get('tasks') or [{}])[0] or {}
    if task.get('status_code') in ACCOUNT_REFUSED:
        _refused[0] = True
        raise net.DownloadError(f'DataForSEO refused the account: {task.get("status_code")} '
                                f'{task.get("status_message")}; DataForSEO is not asked again in this run')
    return data


def _code(text: str) -> int:
    found = re.search(r'\b([45]\d{4})\b', text)
    return int(found.group(1)) if found else 0


def _images_task(query: str, location: str, language: str) -> dict:
    """The task of one search of Google Images; a passing failure of the API (RETRY) is asked again once."""
    from dataforseo_client.models.serp_google_images_live_advanced_request_info import (
        SerpGoogleImagesLiveAdvancedRequestInfo,
    )
    for attempt in (0, 1):
        try:
            task = _answer('google_images_live_advanced', [SerpGoogleImagesLiveAdvancedRequestInfo(
                keyword=query, location_name=location, language_code=language)])['tasks'][0]
        except net.DownloadError as exc:
            if attempt or _code(str(exc)) not in RETRY:
                raise
        else:
            if attempt or task.get('status_code') not in RETRY:
                return task
        pause(RETRY_AFTER)
    raise AssertionError('unreachable')


def images(query: str, location: str, language: str) -> list[dict]:
    """[{image, page, title}] of Google Images, best first; a location or language the API refuses is asked again
    in the United States, in English."""
    for loc, lang in ((location or FALLBACK_LOCATION, language or 'en'), (FALLBACK_LOCATION, 'en')):
        task = _images_task(query, loc, lang)
        if task.get('status_code') == NO_RESULT:
            return []
        if task.get('status_code') == TASK_DONE:
            items = ((task.get('result') or [{}])[0] or {}).get('items') or []
            return [{'image': i.get('source_url') or '', 'page': i.get('url') or '',
                     'title': i.get('title') or i.get('alt') or ''}
                    for i in items if i and i.get('type') == 'images_search']
        if (loc, lang) == (FALLBACK_LOCATION, 'en'):
            break
    raise net.DownloadError(f'DataForSEO: {task.get("status_code")} {task.get("status_message")}')


def _host(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or '').lower()
    return host.removeprefix('www.')


def _path(url: str) -> str:
    return urllib.parse.unquote(urllib.parse.urlsplit(url).path).lower()


def says_logo(url: str) -> bool:
    """An image whose address says it is a logo: an SVG file, or "logo" in its address (a collage or a product
    photo of the channel's website is shown there too, but its file is not named so)."""
    return _path(url).endswith('.svg') or 'logo' in url.lower()


def usable(hit: dict) -> bool:
    url = (hit.get('image') or '').lower()
    path = _path(url)
    if path.endswith(('.jpg', '.jpeg')) and 'logo' not in url:
        return False                                    # photos: logos are drawings (SVG, PNG)
    if 'upload.wikimedia.org' in url and '/archive/' in path:
        return False                                    # an older version of a Wikimedia file
    return url.startswith('https://') and not any(s in url for s in duckduckgo.SKIP) \
        and not any(s in (hit.get('page') or '').lower() for s in duckduckgo.SKIP)


def clean(url: str) -> str:
    """The image's address without what only tracks the visit (Wikimedia's ?utm_source=...)."""
    if 'upload.wikimedia.org/' in url:
        return url.split('?', 1)[0]
    return url


EDITION_WORDS = re.compile(r'\s+(?:HD|UHD|FHD|SD|4K|\+\d+|TV\s*\+\d+)$', re.IGNORECASE)


def brand(name: str, country: str) -> str:
    """The name a channel's logo is known by: without the quality, timeshift and country of the edition ("BBC Four
    Ireland HD" -> "BBC Four"); the whole name when what is left is too short to be searched ("W Ireland")."""
    out = name.strip()
    while True:
        before = out
        out = EDITION_WORDS.sub('', out).strip()
        if country and out.lower().endswith(' ' + country.lower()):
            out = out[:-len(country)].strip()
        if out == before:
            break
    return out if len(names.key(out)) >= 3 else name.strip()


def query_of(unit: dict, country: str, ambiguous: bool) -> str:
    """`"<brand>" channel logo`, with the country for a name shared by channels of several countries."""
    name = brand(unit.get('name') or '', country)
    return f'"{name}" {country} channel logo' if ambiguous and country else f'"{name}" channel logo'


def names_brand(hit: dict, words: list[str]) -> bool:
    """Every word of the brand in the image's address (its site included: levante-tv.es/img/logo.svg) or title
    ("sky" and "nature" in Sky_Nature_(television_channel).svg; not in sky.com/sky-logo.svg nor Sky_Group_logo.webp)."""
    url = hit.get('image') or ''
    text = names.key(_host(url) + ' ' + _path(url) + ' ' + (hit.get('title') or ''))
    return bool(words) and all(w in text for w in words)


def find(unit: dict, ctx) -> list[str]:
    if not enabled():
        return []
    name = unit.get('name') or ''
    if len(names.key(name)) < 3:
        return []
    country = duckduckgo.country_name(ctx.root, ctx.cc)
    query = query_of(unit, country, bool(names.channel_keys(unit) & ctx.ambiguous))
    language = (ctx.languages or ['en'])[0]
    hits = ctx.cached('dataforseo', f'{query}|{country}|{language}', lambda: images(query, country, language),
                      MAX_AGE)
    # those that name the brand, then the channel's own website, then those that say they are a logo, then Google's
    own = _host(unit.get('website') or '')
    words = names.words(brand(name, country))
    hits = [h for h in hits if usable(h)]
    hits.sort(key=lambda h: (not names_brand(h, words),
                             not (own and (_host(h['page']) == own or _host(h['image']) == own)),
                             not says_logo(h['image'])))
    out: list[str] = []
    for h in hits:
        url = clean(h['image'])
        if url not in out:
            out.append(url)
    return out[:KEEP]


def reverse(image_urls: list[str], location: str = '', language: str = 'en', *, wait: float = REVERSE_WAIT,
            poll: float = REVERSE_POLL, sleep=time.sleep, now=time.time, log=print) -> dict[str, list[dict]]:
    """For each image URL, the pages Google shows it on: [{url, domain, title}]. Searches posted together, read when
    ready; those not ready within `wait` seconds, or failed, are left out (no proof, never an error)."""
    if not enabled() or not image_urls:
        return {}
    from dataforseo_client.models.serp_google_search_by_image_task_post_request_info import (
        SerpGoogleSearchByImageTaskPostRequestInfo,
    )
    ids: dict[str, str] = {}
    for start in range(0, len(image_urls), BATCH):
        part = image_urls[start:start + BATCH]
        tasks = [SerpGoogleSearchByImageTaskPostRequestInfo(
            image_url=u, location_name=location or FALLBACK_LOCATION, language_code=language or 'en',
            priority=HIGH_PRIORITY, tag=str(start + i)) for i, u in enumerate(part)]
        try:
            posted = _answer('google_search_by_image_task_post', tasks)['tasks']
        except net.DownloadError as exc:
            log(f'search by image unavailable ({exc})')
            return {}
        for t in posted:
            tag = ((t.get('data') or {}).get('tag'))
            if t.get('id') and tag is not None and t.get('status_code', 0) < 40000:
                ids[t['id']] = image_urls[int(tag)]
    out: dict[str, list[dict]] = {}
    deadline = now() + wait
    while ids and now() < deadline:
        sleep(poll)
        try:
            ready = [r.get('id') for t in _answer('google_search_by_image_tasks_ready')['tasks']
                     for r in (t.get('result') or []) if r]
        except net.DownloadError as exc:
            log(f'search by image: {exc}')
            continue
        for tid in [t for t in ready if t in ids]:
            url = ids.pop(tid)
            try:
                task = _answer('google_search_by_image_task_get_advanced', tid)['tasks'][0]
            except net.DownloadError as exc:
                log(f'search by image of {url}: {exc}')
                continue
            items = ((task.get('result') or [{}])[0] or {}).get('items') or []
            out[url] = [{'url': i.get('url') or '', 'domain': (i.get('domain') or '').lower(),
                         'title': i.get('title') or ''} for i in items if i and i.get('type') == 'organic']
    if ids:
        log(f'search by image: {len(ids)} search(es) not ready after {wait:.0f} s, left out')
    return out


def on_site(pages: list[dict], site_url: str) -> str:
    """The first page of `pages` on the website `site_url` (its domain or a subdomain), or ''."""
    own = _host(site_url)
    if not own:
        return ''
    for p in pages:
        host = _host(p.get('url') or '') or p.get('domain', '').removeprefix('www.')
        if host == own or host.endswith('.' + own):
            return p['url']
    return ''
