"""What of the review of a harvest gets merged (`logos gate`, run by .github/scripts/publish.sh before the commit),
decided by code and not by the reviewer. Against `--base` (a checkout of main), in this order:

1. proofs: every decision that needs a page (ledger.proof_needed) and has no proof of the harvest itself gets its page
   read: the logo kept or set must be seen on it (seen.seen_on), a logo removed too; a logo refused for good must not
   be on it. A page that cannot be read proves nothing. A decision whose proof fails no longer stands;
2. traceability: a channel whose logos differ from main keeps them only when its last standing decision is `keep`
   or `set`; anything else (no decision, `unconfirmed`, a refusal, a failed proof, a change no case explains) gets
   main's logos back (ops.restore): a logo nobody vouched for is proposed again at the next harvest. A logo of main
   removed without a standing `remove` comes back; a row added to data/rejected.csv without a standing refusal goes;
3. circuit breaker: more than MAX_B decisions of class B standing: nothing is merged (`hold`, label needs-human);
4. report: the table of the decisions (case, action, proof, check), the cases without a decision and what was put
   back, for the pull request; the proofs that stand go to data/proofs.csv."""
from __future__ import annotations

import csv
import re
import urllib.parse
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from worldwide_tv_logos import ledger, net, ops
from worldwide_tv_logos.db import Database

MAX_B = 15
PROOF_FIELDS = ['channel', 'action', 'logo', 'proof', 'kind', 'date']


@dataclass
class Check:
    ok: bool
    why: str


@dataclass
class Outcome:
    hold: bool = False
    why: str = ''
    put_back: list[str] = field(default_factory=list)
    checks: dict[int, Check] = field(default_factory=dict)
    report: str = ''


def _host(url: str) -> str:
    h = (urllib.parse.urlsplit(url).hostname or '').lower()
    return h.removeprefix('www.')


def _bytes(d: Database, channel: str) -> bytes | None:
    logo = d.logos.get((channel, ''))
    files = d.source_files(logo) if logo else []
    return files[0].read_bytes() if files else None


def _state(d: Database, channel: str) -> list[tuple]:
    return sorted((k[1], x.origin, x.width, x.height) for k, x in d.logos.items() if k[0] == channel)


def check_proof(d: dict, case: dict, db: Database, base: Database, cases_dir: Path, seen_on) -> Check:
    proof = d.get('proof') or ''
    if not re.match(r'^https?://', proof):
        return Check(False, 'no proof page')
    if case.get('url') and _host(proof) == _host(case['url']):
        return Check(False, 'the address of the logo itself cannot prove it')
    if d['action'] == 'remove':
        logo = _bytes(base, d['channel'])
    elif d['action'] == 'reject':
        found = sorted(cases_dir.glob(f'originals/{d["channel"]}.*'))
        logo = found[0].read_bytes() if found else None
    else:
        logo = _bytes(db, d['channel'])
    if logo is None:
        return Check(False, 'no logo file to look for')
    try:
        how = seen_on(proof, logo)
    except (net.DownloadError, ValueError, OSError) as exc:
        return Check(False, f'page not readable ({str(exc)[:80]})')
    if d['action'] == 'reject':
        return Check(not how, 'the page shows this very logo' if how else 'page read, the logo is not on it')
    return Check(bool(how), f'logo seen on the page ({how})' if how else 'the logo is not on the page')


def run(root: Path, base_root: Path, cases: dict[str, dict], decisions: list[dict], cases_dir: Path,
        seen_on=None, max_b: int = MAX_B, today: str | None = None) -> Outcome:
    if seen_on is None:
        from worldwide_tv_logos import seen
        seen_on = seen.seen_on
    today = today or date.today().isoformat()
    db = Database(Path(root)).load()
    base = Database(Path(base_root)).load()
    out = Outcome()
    for i, d in enumerate(decisions):
        case = cases.get(d['case'])
        if case is None or d.get('auto'):
            continue
        _, needed = ledger.proof_needed(case, d['action'])
        if needed:
            out.checks[i] = check_proof(d, case, db, base, cases_dir, seen_on)
    standing = [d for i, d in enumerate(decisions) if d['case'] in cases and (i not in out.checks or out.checks[i].ok)]

    last: dict[str, str] = {}
    removed: set[str] = set()
    refused: set[tuple[str, str]] = set()
    for d in standing:
        if d['action'] == 'remove':
            removed.add(d['channel'])
        elif d['action'] in ('keep', 'set', 'reject', 'unconfirmed') and cases[d['case']]['kind'] != 'k':
            last[d['channel']] = d['action']
        if d['action'] == 'reject':
            refused.add((d['channel'], d.get('value', '')))
    channels = {k[0] for k in db.logos} | {k[0] for k in base.logos}
    for ch in sorted(channels):
        if _state(db, ch) == _state(base, ch):
            continue
        if last.get(ch) in ('keep', 'set') or (ch in removed and not any(k[0] == ch for k in db.logos)):
            continue
        ops.restore(db, base, ch, today)
        why = {None: 'no decision', 'unconfirmed': 'set aside (unconfirmed)', 'reject': 'refused'}.get(last.get(ch),
                                                                                                    last.get(ch))
        if ch in {d['channel'] for i, d in enumerate(decisions) if i in out.checks and not out.checks[i].ok}:
            why = 'its proof failed'
        out.put_back.append(f'`{ch}`: as on main ({why})')

    rejected = db.root / 'data' / 'rejected.csv'
    if rejected.is_file():
        with open(rejected, encoding='utf-8', newline='') as fh:
            rows = list(csv.DictReader(fh))
        before = set()
        if (base.root / 'data' / 'rejected.csv').is_file():
            with open(base.root / 'data' / 'rejected.csv', encoding='utf-8', newline='') as fh:
                before = {(r['channel'], r['url']) for r in csv.DictReader(fh)}
        keep = [r for r in rows if (r['channel'], r['url']) in before or (r['channel'], r['url']) in refused]
        if len(keep) != len(rows):
            out.put_back.append(f'data/rejected.csv: {len(rows) - len(keep)} refusal(s) without a standing decision '
                                'removed (proposed again)')
            with open(rejected, 'w', encoding='utf-8', newline='') as fh:
                w = csv.DictWriter(fh, ['channel', 'url', 'reason', 'date'], lineterminator='\n')
                w.writeheader()
                w.writerows(keep)

    proofs = [d for d in standing if d.get('proof', '').startswith('http') and d['action'] != 'unconfirmed']
    if proofs:
        path = db.root / 'data' / 'proofs.csv'
        rows = []
        if path.is_file():
            with open(path, encoding='utf-8', newline='') as fh:
                rows = list(csv.DictReader(fh))
        rows += [{'channel': d['channel'], 'action': d['action'], 'logo': d.get('value', ''), 'proof': d['proof'],
                  'kind': 'harvest' if d.get('auto') else 'page', 'date': today} for d in proofs]
        with open(path, 'w', encoding='utf-8', newline='') as fh:
            w = csv.DictWriter(fh, PROOF_FIELDS, lineterminator='\n')
            w.writeheader()
            w.writerows(rows)
    db.save()

    b = [d for d in standing if d.get('class') == 'B']
    if len(b) > max_b:
        out.hold = True
        out.why = (f'{len(b)} decisions of class B (more than {max_b}): a maintainer looks before anything is '
                   'merged')
    out.report = report(cases, decisions, out)
    return out


def _cell(text) -> str:
    return re.sub(r'\s+', ' ', str(text or '')).replace('|', '/')[:80]


def report(cases: dict[str, dict], decisions: list[dict], out: Outcome) -> str:
    lines = ['### Decisions', '', '| Case | Action | Class | Proof | Check | Reason |', '|---|---|---|---|---|---|']
    for i, d in enumerate(decisions):
        c = out.checks.get(i)
        state = ('ok: ' + c.why if c.ok else f'**put back**: {c.why}') if c else ('harvest proof' if d.get('auto')
                                                                                 else '')
        if d['case'] not in cases:
            state = '**not a case of this harvest**'
        lines.append(f'| `{d["case"]}` | {d["action"]} | {d.get("class")} | {_cell(d.get("proof"))} | {_cell(state)} '
                     f'| {_cell(d.get("reason"))} |')
    left = ledger.pending(cases, decisions)
    lines += ['', f'{len(decisions)} decisions on {len(cases) - len(left)} of {len(cases)} cases.']
    if left:
        lines += ['', '### Cases without a decision (logo set aside, proposed again next time)', '',
                  ', '.join(f'`{k}`' for k in left)]
    if out.put_back:
        lines += ['', '### Put back as on main', ''] + [f'- {x}' for x in out.put_back]
    if out.hold:
        lines += ['', f'**Not merged**: {out.why}.']
    return '\n'.join(lines) + '\n'
