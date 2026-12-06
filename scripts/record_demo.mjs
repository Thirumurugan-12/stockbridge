import { chromium } from 'playwright'
const B = 'http://127.0.0.1:8877'
const W = 1440, H = 900
const browser = await chromium.launch({ executablePath: process.env.HOME + '/Library/Caches/ms-playwright/chromium-1248/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing' })
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, recordVideo: { dir: 'out', size: { width: W, height: H } } })
const page = await ctx.newPage()
const sleep = (ms) => page.waitForTimeout(ms)
async function cap(text, sub = '') {
  await page.evaluate(([t, s]) => {
    let el = document.getElementById('demo-cap')
    if (!el) {
      el = document.createElement('div'); el.id = 'demo-cap'
      el.style.cssText = 'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:9999;background:rgba(17,17,17,.94);color:#f2f2f2;border:2px solid #8c8c8c;border-radius:6px;padding:12px 22px;font:600 20px "Hind Madurai",system-ui;max-width:1100px;text-align:center;box-shadow:0 8px 24px rgba(0,0,0,.3);pointer-events:none'
      document.body.appendChild(el)
    }
    el.innerHTML = t + (s ? `<div style="font-weight:400;font-size:15px;color:#c8c8c8;margin-top:4px">${s}</div>` : '')
  }, [text, sub])
}
async function card(title, sub, ms) {
  await page.evaluate(([t, s]) => {
    const el = document.createElement('div'); el.id = 'demo-card'
    el.style.cssText = 'position:fixed;inset:0;z-index:10000;background:#111;color:#f2f2f2;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px;font-family:"Barlow Condensed",sans-serif'
    el.innerHTML = `<div style="display:flex;align-items:center;gap:14px"><span style="width:16px;height:16px;border-radius:50%;background:#f2a900;box-shadow:0 0 12px 3px rgba(242,169,0,.5)"></span><span style="font-size:72px;font-weight:600;letter-spacing:.08em">${t}</span></div><div style="font:400 24px 'Hind Madurai',system-ui;color:#c8c8c8;text-align:center;max-width:1000px;line-height:1.5">${s}</div>`
    document.body.appendChild(el)
  }, [title, sub])
  await sleep(ms)
  await page.evaluate(() => document.getElementById('demo-card')?.remove())
}
await (await fetch(B + '/api/reset', { method: 'POST' })).text()

// 1. PHC pharmacist
await page.goto(B + '/?demo=1'); await sleep(1500)
await card('STOCKBRIDGE', 'Voice-driven stock handoff between a Primary Health Centre and the district warehouse<br><span style="color:#f2a900">Gemini Live · Gemini Enterprise · Tamil + English</span>', 4500)
await cap('PHC pharmacist view', 'S. Kavitha at PHC-014 asks for supplies by voice, in Tamil and English')
await sleep(3000)
const newBtn = page.getByRole('button', { name: /New request/ }).first()
if (!(await page.locator('.mic-btn').isEnabled().catch(() => false))) { await newBtn.click(); await sleep(1500) }
await page.locator('.mic-btn').click()
await cap('The pharmacist speaks in Tamil…', 'Gemini Live calls tools: find_item → set_line, while the transcript streams')
const conv = page.locator('.voice, aside, section').first()
const step = async (re, t, sub) => { await page.locator('li.turn').filter({ hasText: re }).first().waitFor({ timeout: 30000 }).catch(() => {}); await cap(t, sub) }
await step(/pieces/, '"12 pieces": wrong unit. Dressings are issued in packs', 'The line is flagged UNCLEAR on the board, so confirm stays locked')
await step(/correction/, 'The pharmacist corrects herself: "இல்லை, correction, 12 packs"', 'Gemini Live calls set_line again; the edit bumps the version and is logged')
await step(/as per the consumables checklist/, 'Gemini reads the fix back and cites the SOP', 'Checklist grounded in the district indent SOP via Gemini Enterprise search')
await step(/Paracetamol/, 'Paracetamol 40 strips, ORS 200 sachets, Tuesday 10:00 slot', 'Each unit is checked against the item\'s issue unit')
await step(/சரி, confirm/, 'Full read-back, then "சரி, confirm."', 'Confirm works only when the read-back matches the latest version')
await page.getByText('Conversation record').first().waitFor({ timeout: 30000 }).catch(() => {})
await sleep(1200)
await cap('Confirmed: REQ-0412 is now on the district board', 'Every spoken turn is kept as a conversation record on the request')
await sleep(4500)

// 2. Warehouse
await page.goto(B + '/warehouse?demo=1'); await sleep(1200)
await cap('District warehouse clerk view', 'R. Murugan sees the new indent flip onto the split-flap pickup board')
await sleep(4000)
const row = page.getByLabel('REQ-0412').first()
if (await row.count()) { await row.click(); await sleep(1500) }
await cap('Only 8 of 12 dressing packs are on hand', 'The clerk records what is ready; stock limits are checked')
await page.mouse.wheel(0, 380); await sleep(4500)
await page.getByRole('button', { name: /Acknowledge/ }).click()
await sleep(800)
await page.mouse.wheel(0, -1000)
await cap('Acknowledged as PARTIAL', '4 packs stay outstanding on the same request: no new paperwork, no lost balance')
await sleep(5500)

// 3. Receipt
await page.goto(B + '/receipt/REQ-0412?demo=1'); await sleep(1200)
await cap('Shared pickup receipt', 'Requested / ready / outstanding, line by line, in one unit each')
await sleep(4500)
await page.mouse.wheel(0, 450); await sleep(1000)
await cap('Pick list and full audit trail', 'Who changed what, when, and by voice, tap or hand')
await sleep(5000)
await page.mouse.wheel(0, -450); await sleep(1500)
await page.evaluate(() => document.getElementById('demo-cap')?.remove())
await card('STOCKBRIDGE', 'Speak the indent. Confirm the read-back. Collect what\'s ready.<br>The balance never gets lost.<br><span style="color:#8c8c8c;font-size:18px">Synthetic data · Build with Google Gemini 2026 · PS02</span>', 5000)
const v = page.video()
await ctx.close(); await browser.close()
console.log(await v.path())
