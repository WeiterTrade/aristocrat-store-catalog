#!/usr/bin/env python3
"""Раскладывает файлы по запасным местам: GitFlic и сервер. Запускается после update.py.

GitFlic: файлы кладём сами, в ветку store проекта store.gitflic. Ключ в секрете GITFLIC_TOKEN.
Сервер: он забирает файлы сам скриптом server/sync.sh по списку files.txt, ключа к нему здесь нет. Мы только проверяем, что файл уже там.
В mirrors.json попадают копии, которые скачиваются без входа и совпадают с оригиналом.
Если защита GitFlic не пустила проверку, хватает того, что git принял файл и проект открыт всем: такая копия отмечена в unchecked и проверяется снова при каждом запуске. Магазин всё равно сверяет сумму сам.
"""
import hashlib, json, os, re, subprocess, tempfile, urllib.error, urllib.parse, urllib.request
from pathlib import Path

from names import nice_name
from update import get

HERE = Path(__file__).resolve().parent
SITE = 'https://gitflic.ru'
BRANCH = 'store'


def digest_of(response, out=None):
    digest = hashlib.sha256()
    while block := response.read(1 << 20):
        digest.update(block)
        if out:
            out.write(block)
    return digest.hexdigest()


class Guarded(OSError):
    """Защита GitFlic не пускает серверы GitHub. Откроется ли у людей, отсюда не узнать."""


class GitFlic:
    """Ветка store обычного git-проекта. Файл из неё скачивается под своим именем, а в релизах GitFlic имя теряется и нельзя EXE, DEB и RPM.

    Адрес привязан к коммиту, в котором файл добавлен, поэтому старые ссылки живут дальше. В саму ветку скачивать всё не нужно: берём только список.
    """
    def __init__(self, project, token, folder):
        if not re.fullmatch(r'[\w.-]+/[\w.-]+', project):
            raise ValueError('проект пишется так: имя/название')
        self.project, self.folder = project, folder
        self.env = {**os.environ, 'GITFLIC_TOKEN': token, 'GITFLIC_USER': project.split('/')[0], 'GIT_TERMINAL_PROMPT': '0',
                    'GIT_AUTHOR_NAME': 'Aristocrat Store', 'GIT_AUTHOR_EMAIL': 'store@localhost', 'GIT_COMMITTER_NAME': 'Aristocrat Store', 'GIT_COMMITTER_EMAIL': 'store@localhost'}
        self.git('init', '-q')
        # Ключ git спрашивает у этой команды, поэтому в адрес и в журнал он не попадает.
        self.git('config', 'credential.helper', '!f() { echo "username=$GITFLIC_USER"; echo "password=$GITFLIC_TOKEN"; }; f')
        self.git('remote', 'add', 'origin', f'{SITE}/project/{project}.git')
        self.tip = None
        if self.git('ls-remote', 'origin', f'refs/heads/{BRANCH}', step='вход'):
            self.git('fetch', '-q', '--depth=1', '--filter=blob:none', 'origin', BRANCH, step='чтение')
            self.tip = self.git('rev-parse', 'FETCH_HEAD')
            self.git('read-tree', self.tip)

    def git(self, *args, step=None):
        done = subprocess.run(['git', *args], cwd=self.folder, env=self.env, capture_output=True, text=True, timeout=1200)
        if done.returncode:
            text = done.stderr.lower()
            why = next((w for k, w in (('authentication', 'ключ не подошёл'), ('403', 'у ключа не хватает прав'), ('not found', 'нет такого проекта'), ('413', 'файл слишком большой'), ('too large', 'файл слишком большой'), ('exceed', 'файл слишком большой или кончилось место')) if k in text), f'ошибка git {done.returncode}')
            raise OSError(f'{step or args[0]}: {why}')
        return done.stdout.strip()

    def commit(self, text):
        tree = self.git('write-tree', '--missing-ok')
        made = self.git('commit-tree', tree, *(['-p', self.tip] if self.tip else []), '-m', text)
        try:
            self.git('push', '-q', 'origin', f'{made}:refs/heads/{BRANCH}', step='отправка')
        except OSError:
            self.git('read-tree', self.tip or '--empty')
            raise
        self.tip = made

    def add(self, path):
        blob = self.git('hash-object', '-w', str(path))
        self.git('update-index', '--add', '--cacheinfo', f'100644,{blob},{path.name}')
        self.commit(path.name)
        return f'{SITE}/project/{self.project}/blob/raw?' + urllib.parse.urlencode({'file': path.name, 'commit': self.tip})

    def keep(self, names):
        """Убирает из ветки старые версии."""
        old = [n for n in self.git('ls-files').splitlines() if n not in names]
        if old:
            self.git('update-index', '--force-remove', '--', *old)
            self.commit('Убраны старые версии')


def is_public(project):
    """Видна ли ветка без ключа. Адреса git защита сайта не закрывает."""
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0'}
    try:
        done = subprocess.run(['git', '-c', 'credential.helper=', 'ls-remote', f'{SITE}/project/{project}.git', f'refs/heads/{BRANCH}'], env=env, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


def same_outside(url, sha):
    """Скачивает файл так же, как магазин: без ключа. Сверяет сумму."""
    try:
        with get(url) as response:
            return digest_of(response) == sha
    except urllib.error.HTTPError as error:
        if error.code == 403 and 'ddos-guard' in (error.headers.get('Server') or '').lower():
            raise Guarded() from None
        raise OSError(f'копия есть, но без входа не скачивается ({error.code})') from None


def to_gitflic(project, token, wanted, before, waiting, keep):
    """before: проверенные адреса, waiting: выложенные, но ещё не проверенные, keep: копии, которые не перекладываем."""
    copies, unchecked, problems = {}, {}, []
    with tempfile.TemporaryDirectory() as folder:
        service = None
        for sha, (name, url, _) in wanted.items():
            try:
                link = before.get(sha) or waiting.get(sha)
                if link and '/release/' in link and sha not in keep:
                    link = None  # прежний адрес из релиза, там имя из случайных букв
                if not link:
                    service = service or GitFlic(project, token, folder)
                    path = Path(folder) / name
                    with open(path, 'wb') as out, get(url) as response:
                        if digest_of(response, out) != sha:
                            raise OSError('файл на GitHub не совпал с каталогом')
                    try:
                        link = service.add(path)
                    finally:
                        path.unlink()
                if before.get(sha) != link and not same_outside(link, sha):
                    raise OSError('копия скачивается с ошибкой')
                copies[sha] = link
            except Guarded:
                unchecked[sha] = link
            except Exception as error:
                problems.append(f'{name}: {error}')
                if sha in before:
                    copies[sha] = before[sha]
        if unchecked and is_public(project):
            copies |= unchecked
        if service and not problems:
            service.keep({name for name, _, _ in wanted.values()})
    return copies, unchecked, problems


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
    store, wanted, foreign = source['store'], {}, set()
    for app in catalog.get('apps', []):
        for p in app['packages'] if app['id'] in allowed else []:
            wanted[p['sha256']] = (nice_name(app, p), p['urls'][0], p['size'])
            if app.get('foreign'):
                foreign.add(p['sha256'])
    site = read('site.json', {'files': []})['files']
    for f in site:
        wanted[f['sha256']] = (f['file'], f['url'], f['size'])
    places, problems, unchecked = {}, {}, {}
    if store.get('gitflic'):
        before = {sha: c['gitflic'] for sha, c in old['files'].items() if c.get('gitflic') and sha not in old.get('unchecked', {})}
        try:
            if not os.environ.get('GITFLIC_TOKEN'):
                raise ValueError('нет секрета GITFLIC_TOKEN')
            places['gitflic'], unchecked, problems['gitflic'] = to_gitflic(store['gitflic'], os.environ['GITFLIC_TOKEN'].strip(), wanted, before, old.get('unchecked', {}), foreign)
        except Exception as error:
            # GitFlic не ответил: прежние копии, скорее всего, на месте.
            kept = {s: c['gitflic'] for s, c in old['files'].items() if c.get('gitflic') and s in wanted}
            places['gitflic'], problems['gitflic'] = kept, [str(error)]
            unchecked = {s: u for s, u in old.get('unchecked', {}).items() if s in wanted}
    if store.get('server'):
        places['server'], problems['server'] = on_server(store['server'], wanted)
    files = {sha: {k: place[sha] for k, place in places.items() if sha in place} for sha in wanted}
    result = {'files': {s: c for s, c in files.items() if c}, 'problems': {k: v for k, v in problems.items() if v}, 'unchecked': unchecked}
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
