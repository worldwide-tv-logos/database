import io
import json

import pytest
from PIL import Image

from worldwide_tv_logos import cli, guides, harvest, image, issues, ops, registry, site
from worldwide_tv_logos.db import Channel, Database, ExternalId, Logo
from worldwide_tv_logos.iptvorg import IptvOrg

IPTV = IptvOrg({'France3.fr': {'id': 'France3.fr', 'name': 'France 3', 'country': 'FR'},
                'TF1.fr': {'id': 'TF1.fr', 'name': 'TF1', 'country': 'FR'}},
               {('France3.fr', 'Alsace'): {}, ('France3.fr', 'National'): {}})


def png(w, h, color=(200, 0, 0, 255), bg=(0, 0, 0, 0), margin=0):
    img = Image.new('RGBA', (w + 2 * margin, h + 2 * margin), bg)
    img.paste(Image.new('RGBA', (w, h), color), (margin, margin))
    out = io.BytesIO()
    img.save(out, 'PNG')
    return out.getvalue()


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect x="5" y="5" width="30" height="10" fill="#111"/></svg>'


F3, ALS, TF1, BIS = 'ch_france3000', 'ch_f3a5ace000', 'ch_tf1000000a', 'ch_tf1b000000'   # channels of the test registry


@pytest.fixture(autouse=True)
def no_image_search(monkeypatch):
    """No DuckDuckGo search in tests: no result, and no pause between searches."""
    from worldwide_tv_logos.sources import duckduckgo
    monkeypatch.setattr(duckduckgo, 'search_images', lambda query, n: [])
    monkeypatch.setattr(duckduckgo, 'PAUSE', 0)
    monkeypatch.setattr(duckduckgo, 'RETRY_AFTER', 0)
    monkeypatch.delenv('DATAFORSEO_LOGIN', raising=False)       # no paid search in tests
    monkeypatch.delenv('DATAFORSEO_PASSWORD', raising=False)


@pytest.fixture
def bare(tmp_path):
    """A repository with an empty registry."""
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'countries.csv').write_text('code,name\nfr,France\n', encoding='utf-8')
    return Database(tmp_path).load()


@pytest.fixture
def db(bare):
    """France 3 with its edition France 3 Alsace, TF1, and TF1 Bis (no iptv-org ID), in the registry."""
    for cid, slug, name, parent, source, ext in (
            (F3, 'france-3.fr', 'France 3', '', 'iptv-org', 'France3.fr'),
            (ALS, 'france-3-alsace.fr', 'France 3 Alsace', F3, 'iptv-org-feed', 'France3.fr@Alsace'),
            (TF1, 'tf1.fr', 'TF1', '', 'iptv-org', 'TF1.fr'),
            (BIS, 'tf1-bis.fr', 'TF1 Bis', '', '', '')):
        bare.channels[cid] = Channel(cid, slug, name, '', 'fr', 'active', parent, added='2026-11-23')
        if source:
            bare.external_ids[(source, ext)] = ExternalId(cid, source, ext, 'import', '2026-11-23')
    bare.save()
    return Database(bare.root).load()


def test_names_are_derived_from_our_channel_id():
    logo = Logo(ALS, 'white')
    assert (logo.file, logo.logo_id) == (f'logos/{ALS}.white.png', ALS)
    assert Logo(TF1).file == f'logos/{TF1}.png'


def test_prepare_trims_removes_white_frame_and_refuses_bad_images():
    img, notes = image.prepare(png(800, 300, margin=50))
    assert img.size == (800, 300) and notes == []                         # margin trimmed, never upscaled
    img, notes = image.prepare(png(800, 300, bg=(255, 255, 255, 255), margin=40))
    assert notes == ['white frame removed'] and img.size == (800, 300)
    img, notes = image.prepare(png(800, 300, bg=(0, 0, 255, 255), margin=40))   # brand block kept
    assert notes == [] and img.size == (880, 380)
    with pytest.raises(image.ImageError, match='too small'):
        image.prepare(png(250, 100))
    with pytest.raises(image.ImageError, match='HTML'):
        image.prepare(b'<html>blocked</html>')


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, 'PNG')
    return out.getvalue()


def test_white_background_touching_the_drawing_is_removed_unless_the_logo_needs_it():
    # white background (60 % of the border) cut by a red band touching the left, right and bottom edges: it goes,
    # with the white reached from the edges; the red parts stay
    img = Image.new('RGBA', (800, 300), (255, 255, 255, 255))
    img.paste(Image.new('RGBA', (800, 100), (200, 0, 0, 255)), (0, 200))
    img.paste(Image.new('RGBA', (100, 50), (200, 0, 0, 255)), (600, 0))
    out, notes = image.prepare(_png(img))
    assert notes == ['white frame removed'] and out.size == (800, 300)
    assert out.getpixel((10, 10))[3] == 0 and out.getpixel((330, 299))[3] == 255 and out.getpixel((650, 10))[3] == 255
    # black letters with white counters on a white background (EDA TV): without it the logo would be unreadable
    # on a dark screen, so the white background is kept
    img = Image.new('RGBA', (800, 300), (255, 255, 255, 255))
    for x in (0, 325, 650):
        img.paste(Image.new('RGBA', (150, 300), (10, 10, 10, 255)), (x, 0))
        img.paste(Image.new('RGBA', (50, 100), (255, 255, 255, 255)), (x + 50, 100))
    out, notes = image.prepare(_png(img))
    assert notes == [] and out.getpixel((250, 150))[3] == 255
    assert image.without_white_background(out) is None                   # so check_file does not report it


def test_svg_is_rendered_at_target_width_and_dark_logo_gets_white_variant():
    img, _ = image.prepare(SVG)
    assert img.size == (image.TARGET_WIDTH, image.TARGET_WIDTH // 3)
    white = image.white_variant(img)
    assert white is not None and white.getpixel((10, 10))[:3] == (255, 255, 255)
    assert image.white_variant(image.prepare(png(800, 300))[0]) is None     # red logo: readable on dark
    block = Image.new('RGBA', (800, 300), (0, 0, 0, 255))                       # white text on a black block
    block.paste(Image.new('RGBA', (500, 100), (255, 255, 255, 255)), (150, 100))
    assert image.white_variant(block) is None


def test_set_logo_writes_logo_original_variant_and_validates(db):
    changes = ops.set_logo(db, ALS, SVG, 'https://example.org/f3.svg', today='2026-11-21')
    assert len(changes) == 2
    db.save()
    assert (db.root / f'logos/{ALS}.png').is_file()
    assert (db.root / f'logos/{ALS}.white.png').is_file()
    assert (db.root / f'sources/{ALS}.svg').read_bytes() == SVG
    assert cli.validate(Database(db.root).load(), IPTV) == []
    # replacement by a coloured logo: same file names, no white variant any more, dates kept / updated
    ops.set_logo(db, ALS, png(900, 300), 'issue #3', today='2026-12-01')
    db.save()
    again = Database(db.root).load()
    logo = again.logos[(ALS, '')]
    assert (logo.added, logo.updated, logo.origin) == ('2026-11-21', '2026-12-01', 'issue #3')
    assert (ALS, 'white') not in again.logos
    assert not (db.root / f'logos/{ALS}.white.png').exists()
    assert [p.name for p in (db.root / 'sources').iterdir()] == [f'{ALS}.png']
    assert cli.validate(again, IPTV) == []


def test_unknown_ids_are_refused(db):
    with pytest.raises(ops.RequestError, match='not a channel ID of our registry'):
        ops.set_logo(db, 'ch_0000000000', png(800, 300), 'x')
    with pytest.raises(ops.NotRegistered, match='not a channel of our registry yet'):
        ops.channel_of(db, 'Nope.fr')                                   # an iptv-org ID: may come, waits
    with pytest.raises(ops.RequestError, match='unknown channel') as exc:
        ops.channel_of(db, 'France 3')
    assert not isinstance(exc.value, ops.NotRegistered)
    assert ops.channel_of(db, 'France3.fr@Alsace').id == ALS and ops.channel_of(db, 'tf1.fr').id == TF1


def test_validate_finds_stray_and_misnamed_files(db):
    ops.set_logo(db, TF1, png(800, 300), 'x')
    db.save()
    (db.root / 'logos/tf1-fr.png').write_bytes(png(800, 300))
    (db.root / 'sources/Old.fr.png').write_bytes(b'x')
    errors = cli.validate(Database(db.root).load(), IPTV)
    assert any('tf1-fr.png: not listed' in e for e in errors)
    assert any('Old.fr.png: original of no logo' in e for e in errors)


BODY = """### Channel ID

ch_f3a5ace000

### Logo URL

https://example.org/f3-alsace.png

### Notes (optional)

_No response_
"""


def test_issue_form_is_parsed_validated_and_applied(db):
    req = issues.parse(12, ['logos:add', 'approved'], BODY)
    assert (req.kind, req.get('channel'), req.get('notes')) == ('logos:add', ALS, '')
    fake = {'https://example.org/f3-alsace.png': png(1000, 400)}
    assert issues.validate(req, db, downloader=fake.__getitem__) == []
    changes = issues.apply(req, db, downloader=fake.__getitem__)
    assert changes[0].startswith(f'added logos/{ALS}.png')
    assert db.logos[(ALS, '')].origin == 'issue #12'
    with pytest.raises(ops.RequestError, match='one of the labels'):                # guide aliases moved to epg
        issues.parse(14, ['aliases:add'], f'### Channel ID\n\n{ALS}\n')


class FakeGitHub:
    def __init__(self, items):
        self.items, self.comments, self.labels = items, [], []

    def approved_issues(self):
        return self.items

    def comment(self, n, text):
        self.comments.append((n, text))

    def add_labels(self, n, labels):
        self.labels.append((n, labels))

    def remove_label(self, n, label):
        self.labels.append((n, '-' + label))


def test_update_applies_each_issue_alone_and_skips_faulty_ones(db, monkeypatch):
    good = {'number': 1, 'labels': [{'name': 'logos:add'}, {'name': 'approved'}], 'body': BODY}
    bad = {'number': 2, 'labels': [{'name': 'logos:add'}, {'name': 'approved'}], 'body': BODY.replace(ALS, 'France 3')}
    gh = FakeGitHub([good, bad])
    monkeypatch.setattr(cli.net, 'GitHub', lambda: gh)
    monkeypatch.setattr(cli.iptvorg, 'load', lambda root: IPTV)
    monkeypatch.setattr(issues.net, 'download', lambda url: png(1000, 400))
    monkeypatch.setattr(issues, 'apply', lambda req, db_, downloader=None, _a=issues.apply:
                        _a(req, db_, downloader=lambda u: png(1000, 400)))
    assert cli.main(['--root', str(db.root), 'update']) == 0
    assert (db.root / 'temp/processed.txt').read_text() == 'Closes #1'
    assert gh.comments[0][0] == 2 and (2, ['check:failed']) in gh.labels
    assert list(json.loads((db.root / 'temp/changes.json').read_text())) == ['1']
    assert cli.validate(Database(db.root).load(), IPTV) == []


def test_every_form_action(db):
    fake = {'https://example.org/f3-alsace.png': png(1000, 400)}
    get = fake.__getitem__
    add = issues.parse(1, ['logos:add'], BODY)
    issues.apply(add, db, downloader=get)
    assert 'use the logos/edit form' in issues.validate(add, db, downloader=get)[0]
    edit = issues.parse(2, ['logos:edit'], BODY)
    assert issues.validate(edit, db, downloader=get) == []
    assert issues.apply(edit, db, downloader=get)[0].startswith(f'replaced logos/{ALS}.png')
    new_edit = issues.parse(3, ['logos:edit'], BODY.replace(ALS, TF1))
    assert 'use the logos/add form' in issues.validate(new_edit, db, downloader=get)[0]
    request = issues.parse(4, ['logos:request'], f'### Channel ID\n\n{TF1}\n')
    assert issues.validate(request, db) == []
    with pytest.raises(ops.RequestError, match='fulfilled by a logos/add'):
        issues.apply(request, db)
    gone = issues.parse(7, ['logos:remove'], BODY)
    assert issues.apply(gone, db)[0] == f'removed logos/{ALS}.png'


def _logo_issue(n, kind, cid):
    return {'number': n, 'labels': [{'name': kind}, {'name': 'check:passed'}],
            'body': f'### Channel ID\n\n{cid}\n\n### Logo URL\n\nhttps://example.org/{n}.svg\n'}


def test_a_second_request_for_the_same_channel_is_a_duplicate(db):
    others = [_logo_issue(769, 'logos:add', ALS), _logo_issue(771, 'logos:add', TF1),
              _logo_issue(775, 'logos:edit', ALS),
              {'number': 700, 'labels': ['logos:request'], 'body': f'### Channel ID\n\n{F3}\n'}]
    first, second = (issues.parse(n, ['logos:add'], _logo_issue(n, 'logos:add', ALS)['body']) for n in (769, 770))
    assert issues.earlier_request(first, db, others) is None                    # the first one goes on
    number, why = issues.earlier_request(second, db, others)
    assert number == 769 and why.startswith('#769 already asks for a logo of this channel')

    def wanted(n, cid):
        return issues.parse(n, ['logos:request'], f'### Channel ID\n\n{cid}\n')
    assert issues.earlier_request(wanted(701, F3), db, others)[0] == 700        # a second logo wanted
    assert issues.earlier_request(wanted(800, ALS), db, others)[0] == 769       # someone already sends it
    assert issues.earlier_request(wanted(600, ALS), db, others) is None         # the first one


def test_issue_validate_says_which_requests_to_close(db, tmp_path):
    def run(n, kind, cid, others=()):
        (tmp_path / 'open.json').write_text(json.dumps(list(others)), encoding='utf-8')
        cli.main(['--root', str(db.root), 'issue-validate', '--number', str(n), '--labels', kind,
                  '--body', f'### Channel ID\n\n{cid}\n', '--open', str(tmp_path / 'open.json')])
        close = db.root / 'temp' / 'close.json'
        channel = db.root / 'temp' / 'channel.txt'
        return (json.loads(close.read_text()) if close.is_file() else None,
                channel.read_text() if channel.is_file() else None)
    assert run(5, 'logos:request', ALS) == (None, ALS)                          # valid: the channel for the search
    assert run(6, 'logos:request', ALS, [{'number': 5, 'labels': ['logos:request'],
                                          'body': f'### Channel ID\n\n{ALS}\n'}]) == (
        {'reason': 'duplicate', 'of': 5}, None)
    issues.apply(issues.parse(1, ['logos:add'], BODY), db,
                 downloader={'https://example.org/f3-alsace.png': png(1000, 400)}.__getitem__)
    db.save()
    assert run(7, 'logos:request', ALS) == ({'reason': 'completed'}, None)     # it has a logo now


def test_notify_closes_the_logo_requests_whose_channel_has_a_logo_now(db, monkeypatch):
    class GitHub(FakeGitHub):
        def __init__(self):
            super().__init__([])
            self.closed = []

        def open_issues(self, label):
            assert label == 'logos:request'
            return [{'number': 30, 'body': f'### Channel ID\n\n{ALS}\n'},
                    {'number': 31, 'body': f'### Channel ID\n\n{TF1}\n'},
                    {'number': 32, 'body': '### Channel ID\n\nnot an id\n'}]

        def edit_issue(self, n, **fields):
            self.closed.append((n, fields))
    issues.apply(issues.parse(1, ['logos:add'], BODY), db,
                 downloader={'https://example.org/f3-alsace.png': png(1000, 400)}.__getitem__)
    db.save()
    gh = GitHub()
    monkeypatch.setattr(cli.net, 'GitHub', lambda: gh)
    monkeypatch.setattr(cli.iptvorg, 'load', lambda root: IPTV)
    assert cli.main(['--root', str(db.root), 'notify']) == 0                      # no changes.json: still closes
    assert gh.closed == [(30, {'state': 'closed', 'state_reason': 'completed'})]
    assert gh.comments[0][0] == 30 and 'has a logo now' in gh.comments[0][1]


def test_forms_take_our_channel_id_only(db):
    fake = {'https://example.org/f3-alsace.png': png(1000, 400)}
    for other in ('France3.fr@Alsace', 'france-3-alsace.fr', 'France 3 Alsace'):  # iptv-org ID, slug, name
        req = issues.parse(9, ['logos:add'], BODY.replace(ALS, other))
        assert 'not a channel ID' in issues.validate(req, db, downloader=fake.__getitem__)[0]
    req = issues.parse(10, ['logos:add'], BODY.replace(ALS, 'ch_0000000000'))
    assert 'channels/add form' in issues.validate(req, db, downloader=fake.__getitem__)[0]
    db.channels[TF1].status, db.channels[TF1].parent = 'merged', BIS          # merged: the current one is named
    req = issues.parse(11, ['logos:add'], BODY.replace(ALS, TF1))
    assert f'is now `{BIS}`' in issues.validate(req, db, downloader=fake.__getitem__)[0]


def test_iptv_org_changes_are_warnings(db):
    ops.set_logo(db, TF1, png(800, 300), 'x')
    db.save()
    later = IptvOrg({'TF1.fr': {'id': 'TF1.fr', 'country': 'FR', 'replaced_by': 'TF1New.fr'}}, {})
    warnings = []
    assert cli.validate(Database(db.root).load(), later, warnings) == []          # never blocking
    assert 'replaced by `TF1New.fr`' in warnings[0]
    gone = IptvOrg({}, {})
    warnings = []
    assert cli.validate(Database(db.root).load(), gone, warnings) == []
    assert 'no longer in iptv-org' in warnings[0]
    assert ops.remove_logo(db, TF1) == [f'removed logos/{TF1}.png']
    db.save()
    assert cli.validate(Database(db.root).load(), IPTV) == []


def test_second_addition_the_same_night_is_refused(db):
    fake = {'https://example.org/f3-alsace.png': png(1000, 400)}
    first, second = issues.parse(1, ['logos:add'], BODY), issues.parse(2, ['logos:add'], BODY)
    assert issues.validate(second, db, downloader=fake.__getitem__) == []    # valid when submitted
    issues.apply(first, db, downloader=fake.__getitem__)
    with pytest.raises(ops.RequestError, match='already has a logo'):
        issues.apply(second, db, downloader=fake.__getitem__)


def test_changes_issue_body_lists_each_warning():
    body = cli.changes_body(['data/logos.csv Syfy.fr: `Syfy.fr` is replaced by `SciFi.fr` in iptv-org'])
    assert '- [ ] data/logos.csv Syfy.fr: `Syfy.fr` is replaced by `SciFi.fr`' in body


def test_site_data(db, tmp_path):
    from worldwide_tv_logos import site
    ops.set_logo(db, TF1, png(800, 300), 'x')
    ops.set_logo(db, ALS, png(800, 300), 'y')
    plus = registry.add_channel(db, 'TF1 +1', 'fr', parent=TF1, timeshift=1)   # no other ID
    db.save()
    out = tmp_path / 'api'
    stats = site.build(db, IPTV, [{'code': 'FR', 'name': 'France', 'flag': ''}], out)
    assert stats['with_logo'] == 2                                           # TF1, and France 3 by its edition
    import json
    fr = json.loads((out / 'countries' / 'fr.json').read_text(encoding='utf-8'))
    tf1 = next(c for c in fr['channels'] if c['id'] == TF1)
    assert tf1['logos'][0]['url'].endswith(f'logos/{TF1}.png') and tf1['iptv'] == 'TF1.fr'
    f3 = next(c for c in fr['channels'] if c['id'] == F3)
    assert [f['id'] for f in f3['feeds']] == [ALS] and f3['logos'][0]['feed'] == ALS
    assert f3['feeds'][0]['timeshift'] is None
    search = json.loads((out / 'search.json').read_text(encoding='utf-8'))
    assert ALS in next(r for r in search if r[0] == F3)[4].split()               # found by its ID
    assert plus.id in next(r for r in search if r[0] == TF1)[4].split()
    assert ALS not in {c['id'] for c in fr['channels']}                      # listed with its channel
    assert json.loads((out / 'countries.json').read_text(encoding='utf-8'))[0]['name'] == 'France'


def test_a_merged_duplicate_is_not_listed_but_a_replaced_channel_is(db, tmp_path):
    import json

    from worldwide_tv_logos import site
    ops.set_logo(db, TF1, png(800, 300), 'x')
    dup = registry.add_channel(db, 'TF1', 'fr', status='merged', parent=TF1)          # registered twice
    ops.set_logo(db, dup.id, png(900, 300), 'y')
    old = registry.add_channel(db, 'Old Name', 'fr', status='merged', parent=TF1)     # replaced: history
    db.save()
    out = tmp_path / 'api'
    site.build(db, IPTV, [], out)
    page = {c['id']: c for c in json.loads((out / 'countries' / 'fr.json').read_text(encoding='utf-8'))['channels']}
    assert dup.id not in page and page[old.id]['replaced_by'] == TF1
    search = json.loads((out / 'search.json').read_text(encoding='utf-8'))
    assert dup.id in next(r for r in search if r[0] == TF1)[4].split()              # its ID finds TF1
    rows = {c['id']: c for c in json.loads((out / 'channels.json').read_text(encoding='utf-8'))['channels']}
    assert (rows[dup.id]['status'], rows[dup.id]['parent'], rows[dup.id]['logo_from']) == ('merged', TF1, TF1)
    assert site.duplicate_of(db, db.channels[old.id]) == ''


def test_an_edition_of_another_countrys_channel_is_also_on_its_own_country_page(db, tmp_path):
    import json

    from worldwide_tv_logos import site
    qa = registry.add_channel(db, 'beIN Sports 1', 'qa').id
    fr = registry.add_channel(db, 'beIN Sports 1 France', 'fr', parent=qa).id
    ops.set_logo(db, qa, png(800, 300), 'x')
    db.save()
    out = tmp_path / 'api'
    site.build(db, IPTV, [], out)
    page = json.loads((out / 'countries' / 'fr.json').read_text(encoding='utf-8'))['channels']
    card = next(c for c in page if c['id'] == fr)
    assert (card['parent'], card['parent_country']) == (qa, 'qa')
    assert card['logos'][0]['url'].endswith(f'logos/{qa}.png')              # its channel's logo
    main = json.loads((out / 'countries' / 'qa.json').read_text(encoding='utf-8'))['channels'][0]
    assert [f['id'] for f in main['feeds']] == [fr]                          # still listed with its channel


def test_logos_json_gives_our_id_its_slug_and_iptv_org_id(db):
    ops.set_logo(db, ALS, png(800, 300), 'x')
    rec = cli.logo_record(db, db.logos[(ALS, '')])
    assert (rec['channel'], rec['slug'], rec['iptv'], rec['parent']) == (ALS, 'france-3-alsace.fr', 'France3.fr@Alsace', F3)
    assert rec['url'] == f'https://cdn.worldwide-tv.dev/database/logos/{ALS}.png'
    assert rec['country'] == 'fr' and rec['format'] == 'PNG' and rec['variant'] is None


def test_white_logo_gets_a_dark_version_and_white_box_with_black_text_is_kept():
    from PIL import Image as PILImage
    from PIL import ImageDraw as PILDraw
    letters = PILImage.new('RGBA', (800, 300), (0, 0, 0, 0))
    PILDraw.Draw(letters).rectangle((0, 0, 799, 299), outline=(255, 255, 255, 255), width=40)   # white on clear
    main, white = image.variants(letters)
    assert white is letters and main.getpixel((10, 10))[:3] == (image.INK,) * 3
    box = PILImage.new('RGBA', (800, 300), (255, 255, 255, 255))
    for x in range(200, 600, 40):                                                     # thin black letters in a white box
        PILDraw.Draw(box).rectangle((x, 100, x + 8, 200), fill=(0, 0, 0, 255))
    main, white = image.variants(box)
    assert main is box and white is None


def test_reject_restores_the_logo_of_main_and_records_the_url(db, tmp_path_factory):
    import shutil
    ops.set_logo(db, TF1, png(800, 300), 'https://example.org/old.png')
    db.save()
    base = tmp_path_factory.mktemp('base')
    shutil.copytree(db.root, base, dirs_exist_ok=True)
    ops.set_logo(db, TF1, png(1000, 300), 'https://example.org/new.png')   # proposed update
    db.save()
    assert cli.main(['--root', str(db.root), 'reject', 'tf1.fr', '--reason', 'old branding',
                     '--base', str(base)]) == 0
    again = Database(db.root).load()
    assert again.logos[(TF1, '')].origin == 'https://example.org/old.png'
    assert harvest.load_rejected(db.root) == {(TF1, 'https://example.org/new.png')}
    assert cli.validate(again, IPTV) == []


def test_reject_of_a_merged_logo_dates_the_restored_one_today(db, tmp_path_factory):
    import dataclasses
    import shutil
    from datetime import date
    ops.set_logo(db, TF1, png(800, 300), 'https://example.org/old.png')
    db.logos[(TF1, '')] = dataclasses.replace(db.logos[(TF1, '')], added='2026-01-01', updated='')
    db.save()
    base = tmp_path_factory.mktemp('base')
    shutil.copytree(db.root, base, dirs_exist_ok=True)
    ops.set_logo(db, TF1, png(1000, 300), 'https://example.org/new.png')   # merged update
    db.logos[(TF1, '')] = dataclasses.replace(db.logos[(TF1, '')], updated='2026-06-01')
    db.save()
    assert cli.main(['--root', str(db.root), 'reject', 'tf1.fr', '--unconfirmed', '--base', str(base)]) == 0
    again = Database(db.root).load()
    assert again.logos[(TF1, '')].origin == 'https://example.org/old.png'
    assert again.logos[(TF1, '')].updated == date.today().isoformat()


def test_black_drawing_inside_a_white_disc_is_not_darkened():
    from PIL import Image as PILImage
    from PIL import ImageDraw as PILDraw
    disc = PILImage.new('RGBA', (600, 600), (0, 0, 0, 0))
    d = PILDraw.Draw(disc)
    d.ellipse((0, 0, 599, 599), fill=(255, 255, 255, 255))
    d.rectangle((200, 150, 400, 450), fill=(0, 0, 0, 255))                                   # thick black "10"
    main, white = image.variants(disc)
    assert main is disc and white is None


def test_wikidata_logos_keep_only_the_current_one():
    from worldwide_tv_logos import sources

    def claim(file, start='', end='', rank='normal'):
        quals = {}
        if start:
            quals['P580'] = [{'datavalue': {'value': {'time': f'+{start}T00:00:00Z'}}}]
        if end:
            quals['P582'] = [{'datavalue': {'value': {'time': f'+{end}T00:00:00Z'}}}]
        return {'rank': rank, 'mainsnak': {'datavalue': {'value': file}}, 'qualifiers': quals}
    item = sources.parse_entity({'id': 'Q1', 'labels': {'es': {'value': 'Canal Sur'}}, 'claims': {
        'P154': [claim('Canal Sur 2011-2017 logo.svg'), claim('Old.png', '2008-01-01', '2011-01-01'),
                 claim('New.png', '2017-01-01'), claim('New.svg', '2017-01-01')],
        'P31': [{'rank': 'normal', 'mainsnak': {'datavalue': {'value': {'id': 'Q2001305'}}}}]}})
    assert item['names'] == ['Canal Sur'] and item['types'] == ['Q2001305']
    assert sources.current_logos(item) == [sources.COMMONS_FILE + 'New.svg', sources.COMMONS_FILE + 'New.png']


def test_website_logos_and_old_file_names():
    from worldwide_tv_logos import sources
    html = ('<header><img class="site-logo" src="/img/brand.svg"><img src="/photo.jpg" alt="news">'
            '<img src="data:image/png;base64,xx" class="logo"><link rel="icon" href="/favicon.svg"></header>')
    assert sources.website_logos('https://example.org/', html) == ['https://example.org/img/brand.svg',
                                                                    'https://example.org/favicon.svg']
    cand = harvest.Candidate('iptv-org', 'https://upload.wikimedia.org/x/Canal_Sur_2011-2017_logo.svg')
    assert harvest.evaluate(cand, lambda url: b'').error.startswith('old branding')


def test_move_logos_to_another_channel_moves_logos_and_sources(db):
    ops.set_logo(db, TF1, png(800, 300), 'x')
    db.save()
    ops.move_logos(db, TF1, BIS)
    db.save()
    again = Database(db.root).load()
    assert (BIS, '') in again.logos and (TF1, '') not in again.logos
    assert cli.validate(again, IPTV) == []
    with pytest.raises(ops.RequestError):
        ops.move_logos(db, BIS, 'ch_0000000000')


def test_navy_letters_get_a_white_variant_but_not_a_gradient():
    from PIL import Image as PILImage
    from PIL import ImageDraw as PILDraw
    navy = PILImage.new('RGBA', (800, 300), (0, 0, 0, 0))
    PILDraw.Draw(navy).rectangle((0, 0, 500, 299), fill=(5, 20, 80, 255))                       # navy letters
    PILDraw.Draw(navy).rectangle((550, 0, 799, 299), fill=(220, 50, 40, 255))                   # red part
    white = image.white_variant(navy)
    assert white is not None and white.getpixel((10, 10))[:3] == (255, 255, 255)
    assert white.getpixel((700, 10))[:3] == (220, 50, 40)
    gradient = PILImage.new('RGBA', (800, 300), (0, 0, 0, 0))
    d = PILDraw.Draw(gradient)
    for x in range(800):                                                                        # navy to blue
        d.line((x, 0, x, 299), fill=(0, 10 + x // 10, 60 + x // 5, 255))
    assert image.white_variant(gradient) is None


def test_harvest_units_come_from_the_registry():
    iptv = IptvOrg({'France3.fr': {'id': 'France3.fr', 'name': 'France 3', 'country': 'FR'}},
                   {('France3.fr', 'National'): {'id': 'National', 'is_main': True},
                    ('France3.fr', 'Alsace'): {'id': 'Alsace', 'name': 'Alsace'},
                    ('France3.fr', 'HD'): {'id': 'HD', 'name': 'HD'}})
    assert [(u['id'], u['name']) for u in registry.iptv_units(iptv, 'fr')] == [
        ('France3.fr', 'France 3'), ('France3.fr@Alsace', 'France 3 Alsace')]     # quality versions left out


def test_registry_units_are_channels_then_their_editions(db):
    units = harvest.units(db, 'fr')
    assert [u['id'] for u in units] == [F3, ALS, TF1, BIS]
    f3, als = units[0], units[1]
    assert (als['parent'], als['iptv'], als['channel'], als['feed']) == (F3, 'France3.fr@Alsace', 'France3.fr', 'Alsace')
    assert harvest.iptv_key(als) == ('France3.fr', 'Alsace') and harvest.iptv_key(units[3]) == ('', '')
    assert units[3]['channel'] == 'tf1bis.fr'                                   # family name made from the slug
    assert harvest.channel_keys(als) == {'france3alsace'}            # never the key of the channel itself
    assert 'france3' in harvest.channel_keys(f3)


def test_fingerprint_sees_the_same_drawing_through_resizing():
    big = Image.open(io.BytesIO(png(1000, 400))).convert('RGBA')
    small = big.resize((500, 200))
    other = Image.new('RGBA', (1000, 400), (0, 0, 0, 0))
    other.paste((0, 0, 255, 255), (0, 0, 300, 400))
    assert image.same_drawing(image.fingerprint(big), image.fingerprint(small))
    assert not image.same_drawing(image.fingerprint(big), image.fingerprint(other))


def test_iptv_epg_guide_logos_by_alias_id_and_name(tmp_path):
    import gzip

    from worldwide_tv_logos import sources
    xml = (b'<?xml version="1.0"?><tv>'
           b'<channel id="La1.es"><display-name>ES - La 1</display-name><icon src="https://e/la1"/></channel>'
           b'<channel id="Tele5Guide"><display-name>Telecinco</display-name><icon src="https://e/t5"/></channel>'
           b'<channel id="Cuatro.es"><display-name>Cuatro</display-name></channel>'
           b'<channel id="Mega.es"><display-name>ES - Mega</display-name><icon src="https://e/mega"/></channel>'
           b'<programme channel="La1.es"><title>x</title></programme>'
           b'<channel id="Late.es"><icon src="https://e/late"/></channel></tv>')
    channels = sources.parse_iptv_epg(gzip.compress(xml))
    assert [c['id'] for c in channels] == ['La1.es', 'Tele5Guide', 'Cuatro.es', 'Mega.es']
    assert channels[2]['icon'] == ''
    assert channels[0]['names'] == ['La 1']
    assert sources.load_iptv_epg(tmp_path, 'es', lambda *a, **k: gzip.compress(xml)) == channels
    assert sources.load_iptv_epg(tmp_path, 'es', lambda *a, **k: b'') == channels  # cached one day

    epg = sources.EpgIndex(channels, {'ch_mega000000': 'Mega.es'}, harvest.key)      # alias of epg's mapping
    assert epg.logos({'id': 'La1.es'}, set()) == ['https://e/la1']
    assert epg.logos({'id': 'Telecinco.es'}, {harvest.key('Telecinco')}) == ['https://e/t5']
    assert epg.logos({'id': 'ch_mega000000', 'iptv': 'MegaTV.es'}, set()) == ['https://e/mega']
    assert epg.logos({'id': 'ch_1a1000000a', 'iptv': 'La1.es'}, set()) == ['https://e/la1']          # same ID
    assert epg.logos({'id': 'Other.es'}, {harvest.key('Other')}) == []
    assert epg.logos({'id': 'Cuatro.es'}, set()) == []                                          # no icon
    assert epg.match({'id': 'Telecinco.es'}, {harvest.key('Telecinco')}) == 'Tele5Guide'
    assert epg.match({'id': 'La1.es'}, {harvest.key('La 1')}) is None                          # same ID

    def missing(*a, **k):
        raise sources.net.DownloadError('HTTP 404')
    assert sources.load_iptv_epg(tmp_path / 'x', 'zz', missing) == []


def test_drawing_of_another_family_is_a_doubt():
    assert harvest.family('Eurosport6.fr') == harvest.family('Eurosport8.fr') == 'eurosport'
    assert harvest.family('ComedyCentral.es') == harvest.family('ComedyCentral.fr@Paris')
    assert harvest.family('BlueAction.ch') != harvest.family('Action.fr')
    fp = (1 << 200) - 1
    drawings = [('Action.fr', 'Action.fr', fp), ('Eurosport6.fr', 'Eurosport6.fr', 12345)]
    assert harvest.drawing_of_other('BlueAction.ch', fp ^ 0b111, drawings) == 'Action.fr'      # 3 bits apart
    assert harvest.drawing_of_other('BlueAction.ch', fp ^ ((1 << 10) - 1), drawings) is None   # 10 bits apart
    assert harvest.drawing_of_other('Action.fr', fp, drawings) is None                         # itself
    assert harvest.drawing_of_other('Eurosport8.fr', 12345, drawings) is None                  # same family
    assert harvest.shared_drawings('ch', drawings + [('BlueAction.ch', 'BlueAction.ch', fp)]) == \
        [('BlueAction.ch', 'Action.fr')]
    kept, doubts = harvest.split_duplicates(
        [({'id': 'BlueAction.ch', 'channel': 'BlueAction.ch', 'name': 'Blue Action'},
          harvest.Candidate('iptv-epg', 'https://e/x', fp=fp))], {}, drawings)
    assert kept == [] and doubts[0][1] == 'Action.fr'


def test_preview_of_a_request_shows_the_proposed_logo(db, monkeypatch):
    req = issues.parse(15, ['logos:add'], BODY)
    monkeypatch.setattr(cli.net, 'download', lambda url, **kw: png(1000, 400))
    cli._preview(db, req)
    assert (db.root / 'temp' / 'preview' / 'sheet-01.png').is_file()


def test_white_version_rules_for_dark_logos():
    from PIL import ImageDraw

    def logo(draw):
        im = Image.new('RGBA', (600, 200), (0, 0, 0, 0))
        draw(ImageDraw.Draw(im))
        return im
    navy = logo(lambda d: d.rectangle((20, 60, 420, 140), fill=(48, 48, 128, 255)))            # Val TV, Telecinco
    assert image.white_variant(navy) is not None
    badge = logo(lambda d: (d.rectangle((20, 60, 420, 140), fill=(16, 0, 64, 255)),           # Eurosport 6: white
                            d.rectangle((460, 40, 580, 160), fill=(224, 0, 48, 255)),         # digit in a red box
                            d.rectangle((500, 70, 540, 130), fill=(245, 245, 245, 255))))
    assert image.white_variant(badge) is not None
    block = logo(lambda d: (d.rectangle((20, 40, 200, 160), fill=(0, 0, 0, 255)),             # CNEWS: white C on
                            d.rectangle((60, 70, 160, 130), fill=(250, 250, 250, 255)),       # a black block, and
                            d.rectangle((230, 40, 580, 160), fill=(224, 0, 30, 255)),         # white text in red
                            d.rectangle((260, 70, 560, 130), fill=(250, 250, 250, 255))))
    assert image.white_variant(block) is None


def test_painted_holes_of_letters_but_not_letters_in_a_box_are_repainted():
    from PIL import ImageDraw

    def lit(draw):
        im = Image.new('RGBA', (600, 200), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((260, 60, 580, 140), fill=(10, 20, 60, 255))                               # navy text: it vanishes
        draw(d)
        return image.legible(im, dark=True)
    ring = lit(lambda d: (d.ellipse((20, 20, 180, 180), fill=(10, 20, 60, 255)),              # navy "o" whose hole
                          d.ellipse((70, 70, 130, 130), fill=(255, 255, 255, 255))))           # is painted white
    assert ring.getpixel((100, 100))[:3] != (255, 255, 255)                                    # reads as a hole again
    assert ring.getpixel((40, 100))[:3] != (10, 20, 60)                                        # and the letter is lit
    box = lit(lambda d: (d.rectangle((20, 20, 220, 180), fill=(0, 0, 0, 255)),                # Cartoon Network: a
                         d.rectangle((60, 50, 180, 70), fill=(255, 255, 255, 255)),            # white C, a long
                         d.rectangle((60, 50, 80, 150), fill=(255, 255, 255, 255)),            # stroke, in a black
                         d.rectangle((60, 130, 180, 150), fill=(255, 255, 255, 255))))         # box stays white
    assert box.getpixel((70, 100))[:3] == (255, 255, 255)
    badge = lit(lambda d: (d.ellipse((20, 20, 180, 180), fill=(10, 10, 10, 255)),             # red HD disc in a
                           d.ellipse((70, 70, 130, 130), fill=(220, 30, 30, 255))))            # black badge stays red
    assert badge.getpixel((100, 100))[:3] == (220, 30, 30)


def test_sharper_version_says_whether_it_is_the_same_drawing(tmp_path):
    src = tmp_path / 'X.fr.png'
    src.write_bytes(png(512, 200))
    logo = Logo('ch_x000000000', '', 512, 200, 'https://example.org/x.png')
    current = 0x5A5A5A5A5A5A5A5A                                           # fingerprint of the current logo
    same = harvest.Candidate('website', 'https://x.fr/logo.svg', data=SVG, svg=True, size=(1200, 400), fp=current)
    assert harvest.update_reason(logo, src, same, set(), [current]) == 'vector (SVG) version found, same drawing'
    other = harvest.Candidate('iptv-epg', 'https://e.org/x.png', data=b'x', size=(1000, 400), fp=~current & (2**256 - 1))
    assert 'DIFFERENT drawing' in harvest.update_reason(logo, src, other, set(), [current])
    small = harvest.Candidate('iptv-epg', 'https://e.org/x.png', data=b'x', size=(600, 240), fp=current)
    assert harvest.update_reason(logo, src, small, set(), [current]) is None        # not clearly larger
    # another drawing from a collection never replaces a Wikimedia logo or one whose file name gives a recent year
    from worldwide_tv_logos.harvest.candidates import strong_origin
    commons = Logo('ch_x000000000', '', 512, 200, 'https://upload.wikimedia.org/wikipedia/commons/8/84/RobTV_logo.svg')
    assert harvest.update_reason(commons, src, other, set(), [current]) is None
    iptv = harvest.Candidate('iptv-org', 'https://i.imgur.com/H.png', data=b'x', size=(500, 200), fp=other.fp)
    assert harvest.update_reason(commons, src, iptv, {'https://i.imgur.com/H.png'}, [current]) is None
    dated = 'https://i.logos-download.com/1/2/Play_Crime_Logo_2025-s1280.png'
    assert strong_origin(dated, 2026) and not strong_origin(dated, 2028)
    assert not strong_origin('https://iptv-epg.org/images/abc', 2026)
    assert 'same drawing' in harvest.update_reason(commons, src, same, set(), [current])   # a sharper same drawing
    assert cli._slice(['a', 'b', 'c'], 1, 2) == ['c', 'a'] and cli._slice([], 1, 2) == []


def test_logo_copied_from_a_page_as_a_data_uri():
    from worldwide_tv_logos import net
    svg = net.download('data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%2F%3E')
    assert svg == b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    assert net.download('data:image/png;base64,iVBORw0KGgo=') == b'\x89PNG\r\n\x1a\n'
    with pytest.raises(net.DownloadError, match='only https'):
        net.download('http://example.org/logo.png')


def test_seen_on_finds_a_logo_drawn_or_shown_in_a_page():
    from worldwide_tv_logos import seen
    logo = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40"><path d="M10 10 L90 10 L90 30 L50 38 '
            b'L10 30 Z M20 15 L80 15 L80 25 L20 25 Z"/></svg>')
    pages = {'https://tv.example/': b'<header><svg viewBox="0 0 100 40"><path d="M10 10 L90 10 L90 30 L50 38 L10 30 Z '
                                     b'M20 15 L80 15 L80 25 L20 25 Z"/></svg></header>',
             'https://other.example/': b'<img src="/a.png">', 'https://other.example/a.png': png(300, 300)}
    get = lambda url, **kw: pages[url]
    assert 'written in the page' in seen.seen_on('https://tv.example/', logo, get, pause=0)
    assert seen.seen_on('https://other.example/', logo, get, pause=0) is None
    red = png(600, 200)
    pages['https://other.example/a.png'] = png(300, 100)                                    # same drawing, smaller
    assert 'image https://other.example/a.png' in seen.seen_on('https://other.example/', red, get, pause=0)


def test_an_edition_shows_its_own_logo_or_its_channels(db):
    ops.set_logo(db, F3, png(1000, 400), 'https://example.org/f3.png')
    assert db.shown_logo(ALS) is db.logos[(F3, '')] and db.shown_logo(BIS) is None


def test_bulk_adds_the_iptv_org_logos_that_pass_the_rules(db):
    logos = [{'channel': 'TF1.fr', 'feed': '', 'url': 'https://x.org/tf1.svg', 'format': 'SVG'},
             {'channel': 'France3.fr', 'feed': '', 'url': 'https://x.org/f3.png', 'format': 'PNG', 'width': 250,
              'height': 100}]
    files = {'https://x.org/tf1.svg': SVG}
    stats = harvest.bulk(db, IPTV, 'fr', logos, pause=0, downloader=lambda url, **kw: files[url], log=lambda s: None)
    assert stats == {'todo': 4, 'added': 1, 'doubts': 0}                  # France 3 (too small), Alsace, TF1 Bis
    assert (TF1, '') in db.logos and db.logos[(TF1, '')].origin == 'https://x.org/tf1.svg'
    assert cli.validate(Database(db.root).load(), IPTV) == []


def test_epg_sure_match_and_newer_guide_logo_replaced_when_the_website_shows_it(db, tmp_path, monkeypatch):
    from worldwide_tv_logos import sources
    guide = [{'id': 'TF1guide', 'names': ['TF1'], 'icon': 'https://g.org/tf1.png'},
             {'id': 'A', 'names': ['France 3'], 'icon': ''}, {'id': 'B', 'names': ['France 3'], 'icon': ''}]
    epg = sources.EpgIndex(guide, [], harvest.key)
    assert epg.sure({'id': TF1, 'iptv': 'TF1.fr'}, {harvest.key('TF1')})['id'] == 'TF1guide'
    assert epg.sure({'id': F3, 'iptv': 'France3.fr'}, {harvest.key('France 3')}) is None      # two guide channels
    old = Image.new('RGBA', (800, 300), (200, 0, 0, 255))
    old.paste((0, 0, 200, 255), (0, 0, 300, 300))                                         # blue block on the left
    new = old.transpose(Image.Transpose.FLIP_LEFT_RIGHT)                                   # another drawing
    old, new = _png(old), _png(new)
    ops.set_logo(db, TF1, old, 'https://x.org/old.png')
    db.channels[TF1].website = 'https://tf1.fr/'
    iptv = IptvOrg({'TF1.fr': {'id': 'TF1.fr', 'name': 'TF1', 'country': 'FR', 'website': 'https://tf1.fr/'}}, {})
    monkeypatch.setattr(harvest.run, 'load_epg', lambda db, cc, dl, log: epg)
    get = {'https://g.org/tf1.png': new}.__getitem__
    run = lambda out, seen: harvest.epg_check(db, iptv, 'fr', tmp_path / out, downloader=lambda u, **k: get(u),
                                              pause=0, log=lambda s: None, seen_on=seen)
    assert run('a', lambda page, data, dl: None) == {'checked': 1, 'replaced': 0, 'review': 1}   # website: no proof
    assert (tmp_path / 'a' / 'sheet-01.png').is_file()
    assert run('b', lambda page, data, dl: 'found' if data == new else None) == {'checked': 1, 'replaced': 1, 'review': 0}
    assert db.logos[(TF1, '')].origin == 'https://g.org/tf1.png'
    assert run('c', lambda page, data, dl: None)['checked'] == 0                   # now the guide's URL: nothing to do


def test_merge_rows_keeps_the_upstream_version_of_rows_this_commit_did_not_change():
    from worldwide_tv_logos.db import merge_rows
    base = {'W9': 'old', 'TF1': 'a', 'M6': 'x'}
    upstream = {'W9': 'new', 'TF1': 'a', 'M6': 'x', 'Arte': 'up'}       # W9 updated, Arte added on main meanwhile
    ours = {'W9': 'old', 'TF1': 'b', 'Gulli': 'ours'}                     # TF1 changed, M6 removed, Gulli added here
    assert merge_rows(base, upstream, ours) == {'W9': 'new', 'TF1': 'b', 'Arte': 'up', 'Gulli': 'ours'}


def test_download_quotes_spaces_and_reports_malformed_urls():
    from worldwide_tv_logos import net
    seen = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        seen.append(req.full_url)
        return Resp(b'ok')

    assert net.download('https://a.example/img/LOGO nautical WHITE.svg', opener=opener) == b'ok'
    assert seen == ['https://a.example/img/LOGO%20nautical%20WHITE.svg']

    def bad(req, timeout):
        raise ValueError('bad url')

    with pytest.raises(net.DownloadError):
        net.download('https://a.example/x.png', opener=bad)

    def cut(req, timeout):              # a site that cuts its response (bad chunked encoding): one logo lost, not the run
        import http.client
        raise http.client.IncompleteRead(b'')

    with pytest.raises(net.DownloadError):
        net.download('https://a.example/x.png', opener=cut)


def _git_repo(root):
    import subprocess

    def git(*args):
        return subprocess.run(['git', *args], cwd=root, capture_output=True, check=True, text=True).stdout.strip()
    git('init', '-q', '-b', 'main')
    git('config', 'user.email', 't@t')
    git('config', 'user.name', 't')
    return git


def _write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())


HEADER = 'channel,variant,width,height,origin,added,updated\n'
TS, W9 = 'ch_te1esamb00', 'ch_w9w9w9w9w9'


def test_merge_data_files_applies_our_logo_files_on_top_of_main_without_a_rebase(tmp_path):
    git = _git_repo(tmp_path)
    _write(tmp_path, 'data/logos.csv', HEADER + f'{TF1},,10,10,a,2026-01-01,\n')
    _write(tmp_path, 'data/rejected.csv', 'channel,url,reason,date\n')
    _write(tmp_path, f'logos/{TF1}.png', b'tf1')
    git('add', '-A')
    git('commit', '-qm', 'base')
    base = git('rev-parse', 'HEAD')
    # main meanwhile: Telesambre added with a PNG source, TF1 untouched
    _write(tmp_path, 'data/logos.csv', HEADER + f'{TS},,10,10,main,2026-02-01,\n{TF1},,10,10,a,2026-01-01,\n')
    _write(tmp_path, f'logos/{TS}.png', b'main')
    _write(tmp_path, f'sources/{TS}.png', b'main source')
    _write(tmp_path, 'data/rejected.csv', 'channel,url,reason,date\nA.fr,u1,r,2026-02-01\n')
    git('add', '-A')
    git('commit', '-qm', 'main')
    upstream = git('rev-parse', 'HEAD')
    # our change, from base: the same logo from a JPG source, and a rejection
    git('checkout', '-q', base)
    _write(tmp_path, 'data/logos.csv', HEADER + f'{TS},,10,10,ours,2026-02-02,\n{TF1},,10,10,a,2026-01-01,\n')
    _write(tmp_path, f'logos/{TS}.png', b'ours')
    _write(tmp_path, f'sources/{TS}.jpg', b'ours source')
    # a reason over two lines whose second line looks like a line of main: merged by record, nothing lost
    _write(tmp_path, 'data/rejected.csv', 'channel,url,reason,date\nB.fr,u2,r,2026-02-02\n'
                                          'C.fr,u3,"old\nA.fr,u1,r,2026-02-01",2026-02-02\n')
    git('add', '-A')
    git('commit', '-qm', 'ours')
    ours = git('rev-parse', 'HEAD')
    git('checkout', '-q', upstream)                    # the working tree holds main (git reset --hard origin/main)
    assert cli.main(['--root', str(tmp_path), 'merge-data', base, ours, upstream, '--files']) == 0
    assert (tmp_path / f'logos/{TS}.png').read_bytes() == b'ours'
    assert sorted(p.name for p in (tmp_path / 'sources').iterdir()) == [f'{TS}.jpg']   # one source
    assert f'{TS},,10,10,ours,' in (tmp_path / 'data/logos.csv').read_text()
    assert cli.read_rejected(tmp_path / 'data/rejected.csv')[1:] == [
        ['A.fr', 'u1', 'r', '2026-02-01'], ['B.fr', 'u2', 'r', '2026-02-02'],
        ['C.fr', 'u3', 'old\nA.fr,u1,r,2026-02-01', '2026-02-02']]


def test_rejected_csv_records_are_checked_and_reasons_written_on_one_line(db):
    path = db.root / 'data' / 'rejected.csv'
    path.write_text('channel,url,reason,date\nA.fr,u1,"cut\nB.fr,u2,r,2026-02-02\n', encoding='utf-8')
    assert any(e.startswith('data/rejected.csv record 2') for e in cli.validate(db, None))
    path.write_text('channel,url,reason,date\n', encoding='utf-8')
    assert cli.one_line('two\n lines ') == 'two lines'
    assert not [e for e in cli.validate(db, None) if 'rejected' in e]


def test_regress_check_fails_when_an_older_version_of_a_logo_comes_back(tmp_path):
    git = _git_repo(tmp_path)
    _write(tmp_path, 'data/logos.csv', HEADER + f'{W9},,10,10,new,2025-01-01,2026-11-22\n{TF1},,10,10,a,2026-01-01,\n')
    git('add', '-A')
    git('commit', '-qm', 'main')
    root = ['--root', str(tmp_path)]
    assert cli.main([*root, 'regress-check', 'HEAD']) == 0
    _write(tmp_path, 'data/logos.csv', HEADER + f'{W9},,10,10,old,2025-01-01,2026-03-01\n{TF1},,10,10,b,2026-01-01,2026-11-23\n')
    assert cli.main([*root, 'regress-check', 'HEAD']) == 1


def test_one_image_for_numbered_channels_is_a_brand_logo_without_the_number():
    def ch(cid, name):
        return {'id': cid, 'channel': cid, 'name': name}
    generic = b'generic sky sport'
    kept, doubts = harvest.split_duplicates([
        (ch('SkySport1.de', 'Sky Sport 1'), harvest.Candidate('iptv-epg', 'https://e/sky.png', data=generic, fp=7)),
        (ch('SkySport2.de', 'Sky Sport 2'), harvest.Candidate('iptv-epg', 'https://e/sky.png', data=generic, fp=7)),
        (ch('SkySport.de', 'Sky Sport'), harvest.Candidate('iptv-epg', 'https://e/sky.png', data=generic, fp=7)),
    ])
    assert [c['id'] for c, _ in kept] == ['SkySport.de']                    # the brand keeps its logo
    assert sorted(c['id'] for c, _ in doubts) == ['SkySport1.de', 'SkySport2.de']
    assert 'without the channel number' in doubts[0][1]
    # their own logos differ by the digit only (same fingerprint): each channel keeps its own
    kept, doubts = harvest.split_duplicates([
        (ch('Eurosport1.fr', 'Eurosport 1'), harvest.Candidate('wikidata', 'https://w/1.svg', data=b'1', fp=7)),
        (ch('Eurosport2.fr', 'Eurosport 2'), harvest.Candidate('wikidata', 'https://w/2.svg', data=b'2', fp=7)),
    ])
    assert len(kept) == 2 and doubts == []


def test_a_wikipedia_file_page_gives_the_image_itself():
    from worldwide_tv_logos import net
    assert net.image_url('https://fr.wikipedia.org/wiki/Le_Figaro_TV#/media/Fichier:Le_Figaro_TV_IDF_(2023).png') == \
        'https://fr.wikipedia.org/wiki/Special:FilePath/Le_Figaro_TV_IDF_(2023).png'
    assert net.image_url('https://commons.wikimedia.org/wiki/File:TF1_logo_2013.svg') == \
        'https://commons.wikimedia.org/wiki/Special:FilePath/TF1_logo_2013.svg'
    assert net.image_url('https://fr.wikipedia.org/wiki/TF1') == 'https://fr.wikipedia.org/wiki/TF1'
    assert net.image_url('https://example.org/wiki/File:x.png') == 'https://example.org/wiki/File:x.png'


def test_one_brand_shares_its_logo_across_countries_and_differences_are_listed():
    harvest.set_countries([{'name': 'South Africa'}, {'name': 'Poland'}])
    assert harvest.brand('HGTVSouthAfrica.za') == harvest.brand('HGTV.be') == 'hgtv'
    assert harvest.brand('BlueAction.ch') != harvest.brand('Action.fr')
    assert harvest.brand('TF1SeriesFilms.fr') != harvest.brand('TF1.fr')
    fp = (1 << 200) - 1
    nick = 12345
    drawings = [('HGTV.be', 'HGTV.be', fp), ('NickJr.pl', 'NickJr.pl', nick)]
    assert harvest.drawing_of_other('HGTVSouthAfrica.za', fp, drawings) is None        # the same brand: not a doubt
    kept = [({'id': 'NickJr.fr', 'channel': 'NickJr.fr', 'name': 'Nick Jr'},
             harvest.Candidate('iptv-epg', 'https://e/old.png', fp=nick ^ ((1 << 60) - 1)))]    # another drawing
    assert harvest.brand_differences(kept, drawings) == [('NickJr.fr', ['NickJr.pl'])]
    kept[0][1].fp = nick
    assert harvest.brand_differences(kept, drawings) == []
    assert harvest.logo_url(ALS).endswith(f'/logos/{ALS}.png')


def _ctx(tmp_path, responses, **kw):
    from worldwide_tv_logos import sources

    def get(url, **_):
        for part, value in responses.items():
            if part in url:
                return value if isinstance(value, bytes) else json.dumps(value).encode()
        raise sources.net.DownloadError('HTTP 404')
    return sources.Context(root=tmp_path, cc=kw.pop('cc', 'us'), downloader=get, log=lambda s: None, pause=0, **kw)


def test_duckduckgo_keeps_large_images_from_other_sites_than_social_and_stock(tmp_path, monkeypatch):
    from worldwide_tv_logos.sources import duckduckgo
    asked = []

    def search(query, n):
        asked.append(query)
        return [{'image': 'https://www.example-tv.es/logo.png', 'width': 1200, 'height': 400},
                {'image': 'https://www.example-tv.es/small.png', 'width': 250, 'height': 250},
                {'image': 'https://img.freepik.com/stock-logo.jpg', 'width': 2000, 'height': 2000},
                {'image': 'https://upload.wikimedia.org/x/Logo.svg', 'width': '960', 'height': '300'},
                {'image': 'https://www.example-tv.es/logo.png', 'width': 1200, 'height': 400}]
    monkeypatch.setattr(duckduckgo, 'search_images', search)
    ctx = _ctx(tmp_path, {})
    unit = {'id': 'ch_levante0000', 'name': 'Levante TV'}
    assert duckduckgo.find(unit, ctx) == ['https://www.example-tv.es/logo.png', 'https://upload.wikimedia.org/x/Logo.svg']
    assert duckduckgo.find(unit, ctx) and asked == ['Levante TV logo']         # the second time from the cache
    ctx.ambiguous = {'eurosport1'}
    duckduckgo.find({'id': 'ch_es0000000', 'name': 'Eurosport 1'}, ctx)
    assert asked[-1].startswith('Eurosport 1 ') and asked[-1].endswith(' TV logo')   # with the country's name


def test_duckduckgo_without_result_is_retried_never_cached(tmp_path, monkeypatch):
    from worldwide_tv_logos import sources
    from worldwide_tv_logos.sources import duckduckgo
    calls = []
    monkeypatch.setattr(duckduckgo, 'search_images', lambda q, n: calls.append(q) or [])
    ctx = _ctx(tmp_path, {}, deep=True)
    unit = {'id': 'ch_levante0000', 'name': 'Levante TV'}
    with pytest.raises(sources.net.DownloadError):
        duckduckgo.find(unit, ctx)
    assert len(calls) == 2 and not (tmp_path / '.cache' / 'duckduckgo').exists()   # a throttled search: one retry
    assert sources.collect(unit, ctx, only={'duckduckgo'}) == []                    # logged and skipped


def _dataforseo(monkeypatch, answers):
    """DataForSEO with credentials and a fake client: answers by method of SerpApi (a list: one per call)."""
    from types import SimpleNamespace

    from worldwide_tv_logos.sources import dataforseo
    monkeypatch.setenv('DATAFORSEO_LOGIN', 'l')
    monkeypatch.setenv('DATAFORSEO_PASSWORD', 'p')
    calls = []

    class Serp:
        def __getattr__(self, method):
            def call(*args, **kw):
                calls.append((method, args))
                value = answers[method]
                return SimpleNamespace(to_dict=lambda: value.pop(0) if isinstance(value, list) else value)
            return call
    monkeypatch.setattr(dataforseo, 'serp', Serp)
    return calls


def _images_answer(*items, status=20000):
    return {'status_code': 20000, 'tasks': [{'status_code': status, 'status_message': 'x',
                                             'result': [{'items': list(items)}]}]}


def test_dataforseo_gives_google_images_the_channel_site_first_and_duckduckgo_is_then_not_asked(tmp_path, monkeypatch):
    from worldwide_tv_logos import sources
    from worldwide_tv_logos.sources import dataforseo, duckduckgo
    unit = {'id': 'ch_levante0000', 'name': 'Levante TV', 'website': 'https://www.levante-tv.es/'}
    ctx = _ctx(tmp_path, {}, deep=True)
    assert dataforseo.find(unit, ctx) == []                                     # no credentials: nothing asked
    calls = _dataforseo(monkeypatch, {'google_images_live_advanced': _images_answer(
        {'type': 'images_search', 'source_url': 'https://cdn.example.com/levante.png', 'url': 'https://news.example/a'},
        {'type': 'carousel'},
        {'type': 'images_search', 'source_url': 'https://img.freepik.com/x.jpg', 'url': 'https://freepik.com/x'},
        {'type': 'images_search', 'source_url': 'https://static.wikia.nocookie.net/logopedia/images/old.svg',
         'url': 'https://logos.fandom.com/wiki/Levante_TV'},
        {'type': 'images_search', 'source_url': 'https://levante-tv.es/img/logo.svg', 'url': 'https://levante-tv.es/'},
        {'type': 'images_search', 'source_url': 'http://old.example/logo.png', 'url': 'http://old.example/'},
        {'type': 'images_search', 'source_url': 'https://ichef.example.com/1200x675/p0ntdhvn.jpg', 'url': 'https://b/'},
        {'type': 'images_search', 'url': 'https://w/',
         'source_url': 'https://upload.wikimedia.org/wikipedia/en/archive/9/92/2023%21Levante_logo.svg'},
        {'type': 'images_search', 'url': 'https://w/',
         'source_url': 'https://upload.wikimedia.org/wikipedia/commons/a/a6/Levante_TV.svg?utm_source=en.wikipedia.org'},
        {'type': 'images_search', 'source_url': 'https://cdn.example.com/levante-logo.jpg', 'url': 'https://c/'})})
    asked = []
    monkeypatch.setattr(duckduckgo, 'search_images', lambda q, n: asked.append(q) or [])
    # the channel's website first, then the files that say they are a logo; photos (JPEG) and old Wikimedia versions out
    assert sources.collect(unit, ctx, only={'dataforseo', 'duckduckgo'}) == [
        ('dataforseo', 'https://levante-tv.es/img/logo.svg'),
        ('dataforseo', 'https://upload.wikimedia.org/wikipedia/commons/a/a6/Levante_TV.svg'),
        ('dataforseo', 'https://cdn.example.com/levante-logo.jpg'), ('dataforseo', 'https://cdn.example.com/levante.png')]
    assert asked == [] and calls[0][1][0][0].keyword == '"Levante TV" channel logo'
    assert dataforseo.find(unit, ctx) and len(calls) == 1                       # the second time from the cache


def test_dataforseo_asks_again_in_english_and_falls_back_to_duckduckgo(tmp_path, monkeypatch):
    from worldwide_tv_logos import sources
    from worldwide_tv_logos.sources import dataforseo, duckduckgo
    calls = _dataforseo(monkeypatch, {'google_images_live_advanced': [
        _images_answer(status=40501), _images_answer(status=40102)]})
    monkeypatch.setattr(duckduckgo, 'search_images', lambda q, n: [
        {'image': 'https://www.example-tv.es/logo.png', 'width': 1200, 'height': 400}])
    ctx = _ctx(tmp_path, {}, deep=True, cc='es', languages=['es', 'en'])
    unit = {'id': 'ch_levante0000', 'name': 'Levante TV'}
    assert sources.collect(unit, ctx, only={'dataforseo', 'duckduckgo'}) == [
        ('duckduckgo', 'https://www.example-tv.es/logo.png')]                   # no result: DuckDuckGo asked
    assert [c[1][0][0].language_code for c in calls] == ['es', 'en']
    assert calls[1][1][0][0].location_name == dataforseo.FALLBACK_LOCATION


def test_dataforseo_searches_the_brand_and_asks_again_after_a_passing_error(tmp_path, monkeypatch):
    from worldwide_tv_logos.sources import dataforseo
    assert dataforseo.brand('BBC Four Ireland HD', 'Ireland') == 'BBC Four'
    assert dataforseo.brand('Channel 4 Ireland +1', 'Ireland') == 'Channel 4'
    assert dataforseo.brand('W Ireland', 'Ireland') == 'W Ireland'                  # "W" alone: too short
    assert dataforseo.brand('Oireachtas TV Committee Room 4', 'Ireland') == 'Oireachtas TV Committee Room 4'
    assert dataforseo.query_of({'name': 'Nick Jr. Ireland'}, 'Ireland', True) == '"Nick Jr." Ireland channel logo'
    monkeypatch.setattr(dataforseo, 'pause', lambda s: None)
    calls = _dataforseo(monkeypatch, {'google_images_live_advanced': [
        _images_answer(status=40101), _images_answer({'type': 'images_search', 'source_url': 'https://a/logo.png'})]})
    assert [h['image'] for h in dataforseo.images('"X" channel logo', 'Ireland', 'en')] == ['https://a/logo.png']
    assert len(calls) == 2


def test_dataforseo_refused_credentials_are_said_once_in_one_line_then_the_source_is_off(tmp_path, monkeypatch):
    from dataforseo_client.exceptions import UnauthorizedException

    from worldwide_tv_logos import sources
    from worldwide_tv_logos.sources import dataforseo
    monkeypatch.setenv('DATAFORSEO_LOGIN', 'l')
    monkeypatch.setenv('DATAFORSEO_PASSWORD', 'p')
    monkeypatch.setattr(dataforseo, '_refused', [False])
    calls = []

    class Serp:
        def google_images_live_advanced(self, *a, **k):
            calls.append(a)
            raise UnauthorizedException(status=401, reason='Unauthorized',
                                        body='{"status_code": 40100, "status_message": "not authorized"}')
    monkeypatch.setattr(dataforseo, 'serp', Serp)
    logs = []
    ctx = _ctx(tmp_path, {}, deep=True)
    ctx.log = logs.append
    for cid in ('ch_a', 'ch_b'):
        sources.collect({'id': cid, 'name': f'Channel {cid}'}, ctx, only={'dataforseo'})
    assert len(calls) == 1 and not dataforseo.enabled()
    assert len(logs) == 1 and chr(10) not in logs[0] and 'api-access' in logs[0]


def test_dataforseo_ip_not_whitelisted_turns_the_source_off_for_the_run(tmp_path, monkeypatch):
    from worldwide_tv_logos import sources
    from worldwide_tv_logos.sources import dataforseo
    monkeypatch.setattr(dataforseo, '_refused', [False])
    calls = _dataforseo(monkeypatch, {'google_images_live_advanced': _images_answer(status=40207)})
    logs = []
    ctx = _ctx(tmp_path, {}, deep=True)
    ctx.log = logs.append
    for cid in ('ch_a', 'ch_b'):
        sources.collect({'id': cid, 'name': f'Channel {cid}'}, ctx, only={'dataforseo'})
    assert len(calls) == 1 and len(logs) == 1 and '40207' in logs[0] and not dataforseo.enabled()


def test_search_by_image_proves_a_logo_shown_on_a_page_of_the_channel_site(tmp_path, monkeypatch):
    from worldwide_tv_logos.harvest import proofs
    from worldwide_tv_logos.harvest.candidates import Candidate
    from worldwide_tv_logos.sources import dataforseo
    logo, other = 'https://cdn.example.com/levante-logo.png', 'https://cdn.example.com/other-logo.png'
    _dataforseo(monkeypatch, {
        'google_search_by_image_task_post': {'status_code': 20000, 'tasks': [
            {'id': 't0', 'status_code': 20100, 'data': {'tag': '0'}},
            {'id': 't1', 'status_code': 20100, 'data': {'tag': '1'}}]},
        'google_search_by_image_tasks_ready': [
            {'status_code': 20000, 'tasks': [{'result': [{'id': 't0'}]}]},
            {'status_code': 20000, 'tasks': [{'result': [{'id': 't1'}]}]}],
        'google_search_by_image_task_get_advanced': [{'status_code': 20000, 'tasks': [{'result': [{'items': [
            {'type': 'organic', 'url': 'https://blog.example/levante', 'domain': 'blog.example'},
            {'type': 'organic', 'url': 'https://www.levante-tv.es/quienes-somos', 'domain': 'www.levante-tv.es'}]}]}]},
            {'status_code': 20000, 'tasks': [{'result': [{'items': [
                {'type': 'organic', 'url': 'https://other.example/', 'domain': 'other.example'}]}]}]}]})
    pages = dataforseo.reverse([logo, other], 'Spain', 'es', sleep=lambda s: None, log=lambda s: None)
    assert dataforseo.on_site(pages[logo], 'https://levante-tv.es/') == 'https://www.levante-tv.es/quienes-somos'
    assert dataforseo.on_site(pages[other], 'https://levante-tv.es/') == ''
    kept = [({'id': 'ch_a'}, Candidate('duckduckgo', logo)), ({'id': 'ch_b'}, Candidate('duckduckgo', other)),
            ({'id': 'ch_c'}, Candidate('wikidata', 'https://upload.wikimedia.org/c.svg')),
            ({'id': 'ch_d'}, Candidate('dataforseo', 'https://www.levante-tv.es/uploads/About.png'))]
    found = {'ch_a': proofs.Proof('unreadable', 'https://levante-tv.es/', True),
             'ch_b': proofs.Proof('not found', 'https://levante-tv.es/', True),
             'ch_d': proofs.Proof('not found', 'https://levante-tv.es/', True)}
    asked = []
    proofs.reverse_check(kept, found, _ctx(tmp_path, {}), log=lambda s: None,
                         search=lambda urls, *a, **k: asked.extend(urls) or pages)
    assert 'https://www.levante-tv.es/uploads/About.png' not in asked     # not said to be a logo (a collage, a photo)
    assert found['ch_a'].text() == 'FOUND on www.levante-tv.es (Google search by image)'
    assert found['ch_a'].site == 'https://www.levante-tv.es/quienes-somos' and found['ch_b'].result == 'not found'


def test_wikipedia_gives_the_logo_of_the_article_of_the_item_or_of_the_name(tmp_path):
    from worldwide_tv_logos.sources import wikipedia
    ctx = _ctx(tmp_path, {'titles=WABC-TV': {'query': {'pages': {'1': {
        'title': 'WABC-TV', 'original': {'source': 'https://upload.wikimedia.org/wikipedia/en/a/ab/WABC_7_logo.svg'},
        'pageprops': {'wikibase_item': 'Q1'}}}}},
        'titles=Telecinco': {'query': {'pages': {'2': {
            'title': 'Telecinco', 'original': {'source': 'https://upload.wikimedia.org/x/Telecinco_building.jpg'}}}}}})
    ctx._items['WABC.us'] = [{'qid': 'Q1', 'sitelinks': {'en': 'WABC-TV', 'fr': 'WABC'}, 'logos': [], 'website': ''}]
    assert wikipedia.find({'id': 'WABC.us', 'name': 'WABC'}, ctx) == \
        ['https://upload.wikimedia.org/wikipedia/en/a/ab/WABC_7_logo.svg']
    ctx._items['Telecinco.es'] = []
    assert wikipedia.find({'id': 'Telecinco.es', 'name': 'Telecinco'}, ctx) == []    # a photo, not a logo
    assert not wikipedia.plausible('https://u/x/Canal_Sur_2011-2017_logo.svg')        # an old branding


def test_commons_keeps_files_named_after_the_channel_with_logo(tmp_path):
    from worldwide_tv_logos.sources import commons
    ctx = _ctx(tmp_path, {'commons.wikimedia.org': {'query': {'search': [
        {'title': 'File:Antena 3 logo 2023.svg'}, {'title': 'File:Antena 3 Noticias logo.png'},
        {'title': 'File:Antena 3 building.jpg'}, {'title': 'File:Antena 3 logo 2004-2010.svg'},
        {'title': 'File:Logo of Neox.svg'}]}}})
    urls = commons.find({'id': 'Antena3.es', 'name': 'Antena 3'}, ctx)
    assert urls[0].endswith('Antena_3_logo_2023.svg') and len(urls) == 2
    assert not any('2004-2010' in u or 'building' in u or 'Neox' in u for u in urls)
    assert not commons.named_after('Huaju Film Co production logo from Lustrous Pearls, 1927', 'Film&Co')
    assert commons.named_after('LaLiga TV Hypermotion 2023 Logo', 'LaLiga TV')
    assert commons.named_after('Series por Movistar Plus+ 2022 logo', 'Series por Movistar Plus+')
    assert commons.named_after('Logo of America Teve', 'America TeVe')
    assert not commons.named_after('Thoma Bravo logo 2024', 'Bravo')
    assert not commons.named_after('AMC Networks logo', 'AMC')
    assert not commons.named_after('Boomerang HD Logo 2015', 'Boomerang')


def test_picons_and_xmltvse_match_by_name(tmp_path):
    from worldwide_tv_logos.sources import picons, xmltvse
    ctx = _ctx(tmp_path, {'api.github.com': {'tree': [
        {'path': 'bbcone.default.svg', 'type': 'blob'}, {'path': 'bbcone.white.svg', 'type': 'blob'},
        {'path': 'antena3.default.png', 'type': 'blob'}]},
        'utf8snp.index': b'bbc one=bbcone\nbbc one hd=bbcone\n',
        'gitlab.com': [{'name': '1.bluemovie.de_color.svg', 'type': 'blob'},
                       {'name': '1.bluemovie.de_blackwhite.svg', 'type': 'blob'}]})
    assert picons.find({'id': 'BBCOne.uk', 'name': 'BBC One'}, ctx) == [picons.RAW + 'logos/bbcone.default.svg']
    assert picons.find({'id': 'Antena3.es', 'name': 'Antena 3'}, ctx) == [picons.RAW + 'logos/antena3.default.png']
    assert picons.find({'id': 'Nothing.es', 'name': 'Nothing'}, ctx) == []
    assert xmltvse.keys_of('1.bluemovie.de') == ('de', {'1bluemovie', 'bluemovie1'})
    assert xmltvse.find({'id': 'BlueMovie1.de', 'name': 'Blue Movie 1'}, ctx) == \
        [xmltvse.RAW + '1.bluemovie.de_color.svg']
    assert xmltvse.find({'id': 'BlueMovie1.at', 'name': 'Blue Movie 1'}, ctx) == []    # another country


def test_collect_asks_the_costly_sources_for_missing_channels_only(tmp_path, monkeypatch):
    from worldwide_tv_logos import sources
    asked = []
    fake = tuple(sources.Source(s.name, s.rank, s.asked, lambda u, c, n=s.name: asked.append(n) or [f'https://{n}/x.svg'])
                 for s in sources.SOURCES)
    monkeypatch.setattr(sources, 'SOURCES', fake)
    ctx = _ctx(tmp_path, {}, have={'TF1.fr'})
    sources.collect({'id': 'TF1.fr', 'name': 'TF1'}, ctx)
    assert set(asked) == {'wikidata', 'iptv-org', 'iptv-epg', 'picons', 'xmltv-se'}      # has a logo: cheap ones
    asked.clear()
    found = sources.collect({'id': 'M6.fr', 'name': 'M6'}, ctx)
    assert {'wikipedia', 'commons'} <= set(asked) and 'website' not in asked
    assert found[0] == ('wikidata', 'https://wikidata/x.svg')
    asked.clear()
    ctx.deep = True
    sources.collect({'id': 'TF1.fr', 'name': 'TF1'}, ctx)
    assert set(asked) == {s.name for s in fake}


def test_the_website_of_a_channel_is_found_and_confirmed(tmp_path):
    from worldwide_tv_logos import sites, web
    pages = {
        'https://ceutatv.com/pag/directo': web.Page('https://ceutatv.com/pag/directo', status=404, error='HTTP 404'),
        'https://ceutatv.com/': web.Page('https://ceutatv.com/', html='<title>Ceuta TV - Inicio</title>', status=200),
        'https://www.gol.com/': web.Page('https://www.gol.com/', html='<title>Golf shop</title>', status=200),
    }
    fetch = lambda url, **kw: pages.get(url, web.Page(url, error='URLError'))
    ctx = _ctx(tmp_path, {}, cc='es')
    ctx._items['CeutaTV.es'] = []
    site = sites.find({'id': 'CeutaTV.es', 'name': 'Ceuta TV', 'website': 'http://ceutatv.com/pag/directo'}, ctx, fetch)
    assert (site.url, site.how, site.confirmed) == ('https://ceutatv.com/', 'home page', True)
    ctx._items['Gol.es'] = []
    assert sites.find({'id': 'Gol.es', 'name': 'Gol'}, ctx, fetch) is None      # gol.com: the name is not in its title
    assert sites.guesses({'name': 'Ceuta TV'}, 'es')[:2] == ['https://www.ceutatv.es/', 'https://www.ceutatv.com/']
    assert sites.guesses({'name': 'Dave'}, 'uk')[:2] == ['https://www.dave.co.uk/', 'https://www.dave.com/']


def test_picons_skip_names_shared_by_channels_of_several_countries(tmp_path):
    from worldwide_tv_logos.sources import names, picons
    iptv = IptvOrg({'TV4.se': {'id': 'TV4.se', 'name': 'TV4', 'country': 'SE'},
                    'TV4.es': {'id': 'TV4.es', 'name': 'TV4', 'country': 'ES'},
                    'Neox.es': {'id': 'Neox.es', 'name': 'Neox', 'country': 'ES'}}, {})
    ambiguous = names.ambiguous_keys(iptv)
    assert 'tv4' in ambiguous and 'neox' not in ambiguous
    ctx = _ctx(tmp_path, {'api.github.com': {'tree': [{'path': 'tv4.default.svg', 'type': 'blob'},
                                                       {'path': 'neox.default.svg', 'type': 'blob'}]},
                          'utf8snp.index': b''}, ambiguous=ambiguous)
    assert picons.find({'id': 'TV4.es', 'name': 'TV4'}, ctx) == []
    assert picons.find({'id': 'Neox.es', 'name': 'Neox'}, ctx) == [picons.RAW + 'logos/neox.default.svg']


def test_harvest_proof_says_where_the_logo_was_seen(tmp_path, monkeypatch):
    from worldwide_tv_logos import sites
    from worldwide_tv_logos.harvest import proofs
    monkeypatch.setattr(sites, 'find', lambda unit, ctx: sites.Site('https://www.canalcostatv.es/', 'iptv-org', True))
    monkeypatch.setattr(proofs.seen, 'seen_on', lambda url, data, log=None: 'same drawing as the image x')
    monkeypatch.setattr(proofs.web, 'screenshot', lambda url: None)
    proof = proofs.check({'id': 'CanalCosta.es', 'name': 'CanalCosta'}, harvest.Candidate('picons', 'u', b'x'),
                         _ctx(tmp_path, {}))
    assert proof.text() == 'FOUND on www.canalcostatv.es'
    monkeypatch.setattr(sites, 'find', lambda unit, ctx: None)
    assert proofs.check({'id': 'X.es', 'name': 'X'}, harvest.Candidate('picons', 'u', b'x'),
                        _ctx(tmp_path, {})).text() == 'no website found'


def test_unreject_proposes_again_the_logos_set_aside(db):
    path = db.root / 'data' / 'rejected.csv'
    path.write_text('channel,url,reason,date\nA.es,u1,picons logo not confirmed as current,2026-11-23\n'
                    'B.es,u2,wrong channel,2026-11-23\nC.es,u3,not confirmed,2026-11-20\n', encoding='utf-8')
    assert cli.main(['--root', str(db.root), 'unreject', '--date', '2026-11-23', '--reason-contains', 'not confirmed']) == 0
    assert [r.split(',')[0] for r in path.read_text(encoding='utf-8').splitlines()[1:]] == ['B.es', 'C.es']


def test_silhouette_tells_the_same_logo_shifted_from_another_one():
    from PIL import ImageDraw
    def logo(text, dx=0):
        img = Image.new('RGBA', (400, 100), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle((10 + dx, 10, 90 + dx, 90), fill=(200, 0, 0, 255))
        d.text((110 + dx, 30), text, fill=(0, 0, 0, 255), font_size=40)
        return image.trim(img)
    assert image.silhouette(logo('ceuta tv'), logo('ceuta tv', 3)) > 0.9
    assert image.silhouette(logo('ceuta tv'), logo('mar tv', 0)) < image.silhouette(logo('ceuta tv'), logo('ceuta tv', 3))
    assert image.silhouette(logo('ceuta tv'), Image.new('RGBA', (100, 300), (0, 0, 0, 255))) == 0.0   # proportions


def test_site_check_slices_and_compares_logos():
    from worldwide_tv_logos.harvest import sitecheck
    assert sitecheck.weekly_slice(list(range(10)), 1, 4) == [4, 5, 6, 7]
    assert sitecheck.weekly_slice(list(range(10)), 2, 4) == [8, 9, 0, 1]
    a = png(800, 300, (200, 0, 0, 255))
    b = Image.new('RGBA', (800, 300), (0, 0, 0, 0))
    ImageDraw = __import__('PIL.ImageDraw', fromlist=['ImageDraw'])
    ImageDraw.Draw(b).ellipse((0, 0, 300, 300), fill=(0, 0, 200, 255))
    assert sitecheck.same_logo(a, a) and not sitecheck.same_logo(a, _png(b))


# --- channel registry (roadmap/01-channel-registry.md) ---

REG_IPTV = IptvOrg({'France3.fr': {'id': 'France3.fr', 'name': 'France 3', 'country': 'FR', 'alt_names': ['FR3']},
                    'TF1.fr': {'id': 'TF1.fr', 'name': 'TF1', 'country': 'FR', 'website': 'https://www.tf1.fr'},
                    'OldTV.fr': {'id': 'OldTV.fr', 'name': 'Old TV', 'country': 'FR', 'closed': '2020-01-01',
                                 'replaced_by': 'NewTV.fr'},
                    'NewTV.fr': {'id': 'NewTV.fr', 'name': 'New TV', 'country': 'FR'},
                    'ZDF.de': {'id': 'ZDF.de', 'name': 'ZDF', 'country': 'DE'}},
                   {('France3.fr', 'Alsace'): {'name': 'Alsace', 'broadcast_area': ['c/FR']},
                    ('TF1.fr', 'HD'): {'name': 'HD'},
                    ('TF1.fr', 'Belgique'): {'name': 'Belgique', 'broadcast_area': ['c/BE']},
                    ('ZDF.de', 'Europe'): {'name': 'Europe', 'broadcast_area': ['r/EUR']}})


def test_registry_ids_and_slugs():
    taken = set()
    for _ in range(200):
        cid = registry.new_id(taken)
        assert registry.ID_RE.match(cid) and cid not in taken
        taken.add(cid)
    assert registry.slug_base('Canal+ Sport') == 'canal-plus-sport'
    assert registry.slug_base('Télé Monte-Carlo') == 'tele-monte-carlo'
    assert registry.make_slug('TF1', 'fr', {'tf1.fr'}) == 'tf1-2.fr'
    assert registry.make_slug('الجزيرة', 'qa', set(), fallback='AlJazeera') == 'aljazeera.qa'


def test_registry_init_is_complete_and_can_run_again(bare):
    db = bare
    stats = registry.init(db, REG_IPTV, ['fr', 'de'])
    # TF1@HD is a quality feed: not an edition; Old TV is closed
    assert stats == {'channels': 4, 'editions': 3, 'matched': 0, 'already': 0, 'country changed': 0}
    assert registry.resolve(db, 'OldTV.fr') is None
    # an edition broadcast in one other country takes it; a region keeps its channel's
    assert registry.resolve(db, 'TF1.fr@Belgique').slug == 'tf1-belgique.be'
    assert registry.resolve(db, 'ZDF.de@Europe').country == 'de'
    f3 = registry.resolve(db, 'France3.fr')
    alsace = registry.resolve(db, 'France3.fr@Alsace')
    assert (f3.slug, f3.alias_list, alsace.slug, alsace.parent) == ('france-3.fr', ['FR3'], 'france-3-alsace.fr', f3.id)
    assert registry.resolve(db, 'zdf.de').name == 'ZDF'
    assert registry.resolve(db, f3.id) is f3 and registry.resolve(db, 'nothing') is None
    assert registry.check(db) == []
    before = dict(db.channels)
    assert registry.init(db, REG_IPTV, ['fr', 'de'])['already'] == 7 and db.channels == before
    # an edition loaded before with its channel's country follows its broadcast country
    be = registry.resolve(db, 'TF1.fr@Belgique')
    be.country, be.slug = 'fr', 'tf1-belgique.fr'
    assert registry.refresh_editions(db, REG_IPTV) == 1 and be.slug == 'tf1-belgique.be'
    be.country, be.updated = 'fr', '2026-11-23'                    # edited here: left alone
    assert registry.refresh_editions(db, REG_IPTV) == 0


def test_registry_init_maps_a_channel_added_here_before_iptv_org_listed_it(bare):
    db = bare
    tf1 = registry.add_channel(db, 'TF1', 'fr')                       # added from a TV guide, no iptv-org ID yet
    alias = registry.add_channel(db, 'France Trois', 'fr', aliases=['FR3'])
    ed = registry.add_channel(db, 'New TV', 'fr', parent=tf1.id)          # an edition is never taken
    stats = registry.init(db, REG_IPTV, ['fr'])
    assert stats['matched'] == 2 and stats['channels'] == 1                  # only New TV is registered
    assert registry.resolve(db, 'TF1.fr') is tf1 and registry.resolve(db, 'France3.fr') is alias
    assert registry.resolve(db, 'NewTV.fr') is not ed
    assert db.external_ids[('iptv-org', 'TF1.fr')].method == 'match'
    assert registry.init(db, REG_IPTV, ['fr'])['matched'] == 0               # mapped once
    registry.add_channel(db, 'Twin', 'fr')
    registry.add_channel(db, 'Twin', 'fr')                                   # two rows of that name: not guessed
    assert registry.unmapped_twin(db, ['Twin'], 'fr') is None
    assert registry.unmapped_twin(db, ['TF1'], 'fr') is None                 # mapped already


def test_a_channel_registered_twice_is_an_error_and_is_deleted_into_the_row_kept(bare):
    db = bare
    registry.init(db, REG_IPTV, ['fr'])
    tf1 = registry.resolve(db, 'TF1.fr')
    dup = registry.add_channel(db, 'TF1', 'fr', aliases=['TF 1'], website='https://tf1.example')
    registry.map_id(db, dup, 'wikidata', 'Q42', 'review')
    errors = registry.check(db)
    assert any('"TF1" (fr) is registered 2 times' in e and dup.id in e for e in errors)
    other = registry.add_channel(db, 'France 2', 'fr')
    assert registry.delete_twin(db, dup, other)                              # another name: refused
    ed = registry.add_channel(db, 'TF1 Nord', 'fr', parent=dup.id)
    assert any('editions' in p for p in registry.delete_twin(db, dup, tf1))  # its editions first
    ed.parent = tf1.id
    assert registry.delete_twin(db, dup, tf1) == []
    assert dup.id not in db.channels and registry.resolve(db, 'Q42') is tf1    # its Wikidata ID moved
    assert 'TF 1' in tf1.alias_list and not any('registered' in e for e in registry.check(db))
    # iptv-org itself lists two channels of one name: a warning, not an error
    a, b = registry.add_channel(db, 'Twin', 'fr'), registry.add_channel(db, 'Twin', 'fr')
    registry.map_id(db, a, 'iptv-org', 'TwinA.fr', 'import')
    registry.map_id(db, b, 'iptv-org', 'TwinB.fr', 'import')
    warnings = []
    assert not any('Twin' in e for e in registry.check(db, warnings)) and any('Twin' in w for w in warnings)


def test_registry_init_maps_an_edition_added_here_before_iptv_org_listed_it(bare):
    db = bare
    registry.init(db, IptvOrg(REG_IPTV.channels, {}), ['fr'])
    f3 = registry.resolve(db, 'France3.fr')
    alsace = registry.add_channel(db, 'France 3 Alsace', 'fr', parent=f3.id)   # added from a TV guide
    stats = registry.init(db, REG_IPTV, ['fr'])
    assert registry.resolve(db, 'France3.fr@Alsace') is alsace and stats['matched'] >= 1
    assert not any('registered' in e for e in registry.check(db))


def test_registry_check_and_merge(bare, tmp_path):
    db = bare
    registry.init(db, REG_IPTV, ['fr'])
    db.save()
    tf1 = registry.resolve(db, 'TF1.fr')
    other = registry.resolve(db, 'France3.fr')
    tf1.slug = other.slug
    db.external_ids[('iptv-epg', 'TF1.fr')] = registry.ExternalId(tf1.id, 'iptv-epg', 'TF1.fr', 'match', '2026-11-23')
    errors = registry.check(db)
    assert any('already used' in e for e in errors) and any('guide IDs are not stored' in e for e in errors)
    # three-way merge: a channel renamed on one side, another added on the other side, both kept
    base = Database(db.root).load()
    up, ours = Database(db.root).load(), Database(db.root).load()
    c = registry.resolve(up, 'TF1.fr')
    c.name = 'TF1 renamed'
    added = registry.add_channel(ours, 'Brand New', 'fr')
    for name, d in (('base', base), ('up', up), ('ours', ours)):
        d.root = tmp_path / name
        (d.root / 'data').mkdir(parents=True)
        d.save()
    db.merge(base.root, up.root, ours.root)
    assert registry.resolve(db, 'TF1.fr').name == 'TF1 renamed' and added.id in db.channels


def test_registry_commands(bare):
    db = bare
    registry.init(db, REG_IPTV, ['fr'])
    db.save()
    root = ['--root', str(db.root)]
    assert cli.main([*root, 'channel-add', 'TF1', '--country', 'fr']) == 1            # same name in the country
    assert cli.main([*root, 'channel-add', 'Brand New', '--country', 'fr']) == 0
    assert cli.main([*root, 'channel-add', 'Brand New', '--country', 'es']) == 1      # country not followed
    d = Database(db.root).load()
    new = registry.resolve(d, 'brand-new.fr')
    assert new is not None and new.status == 'active'
    assert cli.main([*root, 'channel-edit', 'brand-new.fr', '--name', 'Brand Newer']) == 0
    assert cli.main([*root, 'channel-map', 'brand-newer.fr', 'wikidata', 'Q42']) == 0
    assert cli.main([*root, 'channel-map', 'TF1.fr', 'wikidata', 'Q42']) == 1         # already mapped elsewhere
    assert cli.main([*root, 'channel-map', 'TF1.fr', 'wikidata', 'TF1']) == 1         # malformed
    d = Database(db.root).load()
    assert registry.resolve(d, 'Q42').id == new.id and registry.resolve(d, new.id).slug == 'brand-newer.fr'


# --- iptv-org watch (roadmap/03-iptvorg-watch.md) ---

def test_watch_keeps_the_channel_through_a_rename_with_its_editions(db):
    from worldwide_tv_logos import watch
    ops.set_logo(db, F3, png(800, 300), 'x')
    new = registry.add_channel(db, 'France 3 New', 'fr')                    # registered by an earlier night, empty
    registry.map_id(db, new, 'iptv-org', 'France3New.fr', 'import')
    iptv = IptvOrg({'France3.fr': {'id': 'France3.fr', 'name': 'France 3', 'country': 'FR',
                                   'replaced_by': 'France3New.fr', 'closed': '2026-11-01'},
                    'France3New.fr': {'id': 'France3New.fr', 'name': 'France 3 New', 'country': 'FR'},
                    'TF1.fr': {'id': 'TF1.fr', 'name': 'TF1', 'country': 'FR'}},
                   {('France3New.fr', 'Alsace'): {'name': 'Alsace'}})
    out = watch.watch(db, iptv)
    assert out['renamed'] == 1 and out['decisions'] == []
    assert new.id not in db.channels                                         # absorbed: nothing of its own
    f3 = registry.resolve(db, 'France3New.fr')
    assert f3.id == F3 and (f3.name, f3.slug, f3.status) == ('France 3 New', 'france-3-new.fr', 'active')
    assert registry.resolve(db, 'France3.fr').id == F3                       # the former ID still finds it
    assert registry.iptv_id(db, F3) == 'France3New.fr'
    assert registry.iptv_id(db, ALS) == 'France3New.fr@Alsace'                # its edition followed
    assert (F3, '') in db.logos and registry.check(db) == []
    assert 'France 3 New' in watch.renamed_logos(db)[0]                       # its logo to check this week
    assert watch.watch(db, iptv)['renamed'] == 0                             # applied once
    assert registry.init(db, iptv, ['fr'])['channels'] == 0                  # never registered again


def test_watch_merges_into_a_successor_with_its_own_logo_and_follows_closures(db):
    from worldwide_tv_logos import watch
    ops.set_logo(db, TF1, png(800, 300), 'old')
    other = registry.add_channel(db, 'TF1 Plus', 'fr')
    registry.map_id(db, other, 'iptv-org', 'TF1Plus.fr', 'import')
    ops.set_logo(db, other.id, png(900, 300), 'new')
    iptv = IptvOrg({'TF1.fr': {'id': 'TF1.fr', 'name': 'TF1', 'country': 'FR', 'replaced_by': 'TF1Plus.fr'},
                    'TF1Plus.fr': {'id': 'TF1Plus.fr', 'name': 'TF1 Plus', 'country': 'FR'},
                    'France3.fr': {'id': 'France3.fr', 'name': 'France Trois', 'country': 'FR',
                                   'closed': '2026-11-20', 'website': 'https://f3.fr'}}, {})
    out = watch.watch(db, iptv)
    assert (db.channels[TF1].status, db.channels[TF1].parent) == ('merged', other.id)
    assert (TF1, '') in db.logos and (other.id, '') in db.logos                # each keeps its logo
    f3 = db.channels[F3]
    assert (f3.status, f3.name, f3.website, out['closed']) == ('closed', 'France Trois', 'https://f3.fr', 1)
    iptv.channels['France3.fr'].pop('closed')
    assert watch.watch(db, iptv)['reopened'] == 1 and db.channels[F3].status == 'active'
    db.channels[F3].updated, db.channels[F3].name = '2026-11-23', 'France 3'  # edited here: left alone
    iptv.channels['France3.fr']['closed'] = '2026-11-25'
    watch.watch(db, iptv)
    assert (db.channels[F3].status, db.channels[F3].name) == ('active', 'France 3')
    gone = watch.watch(db, IptvOrg({}, {}))
    assert gone['removed'] >= 1 and any('no longer in iptv-org' in x for x in gone['lines'])
    assert registry.check(db) == []


def test_coming_requests_of_the_followed_countries():
    from worldwide_tv_logos import watch
    issues_ = [{'title': 'Add: Canal 13', 'labels': [{'name': 'channels:add'}], 'html_url': 'u1',
                'body': '### Channel Name\n\nCanal 13\n\n### Country\n\nFR\n\n### NSFW\n\nFALSE\n'},
               {'title': 'Remove: Zeta 93', 'labels': [{'name': 'channels:remove'}], 'html_url': 'u2',
                'body': '### Channel ID\n\nZeta93.pr\n\n### Reason\n\nradio\n'},
               {'title': 'Edit: TF1', 'labels': [{'name': 'channels:edit'}], 'html_url': 'u3',
                'body': '### Channel ID (required)\n\nTF1.fr\n\n### Country\n\n_No response_\n'},
               {'title': 'Logo', 'labels': [{'name': 'logos:add'}], 'body': '### Country\n\nFR\n'}]
    assert watch.coming(issues_, {'fr'}) == ['- add (fr): [Add: Canal 13](u1)', '- edit (fr): [Edit: TF1](u3)']


# --- requests on our registry (roadmap/04-requests.md) ---

ADD_CHANNEL = """### Channel name

Alsace 20 Plus

### Country

FR

### Website

https://www.alsace20.tv/

### Other names (optional)

A20 Plus; Alsace20+

### Main channel (optional)

_No response_

### iptv-org ID (optional)

_No response_

### Wikidata ID (optional)

Q42

### Notes (optional)

_No response_
"""


def test_a_channel_can_be_added_and_edited_by_a_request(db):
    req = issues.parse(20, ['channels:add', 'approved'], ADD_CHANNEL)
    assert (req.get('name'), req.get('country'), req.get('wikidata')) == ('Alsace 20 Plus', 'FR', 'Q42')
    assert issues.validate(req, db) == []
    out = issues.apply(req, db)
    c = registry.resolve(db, 'alsace-20-plus.fr')
    assert out == [f'{c.id}: added channel {c.id} (alsace-20-plus.fr), time zone Europe/Paris, wikidata ID Q42']
    assert (c.alias_list, c.website, registry.resolve(db, 'Q42').id) == (['A20 Plus', 'Alsace20+'], 'https://www.alsace20.tv/', c.id)
    assert registry.check(db) == []
    # the same channel again, by another of its names
    again = issues.parse(21, ['channels:add'], ADD_CHANNEL.replace('Alsace 20 Plus', 'A20 Plus').replace('Q42', 'Q43'))
    assert 'already this channel here' in issues.validate(again, db)[0]
    # an edition of France 3, with its iptv-org ID already taken
    edition = ADD_CHANNEL.replace('Alsace 20 Plus', 'France 3 Lorraine').replace('Q42', '_No response_')
    edition = edition.replace('### Main channel (optional)\n\n_No response_', f'### Main channel (optional)\n\n{F3}')
    taken = edition.replace('### iptv-org ID (optional)\n\n_No response_', '### iptv-org ID (optional)\n\nFrance3.fr@Alsace')
    assert 'already the channel' in issues.validate(issues.parse(22, ['channels:add'], taken), db)[0]
    issues.apply(issues.parse(23, ['channels:add'], edition), db)
    assert registry.resolve(db, 'france-3-lorraine.fr').parent == F3
    bad = ADD_CHANNEL.replace('FR', 'France').replace('https://www.alsace20.tv/', 'alsace20')
    problems = issues.validate(issues.parse(24, ['channels:add'], bad), db)
    assert any('two-letter code' in x for x in problems) and any('web address' in x for x in problems)
    named_id = ADD_CHANNEL.replace('Alsace 20 Plus', 'ch_abcdefghjk')            # the ID is made here, never given
    assert any('automatically' in x for x in issues.validate(issues.parse(28, ['channels:add'], named_id), db))
    slug_parent = ADD_CHANNEL.replace('### Main channel (optional)\n\n_No response_', '### Main channel (optional)\n\nfrance-3.fr')
    assert any('not a channel ID' in x for x in issues.validate(issues.parse(29, ['channels:add'], slug_parent), db))
    # an edit: renamed, closed; the ID and the logo stay, iptv-org no longer overwrites it
    ops.set_logo(db, c.id, png(800, 300), 'x')
    edit = (f'### Channel ID\n\n{c.id}\n\n### Channel name (optional)\n\nAlsace 20 Max\n\n### Status (optional)\n\n'
            'closed\n\n### Reason\n\nrenamed in 2026: https://www.alsace20.tv/\n')
    req = issues.parse(25, ['channels:edit'], edit)
    assert issues.validate(req, db) == []
    issues.apply(req, db)
    c = db.channels[c.id]
    assert (c.name, c.slug, c.status, bool(c.updated)) == ('Alsace 20 Max', 'alsace-20-max.fr', 'closed', True)
    assert (c.id, '') in db.logos
    empty = issues.parse(26, ['channels:edit'], f'### Channel ID\n\n{c.id}\n\n### Reason\n\nx\n')
    assert 'Nothing to change' in issues.validate(empty, db)[0]
    loop = issues.parse(27, ['channels:edit'], f'### Channel ID\n\n{F3}\n\n### Main channel (optional)\n\n{F3}\n\n### Reason\n\nx\n')
    assert 'its own main channel' in issues.validate(loop, db)[0]


def test_a_logo_for_an_unknown_channel_points_to_the_channel_form(db):
    req = issues.parse(30, ['logos:add'], BODY.replace(ALS, 'Some Channel'))
    assert 'not a channel ID' in issues.validate(req, db, downloader=lambda u: png(1000, 400))[0]


def test_channel_names_are_matched_quality_and_timeshift_aside(db):
    def found(name):
        return [(m['channel'], m['score']) for m in guides.match_name(db, name, 'fr')]
    assert found('TF1 BIS HD') == [(BIS, 0.9)]                                 # quality mark aside
    assert found('France 3 + 1') == [(F3, 0.9)]                                # timeshift: the channel itself
    assert found('Nothing Like It') == []
    db.channels[BIS].aliases = 'Télé Une'                                      # another name only: lower score
    assert found('Tele Une') == [(BIS, 0.7)]
    db.channels[F3].aliases = 'Télé Une'                                       # two channels: ambiguous
    assert [s for _, s in found('Tele Une')] == [0.5, 0.5]


def test_lookup_and_channels_json(db, tmp_path):
    ops.set_logo(db, F3, png(800, 300), 'x')
    mapping = {'feeds': {'iptv-epg-fr': {'mapped': {'TF1BIS.fr': [BIS, 'alias'], 'Gone.fr': ['ch_0000000000', 'name']}}}}
    assert guides.lookup(db, 'france3.fr@alsace', mapping={})[0]['channel'] == ALS     # an iptv-org ID
    assert guides.lookup(db, 'TF1BIS.fr', mapping=mapping) == [                         # a guide ID, from epg
        {'channel': BIS, 'score': 1.0, 'how': 'alias (iptv-epg-fr)'}]
    assert guides.lookup(db, 'Gone.fr', mapping=mapping) == []                          # not one of our channels
    assert guides.lookup(db, 'TF1 Bis', 'fr', mapping={})[0]['channel'] == BIS          # a name
    db.root.joinpath('.cache', 'epg').mkdir(parents=True)                               # read once a day
    db.root.joinpath('.cache', 'epg', 'mapping.json').write_text(json.dumps(mapping), encoding='utf-8')
    assert guides.epg_aliases(db.root, 'fr') == {BIS: 'TF1BIS.fr'}
    db.channels[BIS].aliases = 'La Deux'
    assert guides.lookup(db, 'la deux', mapping={}) == [{'channel': BIS, 'score': 0.7, 'how': 'other name'}]
    channels = {c['id']: c for c in site.channels_json(db)['channels']}
    assert channels[ALS]['logo'] == channels[F3]['logo'] and channels[ALS]['logo_from'] == F3   # the channel's logo
    assert channels[F3]['iptv'] == 'France3.fr' and channels[BIS]['logo'] is None
    assert channels[ALS]['iptv_ids'] == ['France3.fr@Alsace'] and channels[F3]['iptv_ids'] == ['France3.fr']


def test_closed_channels_with_programmes_are_checked(db):
    mapping = {'feeds': {'xmltvfr': {'closed': {'TF1.fr': TF1, 'Bis.fr': BIS}},
                         'iptv-epg-fr': {'closed': {'TF1-X.fr': TF1}}}}
    db.channels[TF1].status = 'closed'
    db.channels[BIS].status, db.channels[BIS].updated = 'closed', '2026-11-30'      # set here not long ago
    cases = cli.status_cases(db, mapping, '2026-12-03')
    assert [(c['id'], c['guides']) for c in cases] == [(TF1, ['xmltvfr:TF1.fr', 'iptv-epg-fr:TF1-X.fr'])]
    assert [c['id'] for c in cli.status_cases(db, mapping, '2027-06-01')] == [TF1, BIS]   # asked again later
    db.channels[TF1].status = 'active'
    assert cli.status_cases(db, mapping, '2026-12-03') == []                             # active here: nothing


def test_channels_missing_from_the_registry_are_proposed_for_a_week(db):
    def row(name, cc='fr', day='2026-12-02'):
        return {'feed': 'xmltvfr', 'guide_id': name, 'name': name, 'country': cc, 'website': '', 'date': day}
    missing = {'channels': [row('Canal Z'), row('canal z'), row('TF1'), row('Old One', day='2026-11-01'),
                            row('Canal Z', 'be')]}
    found = cli.missing_cases(db, missing, '2026-12-03')
    assert [(r['name'], r['country']) for r in found] == [('Canal Z', 'fr'), ('Canal Z', 'be')]   # TF1 is here


def _drawing(fill, box=None, outline=None, size=(400, 160)):
    """A test logo on a transparent background: thick bars standing for letters, optionally inside a box."""
    from PIL import ImageDraw
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if box:
        d.rectangle([0, 0, size[0] - 1, size[1] - 1], fill=box)
    for x in range(40, 360, 60):
        d.rectangle([x, 40, x + 30, 120], fill=fill, outline=outline, width=4 if outline else 0)
    return img


def test_legibility_finds_what_vanishes_on_its_screen():
    white, black, yellow, navy = (255, 255, 255, 255), (0, 0, 0, 255), (255, 230, 0, 255), (20, 30, 70, 255)
    assert image.vanishing(_drawing(white)) > 0.9                          # white letters on a light screen
    assert image.vanishing(_drawing(black)) == 0
    assert image.vanishing(_drawing(black, box=white)) == 0                # a white frame around black letters
    assert image.vanishing(_drawing(white, outline=black)) == 0            # white letters edged in black
    assert image.vanishing(_drawing(yellow)) == 0                          # hue: yellow stays visible
    assert image.vanishing(_drawing(navy), dark=True) > 0.9                # navy on a dark screen
    assert image.vanishing(_drawing(white), dark=True) == 0


def test_what_vanishes_is_made_legible_keeping_the_rest():
    white, black, red, navy = (255, 255, 255, 255), (0, 0, 0, 255), (220, 20, 30, 255), (20, 30, 70, 255)
    fixed = image.legible(_drawing(white))
    assert image.vanishing(fixed) < image.VANISH_ALERT
    assert image.legible(_drawing(red)) is not None and image.vanishing(_drawing(red)) == 0
    same = _drawing(black)
    assert image.legible(same) is same                                     # nothing vanishes: unchanged
    assert image.vanishing(image.legible(_drawing(navy), dark=True), dark=True) < image.VANISH_ALERT


def test_variants_give_a_logo_readable_on_light_and_a_white_variant_readable_on_dark():
    for colour in ((255, 255, 255, 255), (200, 200, 205, 255), (20, 30, 70, 255)):   # white, silver, navy letters
        logo, white = image.variants(_drawing(colour))
        assert image.vanishing(logo) < image.VANISH_ALERT
        assert image.vanishing(white if white is not None else logo, dark=True) < image.VANISH_ALERT


def test_a_harvest_stops_at_its_time_budget_and_keeps_what_it_found(db, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from worldwide_tv_logos.harvest import run
    looked = []
    monkeypatch.setattr(run.iptvorg, 'load_countries', lambda root: {})
    monkeypatch.setattr(run, 'load_epg', lambda *a, **k: None)
    monkeypatch.setattr(run.sources.Context, 'for_country', lambda *a, **k: SimpleNamespace())
    monkeypatch.setattr(run.sources.names, 'ambiguous_keys', lambda iptv: set())
    monkeypatch.setattr(run.sources, 'collect', lambda c, ctx: looked.append(c['id']) or [])
    times = iter([0, 0, 30, 61, 62, 63])                        # minutes * 60: past the budget at the third channel
    stats = run.harvest(db, IPTV, 'fr', [], tmp_path / 'out', pause=0, minutes=1, clock=lambda: next(times),
                        log=lambda s: None)
    assert (stats['channels'], stats['looked'], len(looked)) == (4, 2, 2)
    assert (tmp_path / 'out' / 'summary.md').is_file()                  # what was found is still reviewed


def test_timeshift_channels(db):
    plus1 = registry.add_channel(db, 'TF1 +1', 'fr', parent=TF1, timeshift=1)
    assert registry.check(db) == []
    entry = next(c for c in site.channels_json(db)['channels'] if c['id'] == plus1.id)
    assert (entry['parent'], entry['timeshift']) == (TF1, 1)
    assert next(c for c in site.channels_json(db)['channels'] if c['id'] == TF1)['timeshift'] is None
    for shift, parent, needle in (('0', TF1, 'from 1 to 48'), ('49', TF1, 'from 1 to 48'), ('x', TF1, 'from 1 to 48'),
                                  ('1', '', 'needs the channel'), ('2', plus1.id, 'timeshift itself')):
        bad = registry.add_channel(db, f'Bad {shift}{parent}', 'fr', parent=parent, timeshift=shift)
        assert any(needle in e for e in registry.check(db)), shift
        del db.channels[bad.id]
    db.channels[TF1].status = 'closed'
    assert any('is closed' in e for e in registry.check(db))
    db.channels[TF1].status = 'active'
    db.save()
    assert Database(db.root).load().channels[plus1.id].timeshift == '1'


def test_a_timeshift_channel_can_be_added_by_a_request(db):
    body = ADD_CHANNEL.replace('Alsace 20 Plus', 'TF1 Plus 1').replace('Q42', '_No response_')
    body = body.replace('### Main channel (optional)\n\n_No response_', f'### Main channel (optional)\n\n{TF1}')
    body = body.replace('### iptv-org ID (optional)', '### Timeshift (optional)\n\n+1 h\n\n### iptv-org ID (optional)')
    req = issues.parse(30, ['channels:add', 'approved'], body)
    assert issues.validate(req, db) == []
    out = issues.apply(req, db)
    c = registry.resolve(db, 'tf1-plus-1.fr')
    assert (c.parent, c.timeshift) == (TF1, '1') and 'timeshift +1 h' in out[0]
    orphan = body.replace(f'### Main channel (optional)\n\n{TF1}', '### Main channel (optional)\n\n_No response_')
    orphan = orphan.replace('TF1 Plus 1', 'M6 Plus 1')
    assert any('Main channel' in x for x in issues.validate(issues.parse(31, ['channels:add'], orphan), db))
    edit = f'### Channel ID\n\n{c.id}\n\n### Timeshift (optional)\n\n0\n\n### Reason\n\nnot a timeshift\n'
    issues.apply(issues.parse(32, ['channels:edit'], edit), db)
    assert c.timeshift == ''


def test_a_missing_timeshift_shows_its_main_channel_and_hours(db, monkeypatch):
    from worldwide_tv_logos import guides
    today = registry.today()
    missing = {'channels': [{'feed': 'iptv-epg-fr', 'guide_id': 'TF1+1.fr', 'name': 'TF1 +1', 'country': 'fr',
                             'website': '', 'date': today, 'parent': TF1, 'timeshift': '1'}]}
    monkeypatch.setattr(guides, 'epg_mapping', lambda root: {'feeds': {}})
    monkeypatch.setattr(guides, 'epg_file', lambda root, name: missing)
    assert cli.cmd_status_check(None, db) == 0
    summary = (db.root / 'temp' / 'status' / 'summary.md').read_text(encoding='utf-8')
    assert f'| TF1 +1 | fr |  | `{TF1}` TF1 | +1 h | `iptv-epg-fr:TF1+1.fr` |' in summary


def test_names_that_say_a_timeshift_are_proposed_until_checked(db):
    today = registry.today()
    itv = registry.add_channel(db, 'ITV4', 'fr')
    plus = registry.add_channel(db, 'ITV4 +1 HD', 'fr')
    glued = registry.add_channel(db, 'TF1+1hr', 'fr')
    for name in ('Tennis Channel Plus 2', 'Ligue 1+ 2', 'Canal+'):
        registry.add_channel(db, name, 'fr')
    cases = {c['name']: c for c in cli.timeshift_cases(db, today)}
    assert sorted(cases) == ['ITV4 +1 HD', 'TF1+1hr']
    assert cases['ITV4 +1 HD']['candidates'] == [(itv.id, 'ITV4')] and cases['ITV4 +1 HD']['hours'] == '1'
    assert cases['TF1+1hr']['candidates'] == [(TF1, 'TF1')]
    plus.timeshift, plus.parent = '1', itv.id                       # completed
    glued.updated = today                                           # checked: not a timeshift (--timeshift 0)
    assert cli.timeshift_cases(db, today) == []


# --- decision ledger and gate of the review of a harvest ------------------------------------------------------------
def _harvest_case(db, tmp_path_factory, cases):
    """A main checkout (base) with TF1's logo, then this branch with a harvest imported: F3 new, TF1 updated."""
    import shutil

    from worldwide_tv_logos import ledger
    ops.set_logo(db, TF1, png(800, 300), 'https://example.org/old.png')
    db.save()
    base = tmp_path_factory.mktemp('base')
    shutil.copytree(db.root, base, dirs_exist_ok=True)
    ops.set_logo(db, F3, png(600, 300, color=(0, 0, 200, 255)), 'https://iptv.example/f3.png')
    ops.set_logo(db, TF1, png(1000, 300, color=(0, 200, 0, 255)), 'https://iptv.example/tf1.png')
    db.save()
    gate_dir = db.root / 'temp' / 'gate'
    gate_dir.mkdir(parents=True)
    (gate_dir / 'kind').write_text('harvest', encoding='utf-8')
    (gate_dir / 'cases').write_text('temp/harvest/fr/cases.json', encoding='utf-8')
    ledger.write_cases(cases, db.root / 'temp' / 'harvest' / 'fr' / 'cases.json')
    return base


CASES = [{'key': f'n:{F3}', 'kind': 'n', 'channel': F3, 'url': 'https://iptv.example/f3.png', 'source': 'iptv-org',
          'drawing': None, 'auto_proof': ''},
         {'key': f'u:{TF1}', 'kind': 'u', 'channel': TF1, 'url': 'https://iptv.example/tf1.png', 'source': 'iptv-org',
          'drawing': 'different', 'auto_proof': ''}]


def test_with_a_gate_open_each_decision_names_its_case_and_needs_a_proof_when_it_vouches(db, tmp_path_factory):
    from worldwide_tv_logos import ledger
    base = _harvest_case(db, tmp_path_factory, CASES)
    root = ['--root', str(db.root)]
    assert cli.main([*root, 'keep', F3]) == 1                                         # no case
    assert cli.main([*root, 'keep', F3, '--case', f'n:{F3}', '--reason', 'r']) == 1    # no proof: refused
    assert cli.main([*root, 'keep', TF1, '--case', f'n:{F3}', '--reason', 'r', '--proof', 'https://x']) == 1
    assert cli.main([*root, 'keep', F3, '--case', f'n:{F3}', '--reason', 'on its site',
                     '--proof', 'https://france3.example/']) == 0
    assert cli.main([*root, 'reject', TF1, '--base', str(base), '--case', f'u:{TF1}', '--reason', 'old']) == 1
    assert cli.main([*root, 'reject', TF1, '--base', str(base), '--case', f'u:{TF1}', '--reason', 'not found',
                     '--unconfirmed']) == 1                                            # which pages?
    assert cli.main([*root, 'reject', TF1, '--base', str(base), '--case', f'u:{TF1}', '--reason',
                     'no web check done', '--unconfirmed', '--tried', 'https://tf1.example/']) == 1
    assert cli.main([*root, 'reject', TF1, '--base', str(base), '--case', f'u:{TF1}', '--reason', ('old drawing on '
                     'its site'), '--unconfirmed', '--tried', 'https://tf1.example/']) == 0
    assert Database(db.root).load().logos[(TF1, '')].origin == 'https://example.org/old.png'
    _, cases, path = ledger.paths(db.root)
    assert [(d['case'], d['action'], d['class']) for d in ledger.read(path)] == [
        (f'n:{F3}', 'keep', 'A'), (f'u:{TF1}', 'unconfirmed', 'A')]
    assert ledger.pending(ledger.read_cases(cases), ledger.read(path)) == []


def test_a_logo_refused_or_set_aside_settles_its_other_cases():
    from worldwide_tv_logos import ledger
    cases = {k: {'key': k, 'kind': k[0], 'channel': k.split(':')[1]} for k in
             (f'u:{TF1}', f'b:{TF1}', f'n:{F3}', f'b:{F3}', f'k:{TF1}:{F3}')}
    assert ledger.pending(cases, [{'case': f'u:{TF1}', 'action': 'unconfirmed', 'channel': TF1},
                                  {'case': f'n:{F3}', 'action': 'keep', 'channel': F3}]) == [f'b:{F3}', f'k:{TF1}:{F3}']
    # set again after a refusal: the new logo's other cases are open again
    assert ledger.pending(cases, [{'case': f'u:{TF1}', 'action': 'reject', 'channel': TF1},
                                  {'case': f'u:{TF1}', 'action': 'set', 'channel': TF1}]) == [
        f'b:{TF1}', f'n:{F3}', f'b:{F3}', f'k:{TF1}:{F3}']


def test_the_gate_keeps_proven_logos_and_puts_back_the_rest(db, tmp_path_factory):
    from worldwide_tv_logos import gate, ledger
    base = _harvest_case(db, tmp_path_factory, CASES)
    seen = {'https://france3.example/'}
    root = ['--root', str(db.root)]
    assert cli.main([*root, 'keep', F3, '--case', f'n:{F3}', '--reason', 'on its site',
                     '--proof', 'https://france3.example/']) == 0
    assert cli.main([*root, 'keep', TF1, '--case', f'u:{TF1}', '--reason', 'new branding',
                     '--proof', 'https://tf1.example/']) == 0                          # its page does not show it
    _, cases, path = ledger.paths(db.root)
    out = gate.run(db.root, base, ledger.read_cases(cases), ledger.read(path), cases.parent,
                   seen_on=lambda page, logo: 'img' if page in seen else None)
    again = Database(db.root).load()
    assert again.logos[(F3, '')].origin == 'https://iptv.example/f3.png'                # proven: kept
    assert again.logos[(TF1, '')].origin == 'https://example.org/old.png'               # proof failed: main's
    assert out.put_back == [f'`{TF1}`: as on main (its proof failed)']
    assert '**put back**: the logo is not on the page' in out.report
    assert (db.root / 'data' / 'proofs.csv').read_text(encoding='utf-8').count('https://france3.example/') == 1


def test_the_gate_sets_aside_the_logos_without_a_decision_and_holds_too_many_removals(db, tmp_path_factory):
    from worldwide_tv_logos import gate, ledger
    base = _harvest_case(db, tmp_path_factory, CASES)
    _, cases, _path = ledger.paths(db.root)
    out = gate.run(db.root, base, ledger.read_cases(cases), [], cases.parent, seen_on=lambda p, l: None)
    again = Database(db.root).load()
    assert (F3, '') not in again.logos and again.logos[(TF1, '')].origin == 'https://example.org/old.png'
    assert 'Cases without a decision' in out.report
    decisions = [{'case': f'u:{TF1}', 'action': 'keep', 'channel': TF1, 'class': 'B', 'proof': 'https://h',
                  'auto': True}] * 2
    assert gate.run(db.root, base, ledger.read_cases(cases), decisions, cases.parent, max_b=1).hold


# Time zones and categories ----------------------------------------------------------------------------------------

REPO = __import__('pathlib').Path(__file__).resolve().parent.parent


@pytest.fixture
def cats(db):
    """The test registry with the repository's categories and their English names only."""
    (db.root / 'data' / 'categories.csv').write_bytes((REPO / 'data' / 'categories.csv').read_bytes())
    lines = (REPO / 'data' / 'category_labels.csv').read_text(encoding='utf-8').splitlines()
    (db.root / 'data' / 'category_labels.csv').write_text(
        '\n'.join([lines[0], *(x for x in lines[1:] if x.split(',')[1] == 'en')]) + '\n', encoding='utf-8')
    return Database(db.root).load()


def test_every_iptv_category_maps_to_one_of_ours_the_most_specific_first(cats):
    assert set(registry.IPTV_CATEGORIES.values()) == set(cats.categories) == set(registry.CATEGORY_PRIORITY)
    assert registry.category_from_iptv(['news']) == 'news'
    assert registry.category_from_iptv(['cooking']) == 'lifestyle'
    assert registry.category_from_iptv(['general', 'news']) == 'news'          # the more specific wins
    assert registry.category_from_iptv(['news', 'kids']) == 'kids'             # a kids' news channel is for kids
    assert registry.category_from_iptv(['unknown']) == registry.category_from_iptv([]) == ''


def test_the_request_forms_offer_exactly_our_categories(cats):
    import re
    for form in ('07_channels_add.yml', '08_channels_edit.yml'):
        text = (REPO / '.github' / 'ISSUE_TEMPLATE' / form).read_text(encoding='utf-8')
        block = text.split('id: category', 1)[1].split('  - type:', 1)[0]
        options = re.findall(r"^        - '(.+)'$", block, flags=re.MULTILINE)
        assert [o.split(' ')[0] for o in options] == list(cats.categories), form
        assert all(o == f'{c} ({cats.label(c, "en")})' for o, c in zip(options, cats.categories))


FILL_IPTV = IptvOrg(
    {'France3.fr': {'id': 'France3.fr', 'name': 'France 3', 'country': 'FR', 'categories': ['general']},
     'TF1.fr': {'id': 'TF1.fr', 'name': 'TF1', 'country': 'FR', 'categories': ['entertainment', 'news']}},
    {('France3.fr', 'National'): {'is_main': True, 'timezones': ['America/Toronto', 'Europe/Paris']},
     ('France3.fr', 'Alsace'): {'timezones': []},
     ('TF1.fr', 'SD'): {'is_main': True, 'timezones': ['Indian/Reunion'], 'broadcast_area': ['c/RE']}})


def test_fill_takes_iptv_org_zone_and_category_and_respects_edits(cats):
    db = cats
    stats = registry.fill(db, FILL_IPTV)
    f3, als, tf1, bis = (db.channels[x] for x in (F3, ALS, TF1, BIS))
    assert (f3.timezone, f3.category) == ('Europe/Paris', 'general')        # the feed's zone of the country first
    assert (als.timezone, als.category) == ('Europe/Paris', '')             # its channel's zone; category inherited
    assert registry.category_of(db, als) == 'general'
    assert (tf1.timezone, tf1.category) == ('Indian/Reunion', 'news')       # iptv-org's zone, of its broadcast area
    assert (bis.timezone, bis.category) == ('Europe/Paris', '')             # no iptv-org ID: the country's only zone
    assert stats == {'timezone': 4, 'category': 2}
    assert not any(c.updated for c in db.channels.values())                 # never marked as edited by a person
    tf1.timezone, tf1.updated = 'Europe/Paris', '2026-12-17'                # set here: kept
    bis.timezone = ''
    assert registry.fill(db, FILL_IPTV) == {'timezone': 1, 'category': 0}
    assert (tf1.timezone, bis.timezone) == ('Europe/Paris', 'Europe/Paris')
    f3.category = 'news'                                                    # not edited here: follows iptv-org
    registry.fill(db, FILL_IPTV, only={TF1})
    assert f3.category == 'news'                                            # not one of `only`
    registry.fill(db, FILL_IPTV)
    assert f3.category == 'general'
    db.channels[BIS].status, db.channels[BIS].parent, bis.timezone = 'merged', TF1, ''
    registry.fill(db, FILL_IPTV)
    assert bis.timezone == ''                                               # a merged row is left alone


def test_fill_corrects_iptv_org_zones_with_the_broadcast_area(cats):
    db = cats
    iptv = IptvOrg(
        {'KABC.us': {'id': 'KABC.us', 'country': 'US'}, 'KOIN.us': {'id': 'KOIN.us', 'country': 'US'},
         'WTVC.us': {'id': 'WTVC.us', 'country': 'US'}, 'MC.us': {'id': 'MC.us', 'country': 'US'},
         'ESPNLA.us': {'id': 'ESPNLA.us', 'country': 'US'}, 'CNNI.us': {'id': 'CNNI.us', 'country': 'US'}},
        {('KABC.us', 'SD'): {'is_main': True, 'timezones': ['America/Santiago'], 'broadcast_area': ['ct/USLAX']},
         ('KOIN.us', 'SD'): {'is_main': True, 'timezones': ['America/Chicago'], 'broadcast_area': ['ct/USPDX']},
         ('WTVC.us', 'SD'): {'is_main': True, 'timezones': [], 'broadcast_area': ['ct/USCHA']},
         ('MC.us', 'SD'): {'is_main': True, 'timezones': ['Australia/Melbourne'], 'broadcast_area': ['c/US']},
         ('ESPNLA.us', 'SD'): {'is_main': True, 'timezones': ['Europe/London'], 'broadcast_area': ['c/CO', 'c/PE']},
         ('CNNI.us', 'SD'): {'is_main': True, 'timezones': ['Europe/London'], 'broadcast_area': ['r/EUR']}},
        {'USLAX': {'country': 'US', 'subdivision': 'US-CA', 'name': 'Los Angeles'},
         'USPDX': {'country': 'US', 'subdivision': 'US-OR', 'name': 'Portland'},
         'USCHA': {'country': 'US', 'subdivision': 'US-TN', 'name': 'Chattanooga'}},
        {'EUR': {'code': 'EUR', 'countries': ['GB', 'FR']}})
    rows = {i: registry.add_channel(db, i.split('.')[0], 'us', category='news') for i in iptv.channels}
    from worldwide_tv_logos.db import ExternalId
    for i, c in rows.items():
        db.external_ids[('iptv-org', i)] = ExternalId(c.id, 'iptv-org', i)
    registry.fill(db, iptv)
    got = {i: c.timezone for i, c in rows.items()}
    assert got['KABC.us'] == 'America/Los_Angeles'          # its city's zone, not iptv-org's other continent
    assert got['KOIN.us'] == 'America/Los_Angeles'          # same, even when iptv-org's zone is of the country
    assert got['WTVC.us'] == 'America/New_York'             # a city of the other zone of a state of two
    assert got['MC.us'] == 'America/New_York'               # a national feed: the country's main zone
    assert got['ESPNLA.us'] == 'Europe/London'              # a feed for other countries: left for the review
    assert got['CNNI.us'] == 'Europe/London'                # inside its broadcast region: kept
    doubtful = {i for i, c in rows.items() if registry.zone_doubtful(db, c, iptv)}
    assert doubtful == {'ESPNLA.us'}


def test_zone_and_category_checks(cats):
    db = cats
    registry.fill(db, FILL_IPTV)
    warnings = []
    assert registry.check(db, warnings) == []
    assert [w for w in warnings if 'time zone' in w or 'category' in w] == [
        f'data/channels.csv: 1 active channel(s) without a category, e.g. {BIS} (TF1 Bis)',
        (f"data/channels.csv: 1 active channel(s) with a time zone outside the channel's country, e.g. {TF1} (TF1, "
         'Indian/Reunion)')]
    assert registry.zone_warnings(db, FILL_IPTV) == [                             # inside its broadcast area
        f'data/channels.csv: 1 active channel(s) without a category, e.g. {BIS} (TF1 Bis)']
    db.channels[TF1].timezone, db.channels[BIS].category = 'Europe/Pariss', 'cooking'
    errors = registry.check(db)
    assert f'data/channels.csv {TF1}: time zone `Europe/Pariss` is not an IANA time zone (`Europe/Paris`)' in errors
    assert any(e.startswith(f'data/channels.csv {BIS}: category `cooking` is not one of general, news') for e in errors)


def test_category_names_are_required_in_the_languages_of_the_followed_countries(cats):
    db = cats
    assert registry.labels_problems(db) == []
    db.languages['fr'] = ['fr']
    assert registry.labels_problems(db) == [
        'data/countries.csv fr: no name in `fr` for ' + ', '.join(db.categories) + ' (data/category_labels.csv)']
    for cid in db.categories:
        db.category_labels[(cid, 'fr')] = cid.title()
    assert registry.labels_problems(db) == []
    db.languages['fr'] = ['french']
    db.category_labels[('cooking', 'fr')] = 'Cuisine'
    del db.category_labels[('news', 'en')]
    assert registry.labels_problems(db) == [
        'data/category_labels.csv: `news` has no English name',
        'data/category_labels.csv: `cooking` is not a category of data/categories.csv',
        'data/countries.csv fr: language `french` must be an ISO 639-1 code (`fr`, `pt-br`)']
    assert db.label('news', 'de') == 'news' and db.label('sports', 'de') == 'Sports'   # English when none


def test_zones_categories_and_languages_are_saved_and_published(cats, tmp_path):
    db = cats
    registry.fill(db, FILL_IPTV)
    db.languages['fr'] = ['fr']
    db.save()
    db.save_countries()
    again = Database(db.root).load()
    for cid in again.categories:                                            # names are written in the CSV by hand
        again.category_labels[(cid, 'fr')] = f'{cid} (fr)'
    assert (again.channels[F3].timezone, again.channels[F3].category) == ('Europe/Paris', 'general')
    assert again.languages == {'fr': ['fr']} and again.countries == {'fr': 'France'}
    channels = {c['id']: c for c in site.channels_json(again)['channels']}
    assert (channels[ALS]['category'], channels[ALS]['timezone']) == ('general', 'Europe/Paris')   # inherited
    assert (channels[BIS]['category'], channels[TF1]['timeshift']) == (None, None)
    categories = site.categories_json(again)['categories']
    assert [c['id'] for c in categories] == list(again.categories)
    assert categories[1]['labels'] == {'en': 'News', 'fr': 'news (fr)'}
    site.build(again, FILL_IPTV, [{'code': 'FR', 'name': 'France', 'flag': ''}], tmp_path / 'out')
    country = json.loads((tmp_path / 'out' / 'countries' / 'fr.json').read_text(encoding='utf-8'))
    assert country['languages'] == ['fr']
    f3 = next(c for c in country['channels'] if c['id'] == F3)
    assert (f3['category'], f3['timezone'], f3['feeds'][0]['timezone']) == ('general', 'Europe/Paris', 'Europe/Paris')
    assert (tmp_path / 'out' / 'categories.json').is_file()


def test_channel_add_and_edit_set_zone_and_category(cats, monkeypatch):
    monkeypatch.setattr(registry, 'STRICT_SINCE', '2026-12-01')   # after the test registry's rows
    db, root = cats, str(cats.root)
    assert cli.main(['--root', root, 'channel-add', 'Canal Test', '--country', 'fr', '--category', 'news']) == 0
    c = registry.resolve(Database(cats.root).load(), 'canal-test.fr')
    assert (c.timezone, c.category) == ('Europe/Paris', 'news')            # France has a single zone
    assert cli.main(['--root', root, 'channel-add', 'Canal Bad', '--country', 'fr', '--category', 'cooking']) == 1
    assert cli.main(['--root', root, 'channel-edit', c.id, '--timezone', 'Indian/Reunion', '--category', 'kids']) == 0
    c = Database(db.root).load().channels[c.id]
    assert (c.timezone, c.category, bool(c.updated)) == ('Indian/Reunion', 'kids', True)
    assert cli.main(['--root', root, 'channel-edit', c.id, '--category', '']) == 1      # added here: needs one
    assert cli.main(['--root', root, 'channel-edit', c.id, '--timezone', 'Mars/Olympus']) == 1
    us = ['--root', root, 'channel-add', 'Canal Ouest', '--country', 'us', '--any-country', '--category', 'news']
    assert cli.main(us) == 1                                                # several zones: none given, refused
    assert cli.main([*us, '--timezone', 'America/Los_Angeles']) == 0
    assert cli.main(['--root', root, 'channel-add', 'Canal Nord', '--country', 'fr']) == 1     # no category
    assert cli.main(['--root', root, 'channel-add', 'Canal Test 2', '--country', 'fr', '--parent', c.id]) == 0


def test_category_and_zone_by_request(cats, monkeypatch):
    monkeypatch.setattr(registry, 'STRICT_SINCE', '2026-12-01')   # after the test registry's rows
    db = cats
    plain = issues.parse(39, ['channels:add'], ADD_CHANNEL.replace('Q42', '_No response_'))
    assert 'Category is required' in ' '.join(issues.validate(plain, db))            # France: zone found, not category
    body = ADD_CHANNEL.replace('### iptv-org ID (optional)',
                               '### Category (optional)\n\nnews (News)\n\n### Time zone (optional)\n\n_No response_\n\n'
                               '### iptv-org ID (optional)').replace('Q42', '_No response_')
    req = issues.parse(40, ['channels:add', 'approved'], body)
    assert issues.validate(req, db) == []
    out = issues.apply(req, db)
    c = registry.resolve(db, 'alsace-20-plus.fr')
    assert (c.category, c.timezone) == ('news', 'Europe/Paris') and 'category news' in out[0]
    edit = f'### Channel ID\n\n{c.id}\n\n### Category (optional)\n\nkids (Kids)\n\n### Reason\n\nyouth channel\n'
    issues.apply(issues.parse(41, ['channels:edit'], edit), db)
    assert c.category == 'kids'
    bad = edit.replace('### Category (optional)\n\nkids (Kids)', '### Time zone (optional)\n\nParis')
    assert any('Time zone `Paris`' in x for x in issues.validate(issues.parse(42, ['channels:edit'], bad), db))


def test_category_names_by_command_and_regional_languages(cats):
    root = str(cats.root)
    assert cli.main(['--root', root, 'category-label', 'sports', 'pt', 'Desporto']) == 0
    assert cli.main(['--root', root, 'category-label', 'sports', 'pt-BR', 'Esportes']) == 0
    assert cli.main(['--root', root, 'category-label', 'cooking', 'pt', 'Culinária']) == 1     # not a category
    assert cli.main(['--root', root, 'category-label', 'news', 'portuguese', 'Notícias']) == 1
    db = Database(cats.root).load()
    assert db.label('sports', 'pt-br') == 'Esportes' and db.label('sports', 'pt') == 'Desporto'
    assert db.label('news', 'pt-br') == 'News'                                       # neither: English
    for cid in db.categories:
        db.category_labels.setdefault((cid, 'pt'), cid.title())
    db.save_labels()
    db = Database(cats.root).load()
    db.languages = {'br': ['pt-br'], 'pt': ['pt']}
    assert registry.labels_problems(db) == []                                       # pt-br takes pt's other names
    labels = {c['id']: c['labels'] for c in site.categories_json(db)['categories']}
    assert (labels['sports']['pt-br'], labels['news']['pt-br'], labels['news']['pt']) == ('Esportes', 'News', 'News')
    assert cli.main(['--root', root, 'category-label', 'sports', 'pt-br', '']) == 0      # removed
    assert Database(cats.root).load().label('sports', 'pt-br') == 'Desporto'


def test_the_repository_names_every_category_in_each_followed_language():
    db = Database(REPO).load()
    assert registry.labels_problems(db) == []
    assert all(db.languages.get(cc) for cc in db.countries)                          # every followed country


def test_only_channels_added_here_since_the_strict_day_must_have_zone_and_category(cats, monkeypatch):
    db = cats
    late = registry.add_channel(db, 'Canal Late', 'fr')                      # no zone, no category
    late.added = registry.STRICT_SINCE
    errors = registry.check(db)
    assert f'data/channels.csv {late.id}: a channel added here needs its time zone (--timezone, `Europe/Paris`)' in errors
    assert any(e.startswith(f'data/channels.csv {late.id}: a channel added here needs its category') for e in errors)
    late.added = '2026-12-01'                                               # before: a warning only
    assert registry.check(db) == []
    late.added = registry.STRICT_SINCE
    registry.map_id(db, late, 'iptv-org', 'Late.fr', 'import')              # iptv-org's: completed by fill and review
    assert registry.check(db) == []
    edition = registry.add_channel(db, 'Canal Late 2', 'fr', parent=TF1, timezone='Europe/Paris')
    edition.added = registry.STRICT_SINCE
    db.channels[TF1].category = 'news'
    assert registry.check(db) == []                                         # its channel's category


def test_the_daily_review_lists_channels_without_category_and_zones_to_check(cats, monkeypatch):
    db = cats
    registry.fill(db, FILL_IPTV)                       # F3 general, TF1 news in Indian/Reunion, BIS no category
    us = registry.add_channel(db, 'KXYZ', 'us', category='news')                 # several zones: none
    cases, total = cli.category_cases(db, '2026-12-18')
    assert ([c['id'] for c in cases], total) == ([BIS], 1)                       # ALS takes France 3's
    db.channels[F3].category = ''
    assert {c['id'] for c in cli.category_cases(db, '2026-12-18')[0]} == {BIS, F3}   # its edition through it
    zones, total = cli.zone_cases(db, '2026-12-18')
    assert {z['id'] for z in zones} == {TF1, us.id} and total == 2
    assert next(z for z in zones if z['id'] == TF1)['zones'] == ['Europe/Paris']
    db.channels[TF1].updated = '2026-12-18'                                      # confirmed here: no longer listed
    assert [z['id'] for z in cli.zone_cases(db, '2026-12-18')[0]] == [us.id]
    monkeypatch.setattr(cli, 'CATEGORY_BATCH', 1)
    db.countries['us'] = 'United States'
    order = {d: cli.category_cases(db, d)[0][0]['id'] for d in ('2026-12-18', '2026-12-19', '2026-12-20')}
    assert set(order.values()) <= {BIS, F3}                                       # followed countries first
    db.save()
    from worldwide_tv_logos import guides
    monkeypatch.setattr(guides, 'epg_file', lambda root, name, *a, **k: {})        # no guide read in tests
    assert cli.main(['--root', str(db.root), 'status-check']) == 0
    summary = (db.root / 'temp' / 'status' / 'summary.md').read_text(encoding='utf-8')
    assert '## Channels without a category' in summary and '## Time zones to check' in summary
