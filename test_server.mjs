// node test_server.mjs: сервер магазина целиком: забирает файлы, раздаёт по https, меняет сертификат, держит пароль.
import { execFileSync, spawn } from 'node:child_process'
import { createHash, randomBytes } from 'node:crypto'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, utimesSync, writeFileSync } from 'node:fs'
import http from 'node:http'
import https from 'node:https'
import { tmpdir } from 'node:os'
import path from 'node:path'
import assert from 'node:assert/strict'
const here = import.meta.dirname, dir = mkdtempSync(path.join(tmpdir(), 'server-')), source = path.join(dir, 'source'), home = path.join(dir, 'home'), certs = path.join(dir, 'certs')
for (const d of [path.join(source, 'server'), path.join(source, 'icons'), home, certs]) mkdirSync(d, { recursive: true })
const sum = b => createHash('sha256').update(b).digest('hex'), port = 18443, program = path.join(here, 'server/server.mjs')
const cert = (file, name) => { execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', `${dir}/k`, '-out', `${dir}/c`, '-days', '5', '-subj', '/O=x', '-addext', `subjectAltName=${name}`], { stdio: 'ignore' }); writeFileSync(path.join(certs, file), readFileSync(`${dir}/c`, 'utf8') + readFileSync(`${dir}/k`, 'utf8')) }
const good = randomBytes(300_000), icon = randomBytes(500), id = sum(good).slice(0, 16)
const files = http.createServer((q, r) => { const f = path.join(source, q.url); existsSync(f) ? r.end(readFileSync(f)) : r.writeHead(404).end() }).listen(0, '127.0.0.1')
await new Promise(r => files.once('listening', r))
const base = `http://127.0.0.1:${files.address().port}`
for (const n of ['get/index.html', 'tv/index.html', 'server/manage.html']) { mkdirSync(path.dirname(path.join(source, n)), { recursive: true }); copyFileSync(path.join(here, n), path.join(source, n)) }
writeFileSync(path.join(source, 'good.apk'), good); writeFileSync(path.join(source, 'icons/a.png'), icon); writeFileSync(path.join(source, 'links.json'), '{}')
writeFileSync(path.join(source, 'catalog.json'), JSON.stringify({ apps: [{ icon: 'icons/a.png', iconSha256: sum(icon) }, { icon: '../../x' }] }))
const list = lines => writeFileSync(path.join(source, 'files.txt'), lines.join('\n') + '\n')
// первый адрес не отвечает, второй даёт не тот файл, третий верный; имя с выходом из папки не проходит
list([`${id}/Good-1.apk ${sum(good)} ${base}/net.apk ${base}/icons/a.png ${base}/good.apk`])
cert('address.pem', 'IP:127.0.0.1'); cert('cert.pem', 'DNS:magazin.test')
writeFileSync(path.join(home, 'settings.json'), '\uFEFF' + JSON.stringify({ port, base, certs, spareGb: 0 }))
const once = arg => new Promise(ok => { const p = spawn(process.execPath, [program, home, arg]); let text = ''; p.stdout.on('data', d => { text += d }); p.on('exit', code => ok(code || text.trim())) })
const ask = (url, { method = 'GET', headers = {}, body, host } = {}) => new Promise((ok, no) => {
  const q = https.request({ host: '127.0.0.1', port, path: url, method, headers, rejectUnauthorized: false, servername: host ?? '', agent: false }, r => { const names = r.socket.getPeerCertificate().subjectaltname, parts = []; r.on('data', p => parts.push(p)).on('end', () => ok({ code: r.statusCode, headers: r.headers, body: Buffer.concat(parts), names })) })
  q.on('error', no); q.end(body)
})
let running
const until = async fn => { for (let n = 0; n < 100; n++) { if (await fn().catch(() => false)) return; await new Promise(r => setTimeout(r, 100)) } assert.fail('не дождались') }
try {
  assert.equal(await once('--address'), `https://127.0.0.1:${port}`)
  execFileSync(process.execPath, [program, home, '--password'], { input: 'длинный пароль\r\n' })
  assert.equal(readFileSync(path.join(home, 'settings.json'), 'utf8').includes('длинный'), false)
  running = spawn(process.execPath, [program, home], { stdio: 'inherit' })
  await until(async () => (await ask('/catalog.json')).code === 200)
  const file = `/${id}/Good-1.apk`, whole = await ask(file)
  assert.deepEqual([whole.code, sum(whole.body), whole.headers['content-type'], whole.names], [200, sum(good), 'application/vnd.android.package-archive', 'IP Address:127.0.0.1'])
  const part = await ask(file, { headers: { range: 'bytes=299990-' } })
  assert.deepEqual([part.code, part.headers['content-range'], sum(part.body)], [206, 'bytes 299990-299999/300000', sum(good.subarray(299990))])
  assert.equal((await ask(file, { headers: { range: 'bytes=300000-' } })).code, 416)
  assert.equal((await ask(file, { headers: { 'if-none-match': whole.headers.etag } })).code, 304)
  assert.equal((await ask(file, { method: 'HEAD' })).headers['content-length'], '300000')
  assert.deepEqual([(await ask('/')).headers.location, (await ask('/get?x')).headers.location, (await ask('/get/?x')).code, (await ask('/tv/')).code, sum((await ask('/icons/a.png')).body)], ['tv/', 'get/?x', 200, 200, sum(icon)])
  // за пределы папки не выйти
  for (const bad of ['/../settings.json', '/%2e%2e/settings.json', '/..%5csettings.json', '/own/..%2f..%2fsettings.json', '/settings.json', '/C:/x', '/get/index.html::$DATA', '/%00', '/con']) assert.ok([400, 404].includes((await ask(bad)).code), bad)
  // пароль
  const key = p => ({ authorization: `Basic ${Buffer.from(`имя:${p}`).toString('base64')}` })
  assert.deepEqual([(await ask('/manage/')).code, (await ask('/manage/', { headers: key('длинный пароль') })).code, (await ask('/manage/files/a/b.txt', { method: 'PUT', body: 'x' })).code], [401, 200, 401])
  assert.equal((await ask('/manage/files/a/b.txt', { method: 'PUT', body: 'привет', headers: key('длинный пароль') })).code, 201)
  assert.equal((await ask('/own/a/b.txt')).body.toString(), 'привет')
  assert.equal((await ask('/manage/files/..%2fx', { method: 'PUT', body: 'x', headers: key('длинный пароль') })).code, 400)
  assert.equal((await ask('/manage/files/a/', { method: 'DELETE', headers: key('длинный пароль') })).code, 204)
  assert.equal((await ask('/own/a/b.txt')).code, 404)
  const tries = []
  for (let n = 0; n < 6; n++) tries.push((await ask('/manage/', { headers: key('неверный пароль') })).code)
  assert.deepEqual(tries, [401, 401, 401, 401, 401, 429])
  // имя получает свой сертификат
  assert.equal((await ask('/tv/', { host: 'magazin.test' })).names, 'DNS:magazin.test')
  if (!process.env.FAST) {
    cert('address.pem', 'IP:127.0.0.1,IP:127.0.0.9'); cert('cert.pem', 'DNS:magazin.test,DNS:b.test')
    await new Promise(r => setTimeout(r, 61_500))
    assert.deepEqual([(await ask('/tv/')).names, (await ask('/tv/', { host: 'magazin.test' })).names], ['IP Address:127.0.0.1, IP Address:127.0.0.9', 'DNS:magazin.test, DNS:b.test'])
  }
  running.kill(); await new Promise(r => running.once('exit', r)); running = null
  // прежняя версия уходит через три дня, чужие имена не проходят
  list([`../x ${sum(good)} ${base}/good.apk`]); assert.equal(await once('--once'), 1); assert.ok(existsSync(path.join(home, 'www', id)))
  list([]); assert.notEqual(await once('--once'), 1); assert.ok(existsSync(path.join(home, 'www', id)))
  utimesSync(path.join(home, 'www', id), 1, 1); await once('--once'); assert.equal(existsSync(path.join(home, 'www', id)), false)
  console.log('Сервер магазина: всё в порядке')
} finally { running?.kill(); files.close(); files.closeAllConnections(); await new Promise(r => setTimeout(r, 300)); rmSync(dir, { recursive: true, force: true }) }
