"""The proof that a logo found is the one on air now: the channel's website, checked by the harvest itself before the
review (the reviewer does not have to reach the websites itself).

For each logo kept that does not come from Wikidata or the channel's Wikipedia article: its website is found
(sites.find), the logo is looked for on it (seen.seen_on: the same drawing in the page, read plainly or rendered by a
browser), and the top of the home page is captured (web.screenshot) for the review sheet `sites-NN.png`: the logo
found next to the website as people see it.

A logo not found that way (a website that refuses robots, a logo shown on another page than the home page) is
looked for with Google's search by image (sources/dataforseo.py, when its credentials are set): a page of the same
website that shows it is a proof too ("FOUND on <site> (Google search by image)").
"""
from __future__ import annotations

import io
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from worldwide_tv_logos import net, seen, sites, web
from worldwide_tv_logos.harvest.candidates import Candidate
from worldwide_tv_logos.harvest.sheets import website_sheets
from worldwide_tv_logos.sources import dataforseo, duckduckgo

TRUSTED = {'wikidata', 'wikipedia'}                # the channel's own record: no other proof needed


@dataclass
class Proof:
    result: str                 # found | not found | unreadable | no website
    site: str = ''              # the page looked at
    confirmed: bool = False     # the website is the channel's (its name in the title or the domain)
    screenshot: bytes | None = None
    detail: str = ''            # why it could not be read

    def text(self) -> str:
        host = urllib.parse.urlsplit(self.site).hostname or self.site
        where = f'{host}{"" if self.confirmed else " (site not confirmed)"}'
        how = f' ({self.detail})' if self.result == 'found' and self.detail else ''
        return {'found': f'FOUND on {where}{how}', 'not found': f'not found on {where}',
                'unreadable': f'{where} unreadable', 'no website': 'no website found'}[self.result]


def check(unit: dict, cand: Candidate, ctx, shots: bool = True) -> Proof:
    site = sites.find(unit, ctx)
    if site is None:
        return Proof('no website')
    proof = Proof('not found', site.url, site.confirmed)
    try:
        if seen.seen_on(site.url, cand.data, log=ctx.log):
            proof.result = 'found'
    except (net.DownloadError, ValueError, OSError):
        proof.result = 'unreadable'
    if shots and proof.result != 'unreadable':
        proof.screenshot = web.screenshot(site.url)
    return proof


def check_all(kept: list[tuple[dict, Candidate]], ctx, out: Path, log=print) -> dict[str, Proof]:
    """Proofs of the logos kept that need one, and their review sheet (out/sites-NN.png)."""
    proofs: dict[str, Proof] = {}
    rows = []
    for c, cand in kept:
        if cand.source in TRUSTED:
            continue
        try:
            proofs[c['id']] = proof = check(c, cand, ctx)
        except Exception as exc:  # noqa: BLE001 - a website that breaks a tool never stops a harvest
            proofs[c['id']] = proof = Proof('unreadable', detail=f'{type(exc).__name__}: {exc}')
        log(f'{c["id"]}: website {proof.text()}')
        if proof.screenshot:
            rows.append((f'{c["name"]} ({c["id"]}): {proof.text()}', cand.data,
                         Image.open(io.BytesIO(proof.screenshot)).convert('RGB')))
    if rows:
        website_sheets(rows, out)
    reverse_check(kept, proofs, ctx, log)
    return proofs


def reverse_check(kept: list[tuple[dict, Candidate]], proofs: dict[str, Proof], ctx, log=print,
                  search=None) -> None:
    """Google's search by image for the logos whose website is known but did not show them: a page of that website
    among the pages that show the logo makes it FOUND there. Only for images that say they are a logo (an SVG file,
    "logo" in their address): on the hunt of Ireland of 2026-12-07, a collage (dctv.ie/.../About.png) and a product
    picture of Virgin Media were "found" on the channel's website, which proved only that they came from it."""
    todo = {cand.url: c['id'] for c, cand in kept
            if c['id'] in proofs and proofs[c['id']].site and proofs[c['id']].result in ('not found', 'unreadable')
            and cand.url.startswith('https://') and (cand.svg or dataforseo.says_logo(cand.url))}
    if not todo or not (search or dataforseo.enabled()):
        return
    pages = (search or dataforseo.reverse)(list(todo), duckduckgo.country_name(ctx.root, ctx.cc),
                                           (ctx.languages or ['en'])[0], log=log)
    for url, cid in todo.items():
        proof = proofs[cid]
        page = dataforseo.on_site(pages.get(url) or [], proof.site)
        if page:
            proof.result, proof.site, proof.detail = 'found', page, 'Google search by image'
            log(f'{cid}: website {proof.text()}')
