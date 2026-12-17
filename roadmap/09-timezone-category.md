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
- **Languages** (step 2): 10 languages for the 32 followed countries: `en`, `fr`, `es`, `pt` (`pt-br` for Brazil:
  "Esportes"), `de`, `it`, `nl`, `pl`, `ar`, `lb`; countries with several list them all, the main one first
  (`be`: `fr,nl,de`; `ch`: `de,fr,it`; `ca`: `en,fr`; `lu`: `lb,fr,de`; `dz`, `ma`, `tn`: `ar,fr`; `us`: `en,es`).
- **Filled** (2026-12-17): 31,614 rows got a zone and 16,985 a category; of 31,708 active channels, 125 without a
  zone, 5,122 without a category, 2,523 with a zone outside their country (mostly FAST channels in us and uk).
- **Cleared before the daily review** (2026-12-17, step 3):
  - Zones: iptv-org's feed zones are often another continent's (America/Santiago for Los Angeles stations). The
    fill now takes a US station's zone from its city (`broadcast_area`, `ct/USLAX`, with iptv-org's `cities.json`),
    accepts a zone of the broadcast area (countries and `regions.json`), and gives a national feed with another
    continent's zone its country's main zone. 114 of the 125 channels without a zone set by hand (city or market
    known). Left for the review: 11 without a zone, 65 doubtful zones (feeds made for other countries).
  - Categories: 356 set from the genres of their programmes in epg's guides (4 days), each one read against what
    the channel is; guides with one label for the whole day were not used alone. Left: about 3,260.

## Steps

| # | Issue | What | Status |
|---|---|---|---|
| 1 | database#1019 | Schema and tools: columns, checks (errors for unknown values, warnings for what is missing), `channels-fill`, `channel-add`/`channel-edit` options, request forms, `channels.json`, `categories.json`, `languages` of `countries/<cc>.json` | Done |
| 2 | database#1020 | Data: `channels-fill` run, names in the languages of the followed countries (`category-label`, `country-add --languages`), `channels-fill` in the nightly `update` | Done |
| 3 | database#1021 | Strict checks (a channel added here since 2026-12-18 needs its zone and category: `registry.STRICT_SINCE`), the daily review completes what iptv-org does not give (40 categories and 20 zones a day, `status-check`) | Done |
| 4 | website#24 | Category filter in the country's language, channel time zone | To do |

## Published

- `channels.json`: `timezone`, `category` (resolved for editions).
- `categories.json`: `{version, categories: [{id, description, labels: {<language>: <name>}}]}`.
- `countries/<cc>.json`: `languages`; each channel `category`, `timezone`; each edition `timezone`.
