"""Validate the static journal, without network access or changes to its files."""
from __future__ import annotations

import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, parse_qs, unquote
from xml.etree import ElementTree

from PIL import Image, ImageOps

SITE = 'https://achintkarak.com'

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def validate(root: Path) -> None:
    errors, warnings = [], []
    data = json.loads((root / 'journal/journal.json').read_text(encoding='utf-8'))
    albums = [a for m in data['months'] for a in m['albums']]
    versions = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()[:12]
                for name in ('styles.css', 'site.js', 'analytics/ga4-consent.js')}
    pages = [root / 'index.html', root / 'about/index.html', root / 'privacy/index.html']
    pages += [root / 'journal' / m['id'] / 'index.html' for m in data['months']]
    pages += [root / a['url'].strip('/') / 'index.html' for a in albums]
    page_set = set(pages)
    checked = 0

    def resolve(value, base):
        uri = urlsplit(urljoin(base, value))
        if uri.scheme not in ('http', 'https') or uri.netloc != 'achintkarak.com':
            return None
        path = root / unquote(uri.path).lstrip('/')
        if uri.path.endswith('/'):
            path /= 'index.html'
        if not path.is_file():
            errors.append(f'{base}: missing {value}')
        asset = unquote(uri.path).lstrip('/')
        if asset in versions and parse_qs(uri.query).get('v') != [versions[asset]]:
            errors.append(f'{base}: stale asset version for {asset}')
        return path

    for path in pages:
        if not path.is_file():
            errors.append(f'Missing page: {path.relative_to(root)}')
            continue
        base = SITE + '/' + path.relative_to(root).as_posix().removesuffix('index.html')
        parser = Page()
        parser.feed(path.read_text(encoding='utf-8'))
        headings = sum(tag == 'h1' for tag, _ in parser.tags)
        if headings != 1:
            errors.append(f'{base}: expected exactly one h1; found {headings}')
        for tag, attrs in parser.tags:
            for key in ('href', 'src', 'data-full-src'):
                value = attrs.get(key)
                if value:
                    resolve(value, base)
            if tag != 'img':
                continue
            if not attrs.get('alt'):
                errors.append(f'{base}: image missing alternative text')
            if not all(attrs.get(k, '').isdigit() and int(attrs[k]) > 0 for k in ('width', 'height')):
                errors.append(f'{base}: image missing dimensions')
            original = resolve(attrs.get('data-full-src') or attrs.get('src', ''), base)
            if original and original.is_file():
                with Image.open(original) as im:
                    size = ImageOps.exif_transpose(im).size
                if tuple(int(attrs.get(k, 0)) for k in ('width', 'height')) != size:
                    errors.append(f'{base}: incorrect dimensions for {original.name}')
            for candidate in attrs.get('srcset', '').split(','):
                if not candidate.strip():
                    continue
                items = candidate.strip().split()
                if len(items) != 2 or not items[1].endswith('w') or not items[1][:-1].isdigit():
                    errors.append(f'{base}: invalid srcset candidate {candidate}')
                    continue
                target = resolve(items[0], base)
                if target and target.is_file():
                    with Image.open(target) as im:
                        if im.width != int(items[1][:-1]):
                            errors.append(f'{base}: srcset width mismatch {target.name}')
            checked += 1
    for album in albums:
        if album['count'] != 7:
            errors.append(f"{album['url']}: expected seven photographs")
        directory = root / album['url'].strip('/')
        for n in range(1, 8):
            original = directory / f"{n}.{album['ext']}"
            if not original.is_file():
                errors.append(f"Missing original: {original.relative_to(root)}")
            if not album.get('alts', {}).get(str(n), '').strip():
                warnings.append(f"{album['url']}: write descriptive alt text for photo {n}")
        page = directory / 'index.html'
        if page.is_file():
            parser = Page(); parser.feed(page.read_text(encoding='utf-8'))
            count = sum(tag == 'figure' and 'frame' in (a.get('class') or '').split() for tag, a in parser.tags)
            if count != 7:
                errors.append(f'{album["url"]}: expected seven rendered figures; got {count}')
    sitemap = ElementTree.parse(root / 'sitemap.xml')
    for loc in sitemap.findall('.//{*}loc'):
        if loc.text:
            resolve(loc.text, SITE + '/')
    for message in warnings:
        print('WARNING:', message)
    if errors:
        for message in errors:
            print('ERROR:', message)
        raise SystemExit(f'Site validation failed: {len(errors)} error(s).')
    print(f'Validation passed: {len(page_set)} pages, {len(albums)} albums, {checked} image elements, all local references and asset versions.')


if __name__ == '__main__':
    validate(Path(__file__).resolve().parents[1])
