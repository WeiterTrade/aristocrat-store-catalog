// node test_page.mjs [папка для снимков]: страница управления на поддельном GitHub. Нужен playwright.
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const shots = process.argv[2], real = JSON.parse(readFileSync(new URL('apps.json', import.meta.url)))
// Настоящий каталог меняется, поэтому для проверки берём из него четыре постоянные программы.
const files = { 'apps.json': Buffer.from(JSON.stringify({ store: { ...real.store, gitflic: '', server: '' }, apps: ['library', 'net', 'tube', 'hranilishche'].map(id => real.apps.find(a => a.id === id)) })),
  'site.json': Buffer.from('{"files":[]}'), 'mirrors.json': Buffer.from('{"files":{},"problems":{},"gitflic":{"project":"me/files-2","used":1610612736,"limit":4294967296,"cleaned":"2027-01-05"}}') }
const puts = []
let conflict = false
const browser = await chromium.launch()
const page = await (await browser.newContext({ permissions: ['clipboard-read', 'clipboard-write'], viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 })).newPage()
const errors = []
page.on('dialog', d => d.accept())
page.on('pageerror', e => errors.push(e.message))
await page.route('https://store.test/', r => r.fulfill({ contentType: 'text/html', body: readFileSync(new URL('index.html', import.meta.url)) }))
const blobs = [], sent = [], deleted = []
let drop = 0, trees, verdict = null
const branches = new Set()
let refuse = null
// Вместо Actions: «принимает» выгруженный файл.
const accept = meta => {
  if (meta.target === 'site') {
    const s = JSON.parse(files['site.json']), old = s.files.find(f => f.id === meta.site)
    const f = { version: '1.4', file: meta.file, size: meta.size, sha256: meta.sha256, updated: '2027-01-01', url: `https://github.com/me/cat/releases/download/v/${meta.file}`, releases: [7] }
    const same = meta.group && s.files.find(f => f.group === meta.group && f.label === meta.label)
    if (same) Object.assign(same, f, { version: '1.5' })
    else if (meta.group) s.files.push({ id: `${meta.name}-${meta.label}`.toLowerCase().replaceAll(' ', '-'), name: meta.name, group: meta.group, label: meta.label, ...f })
    else old ? Object.assign(old, f, { version: '1.5' }) : s.files.push({ id: 'moy-arhiv', name: meta.name, ...f })
    files['site.json'] = Buffer.from(JSON.stringify(s))
  } else if (meta.target === 'store') {
    const d = JSON.parse(files['apps.json']); d.store.app = { id: 'aristocrat-store', packages: [{ os: 'android', file: 'aristocrat-store_*_all.apk' }] }; files['apps.json'] = Buffer.from(JSON.stringify(d))
  } else {
    const d = JSON.parse(files['apps.json'])
    d.apps.push({ id: 'nova', name: 'Нова', author: meta.author, tagline: meta.tagline, description: meta.description, icon: 'icons/net.png', repo: 'me/cat', mirror: true, packages: [{ os: 'android', file: 'nova_*_all.apk' }] })
    files['apps.json'] = Buffer.from(JSON.stringify(d))
  }
}
const b64 = t => Buffer.from(t).toString('base64')
await page.addInitScript(() => { window.POLL = 50; window.STALL_TEST = 3000 })
await page.route('https://api.github.com/**', r => {
  const q = r.request(), cors = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' }
  if (q.method() === 'OPTIONS') return r.fulfill({ status: 204, headers: cors })
  const json = (status, body) => r.fulfill({ status, headers: cors, json: body })
  if (q.headers().authorization !== 'Bearer good') return json(401, {})
  if (q.url().includes('/users/Happ-proxy/repos')) return json(200, [['happ-android', 'Happ'], ['happ-desktop', ''], ['docs', '']].map(([n, description]) => ({ full_name: `Happ-proxy/${n}`, description })))
  const url = q.url().split('/repos/')[1], m = q.method(), at = (...x) => x.some(s => url.includes(s))
  if (url.endsWith('/git/blobs') && drop > 0) { drop--; return r.abort() }
  if (url.endsWith('/git/blobs')) { blobs.push(Buffer.from(q.postDataJSON().content, 'base64')); return json(201, { sha: `b${blobs.length - 1}` }) }
  if (url.endsWith('/git/trees')) { trees = q.postDataJSON(); return json(201, { sha: 't' }) }
  if (url.endsWith('/git/commits')) return json(201, { sha: 'c' })
  if (at('/git/commits/')) return json(200, { tree: { sha: 'base' } })
  if (url.endsWith('/git/refs')) {
    const branch = q.postDataJSON().ref.replace('refs/heads/', '')
    branches.add(branch)
    const meta = JSON.parse(trees.tree.at(-1).content)
    sent.push({ meta, branch, data: Buffer.concat(trees.tree.slice(0, -1).map(t => blobs[t.sha.slice(1)])) })
    if (!verdict && !(refuse && meta.file === refuse)) setTimeout(() => { accept(meta); branches.delete(branch) }, 400)
    return json(201, {})
  }
  if (at('/git/ref/heads/main')) return json(200, { object: { sha: 'h' } })
  if (at('/git/ref/heads/upload')) return branches.has(url.split('/git/ref/heads/')[1]) ? json(200, {}) : json(404, {})
  if (m === 'DELETE') { deleted.push(url.split('/').slice(2).join('/')); return r.fulfill({ status: 204, headers: cors }) }
  if (at('upload/result.json')) return verdict || (refuse && sent.find(x => x.meta.file === refuse && url.endsWith(x.branch))) ? json(200, { content: b64(JSON.stringify({ error: verdict ?? 'Не вышло' })) }) : json(404, {})
  if (url.startsWith('Happ-proxy/')) {
    const list = { 'happ-android': ['Happ.apk', 'Happ_beta.apk'], 'happ-desktop': ['setup-Happ.x64.exe', 'setup-Happ.arm64.exe', 'Happ.linux.x64.deb', 'Happ.linux.x64.rpm', 'Happ.macOS.universal.dmg'] }[url.split(/[/?]/)[1]] ?? []
    return at('/releases') ? json(200, [{ assets: list.map(name => ({ name })) }]) : url.endsWith('/readme') ? json(404, {}) : json(200, { name: url.split('/')[1], description: 'Happ' })
  }
  if (url.startsWith('autor/Radio')) return json(200, url.endsWith('/readme') ? { content: b64('# Radio Box: player\n\n![x](y.png)\n\n- one\n\nСлушает **радио** со всего мира, [сайт](http://x) не нужен.\n') }
    : at('/releases') ? [{ assets: [{ name: 'src.zip' }] }, { assets: ['radio-1.2.3-arm64.apk', 'Radio-Setup.exe', 'radio_1.2.3_amd64.deb'].map(name => ({ name })) }] : { name: 'Radio', description: 'Радио для телевизора' })
  const path = decodeURIComponent(url.split('/contents/')[1])
  if (q.method() === 'PUT') {
    const body = q.postDataJSON()
    if (conflict) return json(409, {})
    if (files[path] && body.sha !== `s${files[path].length}`) return json(409, {})
    files[path] = Buffer.from(body.content, 'base64'); puts.push([path, body.message])
    return json(200, { content: { sha: `s${files[path].length}` } })
  }
  if (!files[path]) { try { files[path] = readFileSync(new URL(path, import.meta.url)) } catch { return json(404, {}) } }
  return json(200, { content: files[path].toString('base64').replace(/(.{60})/g, '$1\n'), sha: `s${files[path].length}` })
})
const apps = () => JSON.parse(files['apps.json']).apps
const shot = async n => shots && page.screenshot({ path: `${shots}/${n}.png`, fullPage: true })
const said = text => page.locator('#say', { hasText: text }).waitFor({ timeout: 5000 })
await page.goto('https://store.test/')
await page.getByLabel('Ключ GitHub').fill('bad'); await page.getByRole('button', { name: 'Войти' }).click(); await said('не принял ключ')
await page.getByLabel('Ключ GitHub').fill('good'); await page.getByRole('button', { name: 'Войти' }).click()
await page.getByRole('heading', { name: 'Программы' }).waitFor()
assert.equal(await page.evaluate(() => localStorage.token ?? null), null, 'ключ не запоминаем без спроса')
// вход по паролю: ключ в браузере только зашифрован
await page.getByRole('button', { name: 'Настройки', exact: true }).click()
await page.locator('[name=password]').fill('короткий-1'); await page.getByLabel('Ещё раз').fill('другой')
await page.getByRole('button', { name: 'Задать пароль' }).click(); await said('не совпали')
await page.getByLabel('Ещё раз').fill('короткий-1'); await page.getByRole('button', { name: 'Задать пароль' }).click(); await said('по паролю')
const kept = await page.evaluate(() => JSON.stringify(localStorage))
assert.ok(!kept.includes('good') && !kept.includes('короткий') && kept.includes('sealed'))
await page.getByRole('button', { name: 'Программы', exact: true }).click(); await page.getByRole('button', { name: 'Выйти' }).click()
await page.evaluate(() => { document.getElementById('say').hidden = true }); await shot('13-parol')
await page.getByLabel('Пароль').fill('не тот пароль'); await page.getByRole('button', { name: 'Войти' }).click(); await said('не подошёл')
await page.getByLabel('Пароль').fill('короткий-1'); await page.getByRole('button', { name: 'Войти' }).click()
await page.getByRole('heading', { name: 'Программы' }).waitFor()
await page.evaluate(() => { localStorage.removeItem('sealed') })
await page.waitForTimeout(300); await shot('1-spisok')
// место на GitFlic и его предел
await page.getByRole('button', { name: 'Настройки', exact: true }).click()
await page.getByText('Занято 1,5 ГБ из 4,0 ГБ в проекте me/files-2. Старые версии убраны 05.01.2027.').waitFor(); await shot('15-mesto')
await page.getByLabel('Сколько места').fill('0'); await page.getByRole('button', { name: 'Сохранить', exact: true }).click(); await said('число от 1')
await page.getByLabel('Сколько места').fill('2,5'); await page.getByRole('button', { name: 'Сохранить', exact: true }).click(); await said('Сохранено')
assert.equal(JSON.parse(files['apps.json']).store.gitflicLimit, 2.5)
// порядок
await page.getByRole('button', { name: 'Поднять: Aristocrat NET' }).click(); await said('Сохранено')
assert.equal(apps()[0].id, 'net')
// где показывать: по файлу, а правка человека главнее
const card = name => page.locator('section.card', { has: page.getByRole('heading', { name, exact: true }) })
const open = name => card(name).getByRole('button', { name: 'Изменить' }).click()
assert.match(await card('Хранилище').innerText(), /Показывается: телефон, Windows, Linux/)
await open('Хранилище'); await page.getByLabel('Описание').waitFor()
await page.getByText('Где показывать на Android').scrollIntoViewIfNeeded(); await shot('14-ustroystva')
assert.ok(!await page.getByLabel('Телевизор', { exact: true }).isChecked()); assert.ok(await page.getByLabel('Телефон и планшет').isChecked())
await page.getByLabel('Телевизор', { exact: true }).check(); await page.getByRole('button', { name: 'Сохранить' }).click(); await said('Сохранено')
assert.deepEqual(apps().find(a => a.id === 'hranilishche').devices, ['tv', 'phone'])
assert.match(await card('Хранилище').innerText(), /телевизор, телефон/)
await open('Хранилище'); await page.getByLabel('Телевизор', { exact: true }).uncheck(); await page.getByRole('button', { name: 'Сохранить' }).click(); await said('Сохранено')
assert.equal(apps().find(a => a.id === 'hranilishche').devices, undefined)
// новая чужая программа
const fill = (l, v) => page.getByLabel(l).first().fill(v)
const press = name => page.getByRole('button', { name, exact: true }).click()
const quiet = () => page.evaluate(() => { document.getElementById('say').hidden = true; scrollTo(0, 0) })
// из репозитория: название, описание и имена файлов находятся сами
await press('Добавить программу'); await quiet(); await shot('5-dobavit')
await page.getByLabel('Репозиторий').fill('https://github.com/autor/Radio'); await press('Найти программу'); await said('Проверьте и сохраните')
assert.equal(await page.getByLabel('Название').inputValue(), 'Radio Box')
assert.equal(await page.getByLabel('Описание').inputValue(), 'Слушает радио со всего мира, сайт не нужен.')
assert.equal(await page.getByLabel('Файлы для Android').inputValue(), 'radio-*-arm64.apk')
assert.equal(await page.getByLabel('Файлы для Linux').inputValue(), 'radio_*_amd64.deb')
assert.ok(await page.getByLabel('Чужая разработка').isChecked()); assert.ok(!await page.getByLabel('Держать копии').isChecked())
await press('Назад')
// страница автора: файлы для разных систем лежат в разных репозиториях
await press('Добавить программу'); await page.getByLabel('Репозиторий').fill('https://github.com/Happ-proxy/'); await press('Найти программу'); await said('Нашлось репозиториев с файлами: 2')
assert.ok(await page.getByLabel('happ-desktop').isChecked()); await quiet(); await shot('18-avtor'); await press('Дальше'); await said('Проверьте и сохраните')
assert.equal(await page.getByLabel('Название').inputValue(), 'happ'.replace('h', 'H'))
assert.equal(await page.getByLabel('Файлы для Android').inputValue(), 'Happ.apk')
assert.equal(await page.getByLabel('Файлы для Windows').inputValue(), 'Happ-proxy/happ-desktop/setup-Happ.x64.exe\nHapp-proxy/happ-desktop/setup-Happ.arm64.exe')
await page.getByLabel('Файлы для Android').scrollIntoViewIfNeeded(); await shot('19-fayly')
const before0 = apps().length; await page.getByRole('button', { name: 'Сохранить' }).click(); await said('Сохранено')
assert.equal(apps().length, before0 + 1); assert.equal(apps().at(-1).repo, 'Happ-proxy/happ-android')
assert.deepEqual(apps().at(-1).packages.slice(0, 2), [{ os: 'android', file: 'Happ.apk' }, { os: 'windows', file: 'setup-Happ.x64.exe', repo: 'Happ-proxy/happ-desktop' }])
await open('Happ'); await page.getByLabel('Описание').waitFor(); await press('Сохранить'); await said('Сохранено'); assert.equal(apps().at(-1).packages.length, 5)
await open('Happ'); await press('Убрать'); await said('Сохранено')
// файл с устройства: две части, одна сумма
const big = Buffer.alloc((2 << 20) + 5, 7), pick = (name, buffer) => page.locator('input[type=file]').setInputFiles({ name, mimeType: 'application/octet-stream', buffer })
await press('Добавить программу'); await press('Выбрать файл')
await pick('kartinka.png', Buffer.from('x')); await press('Выгрузить'); await said('подходят файлы')
await pick('nabor.xapk', Buffer.from('x')); await press('Выгрузить'); await said('набор из нескольких APK')
await pick('nova-1.0.apk', big); await page.getByLabel('Из Google Play').check(); assert.ok(await page.getByLabel('Чужая разработка').isChecked())
await quiet(); await shot('6b-google-play')
await fill('Автор', 'Кто-то'); await press('Выгрузить'); await said('можно раздавать')
await page.getByLabel('Мне можно раздавать').check()
drop = 6; await press('Выгрузить'); await said('продолжим с 0,0 МБ'); assert.equal(blobs.length, 0)
drop = 2; verdict = 'Файл не похож на APK'; await press('Выгрузить'); await said('не похож'); verdict = null
assert.equal(blobs.length, 2) // обрывы повторяются сами, готовые части второй раз не уходят
await page.getByLabel('Чужая разработка').uncheck(); assert.ok(!await page.getByLabel('Из Google Play').isChecked()); await quiet(); await shot('6-vygruzka')
await page.getByLabel('Репозиторий программы').fill('autor/Radio'); await press('Выгрузить')
await page.getByText('Читаю название').waitFor(); await shot('7-idet')
await said('файл принят'); await page.getByRole('heading', { name: 'Нова' }).waitFor(); await page.waitForTimeout(200); await quiet(); await shot('8-gotovo')
assert.ok(sent.at(-1).data.equals(big)); assert.equal(trees.tree.length, 3); assert.equal(trees.base_tree, 'base')
assert.deepEqual(sent.at(-1).meta, { file: 'nova-1.0.apk', author: 'Aristocrat TEAM', description: 'Слушает радио со всего мира, сайт не нужен.', tagline: 'Радио для телевизора', size: big.length, sha256: createHash('sha256').update(big).digest('hex') })
await press('Убрать'); await said('Сохранено')
// файлы для сайта
await press('Для сайта'); await page.getByText('Пока ничего').waitFor(); await press('Выгрузить файл')
await pick('Moy-Arhiv.zip', Buffer.alloc(9700000, 1)); await fill('Название', 'Мой архив'); await press('Выгрузить'); await said('файл принят')
assert.equal(sent.at(-1).meta.target, 'site'); assert.equal(apps().length, 4)
await press('Настройки'); await fill('Папка на сервере', 'https://files.example/store/'); await fill('Проект на GitFlic', 'me/files'); await press('Сохранить'); await said('Сохранено')
files['mirrors.json'] = Buffer.from(JSON.stringify({ files: { [sent.at(-1).meta.sha256]: { gitflic: 'https://gitflic.ru/project/me/files/release/1/file/2', server: 'https://files.example/store/0123456789abcdef/Moy-Arhiv.zip' } }, problems: {} }))
await page.reload(); await press('Для сайта'); await quiet()
await page.getByText('Прямые ссылки').click(); await shot('9-dlya-sayta')
await page.getByRole('button', { name: 'Скопировать: Общая ссылка' }).click(); await said('скопирована')
assert.equal(await page.evaluate(() => navigator.clipboard.readText()), 'https://files.example/store/get/?moy-arhiv')
await press('Новая версия'); await pick('Moy-Arhiv-2.zip', Buffer.from('zip2')); await press('Выгрузить'); await said('файл принят')
assert.equal(sent.at(-1).meta.site, 'moy-arhiv'); assert.equal(JSON.parse(files['site.json']).files.length, 1)
await press('Удалить'); await said('Сохранено'); await page.getByText('Пока ничего').waitFor(); await page.waitForTimeout(100)
assert.deepEqual(deleted.at(-1), 'releases/7')
// программа для сайта: файлы для разных систем, у каждой своя ссылка
const pickAll = list => page.locator('input[type=file]').setInputFiles(list.map(([name, text]) => ({ name, mimeType: 'application/octet-stream', buffer: Buffer.from(text) })))
const labels = () => page.getByLabel('Для какой системы').evaluateAll(all => all.map(e => e.value))
await press('Добавить программу'); await fill('Название', 'Моя программа')
await pickAll([['app-1.4.apk', 'a'], ['App-1.4-win10-11-setup.exe', 'b'], ['App-1.4-win7-setup.exe', 'c'], ['app_1.4_amd64.deb', 'd'], ['app-1.4.x86_64.rpm', 'e']])
assert.deepEqual(await labels(), ['Android', 'Windows', 'Windows 7', 'Linux DEB', 'Linux RPM'])
await page.getByLabel('Для какой системы').nth(2).fill('Windows'); await press('Выгрузить'); await said('подписью «Windows»')
await page.getByLabel('Для какой системы').nth(2).fill('Windows 7'); await press('Выгрузить'); await said('можно раздавать')
await page.getByLabel('Мне можно раздавать').check(); await quiet(); await shot('16-neskolko')
const was = sent.length; await press('Выгрузить'); await said('файлы приняты')
assert.equal(new Set(sent.slice(was).map(x => x.meta.group)).size, 1); assert.equal(sent.length, was + 5)
await page.getByRole('heading', { name: 'Моя программа' }).waitFor(); await quiet(); await shot('17-programma-dlya-sayta')
assert.equal(await page.locator('section.card').count(), 1)
await page.getByRole('button', { name: 'Скопировать: Windows', exact: true }).click(); await said('скопирована')
assert.equal(await page.evaluate(() => navigator.clipboard.readText()), 'https://files.example/store/get/?моя-программа-windows')
// новая версия одного файла: остальные не тронуты; один из двух не принят, второй раз уходит только он
const group = () => JSON.parse(files['site.json']).files
const others = group().filter(f => f.label !== 'Windows')
await press('Новые файлы'); await pickAll([['App-1.5-setup.exe', 'bb'], ['app-1.5-arm64-v8a.apk', 'aa']])
await page.getByText('Заменит версию 1.4').waitFor(); await page.getByText('Появится новая ссылка').waitFor()
refuse = 'app-1.5-arm64-v8a.apk'; await press('Выгрузить'); await said('Готово 1 из 2'); assert.deepEqual(await labels(), ['Android arm64'])
refuse = null; await press('Выгрузить'); await said('файл принят')
assert.deepEqual(group().filter(f => !['Windows', 'Android arm64'].includes(f.label)), others)
assert.deepEqual(group().map(f => [f.label, f.version]).filter(f => f[0] === 'Windows'), [['Windows', '1.5']])
const card2 = page.locator('section.card'); await card2.getByText('Прямые ссылки').nth(5).click()
await page.getByRole('button', { name: 'Удалить файл: Android arm64' }).click(); await said('Сохранено'); assert.equal(group().length, 5)
await page.waitForTimeout(100); await press('Удалить'); await said('Сохранено'); await page.getByText('Пока ничего').waitFor(); assert.equal(group().length, 0); await page.waitForTimeout(150)
files['mirrors.json'] = Buffer.from(JSON.stringify({ files: {}, problems: { gitflic: ['создание релиза: у ключа не хватает прав'] } }))
await page.reload(); await page.getByText('GitFlic не принял файлы').waitFor(); assert.equal(await page.getByText('GitFlic: не скопировано').count(), 4); assert.equal(await page.getByText('GitFlic: ещё копируется').count(), 0); await shot('12-oshibka')
// вручную
await press('Добавить программу'); await page.getByLabel('Репозиторий').fill('autor/Radio'); await press('Найти программу'); await said('Проверьте и сохраните')
await fill('Название', 'Пример программы'); await fill('Коротко', 'Программа другого автора'); await page.getByLabel('Из Google Play').check()
await fill('Репозиторий GitHub', 'autor/Primer'); await fill('Файлы для Android', 'primer-*.apk'); await fill('Файлы для Windows', ''); await fill('Файлы для Linux', ''); await fill('Автор', '')
await page.getByRole('button', { name: 'Сохранить' }).click(); await said('автор')
await fill('Автор', 'Другой автор'); await fill('Страны', 'kz, Россия')
await page.getByRole('button', { name: 'Сохранить' }).click(); await said('двумя латинскими')
await fill('Страны', 'kz, ru'); await page.getByLabel('Не проверять обновления').check(); await page.getByLabel('В разработке').check()
await fill('Описание', '')
await page.locator('input[type=file]').setInputFiles(new URL('icons/net.png', import.meta.url).pathname)
await page.evaluate(() => { document.getElementById('say').hidden = true; scrollTo(0, 0) }); await shot('2-programma')
await page.getByRole('button', { name: 'Сохранить' }).click(); await said('Сохранено')
const made = apps().at(-1)
assert.deepEqual({ ...made, icon: undefined }, { id: 'primer', name: 'Пример программы', author: 'Другой автор', tagline: 'Программа другого автора', description: '', icon: undefined, foreign: true, play: true, soon: true, countries: ['KZ', 'RU'], repo: 'autor/Primer', pinned: true, packages: [{ os: 'android', file: 'primer-*.apk' }] })
assert.ok(files[made.icon].equals(readFileSync(new URL('icons/net.png', import.meta.url))))
await page.waitForTimeout(300); await page.evaluate(() => { document.getElementById('say').hidden = true }); await shot('4-spisok-posle')
// прямая ссылка на APK с сайта автора
await press('Добавить программу'); await page.getByLabel('Ссылка', { exact: false }).last().fill('https://play.google.com/store/apps/details?id=a.b'); await press('Дальше'); await said('Google Play не отдаёт')
await quiet(); await shot('6c-ssylka'); await page.getByLabel('Ссылка', { exact: false }).last().fill('https://radio.example.org/get/apk'); await press('Дальше'); await said('название и автора')
await fill('Название', 'Радио'); await fill('Автор', 'Радио'); await page.getByLabel('Из Google Play').check(); await press('Сохранить'); await said('Сохранено')
assert.deepEqual(JSON.parse(JSON.stringify({ ...apps().at(-1), icon: undefined })), { id: 'example', name: 'Радио', author: 'Радио', tagline: '', description: '', foreign: true, play: true, packages: [{ os: 'android', file: 'https://radio.example.org/get/apk' }] })
await open('Радио'); await fill('Коротко', 'Играет'); await press('Сохранить'); await said('Сохранено'); assert.equal(apps().at(-1).packages[0].file, 'https://radio.example.org/get/apk')
await open('Радио'); await press('Убрать'); await said('Сохранено')
// программа из RuStore, на компьютере сайт
await press('Добавить программу'); await page.getByLabel('Ссылка').last().fill('https://www.rustore.ru/catalog/app/com.cx.files?utm=1'); await press('Дальше'); await said('название и автора')
await fill('Название', 'Проводник'); await fill('Автор', 'CX'); await page.getByLabel('Телевизор', { exact: true }).uncheck(); await fill('Файлы для Windows', 'https://cx.example.org/')
await quiet(); await shot('6d-rustore'); await press('Сохранить'); await said('Сохранено')
const cx = JSON.parse(JSON.stringify(apps().at(-1)))
assert.deepEqual([cx.id, cx.packages, cx.devices, cx.outside], ['cx-files', [], ['phone'], [{ os: 'android', id: 'com.cx.files', url: 'https://www.rustore.ru/catalog/app/com.cx.files' }, { os: 'windows', id: '', url: 'https://cx.example.org/' }]])
await open('Проводник'); await fill('Коротко', 'Файлы'); await press('Сохранить'); await said('Сохранено'); assert.deepEqual(apps().at(-1).outside, cx.outside)
await open('Проводник'); await press('Убрать'); await said('Сохранено')
// правка не теряет остального, чужая правка не затирается
const before = apps()[1]
await page.getByRole('button', { name: 'Изменить' }).nth(1).click(); await fill('Описание', 'Новое описание')
await shot('2b-pravka'); conflict = true; await page.getByRole('button', { name: 'Сохранить' }).click(); await said('в другом месте')
assert.deepEqual(apps()[1], before); assert.equal(await page.getByLabel('Описание').inputValue(), 'Новое описание')
conflict = false; await page.getByRole('button', { name: 'Сохранить' }).click(); await said('Сохранено')
assert.deepEqual(apps()[1], { ...before, description: 'Новое описание' })
// удаление и настройки
await page.getByRole('button', { name: 'Изменить' }).last().click(); await page.getByRole('button', { name: 'Убрать' }).click(); await said('Сохранено')
assert.equal(apps().length, 4)
await page.getByRole('button', { name: 'Настройки', exact: true }).click(); await fill('Папка на сервере', 'http://x'); await page.getByRole('button', { name: 'Сохранить' }).click(); await said('https://')
await fill('Папка на сервере', 'https://files.example/store'); await page.evaluate(() => { document.getElementById('say').hidden = true }); await shot('3-nastroyki'); await page.getByRole('button', { name: 'Сохранить' }).click(); await said('Сохранено')
assert.deepEqual(JSON.parse(files['apps.json']).store.server, 'https://files.example/store')
// сам магазин
await press('Настройки'); await pick('foto.zip', Buffer.from('x')); await press('Выложить'); await said('Нужен файл APK')
await pick('aristocrat-store-0.1.3.apk', Buffer.from('store')); await page.evaluate(() => { document.getElementById('say').hidden = true }); await shot('10-sam-magazin'); await press('Выложить'); await said('магазин выложен')
assert.deepEqual([sent.at(-1).meta.target, sent.at(-1).meta.file], ['store', 'aristocrat-store-0.1.3.apk'])
await page.getByRole('button', { name: 'Скопировать: Постоянный адрес: Телевизор и телефон' }).click(); await said('скопирована'); await shot('11-adres')
assert.match(await page.evaluate(() => navigator.clipboard.readText()), /\/releases\/download\/store\/Aristocrat-Store\.apk$/)
assert.deepEqual(errors, [])
await browser.close()
console.log('Страница управления: всё в порядке')
