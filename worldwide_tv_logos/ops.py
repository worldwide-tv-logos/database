"""Changes to the database: add or replace a logo, remove one, move them. Used by `import` and `update`."""
from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

from worldwide_tv_logos import image, registry
from worldwide_tv_logos.db import Channel, Database, Logo


class RequestError(ValueError):
    pass


class NotRegistered(RequestError):
    """A channel not (yet) in our registry: a request can wait for it instead of being refused."""


def channel_of(db: Database, ref: str) -> Channel:
    """The registry channel of `ref`: our ID, a slug, or an iptv-org or Wikidata ID."""
    c = registry.resolve(db, ref)
    if c is None and any(registry.SOURCES[s].match(ref) for s in ('iptv-org', 'iptv-org-feed')):
        raise NotRegistered(f'`{ref}` is not a channel of our registry yet (iptv-org channels of the followed '
                            'countries are registered every night)')
    if c is None:
        raise RequestError(f'`{ref}`: unknown channel (give our ID `ch_...`, its slug, or its iptv-org ID; a channel '
                           'not listed yet is added with the channels/add form)')
    return c


def set_logo(db: Database, channel: str, original: bytes, origin: str, today: str | None = None) -> list[str]:
    """Add or replace the logo of a registry channel (its ID) from an original image. Returns a change summary."""
    if channel not in db.channels:
        raise RequestError(f'`{channel}` is not a channel ID of our registry')
    try:
        img, notes = image.prepare(original)
    except image.ImageError as exc:
        raise RequestError(str(exc)) from None
    today = today or date.today().isoformat()
    changes = []
    img, white = image.variants(img)
    pngs = {v: image.png_bytes(p) for v, p in (('', img), ('white', white)) if p is not None}
    if any(len(b) > image.MAX_FILE for b in pngs.values()):
        raise RequestError(f'logo heavier than {image.MAX_FILE // 1000} KB once converted (too detailed)')
    with tempfile.TemporaryDirectory() as tmp:       # the files must pass the repository rules before anything is written
        for variant, data in pngs.items():
            probe = Path(tmp) / f'{variant or "main"}.png'
            probe.write_bytes(data)
            errors = image.check_file(probe, white=variant == 'white')
            if errors:
                raise RequestError(f'prepared logo refused by the repository rules: {"; ".join(errors)}')
    for variant, picture in (('', img), ('white', white)):
        key = (channel, variant)
        old = db.logos.get(key)
        if picture is None:
            if old is not None:                      # the new logo needs no white variant any more
                remove_files(db, old)
                del db.logos[key]
                changes.append(f'removed {old.file}')
            continue
        logo = Logo(channel, variant, picture.size[0], picture.size[1], origin,
                    old.added if old else today, today if old and old.added != today else '')
        for path in db.source_files(logo):
            path.unlink()
        src = db.root / 'sources' / f'{logo.channel}.{image.extension(original)}'
        src.parent.mkdir(parents=True, exist_ok=True)
        if variant == '':
            src.write_bytes(original)
        out = db.path(logo.file)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pngs[variant])
        db.logos[key] = logo
        changes.append(f'{"replaced" if old else "added"} {logo.file} ({logo.width}x{logo.height})'
                       + (f', {", ".join(notes)}' if notes and not variant else ''))
    return changes


def remove_files(db: Database, logo: Logo) -> None:
    db.path(logo.file).unlink(missing_ok=True)
    for path in db.source_files(logo):
        path.unlink()


def restore(db: Database, base: Database, channel: str, today: str | None = None) -> None:
    """The logos of `channel` as in `base` (a checkout of main): this branch's are removed, main's copied back. A
    logo whose version here is newer than main's gets today's date: the image served changes again today, and an
    older date would read as an older version coming back (`regress-check`) when `base` is before a merge."""
    import dataclasses
    today = today or date.today().isoformat()
    current = {}
    for key in [k for k in db.logos if k[0] == channel]:
        current[key] = db.logos.pop(key)
        remove_files(db, current[key])
    for key, old in base.logos.items():
        if key[0] != channel:
            continue
        mine = current.get(key)
        if mine and (mine.updated or mine.added) > (old.updated or old.added):
            old = dataclasses.replace(old, updated=today)
        db.logos[key] = old
        for rel in [old.file] + [p.relative_to(base.root).as_posix() for p in base.source_files(old)]:
            target = db.path(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(base.path(rel).read_bytes())


def remove_logo(db: Database, channel: str) -> list[str]:
    keys = [k for k in db.logos if k[0] == channel]
    if not keys:
        raise RequestError(f'no logo for `{channel}` in this repository')
    out = []
    for k in keys:
        logo = db.logos.pop(k)
        remove_files(db, logo)
        out.append(f'removed {logo.file}')
    return out


def move_logos(db: Database, old: str, new: str, today: str | None = None) -> list[str]:
    """Move every logo (with its variant and original) of channel `old` to channel `new`: a channel
    registered twice. A rename never needs it: the channel keeps its ID."""
    keys = sorted(k for k in db.logos if k[0] == old)
    if not keys:
        raise RequestError(f'no logo for `{old}`')
    if new not in db.channels:
        raise RequestError(f'`{new}` is not a channel ID of our registry')
    if any(k[0] == new for k in db.logos):
        raise RequestError(f'`{new}` already has a logo: remove it first')
    today = today or date.today().isoformat()
    out = []
    for k in keys:
        logo = db.logos.pop(k)
        moved = Logo(new, logo.variant, logo.width, logo.height, logo.origin, logo.added, today)
        files = [(db.path(logo.file), db.path(moved.file))]
        files += [(p, db.root / 'sources' / f'{new}{p.suffix}') for p in db.source_files(logo)]
        for src, dst in files:
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.replace(dst)
        db.logos[moved.key] = moved
        out.append(f'moved {logo.file} to {moved.file}')
    return out
