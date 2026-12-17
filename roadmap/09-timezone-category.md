# Step 9: time zone and category of every channel

**Status: in progress** (epic worldwide-tv-logos/database#1018).

## Goal

Every channel of the registry has the IANA time zone it is broadcast in (`Europe/Paris`) and one category out of a
small fixed set that fits the channels of every country, with category names in the language of the country.

## Decisions (2026-12-17)

- **Time zone**: `timezone` in `data/channels.csv`, on every row, editions included (an edition may be in another
  zone than its channel: US East and West feeds, Canal+ Antilles). From the iptv-org feed (`feeds.json`,
  `timezones`; the first one of the channel's country when there are several), else the main channel's, else the
  country's only zone (`zone.tab` of the IANA database, package `tzdata`); left empty in countries with several
  zones. Measured: a zone for 98 % of the 31,686 active channels.
- **Category**: `category`, one code of `data/categories.csv`: `general`, `news`, `sports`, `movies`,
  `entertainment`, `kids`, `knowledge`, `music`, `lifestyle`, `religion`, `shopping`, `adult`. From iptv-org's 31
  categories (`registry.IPTV_CATEGORIES`; with several, the most specific in `CATEGORY_PRIORITY`). An edition with an
  empty category takes its channel's. Measured: about 5,100 active channels without one, reviewed, never guessed.
- **Names**: the channels store the code only; `data/category_labels.csv` gives the names (`category,language,label`),
  English always, and every language of a followed country (`languages` of `data/countries.csv`, first = default).
- **Edits**: a row not edited here (`updated` empty) follows iptv-org; an edited one only gets what it lacks.

## Steps

| # | Issue | What | Status |
|---|---|---|---|
| 1 | database#1019 | Schema and tools: columns, checks (errors for unknown values, warnings for what is missing), `channels-fill`, `channel-add`/`channel-edit` options, request forms, `channels.json`, `categories.json`, `languages` of `countries/<cc>.json` | Done |
| 2 | database#1020 | Data: `channels-fill` run, names in the languages of the followed countries, `channels-fill` in the nightly `update` | To do |
| 3 | database#1021 | Strict checks, the daily review completes what iptv-org does not give | To do |
| 4 | website#24 | Category filter in the country's language, channel time zone | To do |

## Published

- `channels.json`: `timezone`, `category` (resolved for editions).
- `categories.json`: `{version, categories: [{id, description, labels: {<language>: <name>}}]}`.
- `countries/<cc>.json`: `languages`; each channel `category`, `timezone`; each edition `timezone`.
