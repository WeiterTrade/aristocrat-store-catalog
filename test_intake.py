"""Приём файла целиком: настоящий git, вместо GitHub папка на диске. Нужны git, aapt и Pillow."""
import hashlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

os.environ['GITHUB_REPOSITORY'] = 'me/cat'
import intake, passport

HERE = Path(__file__).resolve().parent
sh = lambda *a, cwd: subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
# Вместо настоящего update.py: каталог собирается из того, что «выложено».
FAKE_UPDATE = '''
import json, fnmatch, os
s = json.load(open('apps.json')); names = os.listdir(os.environ['RELEASES'])
json.dump({'apps': [{'id': a['id'], 'packages': [{'os': p['os'], 'from': p['file'], 'format': p['file'].rsplit('.')[-1], 'id': 'x.y', 'abis': [], 'file': n} for p in a['packages'] for n in sorted(names)[-1:] if fnmatch.fnmatch(n, p['file'])]} for a in s['apps']]}, open('catalog.json', 'w'))
'''


class Intake(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.origin, self.work, self.releases = self.dir / 'origin', self.dir / 'work', self.dir / 'releases'
        self.releases.mkdir()
        sh('git', 'init', '-q', '--bare', '-b', 'main', str(self.origin), cwd=self.dir)
        sh('git', 'clone', '-q', str(self.origin), str(self.work), cwd=self.dir)
        for k, v in (('user.name', 't'), ('user.email', 't@t')):
            sh('git', 'config', k, v, cwd=self.work)
        (self.work / 'icons').mkdir()
        (self.work / 'apps.json').write_text(json.dumps({'store': {}, 'apps': []}))
        (self.work / 'update.py').write_text(FAKE_UPDATE)
        (self.work / 'catalog.json').write_text('{}')
        sh('git', 'checkout', '-qb', 'main', cwd=self.work)
        sh('git', 'add', '-A', cwd=self.work); sh('git', 'commit', '-qm', '1', cwd=self.work); sh('git', 'push', '-q', 'origin', 'main', cwd=self.work)
        os.environ.update(RELEASES=str(self.releases), GITHUB_REF_NAME='upload/1')

    def upload(self, found, data=b'12345678', broken=False, **meta):
        from PIL import Image
        sh('git', 'fetch', '-q', cwd=self.work); sh('git', 'checkout', '-q', '-B', 'upload/1', 'origin/main', cwd=self.work)
        up = self.work / 'upload'; up.mkdir()
        (up / 'part-000').write_bytes(data[:5]); (up / 'part-001').write_bytes(data[5:])
        (up / 'meta.json').write_text(json.dumps({'file': 'a.apk', 'size': len(data), 'sha256': '0' if broken else hashlib.sha256(data).hexdigest(), **meta}))
        sh('git', 'add', '-A', cwd=self.work); sh('git', 'commit', '-qm', 'u', cwd=self.work); sh('git', 'push', '-qf', 'origin', 'upload/1', cwd=self.work)
        whole = {'os': 'android', 'format': 'apk', 'name': 'Моя программа', 'version': '1.0', 'id': 'x.y', 'abis': [], 'tagline': '', 'icon': Image.new('RGBA', (600, 600)), **found}
        def publish(name, title, body, path):
            (self.releases / name).write_bytes(Path(path).read_bytes())
            if self.race:
                self.race()
            return 'tag', 7
        with mock.patch.object(intake, 'HERE', self.work), mock.patch.object(passport, 'read', lambda p, n: whole), mock.patch.object(intake, 'publish', publish):
            intake.main()
        return json.loads(sh('git', 'show', 'main:site.json', cwd=self.origin))['files'] if meta.get('target') == 'site' else json.loads(sh('git', 'show', 'main:apps.json', cwd=self.origin))['apps']

    race = None

    def test_passport_keeps_version_code(self):
        # Без номера сборки новая версия магазина казалась старше выложенной.
        known = {'id': 'x.y', 'code': 105, 'version': '0.1.5', 'abis': []}
        with mock.patch.object(passport, 'read_apk', lambda p: known), mock.patch.object(passport, 'run', lambda *a, **k: ''), mock.patch.object(passport, 'aapt', lambda: 'aapt'):
            self.assertEqual(passport.read('a.apk', 'a.apk')['code'], 105)

    def test_store_itself(self):
        calls, have = [], {'id': 1, 'assets': []}
        def github(method, url, body=None, kind=''):
            calls.append((method, url.split('/releases')[1]))
            if method == 'GET' and not have['assets']:
                raise intake.urllib.error.HTTPError(url, 404, '', {}, None)
            if 'uploads.' in url:
                have['assets'].append({'id': 50 + len(calls), 'name': 'next.apk'}); return have['assets'][-1]
            if method == 'PATCH':
                have['assets'][-1]['name'] = body['name']
            return json.loads(json.dumps(have))
        with mock.patch.object(intake, 'github', github):
            self.upload({'id': intake.STORE_ID, 'code': 3, 'version': '0.1.3'}, target='store')
            self.assertEqual([c[0] for c in calls], ['GET', 'POST', 'POST', 'PATCH'])
            calls.clear(); self.upload({'id': intake.STORE_ID, 'code': 4, 'version': '0.1.4'}, target='store')
            self.assertEqual([c[0] for c in calls], ['GET', 'POST', 'DELETE', 'PATCH'])  # прежний стёрт, только когда новый уже на месте
            calls.clear(); self.upload({'os': 'windows', 'format': 'exe', 'id': '', 'name': 'Aristocrat Store', 'version': '0.1.9'}, target='store')
            self.assertEqual(calls[-1][0], 'PATCH')
        source = json.loads(sh('git', 'show', 'main:apps.json', cwd=self.origin))
        self.assertEqual((source['apps'], source['store']['app']['packages']), ([], [{'os': 'android', 'file': 'aristocrat-store_*_all.apk'}, {'os': 'windows', 'file': 'aristocrat-store_*_all.exe'}]))
        with mock.patch.object(intake, 'github', github), self.assertRaises(intake.Refused):
            self.upload({'os': 'windows', 'format': 'exe', 'id': '', 'name': 'Другая', 'version': '9'}, target='store')  # чужой файл
        self.assertEqual(sorted(p.name for p in self.releases.iterdir()), ['aristocrat-store_0.1.3_all.apk', 'aristocrat-store_0.1.4_all.apk', 'aristocrat-store_0.1.9_all.exe'])

    def branches(self):
        return sh('git', 'branch', '--format=%(refname:short)', cwd=self.origin).split()

    def test_new_then_next_version(self):
        apps = self.upload({}, foreign=True, play=True, author='Автор', countries=['KZ'])
        self.assertEqual(apps[0] | {'icon': ''}, {'id': 'moya-programma', 'name': 'Моя программа', 'author': 'Автор', 'tagline': '', 'description': '', 'repo': 'me/cat', 'mirror': False,
                         'packages': [{'os': 'android', 'file': 'moya-programma_*_all.apk'}], 'foreign': True, 'play': True, 'countries': ['KZ'], 'icon': ''})
        self.assertIn(apps[0]['icon'], sh('git', 'ls-tree', '-r', '--name-only', 'main', cwd=self.origin))
        self.assertEqual(self.branches(), ['main'])
        # та же программа без указания id узнаётся по паспорту APK
        again = self.upload({'version': '2.0'})
        self.assertEqual(again, apps)
        self.assertEqual(sorted(p.name for p in self.releases.iterdir()), ['moya-programma_1.0_all.apk', 'moya-programma_2.0_all.apk'])
        # второй пакет, для Windows
        more = self.upload({'os': 'windows', 'format': 'exe', 'id': ''}, app='moya-programma')
        self.assertEqual([p['os'] for p in more[0]['packages']], ['android', 'windows'])

    def test_site_file_stays_out_of_the_store(self):
        one = self.upload({}, target='site', file='Мой Архив 1.zip', name='')
        self.assertEqual(one[0] | {'updated': ''}, {'id': 'moya-programma', 'name': 'Моя программа', 'version': '1.0', 'file': 'Moy-Arhiv-1.zip', 'size': 8, 'updated': '',
                         'sha256': hashlib.sha256(b'12345678').hexdigest(), 'url': 'https://github.com/me/cat/releases/download/tag/Moy-Arhiv-1.zip', 'releases': [7]})
        self.assertEqual(json.loads(sh('git', 'show', 'main:apps.json', cwd=self.origin))['apps'], [])
        two = self.upload({'version': '2.0'}, b'new-version', target='site', site='moya-programma')
        self.assertEqual([(f['id'], f['version'], f['size'], f['releases']) for f in two], [('moya-programma', '2.0', 11, [7, 7])])

    def test_site_program_for_many_systems(self):
        up = lambda label, version='1.0', file='p.apk': self.upload({'version': version}, target='site', file=file, group='g1', label=label, name='Моя программа')
        up('Android'); self.upload({}, target='site', file='x.zip', name='Другое'); two = up('Windows', file='p.exe')
        self.assertEqual([(f['id'], f.get('label')) for f in two], [('moya-programma-android', 'Android'), ('moya-programma-windows', 'Windows'), ('drugoe', None)])
        new = up('Android', '2.0')
        self.assertEqual([(f['id'], f['version']) for f in new], [('moya-programma-android', '2.0'), ('moya-programma-windows', '1.0'), ('drugoe', '1.0')])
        self.assertEqual(new[1:], two[1:])

    def test_main_changed_meanwhile(self):
        other = self.dir / 'other'
        def race():
            self.race = None
            sh('git', 'clone', '-q', str(self.origin), str(other), cwd=self.dir)
            (other / 'apps.json').write_text(json.dumps({'store': {}, 'apps': [{'id': 'z', 'name': 'Z', 'packages': []}]}))
            sh('git', '-c', 'user.name=t', '-c', 'user.email=t', 'commit', '-qam', 'x', cwd=other); sh('git', 'push', '-q', cwd=other)
        self.race = race
        self.assertEqual([a['id'] for a in self.upload({})], ['z', 'moya-programma'])

    def test_refused(self):
        def why(*a, **k):
            with self.assertRaises(intake.Refused):
                self.upload(*a, **k)
            self.assertEqual(sh('git', 'ls-tree', '-r', '--name-only', 'upload/1', 'upload/', cwd=self.origin), 'upload/result.json')
            shutil.rmtree(self.work / 'upload')
            return json.loads(sh('git', 'show', 'upload/1:upload/result.json', cwd=self.origin))['error']
        self.assertIn('не полностью', why({}, broken=True))
        sh('git', 'checkout', '-qf', 'main', cwd=self.work)
        self.upload({})
        self.assertIn('другая программа', why({'id': 'evil.app'}, app='moya-programma'))


if __name__ == '__main__':
    unittest.main()
