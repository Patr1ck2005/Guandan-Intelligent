/* Managed-server acceptance; never saves game configuration or runs a persisted eval job. */
const {chromium} = require('playwright');
const fs = require('fs');
const path = require('path');
const assert = require('assert');

(async () => {
  const out = path.join(__dirname, '..', 'data', 'llm_acceptance');
  fs.mkdirSync(out, {recursive:true});
  const result = {status:'running', base:'http://127.0.0.1:8766', errors:[], checks:[], coach:[]};
  const browser = await chromium.launch();
  const page = await browser.newPage({viewport:{width:1440, height:1000}});
  page.on('pageerror', e=>result.errors.push(e.message));
  page.setDefaultTimeout(15000);
  async function go(url) { await page.goto(result.base+url, {waitUntil:'networkidle'}); }
  async function coach(question) {
    await page.locator('#coach-open').click();
    await page.locator('#coach-freeze').click();
    await page.waitForFunction(()=>!document.querySelector('#coach-send').disabled);
    for (const q of [question, '继续针对同一个快照，简短解释你的取舍；不要猜测胜率。']) {
      await page.locator('#coach-question').fill(q);
      const response = page.waitForResponse(r=>r.url().includes('/messages') && r.request().method()==='POST', {timeout:70000});
      await page.locator('#coach-send').click();
      const r = await response; const data = await r.json();
      assert.equal(r.status(),200, JSON.stringify(data));
      assert.equal(data.model, 'deepseek-v4.1-flash');
      result.coach.push(data);
      await page.waitForFunction(()=>!document.querySelector('#coach-send').disabled);
    }
    const last = result.coach.slice(-2);
    assert.equal(last[0].snapshot_id,last[1].snapshot_id);
  }
  try {
    await go('/game');
    await page.locator('#btn-config').click();
    await page.locator('#cfg-gdecider').selectOption('llm');
    await page.locator('#cfg-gd-provider').selectOption('bai');
    assert.equal(await page.locator('#cfg-gd-model').getAttribute('type'), 'text');
    await page.screenshot({path:path.join(out,'game-config.png')});
    result.checks.push('game provider/model text configuration without saving');
    await page.evaluate(()=>toggleConfig());
    await coach('请结合一个合法候选，简短说明这个局面的主要取舍。');
    await page.screenshot({path:path.join(out,'game-coach.png')});
    result.checks.push('game frozen coaching and followup');

    await go('/arena');
    await page.getByRole('button',{name:'确定推演',exact:true}).click();
    await page.waitForFunction(()=>P.simId && MODEL_INFO.llm);
    await page.locator('#profs-p .pn select').first().selectOption('llm');
    // Remove the other algorithms using the actual profile controls.
    while (await page.locator('#profs-p .prow').count()>1) {
      await page.locator('#profs-p .prow').last().getByRole('button',{name:'×',exact:true}).click();
    }
    await page.locator('#profs-p button[title="算法介绍与参数"]').click();
    assert(await page.locator('#mdl-panel').innerText().then(t=>t.includes('服务') && t.includes('基础地址')));
    await page.screenshot({path:path.join(out,'arena-config.png')});
    await page.locator('#mdl-panel').getByRole('button',{name:'关闭',exact:true}).click();
    const analysis = page.waitForResponse(r=>r.url().endsWith('/api/arena/sim/analyze'), {timeout:70000});
    await page.locator('#btn-ap').click();
    const data = await (await analysis).json();
    assert(data.results[0].metrics.provider === 'bai');
    result.arena = data.results[0].metrics;
    result.checks.push('arena shared configuration and actual analysis');
    await coach('请解释候选0的优缺点，胜率未知时请直接说明。');
    await page.screenshot({path:path.join(out,'arena-coach.png')});
    result.checks.push('arena frozen coaching and followup');

    await go('/eval');
    await page.locator('#model-picker .mrow > select').first().selectOption('llm');
    assert(await page.locator('#model-picker').innerText().then(t=>t.includes('服务') && t.includes('推理档位')));
    assert(await page.locator('#model-picker input[type="text"]').count() >= 4);
    await page.screenshot({path:path.join(out,'eval-config.png')});
    result.checks.push('eval shared configuration; no persisted evaluation created');
    assert.equal(result.errors.length,0);
    result.status='passed';
  } catch(e) { result.status='failed'; result.error=e.message; await page.screenshot({path:path.join(out,'ui-failure.png')}); }
  finally {
    fs.writeFileSync(path.join(out,'20261024-ui.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify({status:result.status, checks:result.checks, errors:result.errors, error:result.error}));
    await browser.close();
  }
  process.exitCode = result.status==='passed'?0:1;
})();
