"""Копии на GitFlic и сервере: поддельный GitFlic и настоящий sync.sh на папке с диска. Нужен curl."""
import hashlib, http.server, json, os, re, shutil, subprocess, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

import mirror

HERE = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()


class Places(http.server.BaseHTTPRequestHandler):
    """/gh/… как GitHub, /project/… как GitFlic, /srv/… как папка сервера."""
    def log_message(self, *a): pass

    def answer(self, body, code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header('Content-Length', str(len(body))); self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_GET(self):
        s, path = self.server, self.path
        if path.startswith('/gh/') and path[4:] in s.github:
            return self.answer(s.github[path[4:]])
        if path.startswith('/project/me/files/release/r1/'):
            return self.answer(next((f['data'] for f in s.files if f['uuid'] == path.split('/')[6]), b''), 200 if not s.closed else 403)
        if path.startswith('/srv/') and (s.folder / path[5:]).is_file():
            return self.answer((s.folder / path[5:]).read_bytes())
        if path == '/project/me/files/release' and self.headers['Authorization'] == 'token secret':
            return self.answer({'_embedded': {'releaseTagModelList': [s.release()] if s.made else []}, 'page': {}})
        if path in s.packages:
            return self.answer(s.packages[path])
        if path == '/project/me/files/tag':
            return self.answer({'_embedded': {'tagList': [{'name': t} for t in s.tags]}})
        if path == '/project/me/files/branch/default' and not s.empty:
            return self.answer({'name': 'master', 'lastCommit': {'hash': 'c1'}})
        self.answer({}, 404)
    do_HEAD = do_GET

    def do_POST(self):
        s, body = self.server, self.rfile.read(int(self.headers['Content-Length']))
        if self.headers['Authorization'] != 'token secret':
            return self.answer({}, 403)
        if self.path.endswith('/tag/create'):
            s.tags.append(json.loads(body)['tagName'])
            return self.answer({})
        if not self.path.endswith('/file') and json.loads(body)['tagName'] not in s.tags:
            return self.answer({}, 404)
        if self.path.endswith('/file'):
            head, data = body.split(b'\r\n\r\n', 1)
            data = data.rsplit(b'\r\n--', 1)[0]
            if b'.exe"' in head:
                return self.answer({'type': 'HttpMediaTypeNotSupportedException'}, 415)
            s.files.append({'uuid': f'u{len(s.files)}-{sha(data)[:4]}', 'name': re.search(rb'filename="([^"]+)"', head)[1].decode(), 'data': data})
        s.made = True
        self.answer(s.release())

    def do_PUT(self):
        self.server.packages[self.path] = self.rfile.read(int(self.headers['Content-Length']))
        self.answer({}, 201)

    def do_DELETE(self):
        gone = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.files = [f for f in self.server.files if f['uuid'] not in gone]
        self.answer(b'')


class Mirror(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.dir)
        self.s = s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Places)
        self.base = f'http://127.0.0.1:{s.server_port}'
        s.github, s.files, s.made, s.closed, s.packages, s.tags, s.empty, s.folder = {'app-1.apk': b'one', 'site.zip': b'zip', 'free.apk': b'free'}, [], False, False, {}, [], False, self.dir / 'www'
        s.release = lambda: {'id': 'r1', 'title': mirror.RELEASE, 'attachmentFiles': [{'name': f['name'], 'uuid': f['uuid'], 'link': 'https://api.example/closed', 'hashSha256': sha(f['data'])} for f in s.files]}
        s.folder.mkdir()
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        (self.dir / 'site.json').write_text(json.dumps({'files': [{'id': 'arhiv', 'name': 'Архив', 'version': '1', 'file': 'site.zip', 'size': 3, 'sha256': sha(b'zip'), 'url': f'{self.base}/gh/site.zip'}]}))
        self.app('app-1.apk')

    def app(self, name):
        data = self.s.github[name]
        package = lambda n, d: {'sha256': sha(d), 'size': len(d), 'urls': [f'{self.base}/gh/{n}']}
        (self.dir / 'apps.json').write_text(json.dumps({'store': {'gitflic': 'me/files', 'server': f'{self.base}/srv'}, 'apps': [{'id': 'a', 'mirror': True}, {'id': 'b'}]}))
        (self.dir / 'catalog.json').write_text(json.dumps({'apps': [{'id': 'a', 'icon': 'icons/a.png', 'packages': [package(name, data)]}, {'id': 'b', 'packages': [package('free.apk', b'free')]}]}))

    def run_mirror(self, token='secret'):
        with mock.patch.object(mirror, 'HERE', self.dir), mock.patch.object(mirror, 'API', self.base), mock.patch.object(mirror, 'SITE', self.base), mock.patch.object(mirror, 'REGISTRY', self.base + '/reg'), mock.patch.dict(os.environ, GITFLIC_TOKEN=token), mock.patch('builtins.print'):
            mirror.main()
        return json.loads((self.dir / 'mirrors.json').read_text())

    def sync(self):
        # Настоящий скрипт, только с http вместо https: сервер проверки без сертификата.
        script = self.dir / 'sync.sh'
        script.write_text((HERE / 'server/sync.sh').read_text().replace("--proto '=https' ", ''))
        for n in ('files.txt', 'catalog.json', 'links.json'):
            self.s.github[n] = (self.dir / n).read_bytes()
        self.s.github |= {'server/get.html': b'page', 'server/tv.html': b'tv', 'icons/a.png': b'icon'}
        return subprocess.run(['sh', str(script), str(self.s.folder), f'{self.base}/gh'], capture_output=True, text=True)

    def test_three_places(self):
        first = self.run_mirror()
        self.assertEqual({s: list(c) for s, c in first['files'].items()}, {sha(b'one'): ['gitflic'], sha(b'zip'): ['gitflic']})  # программу без разрешения не копируем
        self.assertIn('server', first['problems'])
        done = self.sync(); self.assertEqual((done.returncode, done.stderr), (0, ''))
        www = self.s.folder
        self.assertEqual(sorted(str(p.relative_to(www)) for p in www.rglob('*') if p.is_file()),
                         sorted([f"{sha(b'one')[:16]}/app-1.apk", f"{sha(b'zip')[:16]}/site.zip", 'catalog.json', 'get/index.html', 'get/links.json', 'tv/index.html', 'icons/a.png']))
        second = self.run_mirror()
        self.assertEqual(second['problems'], {}); self.assertEqual(len(self.s.files), 2)
        self.assertEqual(second['files'][sha(b'one')]['server'], f"{self.base}/srv/{sha(b'one')[:16]}/app-1.apk")
        self.assertEqual(len(json.loads((self.dir / 'links.json').read_text())['arhiv']['urls']), 3)
        # новая версия вытесняет старую; с GitHub она серверу не досталась, взял с GitFlic
        self.s.github['app-2.apk'] = b'two!'; self.app('app-2.apk'); self.run_mirror()
        self.assertEqual(sorted(f['name'] for f in self.s.files), ['app-2.apk', 'site.zip'])
        del self.s.github['app-2.apk']
        old = www / sha(b'one')[:16]
        self.assertEqual(self.sync().returncode, 0); self.assertTrue(old.exists())  # три дня ещё лежит
        os.utime(old, (0, 0)); self.sync(); self.assertFalse(old.exists())
        self.assertEqual((www / sha(b'two!')[:16] / 'app-2.apk').read_bytes(), b'two!')

    def test_exe_goes_to_packages(self):
        self.s.github['setup.exe'] = b'exe'; self.app('setup.exe')
        first = self.run_mirror()
        self.assertEqual(first['files'][sha(b'exe')]['gitflic'], f"{self.base}/reg/project/me/files/package/-/generic/store/{sha(b'exe')[:16]}/setup.exe")
        self.s.packages = dict.fromkeys(self.s.packages, b'again')  # второй раз не выгружает и не качает
        self.assertEqual(self.run_mirror()['files'], first['files'])

    def test_bad_days(self):
        self.s.empty = True
        self.assertIn('пустой', self.run_mirror()['problems']['gitflic'][0])
        self.s.empty = False
        self.s.closed = True  # копия есть, но без входа не скачивается: в каталог её не берём
        self.assertEqual(self.run_mirror()['files'], {})
        self.s.closed = False
        good = self.run_mirror()
        bad = self.run_mirror('wrong')
        self.assertIn('нет такого проекта', bad['problems']['gitflic'][0])
        self.assertEqual(bad['files'], good['files'])  # GitFlic не пустил: прежние адреса остаются
        (self.dir / 'files.txt').write_text(f"../evil {sha(b'one')} {self.base}/gh/app-1.apk\n0123456789abcdef/x.apk {'0' * 64} {self.base}/gh/app-1.apk\n")
        done = self.sync()
        self.assertEqual(done.returncode, 1); self.assertIn('Странное имя', done.stderr)
        self.assertFalse((self.dir / 'evil').exists()); self.assertFalse((self.s.folder / '0123456789abcdef').exists())


if __name__ == '__main__':
    unittest.main()
