"""Push through the GitHub REST API, for when `git push` fails (sync.sh, bulk.yml).

    python3 push_api.py [-f] <refspec>      refspec: a branch, or src:dst (HEAD:main)

GitHub answers `git push` to this repository with HTTP 500 or no answer for long periods (a push of a few objects
included), while its REST API keeps working. Every commit of the change since origin/<branch> (else origin/main) is made again on GitHub
(Git Data API: its files as blobs, its tree, the commit with the same author, date and message), then the branch is
moved to it (forced with -f). Every blob and tree made on GitHub must have the hash of the local one: the content
pushed is exactly the local content. The local branch is then reset to the commit made on GitHub (same files).
Uses the GitHub CLI (GH_TOKEN). Exit 0 when pushed, 1 otherwise.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time

PAUSE = 0.8         # seconds between two files: GitHub allows about 80 content creations per minute


def git(*args: str) -> str:
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True).stdout.strip()


def api(method: str, path: str, body: dict | None = None) -> dict:
    repo = os.environ.get('GITHUB_REPOSITORY') or 'worldwide-tv-logos/database'
    for attempt in range(1, 6):
        done = subprocess.run(['gh', 'api', '-X', method, f'repos/{repo}/{path}', '--input', '-'],
                              input=json.dumps(body or {}), capture_output=True, text=True, check=False)
        if done.returncode == 0:
            return json.loads(done.stdout or '{}')
        if method == 'GET' and 'Not Found' in done.stderr + done.stdout:
            return {}
        if attempt == 5:
            raise RuntimeError(f'{method} {path}: {(done.stderr or done.stdout).strip()[:300]}')
        time.sleep(attempt * 20)
    return {}


def blob(sha: str) -> str:
    raw = subprocess.run(['git', 'cat-file', 'blob', sha], capture_output=True, check=True).stdout
    made = api('POST', 'git/blobs', {'content': base64.b64encode(raw).decode(), 'encoding': 'base64'})['sha']
    if made != sha:
        raise RuntimeError(f'blob {sha} made as {made}')
    return made


def commit(local: str, parent: str) -> str:
    """The local commit made again on GitHub on top of `parent` (a commit GitHub has); its sha there."""
    old = git('rev-parse', f'{local}^')
    entries, files = [], 0
    for line in git('diff-tree', '-r', '--no-renames', old, local).splitlines():
        meta, path = line.split('\t', 1)
        _, new_mode, _, new_sha, status = meta[1:].split(' ')
        if status == 'D':
            entries.append({'path': path, 'mode': '100644', 'type': 'blob', 'sha': None})
            continue
        files += 1
        if files > 1:
            time.sleep(PAUSE)
        entries.append({'path': path, 'mode': new_mode, 'type': 'blob', 'sha': blob(new_sha)})
    tree = git('rev-parse', f'{local}^{{tree}}')
    made = api('POST', 'git/trees', {'base_tree': git('rev-parse', f'{old}^{{tree}}'), 'tree': entries})['sha']
    if made != tree:
        raise RuntimeError(f'tree of {local} made as {made}, not {tree}')
    name, email, date, message = git('log', '-1', '--format=%an%x00%ae%x00%aI%x00%B', local).split('\x00', 3)
    who = {'name': name, 'email': email, 'date': date}
    sha = api('POST', 'git/commits', {'message': message, 'tree': tree, 'parents': [parent], 'author': who})['sha']
    print(f'{local[:9]} made on GitHub as {sha[:9]} ({files} file(s), {len(entries) - files} deleted)')
    return sha


def base(head: str, dst: str) -> str:
    """The commit GitHub already has that the change starts from: the branch pushed to when the change is on top of it
    (a pull request branch checked out alone), else main."""
    for ref in (f'origin/{dst}', 'origin/main'):
        known = subprocess.run(['git', 'rev-parse', '--verify', '-q', ref], capture_output=True, text=True, check=False)
        if known.returncode == 0 and subprocess.run(['git', 'merge-base', '--is-ancestor', ref, head],
                                                    check=False).returncode == 0:
            return ref
    raise RuntimeError(f'neither origin/{dst} nor origin/main is under {head[:9]}')


def main(argv: list[str]) -> int:
    force = '-f' in argv
    spec = [a for a in argv if a != '-f'][-1]
    src, _, dst = spec.partition(':')
    dst = (dst or src).removeprefix('refs/heads/')
    head = git('rev-parse', src)
    try:
        start = base(head, dst)
    except RuntimeError as exc:
        print(f'push through the API failed: {exc}')
        return 1
    local = git('rev-list', '--reverse', '--topo-order', f'{start}..{head}').split()
    if not local:
        print('nothing to push')
        return 0
    if any(len(git('rev-list', '--parents', '-n', '1', c).split()) != 2 for c in local):
        print('a merge commit: not pushed through the API')
        return 1
    try:
        made: dict[str, str] = {}
        for c in local:
            parent = git('rev-parse', f'{c}^')
            made[c] = commit(c, made.get(parent, parent))
        sha = made[head]
        if api('GET', f'git/ref/heads/{dst}'):
            api('PATCH', f'git/refs/heads/{dst}', {'sha': sha, 'force': force})
        else:
            api('POST', 'git/refs', {'ref': f'refs/heads/{dst}', 'sha': sha})
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        print(f'push through the API failed: {exc}')
        return 1
    print(f'{dst} pushed through the API ({sha[:9]})')
    if src in ('HEAD', git('rev-parse', '--abbrev-ref', 'HEAD')):
        subprocess.run(['git', 'fetch', '-q', 'origin', dst], check=False)
        if git('rev-parse', 'FETCH_HEAD') == sha:
            git('reset', '-q', '--soft', sha)       # same files: the local branch is the one on GitHub
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
