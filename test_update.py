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

    def test_link(self):
        link = 'https://site.org/get/apk'
        app = {'id': 'a', 'name': 'A', 'packages': [{'os': 'android', 'file': link}]}
        state = {'final': 'https://cdn.site.org/app-1.apk', 'ETag': 'one', 'id': 'org.site', 'cert': 'c1', 'type': 'application/vnd.android.package-archive', 'downloads': 0}
        def get(url, api=False):
            if state.get('down'):
                raise OSError('сайт не отвечает')
            answer = mock.MagicMock(); answer.__enter__.return_value = answer
            answer.geturl.return_value = state['final']
            answer.headers = {'ETag': state['ETag'], 'Content-Length': '5', 'Content-Type': state['type']}
            return answer
        def describe(asset):
            state['downloads'] += 1
            return {'sha256': state['ETag'], 'id': state['id'], 'version': state['ETag'], 'cert': state['cert'], 'size': 5}
        def run(previous, **more):
            state.update(more)
            with mock.patch.object(update, 'get', get), mock.patch.object(update, 'describe', describe):
                return update.build({'store': {}, 'apps': [app]}, previous)
        one, problems = run({})
        p = one['apps'][0]['packages'][0]
        self.assertEqual((p['version'], p['urls'], p['format'], problems), ('one', ['https://cdn.site.org/app-1.apk', link], 'apk', []))
        same, _ = run(one)
        self.assertEqual((same, state['downloads']), (one, 1), 'файл тот же: второй раз не качаем')
        two, _ = run(one, ETag='two', final='https://cdn.site.org/tmp?sign=1')
        self.assertEqual((two['apps'][0]['packages'][0]['version'], two['apps'][0]['packages'][0]['urls']), ('two', [link]), 'временный адрес не берём')
        for change in ({'cert': 'c2'}, {'cert': 'c1', 'id': 'evil'}, {'id': 'org.site', 'type': 'text/html'}, {'down': True}):
            kept, problems = run(two, ETag='three', **change)
            self.assertEqual((kept, len(problems)), (two, 1), change)
        app['pinned'] = True
        self.assertEqual(run(two, down=False, type='', ETag='four')[0], two, 'обновления выключены')

    def test_outside(self):
        shop = {'os': 'android', 'id': 'com.cx', 'url': 'https://www.rustore.ru/catalog/app/com.cx'}
        site = {'os': 'windows', 'url': 'https://site.org/'}
        app = {'id': 'a', 'name': 'A', 'packages': [], 'outside': [shop, site]}
        with mock.patch.object(update, 'get', side_effect=AssertionError):
            one, problems = update.build({'store': {}, 'apps': [app]}, {})
            tv, _ = update.build({'store': {}, 'apps': [{**app, 'devices': ['tv']}]}, one)
        self.assertEqual((one['apps'][0]['outside'], one['apps'][0]['packages'], problems), ([shop, site], [], []))
        self.assertEqual(tv['apps'][0]['outside'], [{**shop, 'devices': ['tv']}, site])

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
        a = self.build({'mirror': True, 'foreign': True, 'play': True, 'countries': ['KZ']}, r, mirrors={'a' * 64: {'server': 'https://m/f', 'gitflic': 'https://gitflic.ru/f'}})[0]['apps'][0]
        self.assertEqual(a['packages'][0]['urls'][1:], ['https://gitflic.ru/f', 'https://m/f'])
        self.assertTrue(a['foreign'] and a['play'])
        self.assertNotIn('soon', a)
        self.assertTrue(self.build({'soon': True}, r)[0]['apps'][0]['soon'])
        self.assertEqual(a['countries'], ['KZ'])
        self.assertEqual(self.build({'hidden': True}, r)[0]['apps'], [])

    def test_files_in_other_repos_and_processors(self):
        want = [{'os': 'windows', 'file': 'setup.x64.exe', 'repo': 'o/desktop'}, {'os': 'windows', 'file': 'setup.arm64.exe', 'repo': 'o/desktop'}, {'os': 'linux', 'file': 'a_amd64.deb'}]
        r = [release('1.2', '2026-01-01', [('setup.x64.exe', 'a'), ('setup.arm64.exe', 'b'), ('a_amd64.deb', 'c')])]
        result = self.build({'packages': want}, r)[0]
        self.assertEqual([(p['abis'], p['version']) for p in result['apps'][0]['packages']], [(['x86_64'], '1.2'), (['arm64'], '1.2'), (['x86_64'], '1.2')])
        self.assertEqual([update.arch_of(n) for n in ('app-1.2.exe', 'app.x86_64.rpm', 'app-win32.exe', 'x640.exe')], [[], ['x86_64'], ['x86'], []])
        del result['apps'][0]['packages'][2]['id']  # старая запись без имени пакета дочитывается один раз
        self.build({'packages': want}, r, result)
        self.assertEqual(self.described, ['a_amd64.deb'])

    def test_known_file_is_not_downloaded_again(self):
        r = [release('1.0', '2026-01-01', [('app-1.0.apk', 'a')])]
        first = self.build({}, r)[0]
        self.assertEqual(self.build({}, r, first)[0], first)
        self.assertEqual(self.described, [])

    def test_devices(self):
        r = [release('1.0', '2026-01-01', [('tv.apk', 'a'), ('phone.apk', 'b')])]
        kinds = {'a' * 64: ['tv'], 'b' * 64: ['phone']}
        files = lambda *names: [{'os': 'android', 'file': n} for n in names]
        def seen(packages, previous=None, **app):
            source = {'store': {}, 'apps': [{'id': 'a', 'name': 'A', 'repo': 'o/r', 'packages': packages, **app}]}
            read = lambda asset: {'sha256': asset['digest'][7:], 'devices': kinds[asset['digest'][7:]]}
            with mock.patch.object(update, 'get', lambda *a, **k: io.StringIO(json.dumps(r))), mock.patch.object(update, 'describe', read):
                made = update.build(source, previous or {})[0]
            return [p['devices'] for p in made['apps'][0]['packages']], made
        both, phone = files('tv.apk', 'phone.apk'), files('phone.apk')
        self.assertEqual(seen(both)[0], [['tv'], ['phone']])
        self.assertEqual(seen(both, devices=['tv', 'phone'])[0], [['tv'], ['phone']], 'у каждого устройства свой файл')
        self.assertEqual(seen(both, devices=['phone'])[0], [['none'], ['phone']])
        forced, made = seen(phone, devices=['tv', 'phone'])
        self.assertEqual(forced, [['tv', 'phone']])
        # галочки сняли: возвращается то, что написано в файле
        self.assertEqual(seen(phone, made)[0], [['phone']])
        # вышла новая версия, а решение человека осталось
        r[:] = [release('2.0', '2026-02-02', [('phone.apk', 'c')])]; kinds['c' * 64] = ['phone']
        again, made = seen(phone, made, devices=['tv'])
        self.assertEqual((again, made['apps'][0]['packages'][0]['version']), ([['tv']], '2.0'))

    def test_launchers(self):
        def screen(tag, enabled, *kinds):
            return [f'      E: {tag} (line=1)', f'        A: android:enabled(0x0101000e)=(type 0x12)0x{enabled}', '        E: intent-filter (line=2)'] + [
                x for k in ('action.MAIN', *kinds) for x in (f'          E: {k.split(".")[0]} (line=3)', f'            A: android:name(0x01010003)="android.intent.{k}" (Raw: "")')]
        both = screen('activity-alias', 'ffffffff', 'category.LAUNCHER', 'category.LEANBACK_LAUNCHER')
        self.assertEqual(update.launchers('\n'.join(both)), ['tv', 'phone'])
        off = screen('activity', '0', 'category.LEANBACK_LAUNCHER') + screen('activity', 'ffffffff', 'category.LAUNCHER')
        self.assertEqual(update.launchers('\n'.join(off)), ['phone'])
        self.assertEqual(update.launchers('\n'.join(screen('receiver', 'ffffffff', 'category.LAUNCHER'))), [])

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
