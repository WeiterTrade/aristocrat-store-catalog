// node test_manage.mjs [папка для снимков]: страница загрузки на свой сервер. Настоящий nginx с server/nginx.conf, нужен пакет nginx.
import { execFileSync, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, existsSync, readdirSync, copyFileSync, chmodSync, rmSync } from 'node:fs'
import { deflateRawSync } from 'node:zlib'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const shots = process.argv[2], dir = mkdtempSync('/tmp/manage-'), www = `${dir}/www`, port = 18097
mkdirSync(`${www}/manage`, { recursive: true }); mkdirSync(`${www}/own`)
for (const d of [dir, www, `${www}/own`]) chmodSync(d, 0o777)
copyFileSync(new URL('server/manage.html', import.meta.url), `${www}/manage/index.html`)
const hash = execFileSync('openssl', ['passwd', '-apr1', 'parol']).toString().trim()
writeFileSync(`${dir}/pass`, `oleg:${hash}\n`)
const conf = readFileSync(new URL('server/nginx.conf', import.meta.url), 'utf8').replaceAll('/var/www/store', www).replaceAll('/etc/nginx/store.htpasswd', `${dir}/pass`)
writeFileSync(`${dir}/nginx.conf`, `daemon off; pid ${dir}/pid; error_log ${dir}/err; events {} http { types { text/html html; application/json json; image/png png; } access_log off; client_body_temp_path ${dir}/tmp; server { listen 127.0.0.1:${port}; ${conf} } }`)
const nginx = spawn('nginx', ['-c', `${dir}/nginx.conf`, '-e', `${dir}/err`], { stdio: 'inherit' })
const base = `http://localhost:${port}/store`
let browser
try {
  await new Promise(r => setTimeout(r, 700))
  // без пароля: ни страницы, ни записи; программы для магазина читаются, но не пишутся
  const status = async (path, method = 'GET') => (await fetch(base + path, { method, body: method === 'PUT' ? 'x' : undefined })).status
  assert.deepEqual([await status('/manage/'), await status('/manage/files/x', 'PUT'), await status('/manage/files/x/', 'DELETE'), await status('/own/x', 'PUT'), await status('/x', 'PUT'), await status('/own/')], [401, 401, 401, 405, 405, 403])

  browser = await chromium.launch()
  const page = await (await browser.newContext({ viewport: { width: 390, height: 800 }, deviceScaleFactor: 2, httpCredentials: { username: 'oleg', password: 'parol' } })).newPage()
  page.on('dialog', d => d.accept())
  const shot = async n => shots && page.screenshot({ path: `${shots}/${n}.png`, fullPage: true })
  const press = name => page.getByRole('button', { name, exact: true }).click()
  const said = text => page.locator('#say', { hasText: text }).waitFor({ timeout: 8000 })
  const catalog = () => JSON.parse(readFileSync(`${www}/own/catalog.json`))
  await page.goto(`${base}/manage/`); await page.getByRole('heading', { name: 'Только на моём сервере' }).waitFor()

  // APK с двоичным манифестом: значок объявлен через activity-alias, как у настоящих программ
  const first = apk({ id: 'a.b', code: 5, version: '1.0.5', tv: true, phone: true }), second = apk({ id: 'a.b', code: 6, version: '1.0.6', tv: true, phone: true })
  const pick = (name, buffer) => page.locator('input[type=file]').first().setInputFiles({ name, mimeType: 'application/octet-stream', buffer })
  const on = name => page.getByLabel(name, { exact: true })
  await press('Добавить программу'); await press('Сохранить'); await page.getByLabel('Название').fill('Пример'); await press('Сохранить'); await said('выберите файл')
  await pick('foto.zip', Buffer.from('x')); await said('Подходят файлы')
  await pick('x.apk', Buffer.from('не архив')); await said('не похож на APK')
  await pick('app.apk', first); await page.getByText('app.apk, ').waitFor()
  assert.equal(await page.getByLabel('Версия').inputValue(), '1.0.5')
  assert.ok(await on('Телевизор').isChecked()); assert.ok(await on('Телефон и планшет').isChecked())
  await on('Телефон и планшет').uncheck(); await page.getByLabel('Только для взрослых').check()
  await page.locator('input[accept]').setInputFiles({ name: 'i.png', mimeType: 'image/png', buffer: readFileSync(new URL('icons/net.png', import.meta.url)) })
  await page.evaluate(() => scrollTo(0, 0)); await shot('m2-novaya'); await press('Сохранить'); await said('Готово')
  await page.locator('#say').evaluate(e => { e.hidden = true }); await shot('m1-spisok')
  let [a] = catalog().apps, [p] = a.packages
  const sum = b => createHash('sha256').update(b).digest('hex')
  assert.deepEqual([a.id, a.adult, p.id, p.code, p.version, p.devices, p.abis, p.minSdk, p.sha256, p.size], ['primer', true, 'a.b', 5, '1.0.5', ['tv'], ['arm64-v8a'], 21, sum(first), first.length])
  assert.equal(sum(Buffer.from(await (await fetch(`${base}/own/${p.urls[0]}`)).arrayBuffer())), p.sha256)
  assert.equal(sum(readFileSync(`${www}/own/${a.icon}`)), a.iconSha256)

  // новая версия: прежний файл стёрт, галочки человека остались; чужой файл не подходит
  await press('Изменить или обновить')
  await pick('other.apk', apk({ id: 'x.y', code: 1, version: '1', phone: true })); await said('другая программа')
  await pick('app.apk', second); await page.getByText('app.apk, ').waitFor(); await press('Сохранить'); await said('Готово')
  ;[a] = catalog().apps
  assert.deepEqual([a.packages.length, a.packages[0].version, a.packages[0].devices, existsSync(`${www}/own/${p.sha256.slice(0, 16)}`)], [1, '1.0.6', ['tv'], false])
  // EXE рядом с APK
  await press('Изменить или обновить'); await pick('App-Setup-2.1.exe', Buffer.alloc(9000, 1)); await page.getByLabel('Версия').waitFor(); await press('Сохранить'); await said('Готово')
  assert.deepEqual(catalog().apps[0].packages.map(x => [x.os, x.version]), [['android', '1.0.6'], ['windows', '2.1']])
  await press('Изменить или обновить'); await press('Убрать'); await said('Убрана')
  assert.deepEqual([catalog().apps, readdirSync(`${www}/own`).sort()], [[], ['catalog.json', 'icons']])
  // настоящий файл, если дали путь
  if (process.env.APK) {
    await press('Добавить программу'); await page.locator('input[type=file]').first().setInputFiles(process.env.APK); await page.getByLabel('Версия').waitFor()
    await page.getByLabel('Название').fill('Настоящая'); await press('Сохранить'); await said('Готово')
    const { urls, sha256, iconSha256, ...rest } = catalog().apps[0].packages[0]; console.log(rest)
  }
  console.log('Страница загрузки на сервер: всё в порядке')
} finally {
  await browser?.close(); nginx.kill(); await new Promise(r => nginx.once('exit', r)); rmSync(dir, { recursive: true, force: true })
}

/** Собирает маленький APK: двоичный AndroidManifest.xml и архив вокруг него. */
function apk({ id, code, version, tv, phone }) {
  const words = [], ids = [0x0101021b, 0x0101021c, 0x0101020c, 0x01010003, 0x0101000e]
  const word = s => { if (!words.includes(s)) words.push(s); return words.indexOf(s) }
  ;['versionCode', 'versionName', 'minSdkVersion', 'name', 'enabled'].forEach(word)
  const u16 = (...n) => Buffer.from(new Uint16Array(n).buffer), u32 = (...n) => Buffer.from(new Uint32Array(n).buffer)
  const open = (tag, attrs = {}) => {
    const list = Object.entries(attrs).map(([k, v]) => Buffer.concat([u32(0xffffffff, word(k), typeof v === 'string' ? word(v) : 0xffffffff), u16(8), Buffer.from([0, typeof v === 'string' ? 3 : 16]), u32(typeof v === 'string' ? word(v) : v)]))
    const body = Buffer.concat([u32(0xffffffff, word(tag)), u16(20, 20, list.length, 0, 0, 0), ...list])
    return Buffer.concat([u16(0x102, 16), u32(16 + body.length, 1, 0xffffffff), body])
  }
  const close = tag => Buffer.concat([u16(0x103, 16), u32(24, 1, 0xffffffff, 0xffffffff, word(tag))])
  const icon = (enabled, ...kinds) => [open('activity-alias', { name: 'X', enabled }), open('intent-filter'), ...['action.MAIN', ...kinds].flatMap(k => { const t = k.startsWith('action') ? 'action' : 'category'; return [open(t, { name: `android.intent.${k}` }), close(t)] }), close('intent-filter'), close('activity-alias')]
  const body = Buffer.concat([open('manifest', { versionCode: code, versionName: version, package: id }), open('uses-sdk', { minSdkVersion: 21 }), close('uses-sdk'),
    ...icon(0xffffffff, ...(tv ? ['category.LEANBACK_LAUNCHER'] : []), ...(phone ? ['category.LAUNCHER'] : [])), ...icon(0, 'category.LAUNCHER'), close('manifest')])
  const texts = words.map(w => Buffer.concat([u16(w.length), Buffer.from(w, 'utf16le'), u16(0)])), at = []
  texts.reduce((n, t) => (at.push(n), n + t.length), 0)
  let strings = Buffer.concat(texts); strings = Buffer.concat([strings, Buffer.alloc(-strings.length & 3)])
  const pool = Buffer.concat([u16(1, 28), u32(28 + at.length * 4 + strings.length, at.length, 0, 0, 28 + at.length * 4, 0), u32(...at), strings])
  const map = Buffer.concat([u16(0x180, 8), u32(8 + ids.length * 4, ...ids)])
  const xml = Buffer.concat([u16(3, 8), u32(8 + pool.length + map.length + body.length), pool, map, body])
  const parts = [], list = []
  let from = 0
  for (const [name, data, packed] of [['AndroidManifest.xml', xml, 8], ['lib/arm64-v8a/libx.so', Buffer.from('so'), 0]]) {
    const d = packed ? deflateRawSync(data) : data, n = Buffer.from(name), info = Buffer.concat([u16(20, 0, packed, 0, 0), u32(0, d.length, data.length), u16(n.length, 0)])
    parts.push(Buffer.concat([u32(0x04034b50), info, n, d])); list.push(Buffer.concat([u32(0x02014b50), u16(20), info, u16(0, 0, 0), u32(0, from), n])); from += parts.at(-1).length
  }
  const table = Buffer.concat(list)
  return Buffer.concat([...parts, table, u32(0x06054b50), u16(0, 0, 2, 2), u32(table.length, from), u16(0)])
}
