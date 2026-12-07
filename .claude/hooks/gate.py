"""Hooks of the unattended runs: do nothing unless a workflow opened a gate (temp/gate/kind, written before Claude
starts), so that @claude (claude.yml) and local sessions are never held.

A run with a structured output (--json-schema) ends as soon as Claude gives it, whatever a Stop hook says (measured
on a runner, worldwide-tv-logos/epg agent_smoke.yml): such a run is kept working by refusing the `StructuredOutput`
tool (`output`).

Gate `harvest` (harvest.yml; temp/gate/cases names the harvest's cases.json):
- `output`: the final answer is refused while cases of the harvest have no decision (cases.json against
  temp/decisions.jsonl, worldwide_tv_logos/ledger.py), at most MAX_REFUSALS times (then the workflow's gate sets the
  logos left aside);
- `edit` (Edit, Write): the data, the ledger, the cases, `.claude/` and `.github/` are never edited by hand; the
  decisions go through `uv run logos keep|set|reject|remove ... --case <key>`.
Every call is logged to temp/gate/hooks.log."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get('CLAUDE_PROJECT_DIR') or Path(__file__).resolve().parents[2])
GATE = ROOT / 'temp' / 'gate'
# below the CLI's own limit of structured outputs refused (5: the run then ends with
# error_max_structured_output_retries and no answer, measured on the hunt of Ireland of 2026-12-07)
MAX_REFUSALS = 3
PROTECTED = ('data/', 'logos/', 'sources/', 'missing/', 'temp/decisions.jsonl', 'temp/gate/', 'temp/harvest/',
             '.claude/', '.github/')


def deny(reason: str) -> None:
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                             'permissionDecisionReason': reason}}))


def pending() -> list[str]:
    where = GATE / 'cases'
    cases_path = ROOT / where.read_text(encoding='utf-8').strip() if where.is_file() else None
    if cases_path is None or not cases_path.is_file():
        return []
    cases = json.loads(cases_path.read_text(encoding='utf-8'))
    ledger_path = ROOT / 'temp' / 'decisions.jsonl'
    decisions = []
    if ledger_path.is_file():
        decisions = [json.loads(line) for line in ledger_path.read_text(encoding='utf-8').splitlines()
                     if line.strip()]
    # as worldwide_tv_logos.ledger.pending: a logo refused or set aside settles its other cases
    done = {d['case'] for d in decisions}
    last = {d['channel']: d['action'] for d in decisions if d.get('channel')}
    gone = {ch for ch, action in last.items() if action in ('reject', 'unconfirmed')}
    return [c['key'] for c in cases if c['key'] not in done
            and not (c.get('kind') in ('n', 'u', 'b') and c.get('channel') in gone)]


def relative(path: str) -> str:
    try:
        return Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.replace(chr(92), '/')


def main(event: str) -> int:
    kind_file = GATE / 'kind'
    if not kind_file.is_file():
        return 0
    kind = kind_file.read_text(encoding='utf-8').strip()
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    with open(GATE / 'hooks.log', 'a', encoding='utf-8') as fh:
        fh.write(json.dumps({'event': event, 'kind': kind, 'input': data}, ensure_ascii=False) + '\n')
    if kind != 'harvest':
        return 0
    if event == 'output':
        left = pending()
        count = GATE / 'output-refusals'
        n = int(count.read_text(encoding='utf-8')) if count.is_file() else 0
        if left and n < MAX_REFUSALS:
            count.write_text(str(n + 1), encoding='utf-8')
            deny(f'{len(left)} case(s) of the harvest have no decision yet: {", ".join(left[:40])}'
                 + (' ...' if len(left) > 40 else '') + '. Settle each one (`uv run logos keep|set|reject|remove '
                 '<id> --case <key> --reason "..."`, `reject ... --unconfirmed` when no proof was found), then give '
                 'the structured output again.')
    elif event == 'edit':
        path = relative((data.get('tool_input') or {}).get('file_path', ''))
        if any(path == p or (p.endswith('/') and path.startswith(p)) for p in PROTECTED):
            deny(f'{path} is changed by the commands of the reviewer only (`uv run logos keep|set|reject|remove ... '
                 '--case <key>`), so that every change is tied to a case and checked.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ''))
