#!/usr/bin/env python3
"""Собирает catalog.json для магазина из apps.json и релизов на GitHub.

apps.json правит человек (или страница управления), catalog.json руками не трогают.
Для каждого файла берётся самый новый релиз, где он есть: черновики и Pre-release не считаются.
Чужие программы устроены так же: в "repo" указывают репозиторий автора.
"""
import fnmatch, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request
from datetime import datetime, timezone
from glob import glob
from pathlib import Path

HERE = Path(__file__).resolve().parent
ABIS = {'arm64-v8a', 'armeabi-v7a', 'x86', 'x86_64'}


def is_link(want):
    """Вместо имени файла из релиза может стоять прямая ссылка на APK с сайта автора."""
    return want['file'].startswith('https://')


def get(url, api=False):
    headers = {'User-Agent': 'aristocrat-store'}
    if api:
        headers['Accept'] = 'application/vnd.github+json'
        if os.environ.get('GITHUB_TOKEN'):
            headers['Authorization'] = 'Bearer ' + os.environ['GITHUB_TOKEN']
    for attempt in range(3):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(3 * (attempt + 1))


def aapt():
    found = shutil.which('aapt') or next(iter(sorted(glob(os.environ.get('ANDROID_HOME', '/none') + '/build-tools/*/aapt'), reverse=True)), None)
    if not found:
        sys.exit('Нужна программа aapt из Android SDK')
    return found


def launchers(tree):
    """На каких устройствах у программы есть значок. Смотрим сам манифест: aapt badging не видит значки, объявленные через activity-alias."""
    found, screen, filters = set(), False, set()
    for line in [*tree.split('\n'), 'E: end']:
        tag = re.match(r'\s*E: ([\w-]+)', line)
        if tag:
            if tag[1] not in ('action', 'category'):
                if screen and 'android.intent.action.MAIN' in filters:
                    found |= {d for d, c in (('tv', 'LEANBACK_LAUNCHER'), ('phone', 'LAUNCHER')) if f'android.intent.category.{c}' in filters}
                filters = set()
            if tag[1] in ('activity', 'activity-alias'):
                screen = True
            elif tag[1] not in ('intent-filter', 'action', 'category', 'data', 'meta-data'):
                screen = False
        elif re.search(r'A: android:enabled\(0x[0-9a-f]+\)=\(type 0x12\)0x0\b', line):
            screen = False
        value = re.search(r'A: android:name\(0x[0-9a-f]+\)="(android\.intent\.(?:action|category)\.\w+)"', line)
        if value:
            filters.add(value[1])
    return [d for d in ('tv', 'phone') if d in found]


def read_apk(path):
    text = subprocess.run([aapt(), 'dump', 'badging', path], capture_output=True, text=True).stdout
    head = re.search(r"package: name='([^']+)' versionCode='(\d*)' versionName='([^']*)'", text)
    if not head:
        raise ValueError('файл не похож на APK')
    native = re.search(r'^native-code: (.*)$', text, re.M)
    extra = re.search(r'^alt-native-code: (.*)$', text, re.M)
    abis = sorted(set(re.findall(r"'([^']+)'", ' '.join(m[1] for m in (native, extra) if m))) & ABIS)
    sdk = re.search(r"^(?:sdkVersion|minSdkVersion):'(\d+)'", text, re.M)
    devices = launchers(subprocess.run([aapt(), 'dump', 'xmltree', path, 'AndroidManifest.xml'], capture_output=True, text=True).stdout)
    if re.search(r"^\s*uses-feature: name='android.software.leanback'", text, re.M):
        devices = ['tv']  # автор прямо написал: только для телевизора
    return {'id': head[1], 'code': int(head[2] or 0), 'version': head[3], 'minSdk': int(sdk[1]) if sdk else 0, 'abis': abis, 'devices': devices}


def describe(asset):
    """Скачивает файл, сверяет размер и сумму и, если это APK, читает его паспорт."""
    with tempfile.NamedTemporaryFile(suffix='.apk') as out:
        digest = hashlib.sha256()
        with get(asset['browser_download_url']) as response:
            while block := response.read(1 << 20):
                digest.update(block)
                out.write(block)
        out.flush()
        if asset['size'] and out.tell() != asset['size']:
            raise ValueError('файл скачался не полностью')
        found = digest.hexdigest()
        if (asset.get('digest') or f'sha256:{found}') != f'sha256:{found}':
            raise ValueError('контрольная сумма не сошлась')
        kind = asset['name'].lower().rsplit('.', 1)[-1]
        if kind == 'apk':
            return {'sha256': found, **read_apk(out.name), **({'size': out.tell(), 'cert': certificate(out.name)} if asset.get('link') else {})}
        # По имени пакета магазин на Linux узнаёт, стоит ли программа.
        return {'sha256': found, **({'id': linux_name(out.name, kind)} if kind in ('deb', 'rpm') else {})}


def certificate(path):
    """Чем подписан APK. Нужен файлам с чужих сайтов: подмену видно по другой подписи."""
    tool = shutil.which('apksigner') or next(iter(sorted(glob(os.environ.get('ANDROID_HOME', '/none') + '/build-tools/*/apksigner'), reverse=True)), None)
    if not tool:
        raise ValueError('нет программы apksigner из Android SDK')
    text = subprocess.run([tool, 'verify', '--print-certs', path], capture_output=True, text=True).stdout
    found = re.search(r'certificate SHA-256 digest: ([0-9a-f]{64})', text)
    if not found:
        raise ValueError('у файла нет верной подписи')
    return found[1]


def linked(app, want, old, mirrors):
    """Файл по прямой ссылке. Качаем заново, только когда сайт говорит, что файл другой."""
    link = want['file']
    with get(link) as response:
        final, head = response.geturl(), response.headers
        if 'html' in (head.get('Content-Type') or ''):
            raise ValueError(f'по ссылке открывается страница, а не файл: {link}')
        size = int(head.get('Content-Length') or 0)
    if not final.startswith('https://'):
        raise ValueError(f'ссылка ведёт на незащищённый адрес: {link}')
    # Адрес с «?» бывает временным, такой в каталог не годится.
    final = final if '?' not in final else link
    changed = head.get('ETag') or head.get('Last-Modified')
    stamp = ' '.join(filter(None, [final, changed, str(size)]))
    # Не все сайты называют дату файла. Тогда судим по размеру: у новой версии он другой.
    if old and (changed or size) and old.get('stamp') == stamp:
        made = {k: v for k, v in old.items() if k != 'urls'}
    else:
        made = describe({'name': 'file.apk', 'browser_download_url': link, 'size': size, 'link': True})
        for key, what in (('id', 'другая программа'), ('cert', 'другая подпись')):
            if old and old.get(key) and old[key] != made[key]:
                raise ValueError(f'по ссылке теперь {what}, оставлена прежняя версия: {link}')
        made['stamp'] = stamp
    made = {**made, 'os': 'android', 'from': link, 'format': 'apk'}
    return {**made, 'urls': [*dict.fromkeys([final, link]), *spare(app, made['sha256'], mirrors)]}


def linux_name(path, kind):
    command = ['dpkg-deb', '-f', path, 'Package'] if kind == 'deb' else ['rpm', '-qp', '--nosignature', '--queryformat', '%{NAME}', path]
    return subprocess.run(command, capture_output=True, text=True).stdout.strip() if shutil.which(command[0]) else ''


def arch_of(name):
    """Процессор компьютера по имени файла: у одной программы бывают отдельные установщики для x64 и arm64."""
    for abi, words in (('arm64', 'arm64|aarch64'), ('x86_64', r'x64|x86[_-]64|amd64|win64'), ('x86', 'x86|ia32|i[36]86|win32')):
        if re.search(rf'(?<![a-z0-9])({words})(?![a-z0-9])', name, re.I):
            return [abi]
    return []


def version_of(release, name):
    for text in (name, release['tag_name']):
        found = re.search(r'\d+(?:\.\d+)+', text)
        if found:
            return found[0]
    return release['tag_name']


def spare(app, sha, mirrors):
    """Запасные адреса по порядку: GitFlic, потом сервер. Только те, где файл уже лежит (проверяет mirror.py)."""
    place = mirrors.get(sha, {}) if app.get('mirror') else {}
    return [place[k] for k in ('gitflic', 'server') if place.get(k)]


def package(app, want, releases, known, mirrors):
    for release in releases:
        asset = next((a for a in release['assets'] if fnmatch.fnmatchcase(a['name'], want['file'])), None)
        if asset:
            break
    else:
        raise ValueError(f"нет файла {want['file']} ни в одном релизе {want.get('repo') or app['repo']}")
    url = asset['browser_download_url']
    sha = (asset.get('digest') or '').removeprefix('sha256:')
    old = known.get(sha)
    if old and old['urls'][0] == url and (want['os'] != 'linux' or 'id' in old):
        made = {k: v for k, v in old.items() if k != 'urls'}
    else:
        made = {'version': version_of(release, asset['name']), **describe(asset)}
    made = {**made, 'os': want['os'], 'from': want['file'], 'format': asset['name'].rsplit('.', 1)[-1].lower(), 'size': asset['size']}
    if want['os'] != 'android' and arch_of(asset['name']):
        made['abis'] = arch_of(asset['name'])
    # Архитектуру программа узнаёт сама, но в apps.json её можно задать вручную.
    if want.get('abis'):
        made['abis'] = want['abis']
    return {**made, 'urls': [url, *spare(app, made['sha256'], mirrors)]}


def choose_devices(app, packages):
    """Телевизор или телефон. В madeFor то, что написано в самом файле, в devices то, что видит магазин.

    Галочки со страницы управления (app['devices']) главнее файла и при обновлениях остаются.
    Отдельные файлы для телевизора и телефона при этом не путаются: чужой файл устройство получит, только если своего нет.
    """
    android = [p for p in packages if p['os'] == 'android']
    for p in android:
        p.setdefault('madeFor', p.get('devices', []))
    known = {d for p in android for d in p['madeFor']}
    for p in android:
        fits = [d for d in ('tv', 'phone') if d in app['devices'] and (d in p['madeFor'] or d not in known)] if 'devices' in app else p['madeFor']
        p['devices'] = fits or (['none'] if 'devices' in app else [])  # пустой список для магазина значит «подходит всем»


def build(source, previous, mirrors=None):
    known = {p['sha256']: p for a in [*previous.get('apps', []), previous.get('store', {}).get('app') or {}] for p in a.get('packages', [])}
    before = {a['id']: a for a in previous.get('apps', [])}
    store, problems = source['store'], []
    mirrors = mirrors or {}

    lists = {}

    def releases_of(repo):
        if repo not in lists:
            page = json.load(get(f'https://api.github.com/repos/{repo}/releases?per_page=100', api=True))
            lists[repo] = sorted((r for r in page if not r['draft'] and not r['prerelease']), key=lambda r: r['published_at'], reverse=True)
        return lists[repo]

    def one(app):
        made = collect(app)
        choose_devices(app, made['packages'])
        return made

    def collect(app):
        made = {k: app[k] for k in ('id', 'name', 'author', 'tagline', 'description', 'icon') if app.get(k)}
        if app.get('icon'):
            made['iconSha256'] = hashlib.sha256((HERE / app['icon']).read_bytes()).hexdigest()
        if app.get('foreign'):
            made['foreign'] = True
        if app.get('play'):
            made['play'] = True
        if app.get('adult'):
            made['adult'] = True
        if app.get('soon'):
            made['soon'] = True
        if app.get('countries'):
            made['countries'] = app['countries']
        if app.get('outside'):
            # Ставит другой магазин или сайт автора. Файлов нет, поэтому и проверять нечего.
            made['outside'] = [{**o, 'devices': app['devices']} if o['os'] == 'android' and 'devices' in app else o for o in app['outside']]
        made['packages'] = []
        wants = app.get('packages', [])
        if app.get('pinned'):
            # Обновления выключены: что уже найдено, то и остаётся. Ищем только файлы, которых ещё не было.
            for p in before.get(app['id'], {}).get('packages', []):
                if any(w['os'] == p['os'] and w['file'] == p.get('from') and (is_link(w) or f"/{w.get('repo') or app['repo']}/".lower() in p['urls'][0].lower()) for w in wants):
                    url = p['urls'][0]
                    made['packages'].append({**p, 'urls': [*dict.fromkeys([url, *([p['from']] if p['from'].startswith('https://') else [])]), *spare(app, p['sha256'], mirrors)]})
            found = {(p['os'], p['from']) for p in made['packages']}
            wants = [w for w in wants if (w['os'], w['file']) not in found]
            if not wants:
                return made
        try:
            # У отдельного файла может быть свой репозиторий: например, его выгрузили через страницу управления.
            releases = {w.get('repo') or app['repo']: releases_of(w.get('repo') or app['repo']) for w in wants if not is_link(w)}
        except Exception as error:
            # GitHub не ответил: оставляем то, что было, чтобы программа не пропала из магазина.
            problems.append(f"{app['name']}: {error}")
            made['packages'] = before.get(app['id'], {}).get('packages', [])
            return made
        for want in wants:
            if is_link(want):
                old = next((p for p in before.get(app['id'], {}).get('packages', []) if p.get('from') == want['file']), None)
                try:
                    made['packages'].append(linked(app, want, old, mirrors))
                except Exception as error:
                    # Чужой сайт может не отвечать. Известная версия остаётся.
                    problems.append(f"{app['name']}: {error}")
                    if old:
                        made['packages'].append(old)
                continue
            try:
                made['packages'].append(package(app, want, releases[want.get('repo') or app['repo']], known, mirrors))
            except Exception as error:
                problems.append(f"{app['name']}: {error}")
        return made

    result = {
        'format': 1,
        'store': {'notice': store.get('notice', ''), 'catalogs': store.get('catalogs', [])},
        'apps': [one(a) for a in source['apps'] if not a.get('hidden')],
    }
    if store.get('server'):
        result['store']['server'] = store['server']  # здесь магазин ищет программы, которых нет на GitHub
    if store.get('tvCode'):
        result['store']['tvCode'] = store['tvCode']
    if store.get('app'):
        result['store']['app'] = one(store['app'])
    return result, problems


def main():
    source = json.loads((HERE / 'apps.json').read_text('utf8'))
    target = HERE / 'catalog.json'
    previous = json.loads(target.read_text('utf8')) if target.exists() else {}
    copies = HERE / 'mirrors.json'
    result, problems = build(source, previous, json.loads(copies.read_text('utf8'))['files'] if copies.exists() else {})
    for line in problems:
        print('::warning::' + line)
    if {k: v for k, v in previous.items() if k != 'updated'} == result:
        print('Каталог не изменился')
        return
    result = {'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), **result}
    target.write_text(json.dumps(result, ensure_ascii=False, indent=1) + '\n', 'utf8')
    print('Каталог обновлён')


if __name__ == '__main__':
    main()
