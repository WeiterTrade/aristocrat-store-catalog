"""Копии на GitFlic и сервере: поддельный GitFlic и настоящий sync.sh на папке с диска. Нужен curl."""
import hashlib, http.server, json, os, shutil, subprocess, tempfile, threading, unittest, urllib.parse
from pathlib import Path
from unittest import mock

import mirror

HERE = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()


class Places(http.server.BaseHTTPRequestHandler):
    """/gh/… как GitHub, /project/… как GitFlic, /srv/… как папка сервера."""
    def log_message(self, *a): pass

    def version_string(self):
        return self.server.guard or 'test'

    def answer(self, body, code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header('Content-Length', str(len(body))); self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_GET(self):
        s, path = self.server, self.path
        if path.startswith('/gh/') and path[4:] in s.github:
            return self.answer(s.github[path[4:]])
        if path.startswith('/api/project/'):  # как api.gitflic.ru: проект, его размер
            size, name = path.endswith('/project-size'), path.split('/')[3 if path.endswith('/project-size') else 4]
            return self.answer({'id': name} if not size else {'readableFilledSpace': f'{s.used.get(name, 0):.1f}'.replace('.', ',') + 'MB'})
        if path.startswith('/project/me/files') and '/blob/raw?' in path:
            q = {k: v[0] for k, v in urllib.parse.parse_qs(path.split('?')[1]).items()}
            done = subprocess.run(['git', 'show', f"{q['commit']}:{q['file']}"], cwd=s.dir / path.split('/')[3], capture_output=True)
            return self.answer(done.stdout, 403 if s.closed else 404 if done.returncode else 200)
        if path.startswith('/srv/') and (s.folder / path[5:]).is_file():
            return self.answer((s.folder / path[5:]).read_bytes())
        self.answer({}, 404)
    do_HEAD = do_GET

    def do_POST(self):
        s, body = self.server, json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.headers['Authorization'] != 'token secret' or body['ownerAliasType'] != 'TEAM' or s.full:
            return self.answer({}, 403)
        s.project(body['alias']); self.answer({'id': body['alias']})


class Mirror(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.dir)
        self.s = s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Places)
        self.base = f'http://127.0.0.1:{s.server_port}'
        s.github, s.closed, s.guard, s.folder, s.git = {'app-1.apk': b'one', 'site.zip': b'zip', 'free.apk': b'free'}, False, '', self.dir / 'www', self.dir / 'flic' / 'files'
        s.dir, s.used, s.full = s.git.parent, {}, False
        def project(name):
            subprocess.run(['git', 'init', '-q', '--bare', str(s.dir / name)], check=True)
            subprocess.run(['git', 'config', 'uploadpack.allowFilter', 'true'], cwd=s.dir / name, check=True)
        s.project = project; project('files')
        s.folder.mkdir()
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        (self.dir / 'site.json').write_text(json.dumps({'files': [{'id': 'arhiv', 'name': 'Архив', 'version': '1', 'file': 'site.zip', 'size': 3, 'sha256': sha(b'zip'), 'url': f'{self.base}/gh/site.zip'}]}))
        self.app('app-1.apk')

    foreign = False

    def app(self, name):
        data = self.s.github[name]
        package = lambda n, d: {'version': n.split('.')[0][-1], 'format': n.rsplit('.')[-1], 'sha256': sha(d), 'size': len(d), 'urls': [f'{self.base}/gh/{n}']}
        (self.dir / 'apps.json').write_text(json.dumps({'store': {'gitflic': 'me/files', 'server': f'{self.base}/srv'}, 'apps': [{'id': 'a', 'mirror': True}, {'id': 'b'}]}))
        (self.dir / 'catalog.json').write_text(json.dumps({'apps': [{'id': 'a', 'name': 'Моя', 'foreign': self.foreign, 'icon': 'icons/a.png', 'packages': [package(name, data)]}, {'id': 'b', 'name': 'Б', 'packages': [package('free.apk', b'free')]}]}))

    def run_mirror(self, token='secret'):
        real = mirror.GitFlic.git
        # git ходит в папку вместо сайта и не просит ключ: его проверяем сами
        def git(g, *args, step=None):
            if step == 'вход' and g.env['GITFLIC_TOKEN'] != 'secret':
                raise OSError('вход: ключ не подошёл')
            return real(g, *[str(self.s.dir / a.split('/')[-1][:-4]) if str(a).endswith('.git') and '://' in a else a for a in args], step=step)
        with mock.patch.object(mirror.GitFlic, 'git', git), mock.patch.object(mirror, 'HERE', self.dir), mock.patch.object(mirror, 'SITE', self.base), mock.patch.object(mirror, 'API', f'{self.base}/api'), mock.patch.dict(os.environ, GITFLIC_TOKEN=token), mock.patch('builtins.print'):
            mirror.main()
        return json.loads((self.dir / 'mirrors.json').read_text())

    def sync(self):
        # Настоящий скрипт, только с http вместо https: сервер проверки без сертификата.
        script = self.dir / 'sync.sh'
        script.write_text((HERE / 'server/sync.sh').read_text().replace("--proto '=https' ", ''))
        for n in ('files.txt', 'catalog.json', 'links.json'):
            self.s.github[n] = (self.dir / n).read_bytes()
        self.s.github |= {'server/get.html': b'page', 'server/tv.html': b'tv', 'server/manage.html': b'manage', 'icons/a.png': b'icon'}
        return subprocess.run(['sh', str(script), str(self.s.folder), f'{self.base}/gh'], capture_output=True, text=True)

    def branch(self, project='files'):
        return subprocess.run(['git', 'ls-tree', '--name-only', 'store'], cwd=self.s.dir / project, capture_output=True, text=True).stdout.split()

    def test_three_places(self):
        first = self.run_mirror()
        self.assertEqual({s: list(c) for s, c in first['files'].items()}, {sha(b'one'): ['gitflic'], sha(b'zip'): ['gitflic']})  # программу без разрешения не копируем
        self.assertIn('/blob/raw?file=Moya-1.apk&commit=', first['files'][sha(b'one')]['gitflic'])
        self.assertIn('server', first['problems'])
        done = self.sync(); self.assertEqual((done.returncode, done.stderr), (0, ''))
        www = self.s.folder
        self.assertEqual(sorted(str(p.relative_to(www)) for p in www.rglob('*') if p.is_file()),
                         sorted([f"{sha(b'one')[:16]}/Moya-1.apk", f"{sha(b'zip')[:16]}/site.zip", 'catalog.json', 'get/index.html', 'get/links.json', 'tv/index.html', 'manage/index.html', 'icons/a.png']))
        second = self.run_mirror()
        self.assertEqual(second['problems'], {}); self.assertEqual(self.branch(), ['Moya-1.apk', 'site.zip'])
        self.assertEqual(second['files'][sha(b'one')]['gitflic'], first['files'][sha(b'one')]['gitflic'])
        self.assertEqual(second['files'][sha(b'one')]['server'], f"{self.base}/srv/{sha(b'one')[:16]}/Moya-1.apk")
        self.assertEqual(len(json.loads((self.dir / 'links.json').read_text())['arhiv']['urls']), 3)
        # новая версия вытесняет старую, но прежняя ссылка ещё открывается; с GitHub она серверу не досталась, взял с GitFlic
        self.s.github['app-2.exe'] = b'two!'; self.app('app-2.exe'); self.run_mirror()
        self.assertEqual(self.branch(), ['Moya-2.exe', 'site.zip'])
        self.assertTrue(mirror.same_outside(first['files'][sha(b'one')]['gitflic'], sha(b'one')))
        del self.s.github['app-2.exe']
        old = www / sha(b'one')[:16]
        self.assertEqual(self.sync().returncode, 0); self.assertTrue(old.exists())  # три дня ещё лежит
        os.utime(old, (0, 0)); self.sync(); self.assertFalse(old.exists())
        self.assertEqual((www / sha(b'two!')[:16] / 'Moya-2.exe').read_bytes(), b'two!')

    def commits(self, project='files'):
        return int(subprocess.run(['git', 'rev-list', '--count', 'store'], cwd=self.s.dir / project, capture_output=True, text=True).stdout)

    def release(self, name, data):
        self.s.github[name] = data; self.app(name); return sha(data)

    def test_cleaning(self):
        first = self.run_mirror(); zip_link = first['files'][sha(b'zip')]['gitflic']
        self.s.used['files'] = 3500  # больше трёх четвертей от 4 ГБ
        del self.s.github['app-1.apk']; two = self.release('app-2.apk', b'two')
        held = self.run_mirror()  # прежней версии на GitHub нет: не стираем
        self.assertIn('нет на GitHub', held['problems']['gitflic'][0]); self.assertGreater(self.commits(), 2)
        self.s.github['app-1.apk'] = b'one'
        self.s.guard, self.s.closed = 'ddos-guard', True  # проверить копии нельзя: тоже не стираем
        self.assertTrue(self.run_mirror()['gitflic']['waits']); self.assertGreater(self.commits(), 2)
        self.s.guard, self.s.closed = '', False
        clean = self.run_mirror()
        self.assertEqual((self.commits(), self.branch(), 'gitflic' in clean['problems']), (1, ['Moya-2.apk', 'site.zip'], False))
        self.assertNotIn('waits', clean['gitflic']); self.assertEqual(set(clean['stored']), {two, sha(b'zip')})
        self.assertNotEqual(clean['files'][sha(b'zip')]['gitflic'], zip_link)
        for s in (two, sha(b'zip')):
            self.assertTrue(mirror.same_outside(clean['files'][s]['gitflic'], s))
        refs = subprocess.run(['git', 'branch'], cwd=self.s.git, capture_output=True, text=True).stdout.split()
        self.assertEqual(refs, ['store'])
        # место освобождается не сразу: на той же неделе второй раз не стираем, файлы идут дальше
        self.release('app-3.apk', b'three'); again = self.run_mirror()
        self.assertEqual((again['files'][sha(b'zip')], self.commits() > 1), (clean['files'][sha(b'zip')], True))

    def test_next_project(self):
        first = self.run_mirror(); self.s.used['files'] = 4090
        two = self.release('app-2.apk', b'two')
        moved = self.run_mirror()
        self.assertEqual(moved['gitflic']['project'], 'me/files-2')
        self.assertIn('/project/me/files-2/blob/raw?', moved['files'][two]['gitflic']); self.assertTrue(mirror.same_outside(moved['files'][two]['gitflic'], two))
        self.assertIn('/project/me/files/', moved['files'][sha(b'zip')]['gitflic'])
        self.assertTrue(mirror.same_outside(moved['files'][sha(b'zip')]['gitflic'], sha(b'zip')))
        # дальше пишем туда же, а если и он полон, а новый не дают, говорим об этом
        three = self.release('app-3.apk', b'three')
        self.assertIn('/files-2/', self.run_mirror()['files'][three]['gitflic'])
        self.s.used['files-2'], self.s.full = 4090, True
        self.release('app-4.apk', b'four!'); last = self.run_mirror()
        self.assertIn('files-3', last['problems']['gitflic'][0]); self.assertEqual(last['gitflic']['project'], 'me/files-2')

    def test_sizes(self):
        self.assertEqual([mirror.in_bytes(t) for t in ('204,9MB', '3.5 GB', '0B', '12 KB')], [214853222, 3758096384, 0, 12288])
        with mock.patch.object(mirror, 'COMMIT', 2):
            self.assertIn('больше 100 МБ', self.run_mirror()['problems']['gitflic'][0])

    def test_old_release_links(self):
        release = f'{self.base}/gh/release/app-1.apk'
        for self.foreign in (True, False):
            self.app('app-1.apk')
            (self.dir / 'mirrors.json').write_text(json.dumps({'files': {sha(b'one'): {'gitflic': release}}, 'problems': {}}))
            self.assertEqual(self.run_mirror()['files'][sha(b'one')]['gitflic'] == release, self.foreign)

    def test_bad_days(self):
        self.s.guard, self.s.closed = 'ddos-guard', True  # защита не пустила нас: в каталог не берём, второй раз не выгружаем
        with mock.patch.object(mirror, 'is_public', return_value=False):
            first = self.run_mirror()
        self.assertEqual((first['files'], len(first['unchecked']), 'gitflic' in first['problems']), ({}, 2, False))
        with mock.patch.object(mirror, 'is_public', return_value=True):  # проект открыт: адрес даём, но проверить ещё надо
            opened = self.run_mirror()
        self.assertEqual({s: c['gitflic'] for s, c in opened['files'].items()}, first['unchecked']); self.assertEqual(opened['unchecked'], first['unchecked'])
        self.s.guard = ''  # отказ уже не от защиты: непроверенный адрес убираем
        with mock.patch.object(mirror, 'is_public', return_value=True):
            self.assertEqual(self.run_mirror()['files'], {})
        (self.dir / 'mirrors.json').write_text(json.dumps(opened)); self.s.closed = False
        good = self.run_mirror()
        self.assertEqual({s: c['gitflic'] for s, c in good['files'].items()}, first['unchecked'])
        self.s.github['app-3.apk'] = b'three'; self.app('app-3.apk')
        bad = self.run_mirror('wrong')
        self.assertIn('ключ не подошёл', bad['problems']['gitflic'][0]); self.assertEqual(list(bad['files']), [sha(b'zip')])
        (self.dir / 'files.txt').write_text(f"../evil {sha(b'one')} {self.base}/gh/app-1.apk\n0123456789abcdef/x.apk {'0' * 64} {self.base}/gh/app-1.apk\n")
        done = self.sync()
        self.assertEqual(done.returncode, 1); self.assertIn('Странное имя', done.stderr)
        self.assertFalse((self.dir / 'evil').exists()); self.assertFalse((self.s.folder / '0123456789abcdef').exists())


if __name__ == '__main__':
    unittest.main()
