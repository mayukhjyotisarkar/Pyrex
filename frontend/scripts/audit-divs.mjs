import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright-core';

const BASE_URL = process.env.PYREX_FRONTEND_URL || 'http://localhost:5173';
const API_URL = process.env.PYREX_API_URL || 'http://127.0.0.1:8000';
const SCREENSHOT_DIR = process.env.PYREX_AUDIT_SCREENSHOTS || '';

const BROWSER_CANDIDATES = [
  process.env.CHROME_PATH,
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
].filter(Boolean);

function findBrowserExecutable() {
  for (const p of BROWSER_CANDIDATES) {
    if (fs.existsSync(p)) return p;
  }
  throw new Error('No Chrome or Edge browser executable found on this machine.');
}

async function runDomDivAudit(page, routeLabel, themeMode) {
  return page.evaluate(
    ({ routeLabel: label, themeMode: mode }) => {
      const colorCanvas = document.createElement('canvas');
      colorCanvas.width = 1;
      colorCanvas.height = 1;
      const colorCtx = colorCanvas.getContext('2d', { willReadFrequently: true });

      function parseRgba(str) {
        if (!str || str === 'transparent') return { r: 0, g: 0, b: 0, a: 0 };
        const m = str.match(/rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[\s,/]+([\d.]+))?\s*\)/i);
        if (m) {
          return {
            r: Number(m[1]),
            g: Number(m[2]),
            b: Number(m[3]),
            a: m[4] === undefined ? 1 : Number(m[4]),
          };
        }
        // Fallback via 2D canvas resolves oklch(), lab(), color-mix(), hsl(), etc. natively
        if (colorCtx) {
          colorCtx.clearRect(0, 0, 1, 1);
          colorCtx.fillStyle = 'rgba(0,0,0,0)';
          colorCtx.fillStyle = str;
          colorCtx.fillRect(0, 0, 1, 1);
          const data = colorCtx.getImageData(0, 0, 1, 1).data;
          return { r: data[0], g: data[1], b: data[2], a: data[3] / 255 };
        }
        return { r: 0, g: 0, b: 0, a: 0 };
      }

      function blendOver(fg, bg) {
        const a = fg.a;
        return {
          r: fg.r * a + bg.r * (1 - a),
          g: fg.g * a + bg.g * (1 - a),
          b: fg.b * a + bg.b * (1 - a),
          a: 1,
        };
      }

      function relativeLuminance({ r, g, b }) {
        const toLin = (c) => {
          const v = c / 255;
          return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
        };
        return 0.2126 * toLin(r) + 0.7152 * toLin(g) + 0.0722 * toLin(b);
      }

      function contrastRatio(c1, c2) {
        const l1 = relativeLuminance(c1);
        const l2 = relativeLuminance(c2);
        const lighter = Math.max(l1, l2);
        const darker = Math.min(l1, l2);
        return (lighter + 0.05) / (darker + 0.05);
      }

      function effectiveBg(el) {
        // Base canvas Minecraft sky-blue color in light mode vs midnight in dark mode
        const base =
          mode === 'light'
            ? { r: 112, g: 184, b: 255, a: 1 }
            : { r: 0, g: 0, b: 24, a: 1 };
        const stack = [];
        let cur = el;
        while (cur && cur.nodeType === 1) {
          const style = getComputedStyle(cur);
          const bg = parseRgba(style.backgroundColor);
          if (bg.a > 0.01) {
            stack.push(bg);
            if (bg.a >= 0.99) break;
          }
          // Check light-mode gradient banners so gradient cards aren't mistaken for transparent sky
          if (style.backgroundImage && style.backgroundImage.includes('gradient')) {
            const firstRgb = style.backgroundImage.match(/rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)/i);
            if (firstRgb) {
              stack.push(parseRgba(firstRgb[0]));
              break;
            }
          }
          cur = cur.parentElement;
        }
        let acc = base;
        for (let i = stack.length - 1; i >= 0; i -= 1) {
          acc = blendOver(stack[i], acc);
        }
        return acc;
      }

      function isVisible(el) {
        const style = getComputedStyle(el);
        if (
          style.display === 'none' ||
          style.visibility === 'hidden' ||
          Number(style.opacity) < 0.05
        ) {
          return false;
        }
        if (el.classList.contains('sr-only')) return false;
        const rect = el.getBoundingClientRect();
        return rect.width > 0.5 && rect.height > 0.5;
      }

      const vw = window.innerWidth;
      const docOverflow = document.documentElement.scrollWidth - vw;

      // 1. Check all divs for horizontal overflow and stray dark backgrounds in Light Mode
      const allDivs = Array.from(document.querySelectorAll('div'));
      const overflowingDivs = [];
      const strayDarkDivs = [];

      for (const div of allDivs) {
        if (!isVisible(div)) continue;
        if (div.closest('[aria-hidden="true"]')) continue;
        const style = getComputedStyle(div);
        if (style.pointerEvents === 'none') continue;
        const rect = div.getBoundingClientRect();

        // Check if inside an intentional horizontal scroller
        let insideScroller = false;
        let p = div.parentElement;
        while (p) {
          const ps = getComputedStyle(p);
          if (ps.overflowX === 'auto' || ps.overflowX === 'scroll' || ps.overflowX === 'hidden' || ps.overflowX === 'clip') {
            insideScroller = true;
            break;
          }
          p = p.parentElement;
        }

        if (!insideScroller && rect.right > vw + 4) {
          overflowingDivs.push({
            right: Math.round(rect.right),
            vw,
            classes: String(div.className || '').slice(0, 120),
            text: (div.innerText || '').trim().slice(0, 50),
          });
        }

        if (mode === 'light') {
          const inDarkSurface = Boolean(div.closest('[data-surface="dark-code"]'));
          if (!inDarkSurface) {
            const bg = parseRgba(style.backgroundColor);
            if (bg.a > 0.65 && rect.width >= 36 && rect.height >= 24) {
              const lum = relativeLuminance(bg);
              if (lum < 0.1) {
                strayDarkDivs.push({
                  bg: style.backgroundColor,
                  lum: Number(lum.toFixed(3)),
                  size: `${Math.round(rect.width)}x${Math.round(rect.height)}`,
                  classes: String(div.className || '').slice(0, 120),
                  text: (div.innerText || '').trim().slice(0, 50),
                });
              }
            }
          }
        }
      }

      // 2. Check WCAG contrast of visible leaf text elements
      const contrastIssues = [];
      const seenKeys = new Set();
      const textEls = Array.from(
        document.querySelectorAll('h1,h2,h3,h4,p,span,a,button,label,li,code,pre,input,textarea,select')
      );

      for (const el of textEls) {
        if (!isVisible(el)) continue;
        if (el.closest('[aria-hidden="true"]')) continue;
        // Skip elements whose text is purely from child elements unless direct text exists
        const directText = Array.from(el.childNodes)
          .filter((n) => n.nodeType === 3)
          .map((n) => (n.textContent || '').trim())
          .join(' ')
          .trim();
        if (!directText) continue;

        const style = getComputedStyle(el);
        const fgRaw = parseRgba(style.color);
        const bg = effectiveBg(el);
        const fg = fgRaw.a < 1 ? blendOver(fgRaw, bg) : fgRaw;
        const ratio = contrastRatio(fg, bg);

        const fontSize = parseFloat(style.fontSize) || 14;
        const fontWeight = parseInt(style.fontWeight, 10) || 400;
        const isLarge = fontSize >= 24 || (fontSize >= 18.66 && fontWeight >= 700);
        const minRatio = isLarge ? 3.0 : 4.5;

        if (ratio < minRatio) {
          const key = `${el.tagName}|${style.color}|rgb(${Math.round(bg.r)},${Math.round(bg.g)},${Math.round(bg.b)})|${directText.slice(0, 24)}`;
          if (!seenKeys.has(key)) {
            seenKeys.add(key);
            contrastIssues.push({
              tag: el.tagName.toLowerCase(),
              text: directText.slice(0, 55),
              ratio: Number(ratio.toFixed(2)),
              minRatio,
              fontSize: Math.round(fontSize),
              fg: style.color,
              bg: `rgb(${Math.round(bg.r)}, ${Math.round(bg.g)}, ${Math.round(bg.b)})`,
              inDarkSurface: Boolean(el.closest('[data-surface="dark-code"]')),
              classes: String(el.className || '').slice(0, 120),
            });
          }
        }
      }

      // 3. Check Cloud Backdrop Aesthetics & Transparent Page Wrapper
      const backdrop = document.querySelector('[data-testid="animated-pixel-backdrop"]');
      const clouds = Array.from(document.querySelectorAll('[data-cloud-layer="backdrop"]'));
      const backdropNonInteractive =
        backdrop !== null &&
        getComputedStyle(backdrop).pointerEvents === 'none' &&
        backdrop.getAttribute('aria-hidden') === 'true';
      const gridWrapper = document.querySelector('.bg-pixel-grid');
      const skyVisibleThroughGrid =
        gridWrapper === null || parseRgba(getComputedStyle(gridWrapper).backgroundColor).a < 0.05;

      return {
        route: label,
        theme: document.documentElement.dataset.theme,
        viewport: `${vw}x${window.innerHeight}`,
        divCount: allDivs.length,
        docOverflowPx: docOverflow,
        overflowingDivs: overflowingDivs.slice(0, 10),
        strayDarkDivs: strayDarkDivs.slice(0, 10),
        contrastIssueCount: contrastIssues.length,
        contrastIssues: contrastIssues.slice(0, 20),
        cloudCount: clouds.length,
        backdropNonInteractive,
        skyVisibleThroughGrid,
      };
    },
    { routeLabel, themeMode }
  );
}

async function main() {
  const executablePath = findBrowserExecutable();
  if (SCREENSHOT_DIR) {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  }

  const browser = await chromium.launch({
    executablePath,
    headless: true,
    args: ['--no-sandbox', '--disable-gpu-sandbox'],
  });

  const allReports = [];
  const consoleErrors = [];

  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        const txt = msg.text();
        // Ignore offline external font requests when running in sandboxed CI
        if (!txt.includes('ERR_NAME_NOT_RESOLVED')) {
          consoleErrors.push(txt);
        }
      }
    });
    page.on('pageerror', (err) => {
      consoleErrors.push(err.message);
    });

    // Enable Light Mode before navigating
    await page.addInitScript(() => {
      window.localStorage.setItem('pyrex-theme', 'light');
    });

    const desktopRoutes = [
      { path: '/', name: 'landing-light' },
      { path: '/dashboard', name: 'roadmap-light' },
      { path: '/practice', name: 'practice-light' },
      { path: '/leaderboard', name: 'leaderboard-light' },
      { path: '/events', name: 'events-light' },
      { path: '/community', name: 'community-light' },
      { path: '/login', name: 'auth-light' },
    ];

    for (const r of desktopRoutes) {
      await page.goto(`${BASE_URL}${r.path}`, { waitUntil: 'networkidle', timeout: 25000 });
      await page.waitForTimeout(700);
      const report = await runDomDivAudit(page, r.name, 'light');
      allReports.push(report);

      if (SCREENSHOT_DIR) {
        await page.screenshot({
          path: path.join(SCREENSHOT_DIR, `${r.name}.png`),
          fullPage: r.path === '/' || r.path === '/dashboard',
        });
      }
    }

    // Also audit interactive Study / Actual PDF Preview modal in Light Mode on /dashboard
    await page.goto(`${BASE_URL}/dashboard`, { waitUntil: 'networkidle', timeout: 25000 });
    await page.waitForTimeout(600);
    const theoryBtn = page.getByRole('button', { name: /Learn Theory First|Explore Theory/i }).first();
    if (await theoryBtn.isVisible()) {
      await theoryBtn.click();
      await page.waitForTimeout(1600);
      const modalReport = await runDomDivAudit(page, 'study-pdf-modal-light', 'light');
      allReports.push(modalReport);
      if (SCREENSHOT_DIR) {
        await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'study-pdf-modal-light.png') });
      }
    }

    // Interactive CodeMirror 6 IDE feature checks on /practice
    await page.goto(`${BASE_URL}/practice`, { waitUntil: 'networkidle', timeout: 25000 });
    await page.waitForTimeout(500);
    await page.getByRole('button', { name: /Clear/i }).click();
    const cmContent = page.locator('[data-testid="pyrex-code-editor"] .cm-content').first();
    await cmContent.click();

    // Test 1: Auto-closing parentheses & quotes
    await page.keyboard.type('print("Pyrex');
    const afterParenQuote = await cmContent.innerText();
    const autoCloseParenQuoteOk = afterParenQuote.includes('print("Pyrex")');

    // Test 2: Auto-closing brackets & braces
    await page.getByRole('button', { name: /Clear/i }).click();
    await cmContent.click();
    await page.keyboard.type('a = [1, {"k": 2');
    const afterBrackets = await cmContent.innerText();
    const autoCloseBracketsOk = afterBrackets.includes('a = [1, {"k": 2}]');

    // Test 3: Smart Python 4-space auto-indent after colon
    await page.getByRole('button', { name: /Clear/i }).click();
    await cmContent.click();
    await page.keyboard.type('def hero():');
    await page.keyboard.press('Enter');
    await page.keyboard.type('return 1');
    const afterIndent = await cmContent.innerText();
    const autoIndentOk = afterIndent.includes('def hero():') && afterIndent.includes('    return 1');

    // Test 4: Run preset code in live backend sandbox
    await page.getByRole('button', { name: /Owl Greeting/i }).click();
    await page.getByRole('button', { name: /Run Python/i }).click();
    await page.waitForTimeout(1200);
    const bodyTextAfterRun = await page.locator('pre').first().innerText().catch(() => '');
    const liveRunOk = bodyTextAfterRun.includes('Pyrex Quest Level 1!');

    const editorChecks = {
      autoCloseParenQuoteOk,
      autoCloseBracketsOk,
      autoIndentOk,
      liveRunOk,
      samples: { afterParenQuote, afterBrackets, afterIndent },
    };

    // Mobile responsive div overflow audit (390x844) in Light Mode
    const mobileCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const mobilePage = await mobileCtx.newPage();
    await mobilePage.addInitScript(() => {
      window.localStorage.setItem('pyrex-theme', 'light');
    });
    for (const r of [
      { path: '/', name: 'landing-mobile-light' },
      { path: '/dashboard', name: 'roadmap-mobile-light' },
    ]) {
      await mobilePage.goto(`${BASE_URL}${r.path}`, { waitUntil: 'networkidle', timeout: 25000 });
      await mobilePage.waitForTimeout(600);
      const mReport = await runDomDivAudit(mobilePage, r.name, 'light');
      allReports.push(mReport);
      if (SCREENSHOT_DIR) {
        await mobilePage.screenshot({ path: path.join(SCREENSHOT_DIR, `${r.name}.png`) });
      }
    }
    await mobileCtx.close();

    // Quick Dark Mode regression check on / and /dashboard
    const darkCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const darkPage = await darkCtx.newPage();
    await darkPage.addInitScript(() => {
      window.localStorage.setItem('pyrex-theme', 'dark');
    });
    for (const r of [
      { path: '/', name: 'landing-dark' },
      { path: '/dashboard', name: 'roadmap-dark' },
    ]) {
      await darkPage.goto(`${BASE_URL}${r.path}`, { waitUntil: 'networkidle', timeout: 25000 });
      await darkPage.waitForTimeout(600);
      const dReport = await runDomDivAudit(darkPage, r.name, 'dark');
      allReports.push(dReport);
      if (SCREENSHOT_DIR) {
        await darkPage.screenshot({ path: path.join(SCREENSHOT_DIR, `${r.name}.png`) });
      }
    }
    await darkCtx.close();

    // Authenticated Phase 1 UI Audits (Light & Dark Modes):
    // 1. Evolution XP ledger badges ("All-Time Only" live from Welcome XP + "50% XP" diminishing multiplier)
    // 2. LessonWorkspace "Practice Replay" badge + role="status" xp_cap_notice
    // 3. DynamicChapterQuizModal role="status" daily chapter quiz xp_cap_notice
    const phase1Checks = {
      liveWelcomeAllTimeBadgeLight: false,
      liveWelcomeAllTimeBadgeDark: false,
      evolutionMultiplierBadgeLight: false,
      evolutionMultiplierBadgeDark: false,
      lessonPracticeReplayAndCapNoticeLight: false,
      lessonPracticeReplayAndCapNoticeDark: false,
      chapterQuizCapNoticeLight: false,
      chapterQuizCapNoticeDark: false,
    };

    const auditSuffix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    const regResp = await fetch(`${API_URL}/api/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email: `pw_${auditSuffix}@pyrex.dev`,
        username: `pw_${auditSuffix}`,
        password: 'auditpassword123',
      }),
    });
    if (!regResp.ok) {
      throw new Error(`Failed to register Playwright audit user: ${regResp.status}`);
    }
    const authPayload = await regResp.json();
    const authToken = authPayload.access_token;
    const authUser = authPayload.user;

    for (const theme of ['light', 'dark']) {
      const authCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const authPage = await authCtx.newPage();
      authPage.on('console', (msg) => {
        if (msg.type() === 'error') {
          const txt = msg.text();
          if (!txt.includes('ERR_NAME_NOT_RESOLVED')) {
            consoleErrors.push(`[auth-${theme}] ${txt}`);
          }
        }
      });
      authPage.on('pageerror', (err) => {
        consoleErrors.push(`[auth-${theme}] ${err.message}`);
      });

      await authPage.addInitScript(
        ({ t, tok, uid }) => {
          window.localStorage.setItem('pyrex-theme', t);
          window.localStorage.setItem('pyrex_access_token', tok);
          // Mark Module 1 theory explored for this user so Lesson & Chapter Quiz open directly to challenges
          window.localStorage.setItem(`pyrex_explored_module_theory_v2:user_${uid}`, JSON.stringify([1]));
          window.localStorage.setItem('pyrex_explored_module_theory_v2:guest', JSON.stringify([1]));
        },
        { t: theme, tok: authToken, uid: authUser.id }
      );

      // (A) Live /evolution check: real backend welcome transaction renders "All-Time Only"
      await authPage.goto(`${BASE_URL}/evolution`, { waitUntil: 'networkidle', timeout: 25000 });
      await authPage.waitForTimeout(500);
      const liveAllTimeVisible = await authPage.getByText('All-Time Only', { exact: true }).first().isVisible();
      if (theme === 'light') phase1Checks.liveWelcomeAllTimeBadgeLight = liveAllTimeVisible;
      else phase1Checks.liveWelcomeAllTimeBadgeDark = liveAllTimeVisible;

      // Augment /api/progression with a 50% XP diminished ledger entry alongside the real Welcome row
      await authPage.route('**/api/progression', async (route) => {
        const upstream = await route.fetch();
        const json = await upstream.json();
        json.recent_xp = [
          {
            id: 9999,
            amount: 15,
            raw_amount: 30,
            multiplier: 0.5,
            source: 'quiz',
            counts_for_weekly: true,
            idempotency_key: 'quiz_session:audit:9999',
            description: 'Dynamic Quiz: Module 01 (2/2)',
            created_at: new Date().toISOString(),
          },
          ...(json.recent_xp || []),
        ];
        await route.fulfill({ response: upstream, json });
      });
      await authPage.reload({ waitUntil: 'networkidle', timeout: 25000 });
      await authPage.waitForTimeout(500);
      const multVisible = await authPage.getByText('50% XP', { exact: true }).first().isVisible();
      if (theme === 'light') phase1Checks.evolutionMultiplierBadgeLight = multVisible;
      else phase1Checks.evolutionMultiplierBadgeDark = multVisible;
      allReports.push(await runDomDivAudit(authPage, `evolution-ledger-${theme}`, theme));
      await authPage.unroute('**/api/progression');

      // (B) Authenticated LessonWorkspace: Repeat Practice badge + role="status" xp_cap_notice
      await authPage.route('**/api/lessons/submit', async (route) => {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            correct: true,
            xp_earned: 0,
            raw_xp: 0,
            total_xp: authUser.xp,
            already_completed: true,
            reward_kind: 'repeat_practice',
            xp_cap_notice:
              'Daily soft cap (600 weekly XP) active — diminishing returns applied (~50% XP) so you still earn XP while keeping weekly leagues fair.',
            mascot_feedback:
              'Already mastered—and still sharp! Keep advancing along the quest path.',
            explanation: 'Great review of Module 1 fundamentals.',
            stdout: '',
            error: null,
            leveled_up: false,
            new_level: authUser.character_level,
            evolved: false,
            evolution_stage: authUser.evolution_stage,
            mascot_stage: authUser.mascot_stage,
            unlocked_next_module: null,
            new_achievements: [],
            streak_update: {
              qualified_today: true,
              current_streak: 2,
              longest_streak: 2,
              previous_streak: 1,
              streak_incremented: true,
              streak_reset: false,
              freeze_used: false,
              freeze_protected_date: null,
              freeze_protected_timezone: null,
              freeze_refilled: false,
              streak_freezes: 1,
              max_streak_freezes: 2,
            },
            quests_updated: [
              {
                quest_id: `dq:${authUser.id}:2026-12-29:1`,
                slot: 1,
                template_id: 'practice_review_1',
                difficulty: 'easy',
                title: 'Revise 1 Completed Lesson',
                progress_before: 0,
                progress_after: 1,
                target: 1,
                just_completed: true,
                raw_xp_reward: 25,
                xp_awarded: 13,
                xp_cap_notice: 'Daily soft cap active.',
                xp_transaction_id: 9991,
              },
            ],
            quest_xp_awarded: 13,
            user: authUser,
          }),
        });
      });

      await authPage.goto(`${BASE_URL}/lesson/1/1`, { waitUntil: 'networkidle', timeout: 25000 });
      await authPage.getByRole('button', { name: /^Check$/i }).waitFor({ state: 'visible', timeout: 15000 });
      // Answer whichever dynamic question type was generated so "Check" becomes enabled
      const textBox = authPage.locator('#pyrex-text-answer');
      const cmBox = authPage.locator('#pyrex-lesson-editor .cm-content');
      if (await textBox.isVisible()) {
        await textBox.fill('print');
      } else if (await cmBox.isVisible()) {
        await cmBox.click();
        await authPage.keyboard.type('print("ok")');
      } else {
        const firstChoice = authPage.locator('button:has(code)').first();
        if (await firstChoice.isVisible()) {
          await firstChoice.click();
        }
      }
      await authPage.getByRole('button', { name: /^Check$/i }).click();
      await authPage.waitForTimeout(500);
      const replayVisible = await authPage.getByText('Practice Replay', { exact: true }).first().isVisible();
      const lessonNoticeVisible = await authPage
        .locator('[role="status"]')
        .filter({ hasText: /600 weekly XP/i })
        .first()
        .isVisible();
      const rewardPillsVisible = await authPage
        .locator('[data-testid="activity-reward-pills"]')
        .filter({ hasText: /2-Day Streak!/i })
        .filter({ hasText: /Quest Done: Revise 1 Completed Lesson/i })
        .first()
        .isVisible();
      if (theme === 'light') {
        phase1Checks.lessonPracticeReplayAndCapNoticeLight =
          replayVisible && lessonNoticeVisible && rewardPillsVisible;
      } else {
        phase1Checks.lessonPracticeReplayAndCapNoticeDark =
          replayVisible && lessonNoticeVisible && rewardPillsVisible;
      }
      allReports.push(await runDomDivAudit(authPage, `lesson-replay-cap-${theme}`, theme));
      await authPage.unroute('**/api/lessons/submit');

      // (C) Authenticated DynamicChapterQuizModal: role="status" daily chapter quiz cap notice
      await authPage.route('**/api/quiz/submit', async (route) => {
        const reqBody = route.request().postDataJSON();
        const ans = Array.isArray(reqBody?.answers) ? reqBody.answers : [];
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            session_id: reqBody?.session_id ?? 1,
            module_id: 1,
            lesson_id: null,
            correct_count: Math.max(1, ans.length),
            total_questions: Math.max(1, ans.length),
            accuracy_pct: 100,
            passed: true,
            xp_earned: 0,
            raw_xp: 75,
            total_xp: authUser.xp,
            already_completed: false,
            reward_kind: 'capped',
            xp_cap_notice:
              'Daily chapter quiz XP cap reached (2 full-XP + 2 half-XP quizzes/day). Your quiz was still graded for practice — tackle new lessons or return tomorrow for fresh quiz XP!',
            mascot_feedback: 'Brilliant mastery! Practice complete.',
            results: ans.map((a) => ({
              question_id: a.question_id,
              correct: true,
              feedback: 'Correct!',
              explanation: '',
              stdout: '',
              error: null,
            })),
            leveled_up: false,
            new_level: authUser.character_level,
            evolved: false,
            evolution_stage: authUser.evolution_stage,
            mascot_stage: authUser.mascot_stage,
            unlocked_next_module: null,
            new_achievements: [],
            streak_update: {
              qualified_today: true,
              current_streak: 2,
              longest_streak: 2,
              previous_streak: 1,
              streak_incremented: true,
              streak_reset: false,
              freeze_used: false,
              freeze_protected_date: null,
              freeze_protected_timezone: null,
              freeze_refilled: false,
              streak_freezes: 1,
              max_streak_freezes: 2,
            },
            quests_updated: [
              {
                quest_id: `dq:${authUser.id}:2026-12-29:1`,
                slot: 1,
                template_id: 'practice_review_1',
                difficulty: 'easy',
                title: 'Revise 1 Completed Lesson',
                progress_before: 0,
                progress_after: 1,
                target: 1,
                just_completed: true,
                raw_xp_reward: 25,
                xp_awarded: 13,
                xp_cap_notice: 'Daily soft cap active.',
                xp_transaction_id: 9991,
              },
            ],
            quest_xp_awarded: 13,
            user: authUser,
          }),
        });
      });

      await authPage.goto(`${BASE_URL}/dashboard`, { waitUntil: 'networkidle', timeout: 25000 });
      await authPage.waitForTimeout(700);

      // (D) Phase 2D: DailyQuestsPanel (3 slots + collapsible toggle) & StreakStatusDialog (calendar, freezes, switch, timezone)
      const questsPanel = authPage.locator('[data-testid="daily-quests-panel"]');
      await questsPanel.waitFor({ state: 'visible', timeout: 15000 });
      const slot1Ok = await authPage.locator('[data-testid="daily-quest-slot-1"]').isVisible();
      const slot2Ok = await authPage.locator('[data-testid="daily-quest-slot-2"]').isVisible();
      const slot3Ok = await authPage.locator('[data-testid="daily-quest-slot-3"]').isVisible();
      // Test collapse & expand
      await questsPanel.getByRole('button', { name: /Hide/i }).click();
      const collapsedOk = !(await authPage.locator('[data-testid="daily-quest-slot-1"]').isVisible());
      await questsPanel.getByRole('button', { name: /Show Quests/i }).click();
      await authPage.locator('[data-testid="daily-quest-slot-1"]').waitFor({ state: 'visible', timeout: 5000 });

      allReports.push(await runDomDivAudit(authPage, `dashboard-quests-${theme}`, theme));
      if (SCREENSHOT_DIR) {
        await authPage.screenshot({
          path: path.join(SCREENSHOT_DIR, `phase2d-dashboard-${theme}.png`),
          fullPage: false,
        });
      }

      // Open StreakStatusDialog via RoadmapHeader streak pill
      await authPage.locator('[data-testid="roadmap-streak-button"]').click();
      const streakDlg = authPage.locator('dialog[open][data-testid="streak-status-dialog"]');
      await streakDlg.waitFor({ state: 'visible', timeout: 10000 });
      await streakDlg.getByText('7-Day Activity Calendar').waitFor({ state: 'visible', timeout: 10000 });

      // Toggle Auto-Freeze switch and verify persisted status message
      const freezeSwitch = streakDlg.locator('input[type="checkbox"][role="switch"]');
      const initialChecked = await freezeSwitch.isChecked();
      await freezeSwitch.click();
      await streakDlg
        .locator('[role="status"]')
        .filter({ hasText: /Automatic streak freeze protection/i })
        .first()
        .waitFor({ state: 'visible', timeout: 10000 });
      const toggledChecked = await freezeSwitch.isChecked();
      // Restore original toggle state
      await freezeSwitch.click();
      await authPage.waitForTimeout(300);

      allReports.push(await runDomDivAudit(authPage, `streak-dialog-${theme}`, theme));
      if (SCREENSHOT_DIR) {
        await authPage.screenshot({
          path: path.join(SCREENSHOT_DIR, `phase2d-streak-dialog-${theme}.png`),
          fullPage: false,
        });
      }
      await streakDlg.getByRole('button', { name: /Close streak dialog/i }).click();
      await authPage.waitForTimeout(250);

      if (theme === 'light') {
        phase1Checks.phase2DailyQuestsAndStreakDialogLight =
          slot1Ok && slot2Ok && slot3Ok && collapsedOk && toggledChecked !== initialChecked;
      } else {
        phase1Checks.phase2DailyQuestsAndStreakDialogDark =
          slot1Ok && slot2Ok && slot3Ok && collapsedOk && toggledChecked !== initialChecked;
      }

      // (E) Mobile 390x844 authenticated /dashboard overflow & contrast audit (DailyQuestsPanel + Streak button)
      if (theme === 'light') {
        await authPage.setViewportSize({ width: 390, height: 844 });
        await authPage.waitForTimeout(400);
        allReports.push(await runDomDivAudit(authPage, 'dashboard-quests-mobile-light', 'light'));
        if (SCREENSHOT_DIR) {
          await authPage.screenshot({
            path: path.join(SCREENSHOT_DIR, 'phase2d-dashboard-mobile-light.png'),
            fullPage: false,
          });
        }
        await authPage.setViewportSize({ width: 1440, height: 900 });
        await authPage.waitForTimeout(300);
      }

      const quizModalBtn = authPage.getByRole('button', { name: /Chapter Quiz|Dynamic Quiz/i }).first();
      if (await quizModalBtn.isVisible()) {
        await quizModalBtn.click();
        const dialog = authPage.locator('dialog[open]').first();
        await dialog
          .getByRole('button', { name: /Submit Dynamic Quiz/i })
          .waitFor({ state: 'visible', timeout: 15000 });
        // Provide at least one answer so "Submit Dynamic Quiz" enables
        const dlgChoice = dialog.locator('button.font-code').first();
        const dlgText = dialog.locator('textarea').first();
        const dlgCm = dialog.locator('.cm-content').first();
        if (await dlgChoice.isVisible()) {
          await dlgChoice.click();
        } else if (await dlgText.isVisible()) {
          await dlgText.fill('print');
        } else if (await dlgCm.isVisible()) {
          await dlgCm.click();
          await authPage.keyboard.type('\nprint(1)');
        }
        await dialog.getByRole('button', { name: /Submit Dynamic Quiz/i }).click();
        await authPage.waitForTimeout(500);
        const quizNoticeVisible = await dialog
          .locator('[role="status"]')
          .filter({ hasText: /Daily chapter quiz XP cap reached/i })
          .first()
          .isVisible();
        if (theme === 'light') phase1Checks.chapterQuizCapNoticeLight = quizNoticeVisible;
        else phase1Checks.chapterQuizCapNoticeDark = quizNoticeVisible;
        allReports.push(await runDomDivAudit(authPage, `chapter-quiz-cap-${theme}`, theme));
      }
      await authPage.unroute('**/api/quiz/submit');
      await authCtx.close();
    }

    console.log(
      JSON.stringify({ consoleErrors, editorChecks, phase1Checks, reports: allReports }, null, 2)
    );

    const editorFailed =
      !editorChecks.autoCloseParenQuoteOk ||
      !editorChecks.autoCloseBracketsOk ||
      !editorChecks.autoIndentOk ||
      !editorChecks.liveRunOk;

    const phase1Failed = Object.values(phase1Checks).some((ok) => !ok);

    const totalFailures =
      (editorFailed ? 1 : 0) +
      (phase1Failed ? 1 : 0) +
      allReports.reduce(
        (sum, r) =>
          sum +
          (r.docOverflowPx > 2 ? 1 : 0) +
          r.overflowingDivs.length +
          r.strayDarkDivs.length +
          r.contrastIssueCount +
          (r.cloudCount < 6 || !r.backdropNonInteractive || !r.skyVisibleThroughGrid ? 1 : 0),
        0
      );

    if (totalFailures > 0 || consoleErrors.length > 0) {
      process.exitCode = 1;
    }
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
