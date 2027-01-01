#!/usr/bin/env python3
"""Программам без иконки ставит ту, что лежит внутри их собственного файла. С «check» только отвечает, есть ли такие."""
import json, sys, tempfile
from pathlib import Path

from update import get

HERE = Path(__file__).resolve().parent


def main():
    source = json.loads((HERE / 'apps.json').read_text('utf8'))
    packages = {a['id']: a['packages'] for a in json.loads((HERE / 'catalog.json').read_text('utf8'))['apps']}
    # В RPM иконки искать негде: берём APK, потом EXE, потом DEB.
    order = ['apk', 'exe', 'deb']
    bare = [(a, sorted((p for p in packages.get(a['id'], []) if p['format'] in order and not a.get('noIcon')), key=lambda p: order.index(p['format']))) for a in source['apps'] if not a.get('icon')]
    bare = [(a, files) for a, files in bare if files]
    if sys.argv[1:] == ['check']:
        return print('yes' if bare else 'no')
    import passport
    from PIL import Image
    for app, files in bare:
        for p in files:
            try:
                with tempfile.NamedTemporaryFile() as out:
                    with get(p['urls'][0]) as response:
                        while block := response.read(1 << 20):
                            out.write(block)
                    out.flush()
                    icon = passport.read(out.name, p['urls'][0].rsplit('/', 1)[-1])['icon']
            except Exception as error:
                print(f"::warning::{app['name']}: {error}")
                continue
            if icon:
                icon.thumbnail((512, 512), Image.LANCZOS)
                app['icon'] = f"icons/{app['id']}-{p['sha256'][:8]}.png"
                (HERE / 'icons').mkdir(exist_ok=True)
                icon.save(HERE / app['icon'])
                break
        else:
            app['noIcon'] = True  # чтобы не искать заново каждый час
    (HERE / 'apps.json').write_text(json.dumps(source, ensure_ascii=False, indent=2) + '\n', 'utf8')


if __name__ == '__main__':
    main()
