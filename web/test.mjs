// From web/: npm run build && npm run e2e. Only a private, disposable practice server is used.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright-core'

const root = resolve(import.meta.dirname, '..')
const chrome = process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const button = (ui, name) => ui.getByRole('button', { name, exact: typeof name === 'string' })
const practice = new Set()
const faults = []
const utterance = '我想听听三号的解释'
const privateNote = '仅我可见的判断'

function startServer() {
  assert(existsSync(resolve(root, 'web/dist/index.html')), '请先在 web 目录运行 npm run build')
  const python = resolve(root, '.venv/bin/python')
  const proc = spawn(
    python,
    // Test-only deals ensure speech and an actionable first night on both boards.
    ['-c', `
import uvicorn
from game import server
from game.engine import Game
server.Game = lambda size, human, **kw: Game(size, human, seed=13 if size == 9 else 0, **kw)
uvicorn.run(server.app, host="127.0.0.1", port=0, access_log=False)
`],
    { cwd: root, env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' } },
  )
  const url = new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('练习服务未就绪')), 12000)
    let log = ''
    proc.once('error', reject)
    proc.once('exit', () => {
      clearTimeout(timer)
      reject(new Error(log))
    })
    proc.stderr.on('data', (data) => {
      log += data.toString()
      const match = log.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/)
      if (match) {
        clearTimeout(timer)
        resolve(match[1])
      }
    })
  })
  return { proc, url }
}

async function instrument(page, origin, local) {
  page.on('pageerror', (e) => faults.push(e.message))
  page.on('response', (res) => {
    if (res.status() >= 400) faults.push(res.status() + ' ' + res.url())
  })
  // Never hit the login check, create a Codex table, or advance an unknown game.
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    const key = req.headers()['x-table']
    if (new URL(req.url()).origin === origin) {
      if (path === '/api/status') return route.fulfill({ json: { codex: false, asr: local } })
      if (path === '/api/asr' && local && req.postDataBuffer()?.length > 640) {
        return route.fulfill({ json: { text: utterance + '，过麦' } })
      }
      if (path === '/api/deal' && req.postDataJSON()?.mode === 'practice') {
        const response = await route.fetch()
        const data = await response.json()
        if (data.state?.mode === 'practice') practice.add(data.key)
        return route.fulfill({ response })
      }
      if (['/api/step', '/api/table', '/api/leave'].includes(path) && practice.has(key)) {
        if (req.postData()?.includes(privateNote)) faults.push('私人笔记被随操作上传')
        if (path === '/api/leave') practice.delete(key)
        return route.continue()
      }
    }
    faults.push('阻止了非练习请求 ' + path)
    await route.abort()
  })
  await page.addInitScript((phrase) => {
    // Mock speech devices only. The offline path still traverses the real AudioWorklet.
    Object.defineProperty(window, 'speechSynthesis', {
      value: {
        getVoices: () => [],
        cancel() {},
        speak(line) {
          setTimeout(() => line.onend?.(), 15)
        },
      },
    })
    window.SpeechRecognition = class {
      start() {
        setTimeout(
          () =>
            this.onresult?.({
              results: [{ 0: { transcript: window.replies?.shift() || phrase + '，过麦' }, isFinal: true }],
            }),
          90,
        )
      }
      abort() {}
      stop() {
        this.onend?.()
      }
    }
    navigator.mediaDevices.getUserMedia = async () => {
      const audio = new AudioContext()
      await audio.resume()
      const tone = audio.createOscillator()
      const sink = audio.createMediaStreamDestination()
      tone.connect(sink)
      tone.start()
      tone.stop(audio.currentTime + 0.6)
      setTimeout(() => audio.close(), 5000)
      return sink.stream
    }
  }, utterance)
}

async function checkWidth(page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  assert(overflow <= 1, '页面水平溢出 ' + overflow + 'px')
}

async function identity(page, size) {
  const confirm = button(page.locator('dialog'), /确认身份|继续游戏/)
  await confirm.waitFor()
  assert.equal(await page.locator('.seat').count(), size)
  await checkWidth(page)
  await confirm.click()
}

async function act(page, click) {
  const [reply] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/step') && r.request().postDataJSON()?.action),
    click(),
  ])
  assert.equal(reply.status(), 200, '提交操作失败')
  return reply.request().postDataJSON().action
}

async function play(browser, origin, size) {
  const mobile = size === 12
  const page = await browser.newPage({
    viewport: mobile ? { width: 375, height: 812 } : { width: 1440, height: 920 },
    hasTouch: mobile,
    isMobile: mobile,
    reducedMotion: 'reduce',
    serviceWorkers: 'block',
  })
  page.setDefaultTimeout(6500)
  await instrument(page, origin, mobile)
  try {
    await page.goto(origin)
    await button(page, new RegExp('^' + size + '\\s*人')).click()
    await page.getByLabel('我的座位').selectOption('6')
    await page.getByLabel('玩家模式').selectOption('practice')
    assert.equal(
      await page.getByRole('switch', { name: '警长竞选' }).getAttribute('aria-checked'),
      String(mobile),
    )
    await checkWidth(page)
    await button(page, '游戏规则').click()
    await button(page, '知道了').click()
    await button(page, '声音与设置').click()
    await page.getByLabel('播放速度').selectOption('1.5')
    await button(page, '试听').click()
    await button(page, '试麦').click()
    await page.locator('dialog .sample').filter({ hasText: utterance }).waitFor()
    assert.equal(await button(page, '试麦').isVisible(), true)
    await button(page, '完成').click()
    await button(page, '开始游戏').click()
    await identity(page, size)
    await button(page, '暂停').click()
    await page.getByText('对局已暂停').waitFor()
    await button(page, '离开对局').click()
    await button(page.locator('dialog'), '继续游戏').click()
    await button(page.locator('.dock'), '继续').click()

    const review = page.locator('dialog').getByText('对局复盘', { exact: true })
    const dock = page.locator('.dock')
    const fast = button(page, '快进')
    let resumed = false,
      speeches = 0,
      choices = 0,
      skips = 0
    for (let i = 0; i < 100; i++) {
      if (
        (await fast.isVisible()) &&
        (await fast.isEnabled()) &&
        (await fast.getAttribute('aria-pressed')) === 'false'
      ) {
        await fast.click({ timeout: 1000 }).catch(async (e) => {
          // Playback can reach the next user prompt while Playwright is waiting for a stable button.
          if (!(await review.isVisible()) && !(await dock.locator('.prompt').isVisible())) throw e
        })
        skips++
      }
      await review.or(dock.locator('.prompt')).or(button(dock, '重试')).first().waitFor()
      if (await review.isVisible()) break
      assert.equal(await button(dock, '重试').count(), 0, await dock.innerText())
      await checkWidth(page)
      if (!resumed) {
        const prompt = await dock.locator('.prompt').innerText()
        const restore = page.waitForResponse((r) => r.url().endsWith('/api/table'))
        await page.reload()
        assert.equal((await restore).status(), 200)
        await identity(page, size)
        await dock.locator('.prompt').waitFor()
        assert.equal(await dock.locator('.prompt').innerText(), prompt)
        await button(page, '私人笔记').click()
        await page.locator('dialog textarea').fill(privateNote)
        await button(page.locator('dialog'), '关闭').click()
        resumed = true
      }
      if (await dock.locator('.writer').isVisible()) {
        if (speeches === 0) {
          const spoken = await act(page, () => button(dock, '开麦').click())
          assert.equal(spoken.text, utterance, '句末过麦应仅提交发言内容')
        } else if (speeches === 1) {
          const pass = await act(page, () => button(dock, '过麦').click())
          assert.equal(pass.text, '过。')
        } else {
          await dock.getByRole('textbox').fill('我会结合票型再看一轮。')
          await act(page, () => button(dock, '发送').click())
        }
        speeches++
      } else {
        const options = dock.locator('.choices button:not(.choice-mic)')
        const stay = button(dock, '继续竞选')
        const pick = (await stay.isVisible()) ? stay : options.first()
        await pick.click()
        if (!choices) {
          await button(dock, '取消').click()
          assert.equal(await dock.locator('.confirm').count(), 0)
          await pick.click()
        }
        if (!mobile && !choices) {
          const chosen = (await button(dock, /^确认/).textContent()).replace(/^确认/, '')
          await button(dock, '取消').click()
          await page.evaluate((label) => {
            window.replies = [label, '确认']
          }, chosen)
          const action = await act(page, () => button(dock, '语音操作').click())
          assert('target' in action || action.save, '语音选择应经过二次确认')
        } else {
          await act(page, () => button(dock, /^确认/).click())
        }
        choices++
      }
    }
    assert(await review.isVisible(), '未进入复盘')
    assert(resumed && speeches && choices && skips, '缺少模拟操作')
    await checkWidth(page)
    const dialog = page.locator('dialog')
    assert.equal(await dialog.locator('.review-grid button').count(), size)
    assert.equal(await dialog.locator('.review-grid b.danger').count(), size / 3)
    await button(dialog, '票型').click()
    await dialog.locator('.review-grid button').nth(5).click()
    await dialog.getByText(privateNote, { exact: true }).waitFor()
    await button(dialog, '全局记录').click()
    assert((await dialog.locator('.review-log').innerText()).includes(utterance))
    await page.keyboard.press('Escape')
    await page.locator('dialog').waitFor({ state: 'hidden' })
    await button(page, '查看复盘').click()
    await review.waitFor()
    await page.keyboard.press('Escape')
    const leave = page.waitForResponse((r) => r.url().endsWith('/api/leave'))
    await button(page, '离开对局').click()
    assert.equal((await leave).status(), 200)
    await button(page, '开始游戏').waitFor()
    assert.deepEqual(faults, [])
    console.log(
      size + ' 人练习局通过，发言 ' + speeches + ' 次，确认操作 ' + choices + ' 次，快进 ' + skips + ' 次',
    )
  } catch (e) {
    console.error(
      await page
        .locator('body')
        .innerText()
        .then((v) => v.slice(-750)),
      faults,
    )
    throw e
  } finally {
    await page.close()
  }
}

const server = startServer()
let browser
try {
  const origin = await server.url
  browser = await chromium.launch({
    executablePath: chrome,
    headless: true,
    args: ['--mute-audio', '--use-fake-device-for-media-stream'],
  })
  for (const size of [9, 12]) await play(browser, origin, size)
  assert.equal(practice.size, 0, '练习局没有正常退出')
} finally {
  await browser?.close()
  server.proc.kill('SIGTERM')
}
