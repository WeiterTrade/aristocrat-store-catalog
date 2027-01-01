#!/usr/bin/env python3
"""Раскладывает файлы по запасным местам: GitFlic и сервер. Запускается после update.py.

GitFlic: файлы кладём сами, в один релиз проекта store.gitflic. Ключ в секрете GITFLIC_TOKEN.
Сервер: он забирает файлы сам скриптом server/sync.sh по списку files.txt, ключа к нему здесь нет. Мы только проверяем, что файл уже там.
В mirrors.json попадают лишь копии, которые действительно скачиваются без входа и совпадают с оригиналом.
"""
import hashlib, json, os, re, subprocess, tempfile, urllib.error, urllib.parse, urllib.request
from pathlib import Path

from update import get

HERE = Path(__file__).resolve().parent
API = 'https://api.gitflic.ru'
SITE = 'https://gitflic.ru'
RELEASE = 'Файлы магазина'
TAG = 'files'
SAFE = r'[0-9A-Za-z_.+-]+'


def digest_of(response, out=None):
    digest = hashlib.sha256()
    while block := response.read(1 << 20):
        digest.update(block)
        if out:
            out.write(block)
    return digest.hexdigest()


class Refused(OSError):
    def __init__(self, text, code):
        super().__init__(text)
        self.code = code


class GitFlic:
    def __init__(self, project, token):
        if not re.fullmatch(r'[\w.-]+/[\w.-]+', project):
            raise ValueError('проект пишется так: имя/название')
        self.name = project
        self.project, self.token = f'{API}/project/{project}', token
        self.base = f'{self.project}/release'

    def call(self, method, path='', body=None, step=None):
        request = urllib.request.Request(path if path.startswith(API) else self.base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                         headers={'Authorization': f'token {self.token}', 'Content-Type': 'application/json', 'User-Agent': 'aristocrat-store'})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                text = response.read()
        except urllib.error.HTTPError as error:
            why = {401: 'ключ не подошёл', 403: 'у ключа не хватает прав', 404: 'нет такого проекта или ключ его не видит'}.get(error.code, f'GitFlic ответил ошибкой {error.code}')
            step = step or {'GET': 'чтение релизов', 'DELETE': 'удаление старых файлов'}.get(method, 'создание релиза')
            # Имя ошибки внутри GitFlic без подробностей: журнал и mirrors.json видны всем.
            name = re.search(rb'(\w+)Exception', error.read())
            raise Refused(f"{step}: {why}{f' ({name[1].decode()})' if name else ''}", error.code) from None
        return json.loads(text) if text.strip() else {}

    def release(self):
        page = self.call('GET')
        lists = page.get('_embedded', page)
        found = next((r for group in lists.values() if isinstance(group, list) for r in group if r.get('title') == RELEASE), None)
        if found:
            return found
        self.tag()
        return self.call('POST', body={'title': RELEASE, 'description': 'Запасные копии программ магазина Aristocrat.', 'tagName': TAG, 'preRelease': False, 'attachProjectArchive': False})

    def tag(self):
        """Релиз можно сделать только на готовом теге, а тег только на ветке, где что-то есть."""
        tags = self.call('GET', f'{self.project}/tag', step='чтение тегов').get('_embedded', {}).get('tagList', [])
        if any(t.get('name') == TAG for t in tags):
            return
        try:
            branch = self.call('GET', f'{self.project}/branch/default', step='чтение ветки')
        except Refused as error:
            raise OSError('проект на GitFlic пустой, добавьте в него файл README') if error.code == 404 else error
        self.call('POST', f'{self.project}/tag/create', {'tagName': TAG, 'commitId': branch['lastCommit']['hash'], 'message': RELEASE}, 'создание тега')

    def upload(self, release, path):
        # Ключ отдаём через ввод, чтобы его не было видно в списке процессов.
        done = subprocess.run(['curl', '-sS', '--fail-with-body', '-m', '900', '-K', '-', '-F', f'files=@{path}', f"{self.base}/{release['id']}/file"],
                              input=f'header = "Authorization: token {self.token}"\n', capture_output=True, text=True)
        if done.returncode:
            if 'MediaTypeNotSupported' in done.stdout:
                raise WrongKind('GitFlic не принимает файлы такого вида')
            raise OSError(f'файл не принят (curl {done.returncode})')
        return json.loads(done.stdout)

    def link(self, release, file):
        """Адрес для людей. В ответе API стоит другой, он без ключа не открывается."""
        return f"{SITE}/project/{self.name}/release/{release['id']}/{file['uuid']}/download"


class WrongKind(OSError):
    pass


class Guarded(OSError):
    """Защита GitFlic не пускает серверы GitHub. Откроется ли у людей, отсюда не узнать."""


def same_outside(url, sha):
    """Скачивает файл так же, как магазин: без ключа. Сверяет сумму."""
    try:
        with get(url) as response:
            print('имя файла:', response.headers.get('Content-Disposition'), response.headers.get('Content-Type'), urllib.parse.urlsplit(response.url)._replace(query='').geturl())
            return digest_of(response) == sha
    except urllib.error.HTTPError as error:
        # Кто именно отказал: сам GitFlic, его защита от роботов или хранилище, куда он перенаправил.
        if error.code == 403 and 'ddos-guard' in (error.headers.get('Server') or '').lower():
            raise Guarded() from None
        where = urllib.parse.urlsplit(error.url or url).hostname
        raise OSError(f"копия есть, но без входа не скачивается ({where} ответил {error.code}, {error.headers.get('Server') or 'без подписи'})") from None


def to_gitflic(service, wanted, before, refused, unchecked):
    release = service.release()
    files = {f['hashSha256'].lower(): f for f in release.get('attachmentFiles') or [] if f.get('hashSha256')}
    copies, problems = {}, []
    for sha, (name, url, _) in wanted.items():
        try:
            if sha in refused:
                continue
            if sha not in files:
                with tempfile.TemporaryDirectory() as folder:
                    path = Path(folder) / name
                    with open(path, 'wb') as out, get(url) as response:
                        if digest_of(response, out) != sha:
                            raise OSError('файл на GitHub не совпал с каталогом')
                    release = service.upload(release, path)
                files = {f['hashSha256'].lower(): f for f in release.get('attachmentFiles') or [] if f.get('hashSha256')}
            link = service.link(release, files[sha])
            if (before.get(sha) != link or name.startswith('Hranilishche.apk')) and not same_outside(link, sha):
                raise OSError('копия скачивается с ошибкой')
            copies[sha] = link
        except WrongKind:
            refused.append(sha)  # EXE, DEB и RPM в релизы GitFlic не берёт: запоминаем, чтобы не качать их каждый час
        except Guarded:
            unchecked[sha] = link
        except Exception as error:
            problems.append(f'{name}: {error}')
    # Старые версии убираем, только когда все новые на месте.
    old = [f['uuid'] for sha, f in files.items() if sha not in wanted]
    if old and not problems:
        service.call('DELETE', f"/{release['id']}/file", old)
    return copies, problems


def on_server(base, wanted):
    copies, missing = {}, []
    for sha, (name, url, size) in wanted.items():
        link = f"{base.rstrip('/')}/{sha[:16]}/{name}"
        try:
            request = urllib.request.Request(link, method='HEAD', headers={'User-Agent': 'aristocrat-store'})
            with urllib.request.urlopen(request, timeout=20) as response:
                ready = response.status == 200 and int(response.headers.get('Content-Length') or 0) == size
        except Exception:
            ready = False
        if ready:
            copies[sha] = link
        else:
            missing.append(f'{name}: сервер его ещё не забрал')
    return copies, missing


def main():
    read = lambda n, default: json.loads((HERE / n).read_text('utf8')) if (HERE / n).exists() else default
    source, catalog, old = read('apps.json', {}), read('catalog.json', {}), read('mirrors.json', {'files': {}, 'problems': {}})
    allowed = {a['id'] for a in source['apps'] if a.get('mirror')}
    store, wanted = source['store'], {}
    for app in catalog.get('apps', []):
        for p in app['packages'] if app['id'] in allowed else []:
            name = p['urls'][0].rsplit('/', 1)[-1]
            if re.fullmatch(SAFE, name):
                wanted[p['sha256']] = (name, p['urls'][0], p['size'])
    site = read('site.json', {'files': []})['files']
    for f in site:
        wanted[f['sha256']] = (f['file'], f['url'], f['size'])
    places, problems, unchecked = {}, {}, {}
    refused = [s for s in old.get('refused', []) if s in wanted]
    if store.get('gitflic'):
        before = {sha: c['gitflic'] for sha, c in old['files'].items() if c.get('gitflic')}
        try:
            if not os.environ.get('GITFLIC_TOKEN'):
                raise ValueError('нет секрета GITFLIC_TOKEN')
            places['gitflic'], problems['gitflic'] = to_gitflic(GitFlic(store['gitflic'], os.environ['GITFLIC_TOKEN'].strip()), wanted, before, refused, unchecked)
        except Exception as error:
            # GitFlic не ответил: прежние копии, скорее всего, на месте.
            places['gitflic'], problems['gitflic'] = {s: u for s, u in before.items() if s in wanted}, [str(error)]
    if store.get('server'):
        places['server'], problems['server'] = on_server(store['server'], wanted)
    files = {sha: {k: place[sha] for k, place in places.items() if sha in place} for sha in wanted}
    result = {'files': {s: c for s, c in files.items() if c}, 'problems': {k: v for k, v in problems.items() if v}, 'refused': refused, 'unchecked': unchecked}
    for kind, lines in result['problems'].items():
        for line in lines:
            print(f'::warning::{kind}: {line}')
    (HERE / 'mirrors.json').write_text(json.dumps(result, ensure_ascii=False, indent=1) + '\n', 'utf8')
    # Список для сервера: куда положить, сумма и адреса, откуда взять.
    lines = [' '.join([f'{sha[:16]}/{name}', sha, url, *filter(None, [places.get('gitflic', {}).get(sha)])]) for sha, (name, url, _) in wanted.items()]
    (HERE / 'files.txt').write_text('\n'.join(sorted(lines)) + '\n', 'utf8')
    # Для страницы server/get.html, которая открывает общую ссылку с сайта.
    links = {f['id']: {'name': f['name'], 'version': f['version'], 'file': f['file'], 'size': f['size'],
                       'urls': [f['url'], *[files[f['sha256']][k] for k in ('gitflic', 'server') if k in files[f['sha256']]]]} for f in site}
    (HERE / 'links.json').write_text(json.dumps(links, ensure_ascii=False, indent=1) + '\n', 'utf8')


if __name__ == '__main__':
    main()
