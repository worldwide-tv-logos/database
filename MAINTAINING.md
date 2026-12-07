# Maintaining

Maintainers review requests; the bot does everything else. A maintainer never edits `data/`, `logos/` or
`sources/` by hand.

## Daily routine

Claude decides every request and every logo of the pull requests it prepares (see CLAUDE.md): it approves the
right requests and closes the others with the reason, rejects the wrong or unverifiable harvested logos, and the
pull requests are merged automatically. Nothing waits for you: a review that did not finish is done again
(`review:redo`), and what breaks is fixed by Claude in the daily health check (issue labelled `health`, which says
what it did). Your part is only checking Claude's decisions from time to time (monthly report). Write `@claude` in an issue or pull request to ask it
something.

1. Open the [requests that passed the checks](../../issues?q=is%3Aopen+label%3Acheck%3Apassed+-label%3Aapproved).
2. For each one, review it (below), then add the `approved` label, or comment and close it.
3. Done: the nightly `update` workflow (03:00 UTC) applies each approved request alone, commits it, closes the
   issue with a summary, and the `deploy` workflow publishes the data
   and logos, read by the [website](https://worldwide-tv.dev).

A request labelled `check:failed` waits for its author: the bot has already explained what to fix, and checks it
again when the issue is edited. Close it after 30 days without an answer.

## Channel registry

`data/channels.csv` gives every channel our own ID (`ch_` + 10 characters, never changed, never reused) and a
readable slug; `data/external_ids.csv` maps its iptv-org and Wikidata IDs. The nightly `update` registers new
iptv-org channels and logos (`logos channels-init`); changes go through `logos channel-add`, `channel-edit` and
`channel-map`, never by hand. The plan is in [roadmap/](roadmap/README.md).

## Reviewing a request

| Request | Check |
|---|---|
| logos/add, logos/edit | the image is the logo **currently on air** for this exact channel or edition (compare with the channel's website or a recent screenshot); it is not a festival, event or temporary logo; the source looks official or faithful |
| logos/remove | the reason is real (wrong channel, outdated branding, poor quality); a closed channel can keep its logo |
| logos/request | nothing to approve: leave it open until someone answers with logos/add, then close it |

The bot has already checked the IDs, the image (format, size, transparency) and duplicates. If a request is edited
after its approval, the bot withdraws the approval: review it again.

A channel that is not in iptv-org yet can be approved: it waits with `waiting:iptv-org` and is applied the night
iptv-org adds it.

## Changes on the iptv-org side

Every night `logos watch-iptvorg` (workflow `update`) applies what changed at iptv-org to our registry: a renamed
channel keeps its ID and its logo, a closed one is marked closed, names and websites follow (unless edited here).
Every Monday the `changes` workflow updates the issue labelled
[`iptv-org:changes`](../../issues?q=is%3Aopen+label%3Aiptv-org%3Achanges): logos of channels renamed in the week (a new
branding?), channels no longer in iptv-org, and the requests open at iptv-org for the followed countries. Claude
checks them; the issue closes by itself when the list is empty.

## Weekly harvest pull requests

Every Sunday the `harvest` workflow looks for the logos of each country of `data/countries.csv` (every source of
`worldwide_tv_logos/sources/`; a weekly slice of 700 channels for the largest countries): missing logos, and newer or better versions of current ones (original changed at its source, SVG found,
much larger, logo replaced in iptv-org). It opens one pull request per country, `Weekly harvest: <country>`, unless
the previous one is still open.

The image search (first source of `logos find` and of the weekly hunts of missing logos, not of the full harvests:
one search per channel; Google Images through DataForSEO when the repository secrets `DATAFORSEO_LOGIN` and
`DATAFORSEO_PASSWORD` are set, about 0.002 USD a search, else DuckDuckGo, free, spaced by 8 seconds) finds many logos the other sources miss, but most of its
results are photos, posters, older brandings or namesakes: check its candidates with extra care, ideally against the
channel's own website. With the same secrets, every harvest also asks Google's search by image (high priority, about 0.0012 USD a
logo said to be one: an SVG file or "logo" in its address) for the logos the channel's website did not show us: a page of that website showing the logo proves it. The secrets are the API login and password of https://app.dataforseo.com/api-access (not the account's), and its
IP whitelist must be off: GitHub's runners change IP at every run (DataForSEO answers `40207 Access denied. Your IP
is not whitelisted`, and the harvest then goes on with DuckDuckGo).

1. Open the *Files changed* tab: every new logo is shown, and an update is shown before and after.
2. Check each one like a logos/add request: the logo currently on air for this exact channel.
3. Refuse a logo by commenting `/reject <channel id> <reason>` (e.g. `/reject Cuatro.es old branding`): the bot
   removes it from the pull request and adds it to `data/rejected.csv`, so it is never proposed again.
4. Merge. Images the bot was unsure about (the same image for several channels) are listed as doubts and are not
   in the pull request.

A country is followed by adding its line to `data/countries.csv` (code, name). On Wednesdays the `hunt` pull
requests bring the logos of channels that had none, found the same way and reviewed by Claude.

## Letting Claude merge

Pull requests prepared by Claude (harvest, hunt, requests, iptv-org changes) contain data only. They are merged
automatically when Claude says they are ready and `logos validate` passes; one whose review did not finish or
said `hold` is closed and done again (label `review:redo`). To review everything by hand for a while, create the repository variable
`AUTO_MERGE` with the value `false` (Settings > Secrets and variables > Actions > Variables); delete it to let Claude
merge again. The monthly `report` issue sums up what Claude did, and any merged change can be reverted.

## Other pull requests

Only for bulk imports (`uv run logos import`). Merge when the `check` workflow is green and a sample of the new
logos looks right on the PR's files tab. Commit messages are in English.

## Becoming a maintainer

Contributors with several accepted requests can ask in an issue. Maintainers have the triage role (enough to add
labels and close issues), or the write role to also merge harvest pull requests.
