"""Decision ledger of the review of a harvest (harvest.yml): every case the harvest wrote (temp/harvest/<cc>/
cases.json, next to summary.md) gets its decisions, written by the commands of the reviewer (`--case <key>`) to
temp/decisions.jsonl.

Cases: `n:<channel>` a new logo, `u:<channel>` an update (`drawing`: same or different), `b:<channel>` a logo found
that differs from the brand's logo in other countries, `k:<logo>:<other>` a current logo with the drawing of a
channel of another family.

A workflow opens a gate (temp/gate/kind, and temp/gate/cases: the path of the day's cases). With a gate open, every
decision needs `--case` and `--reason`, on a channel of that case, with an action its kind allows; a proof page when
the action needs one (`proof_needed`). Without a gate (a maintainer) the commands work as before; `--case` still
records the decision.

Classes: A adds or keeps what is proven, B takes something away or keeps a logo the reviewer alone vouches for
(another drawing than the current one, a logo refused for good, a published logo removed): checked by the workflow
before anything is merged (`logos gate`)."""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

ACTIONS = {
    'n': {'keep', 'set', 'reject', 'unconfirmed'},
    'u': {'keep', 'set', 'reject', 'unconfirmed'},
    'b': {'keep', 'set', 'reject', 'unconfirmed'},
    'k': {'keep', 'remove'},
}
TRUSTED = {'wikidata', 'wikipedia'}
_URL = re.compile(r'^https?://\S+$')
# a logo is set aside for what the pages showed, never because nothing was looked at (worldwide-tv-logos/epg, December
# 2026: a review dismissed its 100 cases "no web check done")
_NOT_LOOKED = re.compile(r'\b(no|without|not)\b.{0,20}\b(web ?checks?|checks?|checked|search(ed)?|lookup|looked)\b', re.IGNORECASE)


class Refused(Exception):
    """A decision the gate refuses: the message says why, for the reviewer."""


def paths(root: Path) -> tuple[Path, Path, Path]:
    """(gate folder, cases of the day, ledger)."""
    gate = Path(root) / 'temp' / 'gate'
    cases = gate / 'cases'
    where = Path(root) / cases.read_text(encoding='utf-8').strip() if cases.is_file() else gate / 'cases.json'
    return gate, where, Path(root) / 'temp' / 'decisions.jsonl'


def gate_open(root: Path) -> bool:
    return (paths(root)[0] / 'kind').is_file()


def catalogue(kept, changes: dict[str, str], differs, shared, proofs: dict) -> list[dict]:
    """The cases of a harvest: `kept` [(unit, Candidate)], `changes` channel -> reason of the update, `differs`
    [(channel, [brand logos])], `shared` [(logo, other)], `proofs` channel -> harvest.proofs.Proof."""
    out = []
    for c, best in kept:
        p = proofs.get(c['id'])
        auto = ('own record' if best.source in TRUSTED else
                p.site if p is not None and p.result == 'found' and p.confirmed else '')
        upd = c['id'] in changes
        out.append({'key': f'{"u" if upd else "n"}:{c["id"]}', 'kind': 'u' if upd else 'n', 'channel': c['id'],
                    'name': c.get('name', ''), 'url': best.url, 'source': best.source,
                    'drawing': ('same' if 'same drawing' in changes[c['id']] else 'different') if upd else None,
                    'auto_proof': auto})
    for cid, others in differs:
        out.append({'key': f'b:{cid}', 'kind': 'b', 'channel': cid, 'others': list(others), 'auto_proof': ''})
    for lid, other in shared:
        out.append({'key': f'k:{lid}:{other}', 'kind': 'k', 'channel': lid, 'others': [other], 'auto_proof': ''})
    return out


def write_cases(cases: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding='utf-8')


def read_cases(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    return {c['key']: c for c in json.loads(path.read_text(encoding='utf-8'))}


def read(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


SETTLES_CHANNEL = ('reject', 'unconfirmed')
OF_THE_LOGO = ('n', 'u', 'b')


def pending(cases: dict[str, dict], decisions: list[dict]) -> list[str]:
    """Cases without a decision. Once the harvest's logo of a channel is refused or set aside (its last decision),
    its other cases about that logo (`n:`, `u:`, `b:`) have nothing left to decide: the logo is gone from the change
    and the commands refuse it (hunt of Ireland, 2026-12-07: 17 `b:` cases stayed open that way and the run ended
    without an answer)."""
    done = {d['case'] for d in decisions}
    last: dict[str, str] = {}
    for d in decisions:
        if d.get('channel'):
            last[d['channel']] = d['action']
    gone = {ch for ch, action in last.items() if action in SETTLES_CHANNEL}
    return [k for k, c in cases.items() if k not in done
            and not (c.get('kind') in OF_THE_LOGO and c.get('channel') in gone)]


def proof_needed(case: dict, action: str) -> tuple[str, bool]:
    """(class, whether a proof page is needed) of an action on a case; the harvest's own proof (`auto_proof`: the
    logo found on the channel's confirmed website, or the channel's own record) stands for a page."""
    kind, auto = case['kind'], bool(case.get('auto_proof'))
    if action == 'unconfirmed':
        return 'A', False
    if action in ('reject', 'remove'):
        return 'B', True
    if action == 'set':
        return 'A', kind != 'b'
    # keep
    if kind == 'k':
        return 'A', False
    if kind == 'u' and case.get('drawing') == 'same':
        return 'A', False
    cls = 'A' if kind == 'n' else 'B'
    return cls, not auto


def check(root: Path, case: str, action: str, channel: str, *, reason: str = '', proof: str = '',
          tried: list[str] = ()) -> tuple[str, dict]:
    """(class, the case) of a decision; raise Refused when the gate is open and it is not allowed."""
    if proof and not _URL.match(proof):
        raise Refused('--proof: the address of the page that proves it (https://...)')
    _, cases_path, _ = paths(root)
    c = read_cases(cases_path).get(case) if case else None
    if not gate_open(root):
        return (proof_needed(c, action)[0] if c else 'A'), c or {}
    if not case:
        raise Refused('--case <key>: the key of the case this decision settles (the cases of the summary)')
    if not reason.strip():
        raise Refused('--reason: why, in a few words (what the page shows)')
    if c is None:
        raise Refused(f'{case}: not a case of this harvest ({cases_path.as_posix()} gives the keys)')
    if action not in ACTIONS[c['kind']]:
        raise Refused(f'{case}: a case of kind `{c["kind"]}` is settled with {", ".join(sorted(ACTIONS[c["kind"]]))}')
    if channel != c['channel']:
        raise Refused(f'{case}: the case is about `{c["channel"]}`, not `{channel}`')
    if _NOT_LOOKED.search(reason):
        raise Refused('a logo is decided on what the pages showed, never because it was not checked: open the '
                      "channel's website or search for its current logo first")
    bad = [t for t in tried if not _URL.match(t)]
    if bad:
        raise Refused(f'--tried: addresses of the pages you opened (https://...), not {bad[0]!r}')
    if action == 'unconfirmed' and not tried and not c.get('auto_proof'):
        raise Refused(f'{case}: setting a logo aside names the pages you opened that did not confirm it: '
                      '--tried <url> (repeat it for each page)')
    cls, needed = proof_needed(c, action)
    if needed and not proof:
        raise Refused(f'{case}: {action} needs --proof <url>, a page that shows the logo (the channel\'s website, '
                      'its Wikipedia article...); without one, set it aside with `reject ... --unconfirmed`')
    return cls, c


def record(root: Path, case: str, action: str, channel: str, *, value: str = '', reason: str = '', proof: str = '',
           cls: str = 'A', auto: str = '', tried: list[str] = ()) -> None:
    if not case:
        return
    path = paths(root)[2]
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {'case': case, 'action': action, 'channel': channel, 'value': value, 'reason': reason.strip(),
           'proof': proof or auto, 'auto': bool(auto and not proof), 'tried': list(tried), 'class': cls,
           'at': datetime.now(UTC).isoformat(timespec='seconds')}
    with path.open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + '\n')
