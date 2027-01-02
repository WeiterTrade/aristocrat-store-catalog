#!/usr/bin/env python3
"""Принимает файл, выгруженный со страницы управления. Запускает GitHub Actions на ветке upload/<номер>.

Браузер не может положить файл прямо в релиз, поэтому страница кладёт его частями в эту временную ветку.
Здесь части собираются, проверяются, из файла читаются название, версия и иконка, сам файл уходит в релиз,
программа попадает в apps.json (а файл для сайта в site.json), ветка удаляется. Если что-то не так, в ветке остаётся upload/result.json с причиной.
"""
import hashlib, json, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

import passport
from names import latin, site_name

HERE = Path(__file__).resolve().parent
REPO, TOKEN = os.environ.get('GITHUB_REPOSITORY', ''), os.environ.get('GITHUB_TOKEN', '')


class Refused(Exception):
    """Причина, которую увидит человек."""


def git(*args, cwd=None):
    return subprocess.run(['git', *args], cwd=cwd or HERE, check=True, capture_output=True, text=True).stdout.strip()


def github(method, url, body=None, kind='application/json'):
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method, headers={
        'Authorization': f'Bearer {TOKEN}', 'Accept': 'application/vnd.github+json', 'Content-Type': kind, 'User-Agent': 'aristocrat-store'})
    with urllib.request.urlopen(request, timeout=600) as response:
        text = response.read()
    return json.loads(text) if text else {}


def assemble(folder, target):
    """Складывает части в один файл и сверяет сумму, посчитанную в браузере."""
    meta = json.loads((folder / 'meta.json').read_text('utf8'))
    digest, size = hashlib.sha256(), 0
    with open(target, 'wb') as out:
        for part in sorted(folder.glob('part-*')):
            data = part.read_bytes()
            digest.update(data)
            size += len(data)
            out.write(data)
    if size != meta['size'] or digest.hexdigest() != meta['sha256']:
        raise Refused('Файл дошёл не полностью. Выгрузите его ещё раз.')
    return meta


def slug(text, taken):
    base = re.sub(r'[^a-z0-9]+', '-', latin(text).lower()).strip('-') or 'app'
    name, n = base, 2
    while name in taken:
        name, n = f'{base}-{n}', n + 1
    return name


def place(source, catalog, meta, found, icon_name):
    """Находит программу в каталоге или заводит новую. Возвращает её и шаблон имени файла для update.py."""
    apps = source['apps']
    same = {a['id'] for a in catalog.get('apps', []) for p in a.get('packages', []) if found['id'] and p.get('id') == found['id']}
    app = next((a for a in apps if a['id'] == meta.get('app')), None)
    if meta.get('app') and not app:
        raise Refused('Этой программы уже нет в каталоге.')
    if app and found['id']:
        ids = {p.get('id') for a in catalog.get('apps', []) if a['id'] == app['id'] for p in a.get('packages', []) if p['os'] == 'android'}
        if ids and found['id'] not in ids:
            raise Refused(f"Это другая программа: в файле {found['name']} ({found['id']}). Добавьте её отдельно.")
    app = app or next((a for a in apps if a['id'] in same), None)
    if not app:
        app = {'id': slug(meta.get('name') or found['name'], {a['id'] for a in apps}), 'name': meta.get('name') or found['name'],
               'author': meta.get('author', ''), 'tagline': meta.get('tagline') or found['tagline'], 'description': meta.get('description', ''),
               'repo': REPO, 'mirror': not meta.get('foreign'), 'packages': []}
        for key in ('foreign', 'play', 'countries'):
            if meta.get(key):
                app[key] = meta[key]
        apps.append(app)
    if found['icon'] and not app.get('icon'):
        app['icon'] = icon_name(app['id'])
    tail = found['abis'][0] if len(found['abis']) == 1 else 'all'
    want = {'os': found['os'], 'file': f"{app['id']}_*_{tail}.{found['format']}"}
    if app.get('repo') != REPO:
        want['repo'] = REPO
    # Выгруженный файл заменяет прежний для той же системы и архитектуры, где бы тот ни лежал.
    old = {p['from'] for a in catalog.get('apps', []) if a['id'] == app['id'] for p in a.get('packages', [])
           if p['os'] == found['os'] and p['format'] == found['format'] and (len(found['abis']) != 1 or p.get('abis') in ([], found['abis']))}
    app['packages'] = [p for p in app['packages'] if p['file'] not in old and p['file'] != want['file']] + [want]
    return app, f"{app['id']}_{re.sub(r'[^0-9A-Za-z.]+', '-', found['version'])}_{tail}.{found['format']}"


def publish(name, title, body, path):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    tag = f"{name.rsplit('.', 1)[0]}-{stamp}"
    release = github('POST', f'https://api.github.com/repos/{REPO}/releases', {
        'tag_name': tag, 'name': title, 'draft': True, 'target_commitish': 'main',
        'body': body})
    # Черновик открываем, только когда файл на месте: пустой релиз никто не увидит.
    github('POST', f"https://uploads.github.com/repos/{REPO}/releases/{release['id']}/assets?name={name}", Path(path).read_bytes(), 'application/octet-stream')
    github('PATCH', f"https://api.github.com/repos/{REPO}/releases/{release['id']}", {'draft': False, 'make_latest': 'false'})
    return tag, release['id']


def site_entry(files, meta, found):
    """Файл только для сайта. При новой версии запись и её номер остаются, поэтому общая ссылка не меняется.

    У программы для нескольких систем записей несколько: group у них общий, label свой (Android, Windows, Linux DEB).
    """
    group, label = meta.get('group'), meta.get('label')
    if group:
        if not label:
            raise Refused('Не указано, для какой системы файл.')
        entry = next((f for f in files if f.get('group') == group and f['label'] == label), None)
        if not entry:
            name = next((f['name'] for f in files if f.get('group') == group), None) or meta.get('name') or found['name'] or group
            entry = {'id': slug(f'{name}-{label}', {f['id'] for f in files}), 'name': name, 'group': group, 'label': label}
            last = max((i for i, f in enumerate(files) if f.get('group') == group), default=len(files) - 1)
            files.insert(last + 1, entry)
        return entry
    entry = next((f for f in files if f['id'] == meta.get('site')), None)
    if meta.get('site') and not entry:
        raise Refused('Этого файла уже нет в списке.')
    if not entry:
        title = meta.get('name') or found['name'] or meta['file'].rsplit('.', 1)[0]
        entry = {'id': slug(title, {f['id'] for f in files}), 'name': title}
        files.append(entry)
    return entry


def save_site(main, meta, found, path, published):
    target = main / 'site.json'
    site = json.loads(target.read_text('utf8')) if target.exists() else {'files': []}
    entry = site_entry(site['files'], meta, found)
    name = site_name(meta['file'])
    if not published:
        published.append(publish(name, f"{entry['name']} {found['version']}".strip(), 'Файл для сайта, в магазине не показан.', path))
    tag, release = published[0]
    entry.update(version=found['version'], file=name, size=meta['size'], sha256=meta['sha256'], updated=datetime.now(timezone.utc).strftime('%Y-%m-%d'),
                 url=f'https://github.com/{REPO}/releases/download/{tag}/{name}', releases=[*entry.get('releases', []), release])
    target.write_text(json.dumps(site, ensure_ascii=False, indent=2) + '\n', 'utf8')
    return entry


def save_app(main, meta, found, path, published):
    from PIL import Image
    source = json.loads((main / 'apps.json').read_text('utf8'))
    target = main / 'catalog.json'
    catalog = json.loads(target.read_text('utf8')) if target.exists() else {}
    app, name = place(source, catalog, meta, found, lambda app_id: f"icons/{app_id}-{int(time.time()):x}.png")
    if app.get('icon') and not (main / app['icon']).exists() and found['icon']:
        picture = found['icon'].copy()
        picture.thumbnail((512, 512), Image.LANCZOS)
        (main / app['icon']).parent.mkdir(exist_ok=True)
        picture.save(main / app['icon'])
    if name not in published:
        publish(name, f"{app['name']} {found['version']}", f"Разработчик: {app['author']}" if app.get('foreign') else '', path)
        published.append(name)
    # У программы без проверки обновлений новый файл всё равно должен попасть в каталог.
    for a in catalog.get('apps', []):
        if a['id'] == app['id']:
            a['packages'] = [p for p in a['packages'] if p.get('from') != app['packages'][-1]['file']]
    target.write_text(json.dumps(catalog, ensure_ascii=False, indent=1) + '\n', 'utf8')
    (main / 'apps.json').write_text(json.dumps(source, ensure_ascii=False, indent=2) + '\n', 'utf8')
    subprocess.run([sys.executable, 'update.py'], cwd=main, check=True)
    return app


STORE_ID = 'io.github.weitertrade.store'


def publish_fixed(path, kind='apk'):
    """Сам магазин по адресу, который не меняется: …/releases/download/store/Aristocrat-Store.apk. На него ведёт код Downloader."""
    fixed = f'Aristocrat-Store.{kind}'
    base = f'https://api.github.com/repos/{REPO}/releases'
    try:
        release = github('GET', f'{base}/tags/store')
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        release = github('POST', base, {'tag_name': 'store', 'name': 'Aristocrat Store: последняя версия', 'target_commitish': 'main', 'make_latest': 'false',
                                        'body': 'Адрес файла не меняется, по нему магазин ставят на телевизор.'})
    # Новый файл сначала ложится рядом: пока он идёт, прежний ещё скачивается.
    for asset in release.get('assets', []):
        if asset['name'] == 'next.apk':
            github('DELETE', f"{base}/assets/{asset['id']}")
    fresh = github('POST', f"https://uploads.github.com/repos/{REPO}/releases/{release['id']}/assets?name=next.apk", Path(path).read_bytes(), 'application/vnd.android.package-archive' if kind == 'apk' else 'application/octet-stream')
    for asset in release.get('assets', []):
        if asset['name'] == fixed:
            github('DELETE', f"{base}/assets/{asset['id']}")
    github('PATCH', f"{base}/assets/{fresh['id']}", {'name': fixed})


def save_store(main, meta, found, path, published):
    """Новая версия самого магазина: постоянный адрес для телевизора и запись, по которой магазин обновляет себя."""
    kind = found['format']
    if found['id'] != STORE_ID if kind == 'apk' else re.sub(r'[\s_]+', '-', found['name']).lower() != 'aristocrat-store':
        raise Refused(f"Это не магазин, а {found['name'] or meta['file']}. Здесь нужен файл Aristocrat Store.")
    source = json.loads((main / 'apps.json').read_text('utf8'))
    now = json.loads((main / 'catalog.json').read_text('utf8')).get('store', {}).get('app') or {}
    number = lambda p: p.get('code', 0) if kind == 'apk' else [int(n) for n in re.findall(r'\d+', p['version'])]
    newer = next((p for p in now.get('packages', []) if p['format'] == kind and number(p) > number(found)), None)
    if newer:
        raise Refused(f"Эта версия старше той, что уже выложена: {newer['version']}.")
    name = f"aristocrat-store_{re.sub(r'[^0-9A-Za-z.]+', '-', found['version'])}_all.{kind}"
    if name not in published:
        publish(name, f"Aristocrat Store {found['version']}", 'Сам магазин.', path)
        publish_fixed(path, kind)
        published.append(name)
    app = {'id': 'aristocrat-store', 'name': 'Aristocrat Store', 'author': 'Aristocrat TEAM', 'repo': REPO, 'mirror': True,
           # Файлы для других систем остаются.
           'packages': [*(p for p in (source['store'].get('app') or {}).get('packages', []) if not p['file'].endswith('.' + kind)),
                        {'os': found['os'], 'file': f'aristocrat-store_*_all.{kind}'}]}
    source['store']['app'] = app
    (main / 'apps.json').write_text(json.dumps(source, ensure_ascii=False, indent=2) + '\n', 'utf8')
    subprocess.run([sys.executable, 'update.py'], cwd=main, check=True)
    return app


def save(meta, found, path):
    """Правит main. Если его тем временем изменили, берёт свежий и повторяет."""
    published, for_site = [], meta.get('target') == 'site'
    put = {'site': save_site, 'store': save_store}.get(meta.get('target'), save_app)
    with tempfile.TemporaryDirectory() as folder:
        main = Path(folder) / 'main'
        git('fetch', '-q', '--depth=1', 'origin', 'main')
        git('worktree', 'add', '-q', '--detach', str(main), 'FETCH_HEAD')
        for attempt in range(6):
            made = put(main, meta, found, path, published)
            git('add', '-A', cwd=main)
            git('commit', '--allow-empty', '-qm', f"Выгружен файл{' для сайта' * for_site}: {made['name']} {found['version']}", cwd=main)
            try:
                git('push', '-q', 'origin', 'HEAD:main', cwd=main)
                return made
            except subprocess.CalledProcessError:
                git('fetch', '-q', '--depth=1', 'origin', 'main', cwd=main)
                git('reset', '-q', '--hard', 'FETCH_HEAD', cwd=main)
                time.sleep(attempt)
    raise Refused('Каталог сейчас меняют в другом месте. Попробуйте ещё раз.')


def main():
    branch = os.environ['GITHUB_REF_NAME']
    try:
        with tempfile.NamedTemporaryFile() as file:
            meta = assemble(HERE / 'upload', file.name)
            try:
                found = passport.read(file.name, meta['file'])
            except Exception as error:
                # На сайт можно выложить любой файл, даже если паспорт из него не прочитать.
                if meta.get('target') != 'site':
                    raise Refused(str(error)) if isinstance(error, ValueError) else error
                found = {'name': '', 'version': next(iter(re.findall(r'\d+(?:\.\d+)+', meta['file'])), '')}
            save(meta, found, file.name)
    except Exception as error:
        text = str(error) if isinstance(error, Refused) else 'Не получилось обработать файл. Подробности в разделе Actions на GitHub.'
        (HERE / 'upload' / 'result.json').write_text(json.dumps({'error': text}, ensure_ascii=False), 'utf8')
        git('rm', '-rq', '--cached', 'upload')
        git('add', '-f', 'upload/result.json')
        git('commit', '-qm', 'Файл не принят')
        git('push', '-q', 'origin', f'HEAD:refs/heads/{branch}')
        raise
    git('push', '-q', 'origin', '--delete', branch)


if __name__ == '__main__':
    main()
