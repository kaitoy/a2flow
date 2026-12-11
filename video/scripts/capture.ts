/**
 * Captures the promo video's screenshots from a running A2Flow instance.
 *
 * Usage: `A2F_PASSWORD=… node scripts/capture.ts <locale> [file…]`
 *
 * Reads `scripts/shots.<locale>.json` (see {@link ShotList}), signs in through the UI,
 * switches the app to its dark theme, and saves each shot as a 3200×1800 JPEG under
 * `public/<locale>/`. Naming files captures only those shots. The password comes from
 * the environment so it never lands in the JSON.
 */
import { mkdirSync } from 'node:fs';
import { chromium, type Page } from 'playwright';

/** One step run on the page before a shot is taken. */
export type Action =
  | { click: string }
  | { fill: [selector: string, value: string] }
  | { press: string }
  | { scroll: [selector: string, block: 'start' | 'center' | 'end'] }
  | { wait: number };

/** One screenshot: where to go, as whom, what to do there, and what must be visible before the shutter. */
export type ShotSpec = {
  /** File name under `public/<locale>/`. */
  file: string;
  /** App path to open, e.g. `/agent-skills`. */
  path: string;
  /** User id to impersonate; omitted means the signed-in user. */
  as?: string;
  /** Steps run after the page loads. */
  actions?: Action[];
  /** Playwright selector that must be visible before the screenshot. */
  waitFor: string;
};

/** Contents of `scripts/shots.<locale>.json`. */
export type ShotList = {
  baseUrl: string;
  /** Browser locale; the GUI follows it for a user who has not picked a language. */
  browserLocale: string;
  login: { username: string; tenantName?: string };
  shots: ShotSpec[];
};

const IMPERSONATION_KEY = 'a2flow.impersonatedUserId';

async function signIn(page: Page, list: ShotList, password: string): Promise<void> {
  await page.goto(`${list.baseUrl}/login`);
  await page.locator('input[name="username"]').fill(list.login.username);
  if (list.login.tenantName) await page.locator('input[name="tenantName"]').fill(list.login.tenantName);
  await page.locator('input[name="password"]').fill(password);
  await page.locator('input[name="password"]').press('Enter');
  await page.waitForURL((url) => !url.pathname.startsWith('/login'));
  await page.evaluate(() => localStorage.setItem('a2flow.theme', 'dark'));
}

/** Starts (or stops, for `undefined`) impersonation the way the app does: the API call plus the stored selection. */
async function actAs(page: Page, userId: string | undefined): Promise<void> {
  await page.evaluate(
    async ({ userId, key }) => {
      const csrf = document.cookie.split('; ').find((c) => c.startsWith('a2flow_csrf='))?.split('=')[1] ?? '';
      const headers = { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf };
      await fetch('/api/v1/auth/impersonate', { method: 'DELETE', headers });
      localStorage.removeItem(key);
      if (!userId) return;
      const res = await fetch('/api/v1/auth/impersonate', { method: 'POST', headers, body: JSON.stringify({ targetUserId: userId }) });
      if (!res.ok) throw new Error(`impersonate ${userId}: HTTP ${res.status}`);
      localStorage.setItem(key, userId);
    },
    { userId, key: IMPERSONATION_KEY },
  );
}

async function run(page: Page, action: Action): Promise<void> {
  if ('click' in action) await page.locator(action.click).first().click();
  else if ('fill' in action) await page.locator(action.fill[0]).first().fill(action.fill[1]);
  else if ('press' in action) await page.keyboard.press(action.press);
  else if ('scroll' in action) {
    const [selector, block] = action.scroll;
    await page.locator(selector).first().evaluate((el, b) => el.scrollIntoView({ block: b }), block);
  }
  else await page.waitForTimeout(action.wait);
}

async function main(): Promise<void> {
  const [locale, ...only] = process.argv.slice(2);
  const password = process.env.A2F_PASSWORD;
  if (!locale || !password) throw new Error('usage: A2F_PASSWORD=… node scripts/capture.ts <locale> [file…]');
  const { default: list } = (await import(`./shots.${locale}.json`, { with: { type: 'json' } })) as { default: ShotList };
  const outDir = new URL(`../public/${locale}/`, import.meta.url);
  mkdirSync(outDir, { recursive: true });

  const browser = await chromium.launch({ channel: 'chrome' });
  const context = await browser.newContext({
    viewport: { width: 1600, height: 900 },
    deviceScaleFactor: 2,
    colorScheme: 'dark',
    locale: list.browserLocale,
  });
  const page = await context.newPage();
  try {
    await signIn(page, list, password);
    let current: string | undefined;
    for (const shot of list.shots) {
      if (only.length > 0 && !only.includes(shot.file)) continue;
      if (shot.as !== current) {
        await actAs(page, shot.as);
        current = shot.as;
      }
      await page.goto(`${list.baseUrl}${shot.path}`);
      for (const action of shot.actions ?? []) await run(page, action);
      await page.locator(shot.waitFor).first().waitFor({ state: 'visible', timeout: 30_000 });
      await page.mouse.move(0, 0);
      await page.waitForTimeout(800);
      const path = new URL(shot.file, outDir);
      await page.screenshot({ path: path.pathname.replace(/^\/(\w:)/, '$1'), type: 'jpeg', quality: 90 });
      console.log(`captured ${locale}/${shot.file}`);
    }
  } finally {
    await actAs(page, undefined).catch(() => {});
    await browser.close();
  }
}

await main();
