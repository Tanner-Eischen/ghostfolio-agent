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

try {
  for (const width of [390, 1366]) {
    await test(width, url, false);
    const lab = await browser.newPage({ viewport: { width, height: 900 } });
    await lab.goto(url);
    await lab.locator('.lab-link').click();
    await lab.locator('#stage').waitFor();
    assert.match(await lab.locator('#final').innerText(), /3 shares/);
    await lab.locator('#showCompare').press('Enter');
    assert.equal(await lab.locator('#answers article').count(), 3);
    await lab.locator('#views button').first().press('Enter');
    assert.equal(await lab.locator('#views button').first().getAttribute('aria-pressed'), 'true');
    assert.ok(await lab.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await lab.close();
    if (site) await test(width, site, true);
  }
  if (site) await test(390, site, true, false);
} finally {
  await browser.close();
}
