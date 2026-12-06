// Browser test with a synthetic room. No local account, service or database is used.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('../frontend/node_modules/playwright')
const fixture = require('../contracts/examples.json').examples.room.value

const root = path.join(__dirname,'../frontend/dist')
const origin = 'http://127.0.0.1:8766'
const rid = 'classic-layout-test'
const base = '/api/v1'
const viewport = [{width:1440,height:900},{width:390,height:844},{width:320,height:720}]
const imageDir = process.argv[2]
const names = ['青竹','松风','远山','听雨']
const stack = [5,18,31,44,59,72,85,98,53,52,12,25,51,11,24,9,22,2,15,3,4,6,8,10,17,27,28]
const bomb = [7,20,33,46,61,74,87,100]
const showCards = ids => ids.map(id => ({id,display:String(id)}))

function openingRoom() {
  const room = structuredClone(fixture)
  Object.assign(room,{room_id:rid,state_revision:1,name:'松风牌桌',viewer_id:'desk-user',
    status:'active',seat:1,owner:'desk-user',turn_deadline:Date.now()/1000+75,
    members:names.map((name,seat) => ({name,seat,user_id:seat===1?'desk-user':'seat-'+seat,online:true,ready:true,auto:false})),
    allowed_actions:['play','pass','auto','close']})
  Object.assign(room.game,{player_id:1,teammate_id:3,level:7,round:4,trick:5,current_player:1,
    hand:showCards(stack),other_hand_sizes:{0:18,2:14,3:19},levels:[6,7],finished:[],results:[],
    table:{combo:{type:'NORMAL_BOMB',cards:bomb},last_player:0,passes:2,leader:2},
    actions:[
      {seq:2,trick:4,player:1,type:'play',cards:[14],passed_on:null},
      {seq:3,trick:5,player:0,type:'play',cards:bomb,passed_on:null},
      {seq:4,trick:5,player:3,type:'pass',cards:[],passed_on:null},
      {seq:5,trick:5,player:2,type:'pass',cards:[],passed_on:null},
    ], pending_returns:[],round_over:false})
  return room
}

async function check(browser, size) {
  const mobile = size.width < 641
  const page = await browser.newPage({viewport:size,isMobile:mobile,hasTouch:mobile})
  const errors = []
  const writes = []
  let room = openingRoom()
  page.on('pageerror',error => errors.push(error.message))
  const activate = locator => mobile ? locator.tap() : locator.click()
  await page.route(origin + '/**',async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname.startsWith(base)) {
      let json = {}
      if (url.pathname===base+'/session') json={user:{id:'desk-user',name:'松风',role:'user'},csrf_token:'synthetic'}
      if (url.pathname===base+'/catalog') json={api_version:'1.0.0',rules_version:'synthetic',algorithms:{},llm_profiles:{},capabilities:{}}
      if (url.pathname===base+'/llm/profiles') json={profiles:{},params:{}}
      if (url.pathname===base+'/preferences') json={selection:null}
      if (url.pathname===base+'/rooms/'+rid) json=room
      if (url.pathname.endsWith('/commands')) {
        const command = request.postDataJSON()
        writes.push(command)
        room.state_revision++
        const removed = command.card_ids ?? (command.card_id === undefined ? [] : [command.card_id])
        room.game.hand = room.game.hand.filter(card => !removed.includes(card.id))
        json={room_id:rid,state_revision:room.state_revision}
      }
      await route.fulfill({json})
      return
    }
    const file = url.pathname.startsWith('/product-assets/') ? path.join(root,'product-assets',path.basename(url.pathname)) : path.join(root,'index.html')
    await route.fulfill({path:file})
  })
  const card = id => page.locator(`.classic-hand button[data-card-id="${id}"]`)
  const button = label => page.getByRole('button',{name:label,exact:true})
  const next = (update) => {
    room = structuredClone(room)
    room.state_revision++
    update(room)
  }
  try {
    await page.goto(origin+'/rooms/'+rid)
    await page.getByRole('region',{name:'当前牌桌'}).waitFor()
    const seats = page.locator('.classic-stage [data-relative-seat]')
    assert.equal(await seats.count(),4)
    for (const [offset, name] of ['松风','远山','听雨','青竹'].entries()) {
      assert.equal(await page.locator(`[data-relative-seat="${offset}"] strong`).textContent(),name)
    }
    assert.equal(await page.locator('.seat-slot.west .target .card').count(),8)
    assert.equal(await page.locator('.seat-pass').count(),2)
    assert.equal(await page.locator('.rank-stack button').count(),27)
    assert.equal(await page.getByRole('group',{name:'7 · 8 张'}).getByRole('button').count(),8)
    assert.equal(await card(31).getAttribute('aria-label'),'红桃7配牌')
    assert.equal(await card(85).getAttribute('aria-label'),'红桃7配牌')
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    const dock = await page.locator('.action-dock').boundingBox()
    if (imageDir) await page.screenshot({path:path.join(imageDir,`classic-${size.width}.png`)})
    assert(dock.y + dock.height <= size.height + 1,`action dock ends at ${dock.y + dock.height}, below first fold at ${size.width}px`)

    await activate(card(31))
    await activate(card(85))
    assert.equal(await card(31).getAttribute('aria-pressed'),'true')
    assert.equal(await card(85).getAttribute('aria-pressed'),'true')
    await activate(button('展开手牌'))
    assert.equal(await page.locator('.classic-spread button').count(),27)
    assert.equal(await card(85).getAttribute('aria-pressed'),'true')
    await activate(button('展开手牌'))
    await activate(button('牌谱'))
    await page.getByRole('dialog').waitFor()
    await page.keyboard.press('Escape')
    await page.getByRole('dialog').waitFor({state:'hidden'})
    assert.equal(await card(85).getAttribute('aria-pressed'),'true')
    await activate(button('出牌 2 张'))
    await card(85).waitFor({state:'detached'})
    assert.deepEqual(writes.at(-1).card_ids,[31,85])

    next(snapshot => {
      snapshot.game.table.combo={type:'NORMAL_BOMB',cards:[...bomb,31,85]}
      snapshot.game.actions[1].cards=[...bomb,31,85]
    })
    await page.waitForFunction(() => document.querySelectorAll('.seat-action.target .card').length===10)
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    next(snapshot => { snapshot.game.trick++; snapshot.game.table.combo=null; snapshot.allowed_actions=['play'] })
    await page.locator('.seat-action.target').waitFor({state:'detached'})
    assert.equal(await page.locator('.seat-pass').count(),0)
    assert(await button('过牌').isDisabled())

    next(snapshot => {
      snapshot.status='tribute'
      snapshot.game.round++
      snapshot.game.hand=showCards(stack)
      snapshot.game.pending_returns=[{legal_ids:[12]}]
      snapshot.allowed_actions=['return']
    })
    await button('还贡').waitFor()
    assert(await card(5).isDisabled())
    await activate(card(12))
    await activate(button('还贡'))
    await card(12).waitFor({state:'detached'})
    assert.equal(writes.at(-1).card_id,12)
    next(snapshot => {
      snapshot.status='round_over'
      snapshot.game.round_over=true
      snapshot.game.results=[{positions:[2,0,3,1]}]
      snapshot.allowed_actions=['next']
    })
    await page.getByRole('link',{name:'复盘本桌'}).waitFor()
    assert.equal(await page.locator('.seat-slot.south .seat-meta span').textContent(),'末游')
    assert.equal(errors.length,0)
    return {viewport:size,actionDockInView:true,writes:writes.map(({action}) => action),pageErrors:errors.length}
  } finally {
    await page.close()
  }
}

async function main() {
  if (!fs.existsSync(path.join(root,'index.html'))) throw Error('Build the frontend first')
  if (imageDir) fs.mkdirSync(imageDir,{recursive:true})
  const browser = await chromium.launch()
  try {
    const results = []
    for (const size of viewport) results.push(await check(browser,size))
    console.log(JSON.stringify(results))
  } finally {
    await browser.close()
  }
}

main().catch(error => { console.error(error); process.exitCode=1 })
