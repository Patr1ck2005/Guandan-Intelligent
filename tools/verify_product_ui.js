// Browser acceptance against an isolated, Project Hub managed preview.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { randomUUID } = require('node:crypto')
const { chromium, devices } = require('../frontend/node_modules/playwright')

const base = 'http://127.0.0.1:8766'
const toolsOnly = process.argv.includes('--tools-only')
const data = process.argv[2] || 'instance/product-preview'
if (!/^instance\/product-[a-z0-9-]+$/i.test(data)) throw Error('Use an isolated product preview data directory')
const users = JSON.parse(fs.readFileSync(data + '/private/development-accounts.json', 'utf8'))
const out = data + '/ui-acceptance'
fs.mkdirSync(out, { recursive: true })
const receipt = { started: new Date().toISOString(), checks: [], errors: [], status: 'running', scope: toolsOnly ? 'tools' : 'all' }

async function api(page, path, body) {
  const options = body === undefined ? {} : { data: body, headers: { 'X-CSRFToken': page.qaCsrf } }
  const response = await page.request[body === undefined ? 'get' : 'post'](base + '/api/v1' + path, options)
  const result = await response.json()
  assert(response.ok(), path + ' → ' + response.status() + ' ' + (result.error?.code || ''))
  return result
}

async function task(page, id) {
  for (let i = 0; i < 150; i++) {
    const value = await api(page, '/tasks/' + id)
    if (value.status === 'complete') return value.result
    assert(['queued','running'].includes(value.status), 'task ' + value.status + ': ' + value.error)
    await new Promise(resolve => setTimeout(resolve, 200))
  }
  throw Error('Task did not complete')
}

const button = (page, name) => page.getByRole('button', { name, exact: typeof name === 'string' })
const activate = (page, locator) => page.qaTouch ? locator.tap() : locator.click()
async function clickCommand(page, name, expectedCards) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/commands')),
      activate(page, button(page,name)),
    ])
    const result = await response.json()
    if (expectedCards) assert.deepEqual(response.request().postDataJSON().card_ids, expectedCards)
    if (response.ok()) return result
    // A separate user changed lobby presence or readiness. Reassess the visible
    // state, just as a player would. Never retry a disputed card action.
    if (result.error?.code !== 'state_conflict' || !['准备','开局'].includes(name)) {
      throw Error('command ' + name + ' rejected: ' + result.error?.code + ' ' + result.error?.message)
    }
    await page.getByRole('status').filter({hasText:'局面已更新'}).first().waitFor()
  }
  throw Error('Concurrent lobby update persisted: ' + name)
}

async function login(page, user) {
  await page.goto(base + '/login')
  await page.getByLabel('用户名').fill(user.name)
  await page.getByLabel('密码', { exact: true }).fill(user.password)
  await button(page, '登录').click()
  await page.getByRole('heading', { name: '今天，打哪一桌？' }).waitFor()
  page.qaCsrf = (await api(page, '/session')).csrf_token
}

async function checkRooms(pages) {
  const host = pages[0]
  await host.screenshot({ path: out + '/lobby-desktop.png', fullPage: true })
  await button(host, '开始练习').click()
  await host.waitForURL('**/rooms/*')
  await host.getByRole('heading', { name: '我的手牌' }).waitFor()
  assert.equal(await host.getByRole('region', {name:'我的手牌'}).locator('[data-card-id]').count(),27)
  await button(host,'结束牌桌').click()
  await clickCommand(host,'确认结束')
  await host.getByRole('heading', {name:'今天，打哪一桌？'}).waitFor()
  receipt.checks.push('入场与一键独立练习，27 张手牌')

  await button(host, '创建牌桌').click()
  await host.getByLabel('牌桌名称').fill('新版验收四人桌')
  await host.getByLabel('AI 补位').selectOption('blind')
  await button(host, '创建好友桌').click()
  await host.waitForURL('**/rooms/*')
  const rid = new URL(host.url()).pathname.split('/').at(-1)
  await host.reload()
  const [rotated] = await Promise.all([
    host.waitForResponse(response => response.request().method() === 'POST' && response.url().endsWith('/invite')),
    button(host, '生成新邀请').or(button(host, '生成邀请')).click(),
  ])
  assert(rotated.ok(), 'Room invitation was not refreshed')
  const refreshed = (await rotated.json()).invite
  const invite = host.getByLabel('邀桌链接')
  await host.waitForFunction(token => document.querySelector('.invite-box input')?.value.endsWith('#table=' + encodeURIComponent(token)),refreshed)
  const link = await invite.inputValue()
  for (let i = 1; i < pages.length; i++) {
    const client = pages[i]
    await client.goto(link)
    await button(client,'加入').click()
    await client.waitForURL('**/rooms/' + rid)
    await clickCommand(client, new RegExp('^' + (i + 1) + ' 号席'))
  }
  for (const page of pages) await clickCommand(page,'准备')
  await clickCommand(host,'开局')
  for (let seat = 0; seat < pages.length; seat++) {
    const page = pages[seat]
    const room = await api(page, '/rooms/' + rid)
    assert.equal(room.game.hand.length,27)
    assert.equal(room.seat,seat)
    assert.equal(Object.keys(room.game.other_hand_sizes).length,3)
    assert.equal(Object.hasOwn(room.game,'hands'),false)
    await page.getByRole('heading',{name:'我的手牌'}).waitFor()
  }
  await pages[1].screenshot({ path: out + '/table-mobile.png', fullPage: true })
  await host.screenshot({ path: out + '/table-desktop.png', fullPage: true })
  for (const page of pages) assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))
  receipt.checks.push('邀请码刷新恢复、四个浏览器上下文入座、27 张起手与本人视角')

  const mobile = pages[1]
  await mobile.context().setOffline(true)
  await mobile.getByText('连接中断，请检查网络后重试',{exact:true}).waitFor()
  await mobile.context().setOffline(false)
  await mobile.getByText('连接中断，请检查网络后重试',{exact:true}).waitFor({state:'hidden'})
  await mobile.reload()
  assert.equal((await api(pages[1],'/rooms/' + rid)).seat,1)
  let sent = 0
  let checkedReplay = false
  let landed = await api(host, '/rooms/' + rid)
  const firstPlayer = pages[landed.game.current_player]
  for (; sent < 240 && !landed.game.round_over; sent++) {
    const player = pages[landed.game.current_player]
    const request = await api(player, '/rooms/' + rid + '/analyze', { kind: 'blind', state_revision: landed.state_revision })
    const result = (await task(player, request.task_id)).value
    const ids = result.choice?.card_ids || []
    await player.locator('.classic-table[data-state-revision="' + landed.state_revision + '"]').waitFor()
    if (result.pass_chosen || !ids.length) await clickCommand(player,'过牌')
    else {
      for (const id of ids) {
        const card = player.locator('.hand-panel [data-card-id="' + id + '"]')
        await activate(player,card)
        await player.locator('.hand-panel [data-card-id="' + id + '"][aria-pressed="true"]').waitFor({timeout:2000}).catch(async () => {
          const selected = await player.locator('.hand-panel [aria-pressed="true"][data-card-id]').evaluateAll(nodes => nodes.map(node => node.dataset.cardId))
          throw Error('Card ' + id + ' was not selected on turn ' + (sent + 1) +
            ' at seat ' + landed.game.current_player + ' (touch: ' + player.qaTouch + ', selected: ' + selected.join(', ') + ')')
        })
      }
      await clickCommand(player, '出牌 ' + ids.length + ' 张', ids)
    }
    landed = await api(host, '/rooms/' + rid)
    if (sent % 20 === 19) console.log('已完成 ' + (sent + 1) + ' 手浏览器操作')
    if (!checkedReplay && sent === 0) {
      const previous = landed.state_revision - 1
      const denied = await host.request.post(base + '/api/v1/rooms/' + rid + '/analyze', {
        data: { kind:'blind', state_revision:previous }, headers:{ 'X-CSRFToken':host.qaCsrf },
      })
      assert.equal(denied.status(),409)
      checkedReplay = true
    }
  }
  assert(landed.game.round_over && sent > 25, 'first round did not settle')
  receipt.moves = sent
  receipt.checks.push('四账号通过界面打完整局，旧版本分析已拒绝，刷新重连保留座位')

  await host.getByRole('link',{name:'复盘本桌'}).click()
  await button(host,'查看第 1 局').click()
  await host.getByText('0 / ' + sent + ' 步', {exact:true}).waitFor()
  await button(host,'下一步').click()
  await host.getByText('1 / ' + sent + ' 步', {exact:true}).waitFor()
  await button(host,'到结算').click()
  await host.getByText(sent + ' / ' + sent + ' 步', {exact:true}).waitFor()
  await host.screenshot({ path: out + '/replay-desktop.png', fullPage: true })
  await firstPlayer.goto(base + '/replays?room=' + rid + '&round=1&step=0')
  await button(firstPlayer,'比较这一步的候选').click()
  await firstPlayer.locator('.candidates li').first().waitFor()
  await host.goto(base + '/rooms/' + rid)
  for (const page of pages) await api(page, '/rooms/' + rid + '/presence', { online:true })
  await clickCommand(host,'开始下一局')
  const next = await api(host,'/rooms/' + rid)
  assert.equal(next.game.round,2)
  if (next.status === 'tribute') {
    for (const page of pages) {
      const state = await api(page,'/rooms/' + rid)
      const legal = state.game.pending_returns[0]?.legal_ids?.[0]
      if (legal !== undefined) {
        // Another return may have advanced the room. The first actor may
        // also still be looking at the completed round's replay.
        await page.goto(base + '/rooms/' + rid)
        await activate(page,page.locator('.hand-panel [data-card-id="' + legal + '"]'))
        await clickCommand(page,'还贡')
        receipt.tributeReturns = (receipt.tributeReturns || 0) + 1
      }
    }
  }
  assert.equal((await api(host,'/rooms/' + rid)).status,'active')
  receipt.checks.push('局后逐手复盘、第一步与结算可跳转、下一局完成进贡流程')

  return rid
}

async function main() {
  const browser = await chromium.launch()
  const pages = []
  try {
    for (let i = 0; i < users.length; i++) {
      const ctx = await browser.newContext(i % 2 ? devices['Pixel 7'] : { viewport: { width: 1440, height: 1000 } })
      const page = await ctx.newPage()
      page.qaTouch = Boolean(i % 2)
      page.setDefaultTimeout(18000)
      page.on('pageerror', error => receipt.errors.push(error.message))
      page.on('response', res => { if (res.status() >= 500) receipt.errors.push(res.status() + ' ' + new URL(res.url()).pathname) })
      await login(page, users[i])
      pages.push(page)
    }
    const host = pages[0]
    const rid = toolsOnly ? null : await checkRooms(pages)
    await host.getByRole('link',{name:'竞技场',exact:true}).click()
    await button(host,'随机发牌').click()
    await button(host,'开始推演').click()
    const simulator = host.locator('section.panel:visible').filter({has:host.getByRole('heading',{name:'私人模拟牌桌'})})
    await simulator.locator('button[data-card-id]').first().click()
    await button(host,'模拟出牌').click()
    await button(host,'模拟过牌').waitFor({ state:'visible' })
    await button(host,'模拟过牌').click()
    await button(host,'比较当前局面').click()
    await host.locator('.analysis-result').first().waitFor()
    await button(host,'确定推演').click()
    await button(host,'比较当前局面').click()
    await host.locator('.analysis-result:visible').first().waitFor()
    await button(host,'真实牌桌').click()
    await button(host,'载入场景牌桌').click()
    await host.getByRole('heading',{name:'私人模拟牌桌'}).waitFor()
    await button(host,'打开教练').click()
    const coach = host.locator('.coach:visible')
    await coach.getByLabel('模型服务').selectOption('bai')
    await coach.getByLabel('付费来源').selectOption('personal')
    await button(host,'冻结此局面').click()
    await host.getByText(/教学快照 ·/).waitFor()
    receipt.checks.push('竞技场三个模式实际运行、冻结教练快照')

    await host.getByRole('link',{name:'设置',exact:true}).click()
    await host.getByLabel('模型服务').selectOption('bai')
    await host.getByLabel('付费来源').selectOption('personal')
    await button(host,'保存默认值').click()
    await host.getByText('已保存模型默认值。').waitFor()
    await host.getByLabel('Key 所属服务').selectOption('bai')
    await host.getByLabel('新 Key').fill('synthetic-preview-only')
    await button(host,'保存 Key').click()
    await host.getByText('已保存 Key，可以替换或撤销。').waitFor()
    await button(host,'撤销').click()
    await button(host,'确认撤销').click()
    await host.getByText('个人 Key 已撤销。').waitFor()
    await host.getByRole('link',{name:'管理',exact:true}).click()
    await button(host,'生成一次性邀请').click()
    await host.getByLabel('一次性邀请码').waitFor()
    const token = await host.getByLabel('一次性邀请码').inputValue()
    const newContext = await browser.newContext()
    const redeemed = await newContext.newPage()
    await redeemed.goto(base + '/login')
    await button(redeemed,'有邀请码？兑换账号').click()
    await redeemed.getByLabel('账号邀请码').fill(token)
    await redeemed.getByLabel('用户名').fill('dev-redeem-' + randomUUID().slice(0,8))
    await redeemed.getByLabel('密码',{exact:true}).fill('synthetic-invitation-acceptance')
    await button(redeemed,'创建账号').click()
    await redeemed.getByRole('heading',{name:'今天，打哪一桌？'}).waitFor()
    if (rid) assert.equal((await redeemed.request.get(base + '/api/v1/replays/' + rid + '/1/0')).status(),404)
    assert.equal((await redeemed.request.get(base + '/api/v1/admin/users')).status(),403)
    await newContext.close()
    receipt.checks.push('个人默认值，凭证保存与撤销，管理员邀请和普通用户越权拒绝')

    await host.getByRole('link',{name:'评测',exact:true}).click()
    await host.getByLabel('题目上限（0 为全部）').fill('1')
    await button(host,'开始场景基准').click()
    await host.getByText(/历史记录 #/).waitFor()
    await button(host,'历史与导出').click()
    await host.locator('.history-list button').first().click()
    await host.getByRole('link',{name:'导出 CSV'}).waitFor()
    await button(host,'基准图表').click()
    await host.getByRole('heading',{name:'排行榜'}).waitFor()
    receipt.checks.push('管理评测提交、完成记录、历史、导出入口和分期图表')
    assert.deepEqual(receipt.errors,[])
    receipt.status = 'passed'
  } catch (e) {
    receipt.status = 'failed'
    receipt.error = e.message
    throw e
  } finally {
    fs.writeFileSync(out + (toolsOnly ? '/tools-receipt.json' : '/receipt.json'), JSON.stringify(receipt,null,2))
    await browser.close()
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1 })
