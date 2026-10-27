"""Error assets must survive the installed-package and web-publication paths."""
import fnmatch
from html.parser import HTMLParser
from pathlib import Path
import shutil
import struct
import tempfile
import unittest

from riverfahrplan.resources import default_web_dir
from riverfahrplan.web_assets import copy_web_assets, FONT_ASSETS, VERSIONED_ASSETS

ROOT = Path(__file__).resolve().parents[1]
CODES = ('403', '404', '410', '429', '500', '502', '503', '504')


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class ErrorPageTests(unittest.TestCase):
    def test_assets_and_links(self):
        web = default_web_dir()
        for code in CODES:
            with self.subTest(code=code):
                source = (web/'errors'/f'{code}.html').read_text()
                page = Page(); page.feed(source)
                self.assertEqual(sum(t == 'h1' for t,a in page.tags), 1)
                self.assertFalse(any(t == 'script' for t,a in page.tags))
                self.assertTrue(any(t == 'meta' and a.get('name') == 'robots' and 'noindex' in a.get('content','') for t,a in page.tags))
                self.assertTrue(any(t == 'a' and a.get('href') == '/' for t,a in page.tags))
                for tag, attrs in page.tags:
                    if tag == 'img':
                        self.assertTrue(attrs.get('alt'))
                        image = web/attrs['src'].lstrip('/')
                        self.assertEqual(struct.unpack('>II', image.read_bytes()[16:24]), (1536,1024))
                    if tag == 'link':
                        self.assertTrue((web/attrs['href'].lstrip('/')).is_file())

    def test_package_patterns_cover_every_error_asset(self):
        import ast
        config = (ROOT/'pyproject.toml').read_text()
        section = config.split('[tool.setuptools.package-data]',1)[1]
        patterns = ast.literal_eval(section.split('=',1)[1].strip())
        package = ROOT/'src/riverfahrplan'
        for path in (default_web_dir()/'errors').rglob('*'):
            if path.is_file():
                self.assertTrue(any(fnmatch.fnmatch(path.relative_to(package).as_posix(), p) for p in patterns), path)

    def test_recursive_web_asset_copy_preserves_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            source, dest = Path(temp)/'source', Path(temp)/'dest'
            source.mkdir()
            for name in (*FONT_ASSETS, *VERSIONED_ASSETS):
                path = source/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(b'fixture')
            (source/'app.css').write_text('\n'.join(f"@font-face{{src:url('{name}')}}" for name in FONT_ASSETS))
            (source/'index.html').write_text('\n'.join(f'<link href="{name}">' for name in VERSIONED_ASSETS))
            shutil.copytree(default_web_dir()/'errors', source/'errors')
            copy_web_assets(source,dest)
            for path in (source/'errors').rglob('*'):
                if path.is_file(): self.assertEqual(path.read_bytes(),(dest/path.relative_to(source)).read_bytes())

    def test_nginx_preserves_error_codes(self):
        config = (ROOT/'deploy/nginx-errors.conf').read_text()
        for code in CODES:
            self.assertIn(f'error_page {code} /errors/{code}.html;', config)
        self.assertNotIn('error_page 404 =200', config)


if __name__ == '__main__':
    unittest.main()
