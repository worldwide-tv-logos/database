"""Pages of the former website (worldwide-tv-logos.github.io/database/...) sent to the website of the organisation.

The website moved to the `website` repository (https://worldwide-tv.dev). GitHub Pages still serves the data files of this repository
(.api/: JSON, logos); a page that no longer exists there gets 404.html, which sends the visitor to the same path on the
new website, with its query and hash (`/database/countries/fr?channel=ch_x` -> `<website>/countries/fr?channel=ch_x`;
the old hash links `#/fr/<id>` are handled by the website). The home page does the same.

    python3 .github/scripts/redirects.py <published dir> <website address>
"""
from __future__ import annotations

import sys
from pathlib import Path

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Worldwide TV Logos</title>
<meta name="robots" content="noindex">
<link rel="canonical" href="{site}/">
<script>
  var path = location.pathname.replace(/^\\/database(\\/|$)/, '/');
  location.replace('{site}' + path + location.search + location.hash);
</script>
</head>
<body>
<p>The website moved to <a href="{site}/">{site}</a>.</p>
</body>
</html>
"""


def main() -> int:
    out, site = Path(sys.argv[1]), sys.argv[2].rstrip('/')
    page = PAGE.replace('{site}', site)
    for name in ('index.html', '404.html'):
        (out / name).write_text(page, encoding='utf-8')
    print(f'{out}/index.html and 404.html send to {site}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
