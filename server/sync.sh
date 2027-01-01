#!/bin/sh
# Забирает файлы магазина в папку, которую раздаёт веб-сервер. Ничего не держит в памяти: запустился, скачал новое, вышел.
#   sync.sh <папка> <адрес каталога, например https://raw.githubusercontent.com/имя/репозиторий/main>
# Раз в 15 минут: */15 * * * * /opt/aristocrat-store/sync.sh /var/www/store https://raw.githubusercontent.com/…/main
set -eu
dir=$1 base=${2%/}
mkdir -p "$dir"
cd "$dir"
# Два запуска сразу не нужны. Забытый замок старше двух часов убираем.
find .lock -maxdepth 0 -mmin +120 -exec rmdir {} \; 2>/dev/null || true
mkdir .lock 2>/dev/null || exit 0
trap 'rm -rf .new; rmdir .lock' EXIT
trap 'exit 1' INT TERM
load() { curl -fsSL --proto '=https' --connect-timeout 15 --speed-limit 1000 --speed-time 30 -o "$2" "$1"; }
rm -rf .new; mkdir .new

load "$base/files.txt" .new/files.txt
load "$base/catalog.json" .new/catalog.json
load "$base/links.json" .new/links.json
load "$base/server/get.html" .new/get.html
load "$base/server/tv.html" .new/tv.html
load "$base/server/manage.html" .new/manage.html
failed=0
while read -r path sum urls; do
  [ -n "$path" ] || continue
  # Только имя вида 0123456789abcdef/файл: за пределы папки список вывести не может.
  case $path in *[!A-Za-z0-9._+/-]*|/*|*..*|*/*/*) echo "Странное имя: $path" >&2; failed=1; continue ;; esac
  [ -f "$path" ] && continue
  ok=
  for url in $urls; do
    if load "$url" .new/file && [ "$(sha256sum .new/file | cut -d' ' -f1)" = "$sum" ]; then ok=1; break; fi
  done
  if [ -n "$ok" ]; then mkdir -p "${path%/*}"; chmod 644 .new/file; mv .new/file "$path"; echo "Скачан $path"; else echo "Не скачался $path" >&2; failed=1; fi
done < .new/files.txt

# Иконки каталога.
mkdir -p icons
for icon in $(grep -o '"icon": *"icons/[A-Za-z0-9._-]*"' .new/catalog.json | sed 's/.*"\(icons\/[^"]*\)"/\1/' | sort -u); do
  [ -f "$icon" ] || { load "$base/$icon" .new/icon && chmod 644 .new/icon && mv .new/icon "$icon"; } || failed=1
done
chmod 644 .new/*.json .new/*.html
mv .new/catalog.json catalog.json
# Страница для общих ссылок с сайта: <папка>/get/?имя
# Страница загрузки программ, которые лежат только здесь: <папка>/manage/, под паролем (nginx.conf). Сами программы в own, их этот скрипт не трогает.
# Страница для людей, как поставить магазин: <папка>/tv/
mkdir -p get tv manage own; mv .new/manage.html manage/index.html; mv .new/tv.html tv/index.html; mv .new/links.json get/links.json; mv .new/get.html get/index.html

# Прежние версии убираем через три дня после того, как они пропали из списка.
if [ "$failed" = 0 ]; then
  for old in [0-9a-f]*/; do
    old=${old%/}
    case $old in *[!0-9a-f]*) continue ;; esac
    [ ${#old} = 16 ] && [ -d "$old" ] || continue
    if grep -q "^$old/" .new/files.txt; then touch "$old"; elif [ -n "$(find "$old" -maxdepth 0 -mtime +2)" ]; then rm -rf "./$old"; echo "Убран $old"; fi
  done
fi
exit $failed
