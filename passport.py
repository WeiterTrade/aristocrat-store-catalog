"""Читает установочный файл: название, версию, систему и иконку. Понимает APK, EXE, DEB и RPM."""
import io, re, shutil, subprocess, tempfile, zipfile
from pathlib import Path

from update import aapt, read_apk, version_of

SYSTEMS = {'apk': 'android', 'exe': 'windows', 'msi': 'windows', 'deb': 'linux', 'rpm': 'linux', 'appimage': 'linux'}


def run(*command, text=True):
    return subprocess.run(command, capture_output=True, text=text, errors='replace' if text else None).stdout


def read(path, name):
    """path: сам файл, name: как он назывался у человека. Возвращает словарь, в нём icon: картинка PIL или None."""
    kind = name.rsplit('.', 1)[-1].lower()
    if kind not in SYSTEMS:
        raise ValueError('Такой файл магазин не понимает. Подойдут APK, EXE, MSI, DEB, RPM и AppImage.')
    plain = re.sub(r'[-_. ]?(setup|installer|install|x64|x86|amd64|arm64|universal|release)\b', '', re.split(r'[-_ ]v?\d', name.rsplit('.', 1)[0])[0], flags=re.I)
    found = {'os': SYSTEMS[kind], 'format': kind, 'name': plain or name, 'version': '', 'id': '', 'abis': [], 'tagline': '', 'icon': None}
    look = {'apk': apk, 'exe': exe, 'deb': deb, 'rpm': rpm}.get(kind)
    if look:
        found.update({k: v for k, v in look(str(path)).items() if v})
    found['version'] = found['version'] or version_of({'tag_name': ''}, name)
    return found


# ---------- Android ----------

def apk(path):
    passport = read_apk(path)
    text = run(aapt(), 'dump', 'badging', path)
    label = re.search(r"^application-label-ru(?:-RU)?:'(.*)'$", text, re.M) or re.search(r"^application-label:'(.*)'$", text, re.M)
    icons = sorted(((int(d), f) for d, f in re.findall(r"^application-icon-(\d+):'([^']+)'", text, re.M)), reverse=True)
    try:
        icon = apk_icon(path, [f for d, f in icons])
    except Exception as error:
        print(f'::warning::Иконку прочитать не вышло: {error}')
        icon = None
    return {'name': label and label[1], 'version': passport['version'], 'code': passport['code'], 'id': passport['id'], 'abis': passport['abis'], 'icon': icon}


def apk_icon(path, files):
    from PIL import Image
    with zipfile.ZipFile(path) as z:
        picture = lambda f: Image.open(io.BytesIO(z.read(f))).convert('RGBA')
        # Готовые картинки: берём самую большую.
        ready = [picture(f) for f in dict.fromkeys(files) if not f.endswith('.xml')]
        if ready:
            return max(ready, key=lambda i: i.width)
        adaptive = next((f for f in files if f.endswith('.xml')), None)
        if not adaptive:
            return None
        # Адаптивная иконка: фон и рисунок лежат отдельно, складываем их сами.
        tree = run(aapt(), 'dump', 'xmltree', path, adaptive)
        table = run(aapt(), 'dump', '--values', 'resources', path)
        layers = {}
        for part in ('background', 'foreground'):
            ref = re.search(rf'E: {part}\b.*\n\s*A: android:drawable\([^)]*\)=@(0x[0-9a-f]+)', tree)
            layers[part] = layer(table, ref[1], picture) if ref else None
        if layers['foreground'] is None or isinstance(layers['foreground'], tuple):
            # Рисунок задан линиями. Для старых Android рядом с ним часто лежат готовые картинки той же иконки.
            for entry in re.split(r'\n(?= +resource 0x)', table):
                if f'"{adaptive}"' in entry:
                    same = layer(table, re.search(r'resource (0x[0-9a-f]+)', entry)[1], picture)
                    if isinstance(same, Image.Image):
                        return same
            return None  # такую иконку выбирают вручную
    size = 648
    back = layers['background']
    image = Image.new('RGBA', (size, size), back if isinstance(back, tuple) else (255, 255, 255, 255))
    if isinstance(back, Image.Image):
        image.alpha_composite(back.resize((size, size)))
    image.alpha_composite(layers['foreground'].resize((size, size)))
    edge = size // 6  # система показывает среднюю часть, две трети ширины
    return image.crop((edge, edge, size - edge, size - edge))


def layer(table, ref, picture, depth=0):
    """Цвет (r, g, b, a), картинка или None, если это рисунок из линий."""
    best, seen, color = None, False, None
    for line, value in re.findall(rf'^ +resource {ref} [^\n]*\n((?: +\([^\n]*\n)?)()', table, re.M):
        seen = True
        file = re.search(r'\(string8\) "([^"]+\.(?:png|webp|jpg))"', line)
        if file:
            image = picture(file[1])
            best = image if best is None or image.width > best.width else best
        paint = re.search(r'\(color\) #([0-9a-f]{8})', line)
        if paint:
            a, r, g, b = bytes.fromhex(paint[1])
            color = color or (r, g, b, a)
        other = re.search(r'\(reference\) (0x[0-9a-f]+)', line)
        if other and depth < 5:
            found = layer(table, other[1], picture, depth + 1)
            if isinstance(found, tuple):
                color = color or found
            elif found is not None:
                best = best or found
    return best if best is not None else color


# ---------- Компьютер ----------

def exe(path):
    from PIL import Image
    found = {}
    if not shutil.which('wrestool'):
        return found
    raw = run('wrestool', '-x', '--raw', '-t16', path, text=False)
    for key, name in (('version', 'ProductVersion'), ('name', 'ProductName')):
        at = raw.find((name + '\0').encode('utf-16le'))
        if at >= 0:
            rest = raw[at + len(name) * 2 + 2:]
            value = rest[:400 - 400 % 2].decode('utf-16le', 'ignore').lstrip('\0').split('\0')[0].strip()
            found[key] = value
    if found.get('version') and not re.match(r'\d+(\.\d+)+', found['version']):
        del found['version']
    with tempfile.TemporaryDirectory() as folder:
        run('wrestool', '-x', '-t14', '-o', folder, path)
        icons = []
        for f in Path(folder).iterdir():
            try:
                icons.append(Image.open(f).convert('RGBA'))
            except Exception:
                pass
        found['icon'] = max(icons, key=lambda i: i.width, default=None)
    return found


def deb(path):
    from PIL import Image
    field = lambda name: run('dpkg-deb', '-f', path, name).strip()
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(['dpkg-deb', '-x', path, folder], capture_output=True)
        icons = []
        for f in Path(folder).rglob('*.png'):
            if re.search(r'/usr/share/(icons|pixmaps)/', str(f)) and not f.is_symlink():
                try:
                    icons.append(Image.open(f).convert('RGBA'))
                except Exception:
                    pass
        names = [re.search(r'^Name(?:\[ru\])?=(.+)$', f.read_text('utf8', 'ignore'), re.M) for f in Path(folder).rglob('*.desktop') if not f.is_symlink()]
    name = next((n[1].strip() for n in names if n), field('Package'))
    return {'name': name, 'version': re.sub(r'^\d+:|-[^-]*$', '', field('Version')), 'tagline': field('Description').split('\n')[0][:90],
            'icon': max(icons, key=lambda i: i.width, default=None)}


def rpm(path):
    if not shutil.which('rpm'):
        return {}
    name, version, text = (run('rpm', '-qp', '--nosignature', '--queryformat', '%{NAME}\n%{VERSION}\n%{SUMMARY}\n', path) + '\n\n\n').split('\n')[:3]
    return {'name': name, 'version': version, 'tagline': text[:90]}
