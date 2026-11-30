const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {spawn} = require('node:child_process');
const {chromium} = require('playwright');

const base = 'http://127.0.0.1:18765';
const messages = [];
const server = spawn(process.env.TIMESUPERMARKET_VERIFY_PYTHON || 'python3',
  ['-u', 'server.py', '--port', '18765', '--no-browser'], {stdio: ['ignore', 'pipe', 'pipe']});
server.stderr.on('data', (data) => messages.push(data.toString()));

async function until(test, message, timeout = 12000) {
  const end = Date.now() + timeout;
  do {
    if (await test()) return;
    await new Promise((resolve) => setTimeout(resolve, 40));
  } while (Date.now() < end);
  throw new Error(message);
}

async function run() {
  await until(async () => {
    try { return (await (await fetch(base + '/api/health')).json()).ortools; }
    catch { return false; }
  }, 'server /api/health did not report OR-Tools');
  const browser = await chromium.launch({
    executablePath: process.env.TIMESUPERMARKET_VERIFY_CHROME ||
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
  });
  console.log('Chrome', browser.version());
  try {
    const page = await browser.newPage({viewport: {width: 1450, height: 950}});
    let jobId;
    let final;
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('response', async (response) => {
      if (response.url().endsWith('/api/solve') && response.ok()) {
        jobId = (await response.json()).id;
      }
      if (/\/api\/job\//.test(response.url()) && response.ok()) {
        const state = await response.json();
        if (state.done) final = state;
      }
    });
    const button = (id) => page.locator('#' + id);
    const value = (id) => button(id).inputValue();
    const demand = (category) => page.locator('#weights [data-cat="' + category + '"]').inputValue();
    const shelfLevels = (category) => button('counts').locator('tr').nth(category)
      .locator('.shelf-level-counts span').allTextContents();
    const save = async (id, filename) => {
      const pending = page.waitForEvent('download');
      await button(id).click();
      const download = await pending;
      if (filename) assert.equal(download.suggestedFilename(), filename);
      return fs.readFile(await download.path());
    };
    await page.goto(base);
    const foreignHost = await page.request.get(base + '/api/health', {headers: {Host: 'example.invalid'}});
    assert.equal(foreignHost.status(), 403);
    const foreignOrigin = await page.request.post(base + '/api/export', {
      headers: {Origin: 'https://example.invalid'}, data: {},
    });
    assert.equal(foreignOrigin.status(), 403);
    await button('gameExport').click();
    assert.match(await button('exportRouteWarning').innerText(), /多条等长最短路线/);
    assert.equal(await button('exportRouteWarning').isVisible(), true);
    await button('cancelExport').click();
    assert.equal(await demand(0), '11');
    assert.equal(await value('demandScale'), '100');
    assert.match(await button('demandSource').innerText(), /单客随机上界/);
    await button('demandScale').fill('0');
    await button('applyDemandScale').click();
    assert.match(await button('message').innerText(), /整体倍率/);
    assert.equal(await demand(0), '11');
    await button('demandScale').fill('120');
    await button('applyDemandScale').click();
    assert.equal(await demand(0), '14');
    assert.equal(await demand(1), '0');
    assert.equal(await button('counts').locator('tr').first().locator('td').nth(4).innerText(), '14');
    await button('demandScale').fill('100');
    await button('applyDemandScale').click();
    await button('seconds').fill('6');
    await button('workers').fill('1');
    await button('solve').click();
    await until(() => final, '1-1 browser solve did not finish', 20000);
    assert.equal(final.status, 'OPTIMAL');
    assert.equal(final.result.avgLevel, 10);
    assert.equal(final.result.capacity[0], 20);
    await until(async () => await button('save').isEnabled(), 'controls did not unlock');
    assert.match(await button('status').innerText(), /已证明升级金币最低/);
    assert.equal(final.result.upgradeGold, 26408);
    assert.equal((await button('mGold').innerText()).replace(/\D/g, ''), '26408');
    assert.match(await button('extra').innerText(), /Lv10 × 2/);
    assert.deepEqual(await shelfLevels(0), ['Lv10 × 2']);
    assert.deepEqual(await shelfLevels(1), []);
    assert.equal(await button('counts').locator('tr').first().locator('td').nth(4).innerText(), '0');
    const saved = await save('save');
    const layout = JSON.parse(saved);
    assert.equal(layout.items.length, 2);
    assert.deepEqual(layout.demands, [11, 0, 0, 0, 0, 0, 0, 0, 0]);
    assert.equal((await save('png')).subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
    assert.match((await save('csv')).toString(), /1/);
    await button('gameExport').click();
    assert.equal(await button('exportRouteWarning').isVisible(), false);
    await button('confirmExport').check();
    await button('slot').fill('2.5');
    await button('doExport').click();
    assert.match(await button('exportInfo').innerText(), /0–5 的整数/);
    const rejectedSlot = await page.request.post(base + '/api/export', {data: {
      shop: 1, level: 1, items: layout.items, blocks: layout.blocks, config: {slot: 2.5},
    }});
    assert.equal(rejectedSlot.status(), 400);
    await button('slot').fill('2');
    const preset = JSON.parse(await save('doExport', 'layout_2.json'));
    assert.equal(preset.nSceneID, 1);
    assert.equal(preset.nScenePraise, 1);
    assert.equal(preset.doodadLayoutDataList.filter((x) => x.nTemplateID === 1).length, 2);
    assert.ok(preset.doodadLayoutDataList.every((x) => x.nGemID_MultiFacet === 0 &&
      x.nGemID_Capacity === 0 && x.nGemID_SellCount === 0));
    console.log('1-1 default demand, demand scale, direct solve, PNG/CSV/game preset', final.result.avgLevel, final.result.capacity[0]);

    await button('reset').click();
    await button('file').setInputFiles({name: 'roundtrip.json', mimeType: 'application/json', buffer: saved});
    await until(async () => (await button('status').innerText()).includes('已读取'), 'layout did not load');
    assert.deepEqual(JSON.parse(await save('save')), layout);
    const mixed = {...layout, items: [{...layout.items[0], lv: 20}, layout.items[1]]};
    await button('file').setInputFiles({name: 'mixed.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(mixed))});
    await until(async () => (await shelfLevels(0)).length === 2, 'mixed shelf levels did not display');
    assert.deepEqual(await shelfLevels(0), ['Lv10 × 1', 'Lv20 × 1']);
    assert.equal(await button('counts').locator('tr').first().locator('td').nth(1).innerText(), '2');
    await button('reset').click();
    const pos = await page.evaluate((i) => {
      const rect = document.getElementById('canvas').getBoundingClientRect();
      const [x, y] = xy(i);
      return {x: rect.left + x + zoom / 2, y: rect.top + y + zoom / 2};
    }, layout.items[0].i);
    await page.locator('[data-tool="cat0"]').click();
    await page.mouse.click(pos.x, pos.y);
    let manual = JSON.parse(await save('save'));
    assert.equal(manual.items.length, 1);
    await page.locator('[data-tool="select"]').click();
    await page.mouse.click(pos.x, pos.y);
    await button('rotate').click();
    await button('manualLevel').selectOption('20');
    assert.deepEqual(await shelfLevels(0), ['Lv20 × 1']);
    let edited = JSON.parse(await save('save'));
    assert.equal(edited.items[0].lv, 20);
    assert.equal(edited.items[0].dir, (manual.items[0].dir + 1) % 4);
    await page.mouse.click(pos.x, pos.y, {button: 'right'});
    assert.equal(JSON.parse(await save('save')).items.length, 0);
    assert.deepEqual(await shelfLevels(0), []);
    await button('undo').click();
    assert.deepEqual(JSON.parse(await save('save')).items, edited.items);
    assert.deepEqual(await shelfLevels(0), ['Lv20 × 1']);
    console.log('layout save/load, manual edit, rotate, grade, delete, undo');

    await button('shop').selectOption('2');
    await button('level').selectOption('3');
    assert.equal(await demand(1), '330');
    assert.equal(await demand(2), '275');
    assert.equal(await demand(3), '165');
    assert.equal(await value('demandScale'), '100');
    await page.locator('#weights [data-cat="1"]').fill('310');
    assert.equal(await demand(1), '310');
    assert.equal(await demand(2), '275');
    assert.match(await button('demandSource').innerText(), /手动/);
    await button('seconds').fill('25');
    final = null;
    jobId = null;
    await button('solve').click();
    await until(() => jobId, '2-3 solve did not create a job');
    const pending = await page.request.post(base + '/api/solve', {data: {
      shop: 2, level: 3, demands: [0,310,275,165,0,0,0,0,0],
      confirmed: true, maxLevel: 60, seconds: 25, workers: 1,
    }});
    assert.equal(pending.status(), 409);
    await page.route(base + '/api/job/' + jobId, route => route.abort(), {times: 1});
    await until(async () => (await button('status').innerText()).includes('正在重新连接'),
      'transient poll error did not preserve monitoring');
    assert.equal(await button('stop').isEnabled(), true);
    await until(async () => (await button('log').innerText()).includes('升级金币') || final,
      '2-3 did not display a result before cancellation window', 20000);
    await page.reload();
    await until(async () => await button('stop').isEnabled(), 'refresh did not restore the active job');
    assert.equal(await demand(1), '310');
    if (!final) {
      await button('stop').click();
      await until(() => final, '2-3 stop did not finish', 8000);
    }
    assert.equal(final.status, 'STOPPED');
    assert.ok(final.result);
    console.log('2-3 category override, concurrency, stop', final.status, final.result.avgLevel);
    await until(async () => await button('save').isEnabled(), 'controls did not unlock after stop');
    assert.deepEqual(JSON.parse(await save('save')).items, final.result.shelves);

    await button('shop').selectOption('7');
    await button('level').selectOption('13');
    await button('solve').click();
    await until(async () => (await button('status').innerText()).includes('至少需 550'), 'precheck error not shown');
    assert.match(await button('status').innerText(), /上限 492/);
    assert.match(await button('status').innerText(), /调低整体倍率/);
    assert.equal(await value('shop'), '7');
    assert.deepEqual(errors, []);
    await button('demandScale').fill('95');
    await button('applyDemandScale').click();
    assert.equal(await demand(0), '10712');
    console.log('7-13 default precheck, adjustable target');

    await button('shop').selectOption('1');
    await button('level').selectOption('1');
    await button('gemFacet').selectOption('9103');
    await button('gemCapacity').selectOption('9201');
    await button('gemSell').selectOption('9309');
    await button('maxLevel').selectOption('10');
    await button('seconds').fill('5');
    final = null;
    await button('solve').click();
    await until(() => final, 'gem solve did not finish');
    assert.equal(final.status, 'OPTIMAL');
    assert.equal(final.result.shelves.length, 1);
    const expectedSupply = Math.min(final.result.contacts[0] * 160, 550);
    assert.equal(final.result.capacity[0], expectedSupply);
    const fruitCells = button('counts').locator('tr').first().locator('td');
    assert.equal(await fruitCells.nth(3).innerText(), String(expectedSupply));
    assert.equal(await fruitCells.nth(6).innerText(), '550');
    const withGems = await save('save');
    assert.deepEqual(JSON.parse(withGems).gems, {facet: 9103, capacity: 9201, sell: 9309});
    await button('gemFacet').selectOption('0');
    await button('file').setInputFiles({name: 'gems.json', mimeType: 'application/json', buffer: withGems});
    await until(async () => await value('gemFacet') === '9103', 'gem loadout did not restore');
    await button('gameExport').click();
    await button('confirmExport').check();
    const gemPreset = JSON.parse(await save('doExport'));
    const gemShelf = gemPreset.doodadLayoutDataList.find(item => item.nTemplateID === 1);
    assert.equal(gemShelf.nGemID_MultiFacet, 9103);
    assert.equal(gemShelf.nGemID_Capacity, 9201);
    assert.equal(gemShelf.nGemID_SellCount, 9309);
    assert.deepEqual(errors, []);
    console.log('gems: joint solve, statistics, layout round trip and game preset');
  } finally {
    await browser.close();
  }
}
run().catch((error) => {
  console.error(error);
  if (messages.length) console.error(messages.join(''));
  process.exitCode = 1;
}).finally(() => server.kill());
