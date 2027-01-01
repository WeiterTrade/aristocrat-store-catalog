// node test_get.mjs [снимок.png]: общая ссылка с сайта. Первое место не отвечает, скачивание идёт со второго.
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 390, height: 700 }, deviceScaleFactor: 2 })).newPage()
const urls = ['https://github.com/me/cat/releases/download/v/a.zip', 'https://gitflic.ru/project/me/files/release/1/file/2', 'https://store.test/0123/a.zip']
let down = [0], got
await page.route('**/*', r => {
  const u = r.request().url(), n = urls.indexOf(u)
  if (n >= 0) { if (down.includes(n)) return r.abort(); if (r.request().method() === 'GET') got = n; return r.fulfill({ headers: { 'content-disposition': 'attachment; filename=a.zip' }, body: 'zip' }) }
  if (u.endsWith('links.json')) return r.fulfill({ json: { arhiv: { name: 'Мой архив', version: '1.4', size: 13002342, urls } } })
  return r.fulfill({ contentType: 'text/html', body: readFileSync(new URL('server/get.html', import.meta.url)) })
})
for (const [off, want] of [[[], 0], [[0], 1], [[0, 1], 2]]) {
  down = off
  const load = page.waitForEvent('download')
  await page.goto('https://store.test/get/?arhiv'); await load
  assert.equal(got, want); assert.equal(await page.locator('#go').getAttribute('href'), urls[want])
  if (want === 1 && process.argv[2]) await page.screenshot({ path: process.argv[2] })
}
for (const bad of ['net', '__proto__', '']) { await page.goto(`https://store.test/get/?${bad}`); await page.getByText('больше нет').waitFor() }
await browser.close()
console.log('Общая ссылка: всё в порядке')
