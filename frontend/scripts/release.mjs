// Run against the built app, with all browser requests restricted to the test origin.
import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { chromium } from '@playwright/test';

const url = process.env.APP_URL || 'http://127.0.0.1:3000';
const out = process.env.RELEASE_SHOTS || 'test-results';
const site = process.env.REPLAY_URL;
const browser = await chromium.launch({
  ...(process.env.BROWSER_CHANNEL && { channel: process.env.BROWSER_CHANNEL }),
});
const cases = ['balance', 'quote', 'swapped', 'invented'];
const decisions = ['Claim accepted', 'Claim accepted', 'Claim rejected', 'Claim rejected'];
await mkdir(out, { recursive: true });

async function test(width, address, replay, javaScriptEnabled = true) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, javaScriptEnabled });
  const errors = [];
  page.setDefaultTimeout(30000);
  page.on('response', response => {
    if (response.status() >= 400 && response.url().includes('/demo/')) {
      console.error('Demo failed', response.url(), response.status());
    }
  });
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', route => {
    const request = route.request();
    const target = new URL(request.url());
    if (target.origin !== new URL(address).origin) {
      errors.push(target.origin);
      return route.abort();
    }
    if (target.pathname.includes('/demo/') && request.headers()['authorization']) {
      errors.push('Owner header on demo');
    }
    return route.continue();
  });
  await page.goto(address, { waitUntil: 'domcontentloaded' });
  if (!javaScriptEnabled) {
    assert.match(await page.locator('#replay').innerText(), /\$30,000/);
    assert.match(await page.locator('#replay').innerText(), /rejected/i);
  } else {
    const group = page.locator(replay ? '#replay .replay-choices' : '.claim-list');
    const result = page.locator(replay ? '#replay [role="status"]' : '.decision');
    if (!replay) {
      const logo = page.locator('.brand img');
      await logo.waitFor();
      await logo.evaluate(image => image.decode());
      assert.ok(await logo.evaluate(image => image.naturalWidth > 0), 'The app icon must load');
    }
    for (let i = 0; i < cases.length; i++) {
      const button = group.getByRole('button').nth(i);
      await button.focus();
      await page.keyboard.press('Enter');
      await result.getByText(decisions[i], { exact: true }).waitFor();
      assert.equal(await button.getAttribute('aria-pressed'), 'true');
      if (i === 2) {
        assert.match(await result.innerText(), /\$30,000/);
        if (replay) {
          const total = page.locator('.replay-book > strong');
          assert.ok(await total.evaluate(el => el.getBoundingClientRect().height < 80 && el.scrollWidth <= el.clientWidth + 1));
          await page.locator('#replay').screenshot({ path: out + '/replay-' + width + '.png' });
        } else {
          await page.screenshot({ path: out + '/app-' + width + '.png', fullPage: true });
        }
      }
    }
    if (!replay) {
      await page.getByRole('button', { name: /Owner or member sign in/ }).click();
      await page.getByLabel('Access token').fill('invalid');
      await page.getByRole('button', { name: 'Sign in', exact: true }).click();
      await page.getByRole('alert').waitFor();
      await page.getByRole('button', { name: 'Back to demo' }).click();
      await result.getByText('Claim accepted').waitFor();
      for (const path of ['portfolio', 'sessions', 'setup', 'docs', 'openapi.json']) {
        const response = await page.request.get(url + '/api/' + path);
        assert.ok([401,503].includes(response.status()), path + ' should be private');
      }
    }
  }
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 1, 'Horizontal overflow ' + overflow);
  assert.deepEqual(errors, []);
  console.log('Passed', width, address, javaScriptEnabled ? 'keyboard' : 'no script');
  await page.close();
}

async function testLab(width) {
  const lab = await browser.newPage({ viewport: { width, height: 900 } });
  const errors = [];
  lab.on('pageerror', error => errors.push(error.message));
  await lab.route('**/*', route => {
    const target = new URL(route.request().url());
    if (target.origin === new URL(url).origin) return route.continue();
    errors.push(target.origin);
    return route.abort();
  });
  await lab.goto(url);
  await lab.locator('.lab-link').click();
  await lab.locator('#stage').waitFor();
  assert.match(await lab.locator('#final').innerText(), /3 shares/);
  assert.equal(await lab.locator('#example option').count(), 4);
  await lab.locator('#showCompare').press('Enter');
  assert.equal(new URL(lab.url()).hash, '#models');
  await lab.reload();
  await lab.locator('#answers').waitFor();
  assert.equal(await lab.locator('#answers article').count(), 3);
  const data = JSON.parse(await lab.locator('#records').textContent());
  const panel = lab.locator('#panelGroup');
  const question = lab.locator('#task');
  const stage = lab.locator('#views button[value="tools"]');
  await stage.press('Enter');
  assert.equal(await stage.getAttribute('aria-pressed'), 'true');
  const selection = await question.inputValue();
  await lab.locator('#releases button[value="rc4"]').press('Enter');
  assert.equal(await question.inputValue(), selection);
  assert.equal(await stage.getAttribute('aria-pressed'), 'true');
  assert.equal(await lab.locator('#answers .primary[data-version="rc4"]').count(), 3);
  assert.equal(await lab.locator('#answers .alternate[data-version="rc5"]').count(), 3);
  // The RC4 default case is the recorded split-line MSFT failure.
  const qwen3 = lab.locator('#answers article').filter({ hasText: 'Qwen3-8B' });
  assert.match(await qwen3.locator('.primary .answer').textContent(), /MSFT[ \t]*\n7\.5 shares/);
  await lab.locator('#releases button[value="rc5"]').press('Enter');
  await lab.locator('#views button[value="full"]').press('Enter');
  for (const [name, count] of [['heldout', 16], ['controls', 6], ['recheck', 3]]) {
    await panel.selectOption(name);
    assert.equal(await question.locator('option').count(), count);
    for (const [version, key] of [['rc5', 'comparison'], ['rc4', 'previous']]) {
      const records = data[key][name];
      assert.equal(records.cases.length, count);
      const score = await lab.locator('#setScore [data-version="' + version + '"] span').innerText();
      assert.equal(score, records.totals.totals.full.pass + ' / ' + count * 3 + ' passed');
      const rendered = lab.locator('#answers [data-version="' + version + '"] .route');
      const models = records.cases[Number(await question.inputValue())].models;
      const routes = await rendered.allTextContents();
      assert.equal(routes.length, models.length);
      for (const [i, { lookup }] of models.entries()) {
        assert.equal(/model lookup/i.test(routes[i]), lookup.native);
        assert.equal(/app fallback/i.test(routes[i]), lookup.app_lookup);
      }
    }
  }
  await lab.locator('#answers .primary summary').first().press('Enter');
  assert.match(await lab.locator('#answers details[open] pre').innerText(), /"lookup"/);
  assert.ok(await lab.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  for (const [params, set, id, first] of [
    ['panel=heldout&case=split', 'heldout', 'split', 'rc5'],
    ['panel=controls&case=partial', 'controls', 'partial', 'rc5'],
    ['panel=controls&case=old-quote&version=rc4', 'controls', 'old-quote', 'rc4'],
    ['version=rc4', 'heldout', 'split', 'rc4'],
    ['panel=invalid&case=bad&version=unknown', 'heldout', 'split', 'rc5'],
  ]) {
    await lab.goto(new URL('?' + params + '#models', lab.url()).href);
    assert.ok(await lab.locator('#compare').isVisible());
    assert.equal(await panel.inputValue(), set);
    assert.equal(data.comparison[set].cases[Number(await question.inputValue())].id, id);
    assert.equal(await lab.locator('#releases button[aria-pressed="true"]').getAttribute('value'), first);
    assert.equal(await lab.locator('#answers .primary').first().getAttribute('data-version'), first);
  }
  assert.deepEqual(errors, []);
  await lab.close();
}

try {
  for (const width of [390, 1366]) {
    await test(width, url, false);
    await testLab(width);
    if (site) await test(width, site, true);
  }
  if (site) await test(390, site, true, false);
} finally {
  await browser.close();
}
