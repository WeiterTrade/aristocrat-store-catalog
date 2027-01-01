#!/usr/bin/env python3
"""Раскладывает файлы по запасным местам: GitFlic и сервер. Запускается после update.py.

GitFlic: файлы кладём сами, в ветку store проекта store.gitflic. Ключ в секрете GITFLIC_TOKEN.
Сервер: Библиотека на нём забирает файлы сама по списку files.txt, ключа к нему здесь нет. Мы только проверяем, что файл уже там.
В mirrors.json попадают копии, которые скачиваются без входа и совпадают с оригиналом.
Если защита GitFlic не пустила проверку, хватает того, что git принял файл и проект открыт всем: такая копия отмечена в unchecked и проверяется снова при каждом запуске. Магазин всё равно сверяет сумму сам.
"""
import hashlib, json, os, re, subprocess, tempfile, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

from names import nice_name
from update import get

HERE = Path(__file__).resolve().parent
SITE, API = 'https://gitflic.ru', 'https://api.gitflic.ru'
COMMIT = 100 << 20  # больше в один коммит GitFlic не принимает, а файл занимает ровно один (gitflic.ru/price)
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
        return self.link(path.name, self.tip)

    def link(self, name, commit):
        return f'{SITE}/project/{self.project}/blob/raw?' + urllib.parse.urlencode({'file': name, 'commit': commit})

    def rewrite(self):
        """Те же файлы одним коммитом без истории, пока в стороне, в ветке store-clean."""
        made = self.git('commit-tree', self.git('write-tree', '--missing-ok'), '-m', 'Текущие версии')
        self.git('push', '-q', '--force', 'origin', f'{made}:refs/heads/{BRANCH}-clean', step='очистка')
        return made

    def forget(self):
        self.git('push', '-q', 'origin', f':refs/heads/{BRANCH}-clean', step='очистка')

    def replace(self, commit):
        self.git('push', '-q', '--force', 'origin', f'{commit}:refs/heads/{BRANCH}', step='очистка')
        self.tip = commit
        self.forget()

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


def gitflic_api(token, method, path, body=None):
    request = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={'Authorization': f'token {token}', 'Content-Type': 'application/json', 'User-Agent': 'aristocrat-store'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def in_bytes(text):
    """«204,9MB» в байты."""
    number, unit = re.fullmatch(r'([\d.,]+)\s*([KMGT]?)i?B?', text.strip(), re.I).groups()
    return int(float(number.replace(',', '.')) * 1024 ** ' KMGT'.index(unit.upper() or ' '))


def space_used(project, token, stored):
    """Сколько занято в проекте. Если GitFlic не ответил, считаем по своему списку."""
    try:
        uuid = gitflic_api(token, 'GET', f'/project/{project}')['id']
        return in_bytes(gitflic_api(token, 'GET', f'/project/{uuid}/project-size')['readableFilledSpace'])
    except Exception:
        return sum(f['size'] for f in stored.values() if f['project'] == project)


def next_project(first, current, token):
    """Заводит следующий открытый проект: store-files, store-files-2, store-files-3."""
    owner, name = first.split('/')
    number = int(current.removeprefix(f'{first}-')) + 1 if current != first else 2
    fresh = f'{name}-{number}'
    for kind in ('USER', 'TEAM', 'COMPANY'):
        try:
            gitflic_api(token, 'POST', '/project', {'title': fresh, 'alias': fresh, 'isPrivate': False, 'ownerAlias': owner, 'ownerAliasType': kind, 'language': '', 'description': 'Файлы магазина'})
            return f'{owner}/{fresh}'
        except urllib.error.HTTPError as error:
            code = error.code
    raise OSError(f'место кончилось, а новый проект GitFlic создать не дал ({code}). Создайте открытый проект {fresh} и впишите его в настройках')


def on_github(url):
    try:
        with get(url) as response:
            return response.status == 200
    except OSError:
        return False


class Shelf:
    """Место на GitFlic: что и в каком проекте лежит, когда чистить и когда переходить в следующий проект.

    Старые версии остаются в истории git и занимают место. Когда занято три четверти, история стирается: остаются текущие файлы.
    Если и после этого новый файл не помещается, заводим следующий проект. Прежний не трогаем, ссылки на него работают.
    """
    def __init__(self, first, token, limit, old, wanted, folder):
        self.first, self.token, self.limit, self.wanted, self.folder = first, token, limit, wanted, folder
        state = old.get('gitflic', {})
        fits = re.fullmatch(re.escape(first) + r'(-\d+)?', state.get('project', ''))
        self.project = state['project'] if fits else first
        self.used, self.cleaned, self.waits = state.get('used', 0) if fits else 0, state.get('cleaned', ''), bool(state.get('waits'))
        # Всё, что лежит в ветках, вместе с прежними версиями.
        self.stored = dict(old.get('stored', {}))
        for sha, link in [*((s, c.get('gitflic')) for s, c in old.get('files', {}).items()), *old.get('unchecked', {}).items()]:
            if link and '/blob/raw?' in link and sha in wanted:
                self.stored.setdefault(sha, {'name': wanted[sha][0], 'url': wanted[sha][1], 'size': wanted[sha][2], 'project': '/'.join(link.split('/')[4:6])})
        self.service = None

    def state(self):
        made = {'project': self.project, 'used': self.used, 'limit': self.limit}
        return made | ({'cleaned': self.cleaned} if self.cleaned else {}) | ({'waits': True} if self.waits else {})

    def open(self):
        if not self.service:
            folder = Path(self.folder) / self.project.replace('/', '-')
            folder.mkdir(exist_ok=True)
            self.service = GitFlic(self.project, self.token, folder)
            self.used = space_used(self.project, self.token, self.stored)
        return self.service

    def outdated(self):
        return {s: f for s, f in self.stored.items() if f['project'] == self.project and s not in self.wanted}

    def add(self, sha, path, copies):
        size = path.stat().st_size
        self.open()
        if self.used + size > self.limit * .97:
            self.clean(copies)
        if self.used + size > self.limit * .97:
            self.project, self.service, self.cleaned, self.waits = next_project(self.first, self.project, self.token), None, '', False
            self.open()
        link = self.service.add(path)
        self.used += size
        self.stored[sha] = {'name': path.name, 'url': self.wanted[sha][1], 'size': size, 'project': self.project}
        return link

    def tidy(self, copies, unchecked):
        """Раз за запуск, когда файлы уже на месте. Возвращает, что помешало."""
        if self.service:
            self.service.keep({name for name, _, _ in self.wanted.values()})
        full = self.used > self.limit * .75 and self.outdated()
        if self.waits or (self.service and full):
            self.waits = True
            if not unchecked:
                self.open()
                return self.clean(copies)

    def clean(self, copies):
        """Стирает прежние версии. Сначала убеждается, что они есть на GitHub, а текущие скачиваются из новой ветки."""
        old, today = self.outdated(), datetime.now(timezone.utc).date()
        if not old:
            self.waits = False
            return None
        # Место освобождается не сразу, поэтому чаще раза в неделю не повторяем.
        if self.cleaned and (today - date.fromisoformat(self.cleaned)).days < 7:
            return None
        self.waits = True
        mine = {s: f['name'] for s, f in self.stored.items() if f['project'] == self.project and s in self.wanted}
        if not all(copies.get(s) for s in mine):
            return None  # не все текущие копии проверены
        lost = [f['name'] for f in old.values() if not on_github(f['url'])]
        if lost:
            return f'очистка отложена: прежней версии {lost[0]} нет на GitHub'
        service = self.open()
        service.keep({name for name, _, _ in self.wanted.values()})
        fresh = service.rewrite()
        links = {s: service.link(name, fresh) for s, name in mine.items()}
        try:
            if not all(same_outside(link, s) for s, link in links.items()):
                raise OSError('копия скачивается с ошибкой')
        except Guarded:
            service.forget()
            return None  # защита не пустила, попробуем через час
        except OSError as error:
            service.forget()
            return f'очистка отложена: {error}'
        service.replace(fresh)
        copies.update(links)
        for s in old:
            del self.stored[s]
        self.cleaned, self.waits = today.isoformat(), False
        self.used = space_used(self.project, self.token, self.stored)
        return None


def to_gitflic(project, token, wanted, old, keep, limit):
    """keep: чужие программы, их прежние копии из релизов не перекладываем."""
    waiting = old.get('unchecked', {})
    before = {sha: c['gitflic'] for sha, c in old['files'].items() if c.get('gitflic') and sha not in waiting}
    copies, unchecked, problems, big = {}, {}, [], []
    with tempfile.TemporaryDirectory() as folder:
        shelf = Shelf(project, token, limit, old, wanted, folder)
        todo = []
        for sha in wanted:
            link = before.get(sha) or waiting.get(sha)
            if link and '/release/' in link and sha not in keep:
                link = None  # прежний адрес из релиза, там имя из случайных букв
            todo.append((sha, link))
        # Сначала то, что уже лежит: при очистке у этих файлов меняются адреса.
        for sha, link in sorted(todo, key=lambda x: not x[1]):
            name, url, size = wanted[sha]
            try:
                if not link and size > COMMIT:
                    big.append(f'{name}: больше 100 МБ, GitFlic такие не принимает')
                    continue
                if not link:
                    path = Path(folder) / name
                    with open(path, 'wb') as out, get(url) as response:
                        if digest_of(response, out) != sha:
                            raise OSError('файл на GitHub не совпал с каталогом')
                    try:
                        link = shelf.add(sha, path, copies)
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
                    copies[sha] = copies.get(sha) or before[sha]
        if not problems:
            try:
                late = shelf.tidy(copies, unchecked)
            except Exception as error:
                late = f'очистка не удалась: {error}'
            if late:
                problems.append(late)
        for p in {'/'.join(link.split('/')[4:6]) for link in unchecked.values()}:
            if is_public(p):
                copies |= {s: link for s, link in unchecked.items() if f'/project/{p}/' in link}
    shelf.used = shelf.used or space_used(shelf.project, token, shelf.stored)
    return copies, unchecked, problems + big, shelf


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
    if (store.get('app') or {}).get('mirror'):
        allowed.add(store['app']['id'])
    for app in [*catalog.get('apps', []), *filter(None, [catalog.get('store', {}).get('app')])]:
        for p in app['packages'] if app['id'] in allowed else []:
            wanted[p['sha256']] = (nice_name(app, p), p['urls'][0], p['size'])
            if app.get('foreign'):
                foreign.add(p['sha256'])
    site = read('site.json', {'files': []})['files']
    for f in site:
        wanted[f['sha256']] = (f['file'], f['url'], f['size'])
    places, problems, unchecked = {}, {}, {}
    shelf = {k: old[k] for k in ('gitflic', 'stored') if k in old}
    if store.get('gitflic'):
        try:
            if not os.environ.get('GITFLIC_TOKEN'):
                raise ValueError('нет секрета GITFLIC_TOKEN')
            places['gitflic'], unchecked, problems['gitflic'], used = to_gitflic(store['gitflic'], os.environ['GITFLIC_TOKEN'].strip(), wanted, old, foreign, int((store.get('gitflicLimit') or 4) * 1024 ** 3))
            shelf = {'gitflic': used.state(), 'stored': used.stored}
        except Exception as error:
            # GitFlic не ответил: прежние копии, скорее всего, на месте.
            kept = {s: c['gitflic'] for s, c in old['files'].items() if c.get('gitflic') and s in wanted}
            places['gitflic'], problems['gitflic'] = kept, [str(error)]
            unchecked = {s: u for s, u in old.get('unchecked', {}).items() if s in wanted}
    if store.get('server'):
        places['server'], problems['server'] = on_server(store['server'], wanted)
    files = {sha: {k: place[sha] for k, place in places.items() if sha in place} for sha in wanted}
    result = {'files': {s: c for s, c in files.items() if c}, 'problems': {k: v for k, v in problems.items() if v}, 'unchecked': unchecked, **shelf}
    for kind, lines in result['problems'].items():
        for line in lines:
            print(f'::warning::{kind}: {line}')
    (HERE / 'mirrors.json').write_text(json.dumps(result, ensure_ascii=False, indent=1) + '\n', 'utf8')
    # Список для сервера: куда положить, сумма и адреса, откуда взять.
    lines = [' '.join([f'{sha[:16]}/{name}', sha, url, *filter(None, [places.get('gitflic', {}).get(sha)])]) for sha, (name, url, _) in wanted.items()]
    (HERE / 'files.txt').write_text('\n'.join(sorted(lines)) + '\n', 'utf8')
    # Для страницы get/index.html, которая открывает общую ссылку с сайта.
    links = {f['id']: {'name': f"{f['name']}, {f['label']}" if f.get('label') else f['name'], 'version': f['version'], 'file': f['file'], 'size': f['size'],
                       'urls': [f['url'], *[files[f['sha256']][k] for k in ('gitflic', 'server') if k in files[f['sha256']]]]} for f in site}
    (HERE / 'links.json').write_text(json.dumps(links, ensure_ascii=False, indent=1) + '\n', 'utf8')


if __name__ == '__main__':
    main()
