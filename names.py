"""Имена файлов латиницей."""
import re


def latin(text):
    letters = dict(zip('абвгдеёжзийклмнопрстуфхцчшщъыьэюя', 'a b v g d e e zh z i y k l m n o p r s t u f h c ch sh sch  y  e yu ya'.split(' ')))
    return ''.join(letters[c.lower()].capitalize() if c.isupper() and c.lower() in letters else letters.get(c, c) for c in text)


def site_name(file):
    """Имя файла для ссылки: латиница, цифры, точка, дефис."""
    return re.sub(r'[^0-9A-Za-z._+]+', '-', latin(file)).strip('-.') or 'file'


def nice_name(app, package):
    """Имя, под которым файл увидит человек: Biblioteka-2.0.5.apk, Aristocrat-NET-0.11-arm64-v8a.apk."""
    abis = package.get('abis') or []
    parts = [app['name'], package['version'], *(abis if len(abis) == 1 else [])]
    return site_name('-'.join(parts)) + '.' + package['format']
