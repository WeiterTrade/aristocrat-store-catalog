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
let drop = 0, trees, branch, verdict = null
// Вместо Actions: «принимает» выгруженный файл.
const accept = meta => {
  branch = null
  if (meta.target === 'site') {
    const s = JSON.parse(files['site.json']), old = s.files.find(f => f.id === meta.site)
    const f = { version: '1.4', file: meta.file, size: meta.size, sha256: meta.sha256, updated: '2027-01-01', url: `https://github.com/me/cat/releases/download/v/${meta.file}`, releases: [7] }
    old ? Object.assign(old, f, { version: '1.5' }) : s.files.push({ id: 'moy-arhiv', name: meta.name, ...f })
    files['site.json'] = Buffer.from(JSON.stringify(s))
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
  const url = q.url().split('/repos/')[1], m = q.method(), at = (...x) => x.some(s => url.includes(s))
  if (url.endsWith('/git/blobs') && drop > 0) { drop--; return r.abort() }
  if (url.endsWith('/git/blobs')) { blobs.push(Buffer.from(q.postDataJSON().content, 'base64')); return json(201, { sha: `b${blobs.length - 1}` }) }
  if (url.endsWith('/git/trees')) { trees = q.postDataJSON(); return json(201, { sha: 't' }) }
  if (url.endsWith('/git/commits')) return json(201, { sha: 'c' })
  if (at('/git/commits/')) return json(200, { tree: { sha: 'base' } })
  if (url.endsWith('/git/refs')) {
    branch = q.postDataJSON().ref.replace('refs/heads/', '')
    const meta = JSON.parse(trees.tree.at(-1).content)
    sent.push({ meta, data: Buffer.concat(trees.tree.slice(0, -1).map(t => blobs[t.sha.slice(1)])) })
    if (!verdict) setTimeout(() => accept(meta), 400)
    return json(201, {})
  }
  if (at('/git/ref/heads/main')) return json(200, { object: { sha: 'h' } })
  if (at('/git/ref/heads/upload')) return branch ? json(200, {}) : json(404, {})
  if (m === 'DELETE') { deleted.push(url.split('/').slice(2).join('/')); return r.fulfill({ status: 204, headers: cors }) }
  if (at('upload/result.json')) return verdict ? json(200, { content: b64(JSON.stringify({ error: verdict })) }) : json(404, {})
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
// файл с устройства: две части, одна сумма
const big = Buffer.alloc((2 << 20) + 5, 7), pick = (name, buffer) => page.locator('input[type=file]').setInputFiles({ name, mimeType: 'application/octet-stream', buffer })
await press('Добавить программу'); await press('Выбрать файл')
await pick('kartinka.png', Buffer.from('x')); await press('Выгрузить'); await said('подходят файлы')
await pick('nova-1.0.apk', big); await page.getByLabel('Чужая разработка').check()
await fill('Автор', 'Кто-то'); await press('Выгрузить'); await said('можно раздавать')
await page.getByLabel('Мне можно раздавать').check()
drop = 6; await press('Выгрузить'); await said('продолжим с 0,0 МБ'); assert.equal(blobs.length, 0)
drop = 2; verdict = 'Файл не похож на APK'; await press('Выгрузить'); await said('не похож'); verdict = null
assert.equal(blobs.length, 2) // обрывы повторяются сами, готовые части второй раз не уходят
await page.getByLabel('Чужая разработка').uncheck(); await quiet(); await shot('6-vygruzka')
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
assert.equal(await page.getByText('Общая ссылка', { exact: true }).count(), 0)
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
files['mirrors.json'] = Buffer.from(JSON.stringify({ files: {}, problems: { gitflic: ['создание релиза: у ключа не хватает прав'] } }))
await page.reload(); await page.getByText('GitFlic не принял файлы').waitFor(); assert.equal(await page.getByText('GitFlic: не скопировано').count(), 4); assert.equal(await page.getByText('GitFlic: ещё копируется').count(), 0); await shot('12-oshibka')
// вручную
await press('Добавить программу'); await page.getByLabel('Репозиторий').fill('autor/Radio'); await press('Найти программу'); await said('Проверьте и сохраните')
await fill('Название', 'Пример программы'); await fill('Коротко', 'Программа другого автора'); await page.getByLabel('Чужая разработка').check()
await fill('Репозиторий GitHub', 'autor/Primer'); await fill('Файлы для Android', 'primer-*.apk'); await fill('Файлы для Windows', ''); await fill('Файлы для Linux', ''); await fill('Автор', '')
await page.getByRole('button', { name: 'Сохранить' }).click(); await said('автор')
await fill('Автор', 'Другой автор'); await fill('Страны', 'kz, Россия')
await page.getByRole('button', { name: 'Сохранить' }).click(); await said('двумя латинскими')
await fill('Страны', 'kz, ru'); await page.getByLabel('Не проверять обновления').check()
await fill('Описание', '')
await page.locator('input[type=file]').setInputFiles(new URL('icons/net.png', import.meta.url).pathname)
await page.evaluate(() => { document.getElementById('say').hidden = true; scrollTo(0, 0) }); await shot('2-programma')
await page.getByRole('button', { name: 'Сохранить' }).click(); await said('Сохранено')
const made = apps().at(-1)
assert.deepEqual({ ...made, icon: undefined }, { id: 'primer', name: 'Пример программы', author: 'Другой автор', tagline: 'Программа другого автора', description: '', icon: undefined, foreign: true, countries: ['KZ', 'RU'], repo: 'autor/Primer', pinned: true, packages: [{ os: 'android', file: 'primer-*.apk' }] })
assert.ok(files[made.icon].equals(readFileSync(new URL('icons/net.png', import.meta.url))))
await page.waitForTimeout(300); await page.evaluate(() => { document.getElementById('say').hidden = true }); await shot('4-spisok-posle')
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
assert.deepEqual(errors, [])
await browser.close()
console.log('Страница управления: всё в порядке')
