# Scripts

Python 3.12 and [uv](https://docs.astral.sh/uv/). `uv sync` once, then `uv run logos <command>`.

| Command | What it does |
|---|---|
| `logos validate [--offline]` | checks `data/`, every file in `logos/` and `sources/`, and (unless `--offline`) the IDs against iptv-org |
| `logos import <file.csv> [--pause 5]` | adds or replaces logos from a CSV `channel,origin[,label]` (channel: our ID, slug or iptv-org ID); `origin` is an `https://` URL or a local file; remote downloads are spaced by `--pause` seconds |
| `logos issue-validate --number N --labels L` | checks one request (body in `RAW_BODY`); writes the problems to `temp/errors.md` |
| `logos update` | applies the approved issues (`GITHUB_REPOSITORY`, `GITHUB_TOKEN`); writes `temp/processed.txt` and `temp/changes.json` |
| `logos notify --commit SHA` | comments each processed issue with what changed |
| `logos export [--offline]` | writes `.api/logos.json` and (unless `--offline`) the data of the website (`countries.json`, `countries/<cc>.json`, `search.json`), `channels.json` and `missing/<cc>.md` |
| `logos harvest --country <cc> [--updates] [--max n] [--offset n] [--pause s] [--limit n]` | best logo of each channel of a country from every source (`worldwide_tv_logos/sources/`: Wikidata, Wikipedia and Commons for channels without a logo, iptv-org, iptv-epg, picons, xmltv-se; answers cached in `.cache/`), a weekly slice of `--max` (700) channels when the country has more, same checks as requests, into `temp/harvest/<cc>/` (manifest.csv for `logos import`, report.csv, doubts.csv, summary.md, contact sheets); `--updates` also proposes newer or better versions of current logos |
| `logos reject <channel> --base <main checkout> [--reason r] [--unconfirmed]` | refuse a logo of a harvest pull request: back to the logo of main, URL added to `data/rejected.csv`; `--unconfirmed` (no proof found, not wrong): only removed from the pull request, proposed again next time |
| `logos unreject [--channel id] [--date d] [--reason-contains text]` | remove rows of `data/rejected.csv`: those logos are proposed again |
| `logos sheet --changed [--base ref] \| --channels A,B \| --country cc` | contact sheets of logos of the repository (temp/sheets/) |
| `logos legibility [--country cc] [--min 0.02] [--sheets 300]` | logos whose drawing vanishes on the screen they are made for (the logo on a light screen, its white variant on a dark one): white or silver letters, navy on dark, measured by colour difference (CIEDE2000) of the parts that meet the transparent outside, frames and outlined shapes left out; `temp/legibility/legibility.csv` (worst first) and contact sheets |
| `logos country-add <cc>...` | follow countries (`data/countries.csv`, iptv-org codes: `uk` for the United Kingdom): harvested and hunted every week |
| `logos site-check --country <cc>... [--size 150] [--review 20] [--offset n]` | current logos looked for on their channel's website (a weekly slice); those absent from it while the website shows another logo are listed for review in `temp/site-check/<cc>/` (summary.md, sites-NN.png) |
| `logos find <id>` | every candidate for a channel or feed from every source (`worldwide_tv_logos/sources/`: an image search first: Google Images through DataForSEO, else DuckDuckGo, the channel website included), checked, ranked, on a contact sheet (temp/find/<id>/) |
| `logos set <id> <url or file>` | add or replace a logo (same preparation and checks as a request) |
| `logos move <id> <other id>` | move the logos and originals of a channel to another channel of the registry (a channel registered twice; a rename keeps its ID) |
| `logos remove <id>` | remove a logo with its variant and original |
| (harvest and hunt) | work on channels **and editions** (feeds other than the main one, named after their channel: "France 3 Alsace"); quality versions (HD, 4K...) are skipped, an edition whose logo is the drawing of its channel is skipped, and the same drawing found for several channels or editions, or already used anywhere in the repository by a
channel of another family, is a doubt (perceptual fingerprint; a family is one brand across countries or numbered
sister channels: `Eurosport6.fr`, `Eurosport8.fr`). Current logos of the country with the drawing of a channel of
another family are listed in the summary ("Current logos to check") for the review |
| `logos bulk --country <cc> [<cc>...]` | adds directly, without review, the iptv-org logos of whole countries that pass the rules (SVG or at least 300 px once prepared): every channel and edition without a logo here; skips editions with their channel's drawing, rejected URLs and drawings of a channel of another family; details in `temp/bulk/<cc>.csv` (workflow `bulk`) |
| `logos epg-check --country <cc> [--review 15]` | current logos whose iptv-epg guide channel (found without doubt: guide alias, same ID or a single channel of that name) shows another drawing: replaced when the channel website shows the guide's drawing and not ours (`seen-on`), else listed for review in `temp/epg-check/<cc>/summary.md` with a sheet (ours, then the guide's) |
| `logos dismiss <id> <url> [--reason]` | never propose this logo URL again for this channel (`data/rejected.csv`) |
| `logos seen-on <page> <logo>` | is the logo (URL, `data:image/...`, file or logo ID) shown on the page? Reads it like a browser; FOUND (the SVG written in the page, or one of its images with the same drawing, by perceptual fingerprint) or NOT FOUND: the proof a reviewer gives that a logo is current Read plainly, then rendered by a headless browser (`web.py`, Playwright) when the site refuses it or the logo is not found; drawings compared by fingerprint and by silhouette |
| harvest proofs | every logo kept that does not come from Wikidata or Wikipedia is looked for on its channel's website (`sites.py` finds it: iptv-org's address, Wikidata's, the home page, or one made from the name, confirmed by its title or domain); Website column of the summary, and `sites-NN.png`: each logo next to the top of the website |
| `logos hunt --country <cc> [--limit 40] [--sharpen 30] [--recent N]` | like harvest, for a weekly slice of the channels without a logo and of the small logos (under 1000 px, raster original: a sharper version is proposed, marked same or different drawing), every source including the website; `--recent N`: only the channels added in the last N days without a logo |
| `logos verdict ready\|hold "<report>"` | a reviewer's decision for the workflows (temp/verdict.json) |
| `logos keep <id> --case <key> --reason r [--proof page]` | a harvest review: keep a logo proposed (recorded in `temp/decisions.jsonl`, `ledger.py`); `set`, `reject` and `remove` take `--case`, `--reason` and `--proof` too |
| `logos pending` | the cases of the harvest without a decision yet (fails when there are some) |
| `logos gate --base <main checkout>` | what of a harvest review is merged (`publish.sh`): proof pages read again, logos without a standing decision put back as on main, more than 15 class B decisions held; report in `temp/gate-report.md` |
| `logos merge-data <base> <ours> [<upstream>] [--files]` | puts a change on top of main (workflows, `.github/scripts/sync.sh`): `data/logos.csv`, `data/channels.csv` and `data/external_ids.csv` rebuilt from `upstream` (default `origin/main`) and the change (`ours`), merged row by row against their common ancestor (`base`): a row the change did not touch keeps main's version. With `--files` the working tree holds main (`git reset --hard origin/main`) and the change's logo files are applied on top (one source per logo, `data/rejected.csv` rows added): no rebase, so two versions of an image never conflict |
| `logos channels-init` | our channel registry (`data/channels.csv`, `data/external_ids.csv`, see `roadmap/01-channel-registry.md`): every iptv-org channel and edition of the followed countries gets a `ch_` ID and its iptv-org ID; adds only, run every night by `update` |
| `logos channel <ref>` | show a registry channel from our ID, its slug, or its iptv-org or Wikidata ID |
| `logos lookup <text> [--country cc]` | channels and logos for an ID (ours, iptv-org, Wikidata, a TV guide channel: `mapping.json` of worldwide-tv-logos/epg, read once a day) or a name, with their score |
| `logos channel-add <name> --country <cc> [--alias a] [--website u] [--parent ref]` | a new channel (new `ch_` ID); refused when a channel of the country has the same name (`--force`) or the country is not followed (`--any-country`) |
| `logos channel-edit <ref> [--name] [--slug] [--alias] [--website] [--status active\|closed\|merged] [--parent]` | change a channel; its ID never changes, its slug follows the name |
| `logos status-check` | the channels closed here that a TV guide still gives real programmes for (`closed` of the `mapping.json` of worldwide-tv-logos/epg), except those whose status was set here less than 90 days ago: and the channels a guide of epg gives that are not in the registry (`missing.json` of epg, a week): `temp/status/summary.md`, reviewed by Claude (`status_check.yml`) |
| `logos channel-delete <ref> --into <kept>` | a channel registered twice (same name, as a slug, and country): the row deleted, its IDs, name and website given to the row kept; refused when it has a logo (`logos move` first) or editions. The only way a `ch_` ID goes away (`registry.check` refuses two active rows of one name, parent and timeshift in a country) |
| `logos channel-map <ref> iptv-org\|iptv-org-feed\|iptv-org-former\|iptv-org-feed-former\|wikidata <id> [--remove]` | map another project's ID to a channel; guide IDs are never stored |
| `logos regress-check <ref>` | fails when a logo is older (its `updated`, else `added`, date) than in `ref`: an older version would come back. Run by `check` on pull requests and by `sync.sh` |
| `logos reprocess` | rebuild every logo from its original after a change of the image rules |
| `logos watch-iptvorg` | iptv-org's changes applied to the registry (`watch.py`): a rename keeps its channel (new iptv-org ID mapped, old one kept as `iptv-org-former`; an empty duplicate absorbed, one with its own logo becomes the channel ours is merged into), closures and reopenings, names and websites (unless edited here); summary in `temp/watch.md`; run every night by `update` before `channels-init` |
| `logos changes [--dry-run]` | opens, updates or closes the `iptv-org:changes` issue: channels no longer in iptv-org (warnings of `validate`), logos of channels renamed in the week, requests open at iptv-org for the followed countries |

Tests: `uv run pytest`. Style: `uv run ruff check worldwide_tv_logos tests`.

Downloads identify themselves with the repository address and honour `Retry-After`; iptv-org data is cached one
day in `.cache/`.
