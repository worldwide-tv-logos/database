"""DataForSEO (https://dataforseo.com, paid, pay as you go): Google's results, read through its API.

- `find`: Google Images for "<channel name> logo" (live mode, one SERP of up to 100 images per channel, about
  0.002 USD), in the country's location and language. Asked before DuckDuckGo, which is then asked only when this
  source gives nothing (no key, an error, no result): Google's images are better ranked than DuckDuckGo's, which on
  the hunt of Ireland of 2026-12-07 gave photos, memes and posters for 12 of its 16 candidates. Results without
  their size (the API gives none): the harvest checks it when it downloads them.
- `reverse`: Google's search by image (standard queue only: tasks posted, then read when ready, about 0.0006 USD
  each) gives the pages that show an image. A candidate shown on a page of the channel's own website is a proof that
  it is on air there, even when the website cannot be read by us (harvest/proofs.py).

Credentials: DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD (the API's login and password, not the account's); without
them the source answers nothing and DuckDuckGo is asked as before. Answers cached thirty days (.cache/dataforseo).
Requests go through DataForSEO's official client (`dataforseo-client`, github.com/dataforseo/PythonClient, generated
from the API's specification); its answers are read as dictionaries (`to_dict()`).
"""
from __future__ import annotations

import os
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
REVERSE_WAIT = 600.0            # seconds to wait for the searches by image of one harvest
REVERSE_POLL = 20.0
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


def images(query: str, location: str, language: str) -> list[dict]:
    """[{image, page, title}] of Google Images, best first; a location or language the API refuses is asked again
    in the United States, in English."""
    for loc, lang in ((location or FALLBACK_LOCATION, language or 'en'), (FALLBACK_LOCATION, 'en')):
        from dataforseo_client.models.serp_google_images_live_advanced_request_info import (
            SerpGoogleImagesLiveAdvancedRequestInfo,
        )
        task = _answer('google_images_live_advanced', [SerpGoogleImagesLiveAdvancedRequestInfo(
            keyword=query, location_name=loc, language_code=lang)])['tasks'][0]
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


def usable(hit: dict) -> bool:
    url = (hit.get('image') or '').lower()
    return url.startswith('https://') and not any(s in url for s in duckduckgo.SKIP) \
        and not any(s in (hit.get('page') or '').lower() for s in duckduckgo.SKIP)


def find(unit: dict, ctx) -> list[str]:
    if not enabled():
        return []
    name = unit.get('name') or ''
    if len(names.key(name)) < 3:
        return []
    query = f'{name} logo'
    country = duckduckgo.country_name(ctx.root, ctx.cc)
    if names.channel_keys(unit) & ctx.ambiguous:
        query = f'{name} {country} TV logo'.replace('  ', ' ')
    language = (ctx.languages or ['en'])[0]
    hits = ctx.cached('dataforseo', f'{query}|{country}|{language}', lambda: images(query, country, language),
                      MAX_AGE)
    # the images of the channel's own website first, then Google's order
    own = _host(unit.get('website') or '')
    hits = [h for h in hits if usable(h)]
    hits.sort(key=lambda h: not (own and (_host(h['page']) == own or _host(h['image']) == own)))
    out: list[str] = []
    for h in hits:
        if h['image'] not in out:
            out.append(h['image'])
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
            tag=str(start + i)) for i, u in enumerate(part)]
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
