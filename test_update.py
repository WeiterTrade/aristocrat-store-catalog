"""python3 -m unittest test_update: сборка каталога на поддельных релизах, без сети."""
import io, json, unittest
from unittest import mock
import update

SUM = lambda c: 'sha256:' + c * 64


def release(version, when, names, **more):
    return {'tag_name': 'v' + version, 'draft': False, 'prerelease': False, 'published_at': when, **more,
            'assets': [{'name': n, 'size': 5, 'digest': SUM(s), 'browser_download_url': f'https://github.com/o/r/releases/download/v{version}/{n}'} for n, s in names]}


class Update(unittest.TestCase):
    def build(self, app, releases, previous=None, mirrors=None):
        self.described = []
        def describe(asset):
            self.described.append(asset['name'])
            return {'sha256': asset['digest'][7:], 'id': 'x.y', 'code': 1}
        source = {'store': {}, 'apps': [{'id': 'a', 'name': 'A', 'repo': 'o/r', 'packages': [{'os': 'android', 'file': 'app-*.apk'}], **app}]}
        api = mock.Mock(side_effect=releases if isinstance(releases, Exception) else lambda *a, **k: io.StringIO(json.dumps(releases)))
        with mock.patch.object(update, 'get', api), mock.patch.object(update, 'describe', describe):
            return update.build(source, previous or {}, mirrors)

    def test_newest_release_with_file(self):
        result, problems = self.build({}, [
            release('3.0', '2026-03-03', [('app-3.0.apk', 'c')], prerelease=True),
            release('2.0', '2026-02-02', [('other.exe', 'b')]),
            release('1.0', '2026-01-01', [('app-1.0.apk', 'a')])], mirrors={'a' * 64: {'server': 'https://m/f'}})
        p = result['apps'][0]['packages'][0]
        self.assertEqual(p['version'], '1.0')
        self.assertEqual(len(p['urls']), 1, 'без разрешения копий нет')
        self.assertEqual(problems, [])

    def test_mirror_foreign_countries_hidden(self):
        r = [release('1.0', '2026-01-01', [('app-1.0.apk', 'a')])]
        a = self.build({'mirror': True, 'foreign': True, 'countries': ['KZ']}, r, mirrors={'a' * 64: {'server': 'https://m/f', 'gitflic': 'https://gitflic.ru/f'}})[0]['apps'][0]
        self.assertEqual(a['packages'][0]['urls'][1:], ['https://gitflic.ru/f', 'https://m/f'])
        self.assertTrue(a['foreign'])
        self.assertEqual(a['countries'], ['KZ'])
        self.assertEqual(self.build({'hidden': True}, r)[0]['apps'], [])

    def test_known_file_is_not_downloaded_again(self):
        r = [release('1.0', '2026-01-01', [('app-1.0.apk', 'a')])]
        first = self.build({}, r)[0]
        self.assertEqual(self.build({}, r, first)[0], first)
        self.assertEqual(self.described, [])

    def test_pinned(self):
        first = self.build({'pinned': True}, [release('1.0', '2026-01-01', [('app-1.0.apk', 'a')])])[0]
        self.assertEqual(first['apps'][0]['packages'][0]['version'], '1.0')
        newer = [release('2.0', '2026-02-02', [('app-2.0.apk', 'b')])]
        self.assertEqual(self.build({'pinned': True}, newer, first)[0], first)
        self.assertEqual(self.build({}, newer, first)[0]['apps'][0]['packages'][0]['version'], '2.0')

    def test_github_down_keeps_previous(self):
        first = self.build({}, [release('1.0', '2026-01-01', [('app-1.0.apk', 'a')])])[0]
        result, problems = self.build({}, OSError('нет связи'), first)
        self.assertEqual(result, first)
        self.assertEqual(len(problems), 1)


if __name__ == '__main__':
    unittest.main()
