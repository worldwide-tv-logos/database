# Workflows

Same flow as [iptv-org/database](https://github.com/iptv-org/database): issue forms, automatic check, manual
approval, nightly update. Difference: each request is applied on its own, so one faulty request never blocks
the others.

## check

On every push, and on every pull request that changes more than data (`data/`, `logos/`, `sources/`, `missing/`): every workflow file parses as YAML (GitHub silently skips an invalid one), `ruff`, tests, `logos validate`, and `logos regress-check HEAD^1` (no older version of a logo comes back). Blocks the merge on any error. The data pull requests of the workflows are not checked here: `publish.sh` and `sync.sh` run `logos validate` and `logos regress-check` before merging them (GitHub holds the check of a pull request opened by the workflow token for approval, and it turns into a failure once merged).

## validate_issue

When an issue with a `logos:*` or `channels:*` label is opened or edited (an edit withdraws `approved`: the new
content must be reviewed again): `logos issue-validate` downloads and
checks the logo, then labels the issue `check:passed`, or comments the problems and labels it `check:failed`. A
Wikipedia or Wikimedia Commons file page (`.../wiki/File:X.svg`, `...#/media/Fichier:X.png`) is read as the image
itself. When the image is refused (too small, a web page, unreadable), Claude looks for a better file of the same
logo (`logos find`) and comments its URL, so that the author only has to edit the issue.

## Changes on the iptv-org side

Every night, `update` runs `logos watch-iptvorg` before `logos channels-init`: a channel renamed at iptv-org keeps
our ID and its logo (the new iptv-org ID mapped to it, the old one kept as `iptv-org-former`), a closed one is marked
closed, names and websites follow unless the channel was edited here. Then `logos channels-fill` gives every
channel the time zone of its iptv-org feed and its category (a channel edited here only gets what it lacks). A channel removed from iptv-org is a
**warning** of `logos validate`, never an error: it never blocks the nightly update.

## changes

Every Monday at 06:00 UTC (or by hand): `logos changes` opens, updates or closes the single issue labelled
`iptv-org:changes`: logos of channels renamed in the week, channels no longer in iptv-org, and (information only) the
requests open at iptv-org for the followed countries.

## New channels, right away

A `channels:add` or `channels:edit` request approved by the review starts `update` at once (`validate_issue`): the
channel is added within minutes, not at night. `update` then starts `harvest` in mode `new` for the countries that got
channels without a logo: `logos hunt --recent 2` looks for their logos in every source, website included, and the pull
request `new/<cc>` is reviewed and merged like a hunt. Mode `new` has its own queue: it never waits for the weekly runs.
Mode `missing` (started by hand) fills a country quickly: a slice of 150 channels still without a logo, another
slice at each run, five countries at a time, each country reviewed and merged like a hunt (`missing/<cc>`).

## harvest

One pull request per country of `data/countries.csv` (skipped while the previous one of the same kind is open).
Five countries at a time, each with a time budget of 150 minutes for its collection (the channels not
reached are left for a later week's slice); one run of each mode at a time, the modes never wait for each other:

- **Sunday 04:00 UTC, harvest**: `logos harvest --country <cc> --updates`: missing logos and newer or better
  versions of current ones, for every channel and edition (a weekly slice of 700 for the largest countries), from
  every source of `worldwide_tv_logos/sources/` (branch `harvest/<cc>`; their answers are kept in the Actions cache). A new iptv-org channel of a followed country is therefore looked for the first Sunday after it
  appears;
- **Wednesday 04:00 UTC, hunt**: `logos hunt --country <cc>`: a different slice of 40 channels still without a logo
  and of 30 small logos (under 1000 px, raster original) every week, every source including the channel website:
  missing logos, and sharper versions of the small ones (SVG, or 1.5 times larger), each marked "same drawing" or
  "DIFFERENT drawing" (branch `hunt/<cc>`).

The logos found are imported, then Claude looks at every one of them on the contact sheets, rejects the wrong ones
(`logos reject`), looks for better ones (`logos find`, `logos set`) and keeps the right ones (`logos keep`): every
logo is a case of `temp/harvest/<cc>/cases.json`, every decision names its case (`--case`) and goes to
`temp/decisions.jsonl` (`ledger.py`); a hook refuses Claude's final answer (a structured output) while a case has no
decision. Then `logos gate` (`gate.py`, run by `publish.sh`) decides what is merged: the proof pages are read again
(the logo must be seen on them), a logo without a decision that stands gets main's back (proposed again next time),
more than 15 class B decisions hold everything (label `needs-human`), and the report is made from the decisions.
`.github/scripts/publish.sh` commits the data only, puts it on top of the current main without a rebase
(`.github/scripts/sync.sh`: rows merged row by row, the change's logo files applied on top, validated, no older logo
back), opens the pull request with Claude's report, and when Claude said `ready` labels it `review:ready` and merges
it (`.github/scripts/merge.sh`, which then starts `deploy` so the website has the logos at once), unless the
repository variable `AUTO_MERGE` is `false`. Claude decides every logo
itself (a doubt is rejected, never published; one image found for several numbered channels of a family, such as
Sport 1 and Sport 2, is the brand logo without the number and is kept out of all of them). One brand shares its logo across countries
(HGTV.be and HGTVSouthAfrica.za: the name without a country or region at the end): that is never a doubt, and a logo
found that differs from the brand's logo published for other countries (often an older branding) is listed for the
review and says `hold` only when the change is broken. A review that did not finish (a usage limit) or said `hold`
labels the pull request `review:redo`: the retry workflow closes it and starts the harvest of that country again.

## retry

Every 3 hours: the open pull requests labelled `review:ready` that could not be merged when they were published
(main moved meanwhile) are put on top of main again and merged. One that is no longer valid once on top of main gets
`review:redo`; one whose change main already holds is closed. The pull requests labelled `review:redo` are closed and
their work started again (`.github/scripts/redo.sh`: the harvest, check or request of that country or issue).

## Review by Claude (validate_issue)

When the secret `CLAUDE_CODE_OAUTH_TOKEN` is set, a request that passes the checks is reviewed by Claude following
CLAUDE.md: the preview of the logo (`temp/preview/sheet-01.png`, on dark and light tiles) is compared with the
channel; a logo gets `approved` (applied the next night) unless there is a concrete reason against it, then it is closed
with the reason (when something is broken, a comment saying what: the health check has it fixed).
Issue texts are treated as data: Claude can only read, comment and label. For a `logos:request`, Claude looks for the
logo itself (`logos find`, `logos set`) and opens a pull request `request/<n>` that closes the issue.

## changes (Claude)

After the Monday update of the `iptv-org:changes` issue, Claude checks the logo of each renamed channel (`logos find`,
the website; `logos set` for a new branding) and removes the logo of a channel gone for good (`logos remove`), in the
pull request `iptv-org-changes`.

## report

On the 1st of every month, Claude writes an activity report as an issue labelled `report`.

## claude

A maintainer (owner, member or collaborator) writes `@claude` in an issue or a pull request: Claude answers there,
and works on a branch with a pull request when asked to change something.

## harvest_reject

A comment `/reject <channel id> <reason>` from a maintainer on a harvest pull request: `logos reject` gives the channel
back its logo of `main` (or none) and adds the proposed URL to `data/rejected.csv`; the bot commits and answers.

## epg-check

Every Friday at 04:00 UTC (or by hand for given countries): `logos epg-check` for a weekly slice of 30 countries of
iptv-org (every country in about 8 weeks). Replacements proved by the channel website are automatic; Claude reviews
the other cases (`logos set` the guide's logo when it is the current one, `logos dismiss` it otherwise, with the page
that proved it). One pull request per country (branch `epg/<cc>`), merged when Claude says it is ready.

## status check

Every day at 05:30 UTC: `logos status-check` lists the channels closed here (from iptv-org, most often) that a TV
guide of worldwide-tv-logos/epg still gives real programmes for. Claude checks each one on the web and sets its
status with `logos channel-edit` (kept against iptv-org afterwards; a channel confirmed closed is not asked again
for 90 days). The same run lists the channels that a guide of epg gives and that are not in the registry
(`missing.json` of epg, checked by epg's reviewer, proposed for a week): Claude adds the real ones with
`logos channel-add`, and epg maps their guide by name at its next pass. It also lists 40 channels without a
category and 20 time zones to check, which Claude sets with `logos channel-edit --category` / `--timezone` (a
channel it could not check comes back another day). One pull request (branch `status/check`),
merged when Claude says it is ready.

## site-check

Thursday 04:00 UTC: `logos site-check --country <cc>` for every followed country, a weekly slice of 150 current
logos. Each channel's website is found and confirmed (`sites.py`); when our logo is not on it (read plainly, then
rendered by a headless browser) and the website shows other logos, the case is listed (`summary.md`, `sites-NN.png`:
ours, then each website logo, next to the top of the website). Claude applies a newer logo (`logos set`) or
dismisses it (`logos dismiss`); one pull request per country (branch `site/<cc>`).

## health

Every day 08:30 UTC: a workflow whose last run on main failed, a pull request of the bot open for more than two
days (or `review:redo` for more than one), an old `needs:maintainer` label: listed by `.github/scripts/health.py`,
then fixed by Claude in the same run (CLAUDE.md, "Health check": a run started again, a pull request redone, a fix of
the code by a tested pull request). One issue labelled `health` keeps the list and what Claude did, closed when all
is clear.

## clock

GitHub delays or drops scheduled runs when it is busy (measured: `update` started from 1 to 13 hours late or not at
all, the Wednesday hunt a day late, a Thursday check not started). The `clock` workflow starts every workflow of
`.github/clock.json` that did not start since its last slot (by `workflow_dispatch`, which is not dropped), waits until
the next slot and starts itself again (`.github/scripts/clock.py`); one clock at a time. Its hourly schedule restarts
the chain if it broke, and each workflow keeps its own schedule as a fallback.

## bulk

By hand only: `logos bulk` for every country of iptv-org (or the countries given), four at a time, one commit per
country pushed to main. The iptv-org logos are added without review (maintainer's decision of 2026-11-22).

## update

Every night at 03:00 UTC (or by hand): `logos update` applies the open issues labelled `approved`, one by one
(a faulty one is commented, labelled `check:failed` and loses `approved`); then `logos validate`, `logos export`
(`missing/`), one commit closing the processed issues (`Closes #N`), and a comment on each with what changed.
If the repository had no commit for 45 days, it makes an empty commit: GitHub disables scheduled workflows after 60
days without activity.

## deploy

On every push to `main` and after every nightly `update` (a push made by a workflow starts no other workflow):
`logos export` builds the published files (every iptv-org country and channel, `search.json`, `channels.json`,
`logos.json`, the logos) in `.api/`, published to Cloudflare R2 (`.github/scripts/r2.sh`, bucket `worldwide-tv`, keys
in the `R2_*` secrets): https://cdn.worldwide-tv.dev/database/

The website is the [website](https://github.com/worldwide-tv-logos/website) repository (https://worldwide-tv.dev), which reads these files
at runtime.

## Labels to create in the repository

`logos:add`, `logos:edit`, `logos:remove`, `logos:request`, `approved`,
`check:passed`, `check:failed`, `review:ready` and `review:redo` (created by `publish.sh`), `health`, `report`, `iptv-org:changes`, `waiting:iptv-org` (a logo for a channel or feed not in iptv-org yet: kept
`approved`, tried again every night, applied as soon as iptv-org has it). A `logos:request` issue is only checked (the channel exists and has no logo yet):
it is closed by hand once a `logos:add` request brings the image.
