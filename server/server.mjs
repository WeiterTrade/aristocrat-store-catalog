// Папка магазина на своём сервере: раздаёт файлы, сама забирает новые и принимает программы, которые лежат только здесь.
// Один файл без зависимостей, нужен Node.js 22 или новее. На Windows всё ставит server/install.ps1.
//   node server.mjs <папка данных>             работать
//   node server.mjs <папка данных> --password  записать пароль страницы /manage/ (из STORE_SECRET или со входа)
//   node server.mjs <папка данных> --address   напечатать адрес из сертификата
//   node server.mjs <папка данных> --once      один раз забрать файлы и выйти
// В папке данных: settings.json { port, base, certs, password } и www (то, что видно снаружи).
//   certs: папка с сертификатами PEM, где в одном файле и ключ. Пусто: http, и только на этом компьютере (для проверок).
import { X509Certificate, createHash, randomBytes, scryptSync, timingSafeEqual } from 'node:crypto'
import { appendFileSync, createReadStream, createWriteStream, existsSync, mkdirSync, readFileSync, readdirSync, renameSync, statSync, writeFileSync } from 'node:fs'
import { mkdir, readFile, readdir, rename, rm, stat, statfs, utimes } from 'node:fs/promises'
import http from 'node:http'
import https from 'node:https'
import net from 'node:net'
import path from 'node:path'
import tls from 'node:tls'
import { Transform } from 'node:stream'
import { pipeline } from 'node:stream/promises'

const [home, command] = process.argv.slice(2)
const settingsFile = path.join(home, 'settings.json')
const settings = JSON.parse(readFileSync(settingsFile, 'utf8').replace(/^\uFEFF/, ''))
const www = path.join(home, 'www'), fresh = path.join(home, 'new'), own = path.join(www, 'own')
const GB = 1024 ** 3, LARGEST = GB
const SPARE = (settings.spareGb ?? 5) * GB // столько места на диске не занимаем никогда
const local = /^http:\/\/127\.0\.0\.1:\d+(\/|$)/.test(settings.base ?? '') // каталог на этом же компьютере бывает только в проверках
const journal = path.join(home, 'log.txt')
function log(...text) {
  const line = [new Date().toISOString().slice(0, 19), ...text].join(' ')
  console.log(line)
  try { if (existsSync(journal) && statSync(journal).size > 1e6) renameSync(journal, `${journal}.old`); appendFileSync(journal, line + '\n') } catch {}
}
const room = async () => { const { bavail, bsize } = await statfs(home); return bavail * bsize - SPARE }
const temporary = () => path.join(fresh, randomBytes(8).toString('hex'))
/** В Windows файл нельзя заменить, пока его открыл антивирус. Это доли секунды, поэтому пробуем ещё. */
async function put(from, to) {
  await mkdir(path.dirname(to), { recursive: true })
  for (let n = 1; ; n++) try { return await rename(from, to) } catch (e) { if (n === 10 || !['EPERM', 'EBUSY', 'EACCES'].includes(e.code)) throw e; await new Promise(r => setTimeout(r, 100 * n)) }
}

// ---- Забрать файлы ----
async function load(url, file) {
  const stop = new AbortController()
  let timer
  const wait = () => { clearTimeout(timer); timer = setTimeout(() => stop.abort(new Error('сервер замолчал')), 30_000) }
  wait()
  try {
    if (!local && !url.startsWith('https://')) throw new Error('нужен https')
    const r = await fetch(url, { signal: stop.signal })
    if (!r.ok) throw new Error(`ответ ${r.status}`)
    if (!local && !r.url.startsWith('https://')) throw new Error('нужен https')
    const sum = createHash('sha256')
    await pipeline(r.body, new Transform({ transform(part, _, next) { wait(); sum.update(part); next(null, part) } }), createWriteStream(file), { signal: stop.signal })
    return sum.digest('hex')
  } finally { clearTimeout(timer) }
}
const exists = file => stat(file).then(() => true, () => false)
const sumOf = async file => { const sum = createHash('sha256'); await pipeline(createReadStream(file), sum); return sum.digest('hex') }

async function sync() {
  const base = settings.base.replace(/\/+$/, ''), got = {}
  for (const name of ['files.txt', 'catalog.json', 'links.json', 'server/get.html', 'server/tv.html', 'server/manage.html']) await load(`${base}/${name}`, got[name] = temporary())
  const catalog = JSON.parse(await readFile(got['catalog.json'], 'utf8'))
  JSON.parse(await readFile(got['links.json'], 'utf8'))
  let failed = 0
  const wanted = new Set()
  for (const line of (await readFile(got['files.txt'], 'utf8')).split('\n').filter(Boolean)) {
    const [name, sum, ...urls] = line.split(/\s+/)
    // Только имя вида 0123456789abcdef/файл: за пределы папки список вывести не может.
    if (!/^[0-9a-f]{16}\/[A-Za-z0-9_+-][A-Za-z0-9._+-]*$/.test(name)) { log('Странное имя:', name); failed++; continue }
    wanted.add(name.slice(0, 16))
    const file = path.join(www, name)
    if (await exists(file)) continue
    if (await room() < LARGEST) { log('Мало места на диске, новые файлы не забираю'); failed++; break }
    let done = false
    for (const url of urls) {
      const part = temporary()
      try { if (await load(url, part) !== sum) throw new Error('сумма не сошлась'); await put(part, file); done = true; log('Скачан', name); break } catch (e) { log('Не скачался', name, e.cause?.code ?? e.message); await rm(part, { force: true }) }
    }
    failed += !done
  }
  for (const { icon, iconSha256 } of catalog.apps) {
    if (!/^icons\/[A-Za-z0-9_-][A-Za-z0-9._-]*$/.test(icon ?? '')) continue
    const file = path.join(www, icon), part = temporary()
    if (await exists(file) && (!iconSha256 || await sumOf(file) === iconSha256)) continue
    await load(`${base}/${icon}`, part).then(() => put(part, file)).catch(e => { log('Не скачалась', icon, e.message); failed++ })
  }
  await put(got['server/get.html'], path.join(www, 'get/index.html')); await put(got['links.json'], path.join(www, 'get/links.json'))
  await put(got['server/tv.html'], path.join(www, 'tv/index.html')); await put(got['server/manage.html'], path.join(www, 'manage/index.html'))
  await put(got['catalog.json'], path.join(www, 'catalog.json'))
  // Прежние версии убираем через три дня после того, как они пропали из списка.
  if (!failed) for (const name of await readdir(www)) {
    if (!/^[0-9a-f]{16}$/.test(name)) continue
    const folder = path.join(www, name), now = new Date()
    if (wanted.has(name)) await utimes(folder, now, now)
    else if (now - (await stat(folder)).mtime > 3 * 86400_000) { await rm(folder, { recursive: true, force: true }); log('Убран', name) }
  }
  await rm(got['files.txt'], { force: true })
  return failed
}

// ---- Раздавать ----
const TYPES = { '.html': 'text/html; charset=utf-8', '.json': 'application/json; charset=utf-8', '.png': 'image/png', '.webp': 'image/webp', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml', '.apk': 'application/vnd.android.package-archive' }
/** Путь из адреса или null. Части пути простые: ни точек в начале, ни двоеточий, ни обратных черт. */
function pathOf(url) {
  let text
  try { text = decodeURIComponent(url.split('?')[0]) } catch { return null }
  const parts = text.split('/').slice(1), last = parts.at(-1) === '' ? parts.pop() : undefined
  return parts.every(p => /^[\p{L}\p{N}_+()-][\p{L}\p{N} ._+()-]*$/u.test(p) && !/[. ]$/.test(p) && !/^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(p)) ? { parts, folder: last === '' } : null
}
async function give(req, res, file) {
  const info = await stat(file).catch(() => null)
  if (!info?.isFile()) return end(res, 404, 'Такого файла здесь нет')
  const tag = `"${info.size.toString(36)}-${Math.trunc(info.mtimeMs).toString(36)}"`, type = TYPES[path.extname(file).toLowerCase()] ?? 'application/octet-stream'
  const headers = { 'Content-Type': type, ETag: tag, 'Last-Modified': info.mtime.toUTCString(), 'Accept-Ranges': 'bytes', 'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff' }
  if (req.headers['if-none-match'] === tag) return res.writeHead(304, headers).end()
  let from = 0, to = info.size - 1, code = 200
  const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range ?? '')
  if (range && (range[1] || range[2]) && [undefined, tag, headers['Last-Modified']].includes(req.headers['if-range'])) {
    from = range[1] ? Number(range[1]) : Math.max(0, info.size - Number(range[2]))
    if (range[1] && range[2]) to = Math.min(to, Number(range[2]))
    if (from > to) return res.writeHead(416, { 'Content-Range': `bytes */${info.size}` }).end()
    code = 206; headers['Content-Range'] = `bytes ${from}-${to}/${info.size}`
  }
  headers['Content-Length'] = to - from + 1
  res.writeHead(code, headers)
  if (req.method === 'HEAD' || !info.size) return res.end()
  await pipeline(createReadStream(file, { start: from, end: to }), res)
}
function end(res, code, text = '', headers = {}) { res.writeHead(code, { 'Content-Type': 'text/plain; charset=utf-8', ...headers }).end(text) }

// Пароль: имя может быть любым. Верный ответ помним, чтобы не считать долгую сумму на каждый запрос.
const hashOf = (password, salt) => scryptSync(password, Buffer.from(salt, 'hex'), 32, { N: 32768, r: 8, maxmem: 64 * 1024 ** 2 })
let known
const misses = new Map()
function allowed(req) {
  const text = /^Basic (.+)$/i.exec(req.headers.authorization ?? '')?.[1], who = req.socket.remoteAddress
  if (!text || !settings.password) return 401
  const quick = createHash('sha256').update(text).digest()
  if (known && timingSafeEqual(known, quick)) return 0
  const miss = misses.get(who) ?? { count: 0, until: 0 }
  if (miss.until > Date.now()) return 429
  const plain = Buffer.from(text, 'base64').toString(), [salt, hash] = settings.password.split(':')
  if (timingSafeEqual(hashOf(plain.slice(plain.indexOf(':') + 1), salt), Buffer.from(hash, 'hex'))) { known = quick; misses.delete(who); return 0 }
  // Пять ошибок подряд: минута ожидания, дальше каждый раз вдвое дольше, до часа.
  miss.count++
  if (miss.count >= 5) miss.until = Date.now() + Math.min(3600_000, 60_000 * 2 ** (miss.count - 5))
  if (misses.size > 10_000) misses.clear()
  misses.set(who, miss)
  return 401
}

async function receive(req, res, file) {
  const size = Number(req.headers['content-length'])
  if (!Number.isInteger(size)) return end(res, 411)
  if (size > LARGEST) return end(res, 413, '', { Connection: 'close' })
  if (await room() < size) return end(res, 507, '', { Connection: 'close' })
  const part = temporary()
  try { await pipeline(req, createWriteStream(part)); await put(part, file) } catch (e) { await rm(part, { force: true }); throw e }
  end(res, 201)
}

async function answer(req, res) {
  const place = pathOf(req.url), reading = req.method === 'GET' || req.method === 'HEAD'
  if (!place) return end(res, 400)
  const { parts, folder } = place
  if (parts[0] === 'manage') {
    const no = allowed(req)
    if (no) return end(res, no, no === 429 ? 'Слишком много неверных паролей. Подождите.' : 'Нужен пароль', no === 401 ? { 'WWW-Authenticate': 'Basic realm="Aristocrat Store", charset="UTF-8"' } : {})
    if (parts[1] === 'files') {
      const target = path.join(own, ...parts.slice(2))
      if (parts.length < 3 || parts.length > 4) return end(res, 404)
      if (reading) return give(req, res, target)
      if (req.method === 'PUT' && !folder) return receive(req, res, target)
      if (req.method === 'DELETE') { if (!await exists(target)) return end(res, 404); await rm(target, { recursive: true, force: true, maxRetries: 5 }); return res.writeHead(204).end() }
      return end(res, 405)
    }
  }
  if (!reading) return end(res, 405, '', { Connection: 'close' })
  if (!parts.length) return end(res, 302, '', { Location: 'tv/' })
  if (folder) return give(req, res, path.join(www, ...parts, 'index.html'))
  if (['get', 'tv', 'manage'].includes(parts.join('/'))) return end(res, 301, '', { Location: `${parts[0]}/${req.url.includes('?') ? req.url.slice(req.url.indexOf('?')) : ''}` })
  return give(req, res, path.join(www, ...parts))
}
const handler = (req, res) => answer(req, res).catch(e => {
  if (!['ERR_STREAM_PREMATURE_CLOSE', 'ECONNRESET', 'EPIPE'].includes(e.code)) log('Ошибка:', e.code ?? '', e.message)
  res.headersSent ? res.destroy() : end(res, 500, '', { Connection: 'close' })
})

// ---- Сертификат: берём готовый, его продлевает другая программа ----
function certificates() {
  const list = []
  for (const name of readdirSync(settings.certs).filter(n => n.endsWith('.pem')).sort()) try {
    const pem = readFileSync(path.join(settings.certs, name), 'utf8')
    if (!pem.includes('PRIVATE KEY') || !pem.includes('BEGIN CERTIFICATE')) continue
    const cert = new X509Certificate(pem), names = [...(cert.subjectAltName ?? '').matchAll(/(?:DNS|IP Address):([^,\s]+)/g)].map(m => m[1])
    if (cert.validToDate > new Date()) list.push({ pem, names, until: cert.validToDate })
  } catch (e) { log('Сертификат не читается:', name, e.message) }
  return list.sort((a, b) => net.isIP(b.names[0]) - net.isIP(a.names[0])) // без имени приходят те, кто открыл адрес цифрами
}
let named
function options(list) {
  named = new Map(list.flatMap(c => c.names.map(n => [n, tls.createSecureContext({ key: c.pem, cert: c.pem })])))
  return { key: list[0].pem, cert: list[0].pem, minVersion: 'TLSv1.2', SNICallback: (name, done) => done(null, named.get(name)) }
}

async function run() {
  await rm(fresh, { recursive: true, force: true })
  for (const d of [fresh, own]) mkdirSync(d, { recursive: true })
  if (command === '--once') { process.exitCode = await sync() ? 1 : 0; return }
  let server
  if (settings.certs) {
    let list = certificates()
    if (!list.length) throw new Error(`Нет действующего сертификата в папке ${settings.certs}`)
    server = https.createServer(options(list), handler)
    setInterval(() => {
      try {
        const next = certificates()
        if (!next.length || next.map(c => c.pem).join() === list.map(c => c.pem).join()) return
        list = next; server.setSecureContext(options(list)); log('Новый сертификат до', list[0].until.toISOString())
      } catch (e) { log('Сертификат:', e.message) }
    }, 60_000).unref()
  } else server = http.createServer(handler)
  server.requestTimeout = 0 // большой файл может идти дольше пяти минут; молчащих отключает setTimeout
  server.setTimeout(120_000)
  server.maxConnections = 300
  server.on('error', e => { log('Не открылся порт', settings.port, e.code); process.exit(1) })
  server.listen(settings.port, settings.certs ? undefined : '127.0.0.1', () => log('Работает, порт', settings.port))
  if (!settings.base) return
  const turn = async () => {
    try { await sync() } catch (e) { log('Каталог не обновился:', e.cause?.code ?? e.message); for (const f of await readdir(fresh)) if (Date.now() - (await stat(path.join(fresh, f)).catch(() => ({ mtimeMs: Date.now() }))).mtimeMs > 3600_000) await rm(path.join(fresh, f), { force: true }) }
    setTimeout(turn, 15 * 60_000)
  }
  turn()
}

if (command === '--password') {
  const password = process.env.STORE_SECRET ?? readFileSync(0, 'utf8').replace(/\r?\n$/, '')
  if (password.length < 10) { console.error('Пароль короче 10 знаков'); process.exit(1) }
  const salt = randomBytes(16).toString('hex')
  writeFileSync(settingsFile, JSON.stringify({ ...settings, password: `${salt}:${hashOf(password, salt).toString('hex')}` }, null, 1))
} else if (command === '--address') {
  const name = existsSync(settings.certs ?? '') && certificates()[0]?.names[0]
  if (!name) process.exit(1)
  console.log(`https://${name}:${settings.port}`)
} else await run().catch(e => { log(e.message); process.exit(1) })
