# Step 5: status watch

**Status: replaced** (2026-12-04) by the daily `status check` workflow (`.github/workflows/status_check.yml`): the channels closed here that a TV guide still gives real programmes for, and the channels a guide gives that the registry lacks (`mapping.json` and `missing.json` of worldwide-tv-logos/epg), each checked on the web by Claude. The plan below is kept as it was written.

## Goal

A channel is marked `closed` only when several independent signals agree, and its logos are kept. A channel that
reappears is reopened.

## How

- **Signals**, gathered weekly per channel:
  - iptv-org `closed` date (step 3);
  - Wikidata "dissolved" (P576) or "end time" (P582);
  - no programmes in any mapped guide for 14 days;
  - website dead, or redirected to another channel's site (`web.fetch`, `sites.find`).
- **Decision**: two signals or more → proposal in a weekly pull request reviewed by Claude, like site-check
  (`status set <id> closed --reason`). One signal alone → listed only.
- **Health**: proposals left unreviewed for seven days appear in the `health` issue.

## Files to change

| File | Change |
|---|---|
| `worldwide_tv_logos/status.py` (new) | signals, decision, summary |
| `worldwide_tv_logos/sources/wikidata.py` | read P576 / P582 |
| `worldwide_tv_logos/sources/iptvepg.py` | last programme date per guide channel |
| `worldwide_tv_logos/cli.py` | `logos status-check`, `logos status set` |
| `.github/workflows/status_check.yml` (new) | weekly, with Claude review and `publish.sh` |
| `tests/test_logos.py` | signals combined, reopening |
| `CLAUDE.md`, `.github/docs/workflows.md` | the watch and how to review it |
