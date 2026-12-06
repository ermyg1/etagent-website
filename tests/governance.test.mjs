// Run against "npm run build" with a local Chrome installation.
import assert from 'node:assert/strict'
import { after, afterEach, before, beforeEach, test } from 'node:test'
import { chromium } from 'playwright-core'
import { preview } from 'vite'

const courier = '/demo/delivery-exception-review'
const banking = '/demo/fraud-reimbursement-review'
const command = '/demo/command-centre'
let server, browser, page, context, origin, unexpectedRequests

before(async () => {
  server = await preview({ preview: { host: '127.0.0.1', port: 0 } })
  origin = 'http://127.0.0.1:' + server.httpServer.address().port
  browser = await chromium.launch(process.env.PLAYWRIGHT_EXECUTABLE_PATH
    ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH }
    : { channel: 'chrome' })
})
after(async () => {
  try { await browser?.close() } finally { await server?.close() }
})

beforeEach(async () => {
  context = await browser.newContext({
    baseURL: origin, viewport: { width: 1600, height: 1000 },
    reducedMotion: 'reduce', serviceWorkers: 'block',
  })
  unexpectedRequests = []
  // Only serve the built page and its assets. Omit the site's external font stylesheet.
  await context.route('**/*', route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin === origin && request.method() === 'GET' &&
        (request.resourceType() === 'document' || url.pathname.startsWith('/assets/'))) {
      return route.continue()
    }
    if (!(url.origin === 'https://fonts.googleapis.com' && request.resourceType() === 'stylesheet')) {
      unexpectedRequests.push(request.method() + ' ' + url)
    }
    return route.abort()
  })
  page = await context.newPage()
  page.setDefaultTimeout(5000)
})
afterEach(async () => {
  await context?.close()
  assert.deepEqual(unexpectedRequests, [], 'Unexpected HTTP requests during the exercised journey')
})

const button = (name, scope = page) => scope.getByRole('button', { name, exact: typeof name === 'string' })
const visible = locator => locator.waitFor({ state: 'visible' })
const shown = text => visible(page.getByText(text, { exact: typeof text === 'string' }))
const field = (scope, label) => scope.getByRole('term').filter({ hasText: new RegExp('^' + label + '$', 'i') })
  .locator('xpath=following-sibling::dd[1]')

test('public routes render their own page and internal navigation resolves to real targets', async () => {
  const headings = new Map([
    ['/', /governance-first design/i], ['/product', /architecture for governed AI/i],
    ['/trust', /governance and trust design/i], ['/governance-demo', /governed AI decision flow/i],
    ['/use-cases', /governed workflows/i], [command, /command centre/i],
    [courier, /governed delivery exception/i], [banking, /governed fraud reimbursement/i],
    ['/privacy-policy', /privacy policy/i], ['/terms-of-use', /terms of use/i],
  ])
  const destinations = new Map()
  const links = []
  for (const [path, name] of headings) {
    await page.goto(path)
    await visible(page.getByRole('heading', { level: 1, name }))
    destinations.set(path, await page.locator('[id]').evaluateAll(nodes => nodes.map(node => node.id)))
    for (const href of await page.locator('a[href]').evaluateAll(nodes => nodes.map(node => node.href))) {
      const url = new URL(href)
      if (url.origin === origin) links.push({ path, url })
    }
  }
  for (const { path, url } of links) {
    const ids = destinations.get(url.pathname)
    assert.ok(ids, path + ' links to unknown route ' + url.pathname)
    if (url.hash) assert.ok(ids.includes(decodeURIComponent(url.hash.slice(1))), path + ' links to missing ' + url.href)
  }
  await page.goto('/')
  const nav = page.getByRole('navigation', { name: 'Primary navigation' })
  for (const href of ['/#home', '/#governance-model', '/governance-demo', '/use-cases', command, '/trust']) {
    await visible(nav.locator('a[href="' + href + '"]'))
  }
  await nav.getByRole('link', { name: 'Use Cases' }).click()
  for (const path of [courier, banking, command]) {
    const link = page.getByRole('main').locator('a[href="' + path + '"]')
    await link.click()
    await visible(page.getByRole('heading', { level: 1, name: headings.get(path) }))
    await page.goBack()
  }
  await page.goto('/missing-regression-route')
  await visible(page.getByRole('heading', { level: 1, name: 'Page Not Found' }))
})

test('shared links with a trailing slash keep route metadata and navigation state', async () => {
  const routes = ['/product', '/trust', '/use-cases', '/governance-demo', courier,
    banking, command, '/privacy-policy', '/terms-of-use']
  for (const path of routes) {
    await page.goto(path)
    const heading = await page.getByRole('heading', { level: 1 }).innerText()
    const title = await page.title()
    const nav = page.getByRole('navigation', { name: 'Primary navigation' })
    const active = await nav.locator('[aria-current="page"]').allTextContents()
    await page.goto(path + '/?shared=1')
    await visible(page.getByRole('heading', { level: 1, name: heading, exact: true }))
    await page.waitForFunction(expected => document.title === expected, title)
    assert.deepEqual(await nav.locator('[aria-current="page"]').allTextContents(), active, path)
  }
  await page.goto('/missing-regression-route/')
  await visible(page.getByRole('heading', { level: 1, name: 'Page Not Found' }))
})

test('desktop navigation highlights the current homepage section after clicks and history changes', async () => {
  await page.goto('/')
  const nav = page.getByRole('navigation', { name: 'Primary navigation' })
  const current = nav.locator('[aria-current="page"]')
  await visible(current.filter({ hasText: 'Home' }))
  await nav.getByRole('link', { name: 'Governance model', exact: true }).press('Enter')
  await visible(current.filter({ hasText: 'Governance model' }))
  assert.equal(new URL(page.url()).hash, '#governance-model')
  await page.goBack()
  await visible(current.filter({ hasText: 'Home' }))
  await page.goForward()
  await visible(current.filter({ hasText: 'Governance model' }))
  await page.goto('/')
  await page.getByText('On this page', { exact: true }).click()
  await page.getByRole('navigation', { name: 'Homepage sections' })
    .getByRole('link', { name: 'How approvals work' }).click()
  await visible(current.filter({ hasText: 'Governance model' }))
})

async function assertPreviewTargetVisible(target) {
  const result = await target.evaluate(el => {
    const rect = el.getBoundingClientRect()
    const headerBottom = document.querySelector('.site-header').getBoundingClientRect().bottom
    const x = rect.left + rect.width / 2
    const style = getComputedStyle(el)
    const extent = Math.max(0, parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset))
    const outlineGaps = [
      rect.top - extent - headerBottom, innerHeight - rect.bottom - extent,
      rect.left - extent, innerWidth - rect.right - extent,
    ]
    return {
      top: rect.top, bottom: rect.bottom, headerBottom, height: innerHeight,
      button: el.tagName === 'BUTTON', outlineGaps,
      visibleFocus: el.matches(':focus-visible') && style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0,
      unobscured: [rect.top + 2, rect.bottom - 2].every(y => el.contains(document.elementFromPoint(x, y))),
    }
  })
  assert.ok(result.top >= result.headerBottom && result.bottom <= result.height && result.unobscured,
    JSON.stringify(result))
  if (result.button) {
    assert.ok(result.visibleFocus && result.outlineGaps.every(gap => gap >= 12), JSON.stringify(result))
  }
}

for (const width of [320, 1440]) {
  test(`homepage contents is a compact, keyboard-operable section list at ${width}px`, async () => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/')
    const toggle = page.getByText('On this page', { exact: true })
    const contents = page.getByRole('navigation', { name: 'Homepage sections' })
    assert.equal(await contents.isVisible(), false)
    await toggle.focus()
    await page.keyboard.press('Enter')
    assert.deepEqual(await contents.getByRole('link').evaluateAll(links => links.map(link => link.hash)),
      ['#problem', '#why-governance-matters', '#governance-model', '#how-et-agent-works', '#homepage-documentation'])
    assert.ok(await contents.evaluate(el => getComputedStyle(el.parentElement).position === 'static' &&
      document.documentElement.scrollWidth === document.documentElement.clientWidth))
    await page.keyboard.press('Tab')
    await page.keyboard.press('Enter')
    assert.equal(new URL(page.url()).hash, '#problem')
    assert.equal(await page.evaluate(() => document.activeElement.id), 'problem')
    await assertPreviewTargetVisible(page.locator('#problem-title'))
  })
}

for (const width of [320, 375]) {
  test(`preview anchor and keyboard focus clear the sticky header at ${width}px`, async () => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/#governance-model', { waitUntil: 'networkidle' })
    const heading = page.locator('#workflow-preview-title')
    await assertPreviewTargetVisible(heading)

    await page.goto('/')
    await page.getByText('On this page', { exact: true }).click()
    await page.getByRole('navigation', { name: 'Homepage sections' })
      .getByRole('link', { name: 'How approvals work' }).click()
    assert.equal(new URL(page.url()).hash, '#governance-model')
    await assertPreviewTargetVisible(heading)

    const controls = page.locator('#governance-model button')
    for (let i = 0; i < 13; i++) {
      const index = i < 7 ? i : 12 - i
      await page.keyboard.press(i < 7 ? 'Tab' : 'Shift+Tab')
      const current = controls.nth(index)
      assert.ok(await current.evaluate(el => el === document.activeElement))
      await assertPreviewTargetVisible(current)
      await page.keyboard.press(i % 2 ? 'Space' : 'Enter')
      await assertPreviewTargetVisible(current)
      assert.equal(await current.getAttribute('aria-expanded'), 'true')
    }

    // Both controls fit comfortably; focus and opening the earlier detail should leave scrollY alone.
    await controls.nth(1).focus()
    await controls.first().evaluate(el => window.scrollBy({
      top: el.getBoundingClientRect().top - 200, behavior: 'instant',
    }))
    await page.keyboard.press('Enter')
    const comfortableScroll = await page.evaluate(() => scrollY)
    await page.keyboard.press('Shift+Tab')
    await assertPreviewTargetVisible(controls.first())
    await page.keyboard.press('Space')
    assert.equal(await page.evaluate(() => scrollY), comfortableScroll)

    // Start with Impact visible and the preceding policy button underneath the header.
    await controls.nth(3).focus()
    await controls.nth(2).evaluate(el => window.scrollBy({
      top: el.getBoundingClientRect().top - 8, behavior: 'instant',
    }))
    await page.keyboard.press('Shift+Tab')
    assert.ok(await controls.nth(2).evaluate(el => el === document.activeElement))
    await assertPreviewTargetVisible(controls.nth(2))
    await page.keyboard.press('Enter')
    await assertPreviewTargetVisible(controls.nth(2))
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  })
}

for (const width of [320, 375, 768, 1440]) {
  test(`Command Centre evaluation invitation before any human decision at ${width}px`, async () => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto(command, { waitUntil: 'networkidle' })
    const requests = []
    page.on('request', request => requests.push(request.url()))
    const title = 'Explore a governed workflow for your organisation'
    const invitation = page.getByRole('complementary', { name: title, exact: true })
    await visible(invitation.getByRole('heading', { level: 2, name: title }))
    await shown('No temporary Decision Record')
    assert.ok(await invitation.evaluate(el => el.previousElementSibling?.id === 'audit-record' &&
      el.nextElementSibling === null && el.scrollWidth <= el.clientWidth &&
      document.documentElement.scrollWidth <= document.documentElement.clientWidth))
    await visible(invitation.getByText('This Command Centre is a synthetic, browser-local prototype. It does not connect to live operational systems, grant execution authority or create persistent audit records.', { exact: true }))
    assert.equal(await invitation.getByRole('link').count(), 2)
    await button('Reset synthetic demo').focus()
    for (const [name, href] of [
      ['Discuss an architecture review', 'mailto:ermias@etagent.io?subject=E.T%20Agent%20architecture%20review'],
      ['Explore the Trust Centre', '/trust'],
    ]) {
      const link = invitation.getByRole('link', { name, exact: true })
      assert.equal(await link.getAttribute('href'), href)
      await page.keyboard.press('Tab')
      assert.ok(await link.evaluate(el => el === document.activeElement && el.matches(':focus-visible') &&
        getComputedStyle(el).outlineStyle === 'solid' && parseFloat(getComputedStyle(el).outlineWidth) > 0 &&
        el.offsetHeight >= 44 && el.offsetWidth >= 44), name)
    }
    assert.deepEqual(requests, [])
    await page.keyboard.press('Enter')
    await visible(page.getByRole('heading', { level: 1, name: /governance and trust design/i }))
    assert.equal(page.url(), origin + '/trust')
  })

  test(`synthetic homepage preview and Command Centre journey at ${width}px`, async () => {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/#governance-model')
    const hero = page.locator('#home')
    const preview = hero.getByRole('region', { name: 'Partnership brief for human review' })
    await visible(preview.getByText('Synthetic workflow illustration', { exact: true }))
    await visible(preview.getByText('SYN-CMD-001 · Mara Vale — fictional individual creator'))
    const status = preview.locator('.workflow-preview__case')
    const checkpoints = [
      ['Request', /Assess synthetic public-presence signals/],
      ['Intelligence', /Pre-authored advisory recommendation.*Prepare a partnership brief for human review/s],
      ['Illustrated policy check', /Audience demographics, campaign performance and contact currency are not verified.*EVID-01 · Evidence incomplete.*OUTR-01 · Requires human decision/s],
      ['Impact Summary', /could mischaracterise the fictional subject.*External systems affected — None/s],
      ['Human Approval', /Authorise preparation of a simulated draft outreach brief only/],
      ['Simulated Execution', /pending human review.*No message will be sent.*no API will be triggered/s],
      ['Demonstration Audit Record', /Sample record layout.*PLAN-REF-SYN-CMD-001-V1-COMMS-INTERNAL.*IMP-SYN-CMD-001-A/s],
    ]
    const controls = preview.getByRole('button')
    assert.equal(await controls.count(), checkpoints.length)
    assert.equal(await preview.getByRole('listitem').count(), checkpoints.length)
    assert.deepEqual(await page.locator('main section[id]').evaluateAll(nodes =>
      nodes.filter(node => !node.parentElement.closest('section')).map(node => node.id)), [
      'home', 'problem', 'why-governance-matters', 'introducing-et-agent', 'how-et-agent-works',
      'comparison', 'core-enterprise-capabilities', 'enterprise-trust', 'interactive-governance',
      'enterprise-use-cases', 'built-for-enterprise', 'homepage-documentation', 'contact',
    ])
    assert.equal(await controls.first().getAttribute('aria-expanded'), 'true')
    assert.equal(await preview.locator('form, input, textarea, select').count(), 0)
    await controls.first().focus()
    for (const [index, [label, detail]] of checkpoints.entries()) {
      const control = button(label, preview)
      if (index > 0) await page.keyboard.press('Tab')
      await page.keyboard.press(index % 2 ? 'Space' : 'Enter')
      assert.ok(await control.evaluate(el => document.activeElement === el &&
        getComputedStyle(el).outlineStyle !== 'none' &&
        el.offsetWidth >= 44 && el.offsetHeight >= 44))
      assert.equal(await preview.getByRole('button', { expanded: true }).count(), 1)
      assert.equal(await control.getAttribute('aria-expanded'), 'true')
      const panel = page.locator('#' + await control.getAttribute('aria-controls'))
      await visible(panel)
      assert.match(await panel.innerText(), detail)
      assert.equal(await preview.locator('.workflow-preview__detail:visible').count(), 1)
      assert.equal(await preview.locator('.workflow-preview__detail[hidden]').count(), 6)
      assert.ok(await panel.evaluate(el => el.scrollWidth <= el.clientWidth &&
        document.documentElement.scrollWidth <= document.documentElement.clientWidth))
      await visible(status.getByText('Awaiting human decision', { exact: true }))
    }
    for (const label of ['Human decision', 'Rationale', 'Simulated outcome']) {
      assert.equal(await field(preview, label).innerText(), 'Awaiting human decision')
    }
    await page.keyboard.press('Shift+Tab')
    await page.keyboard.press('Enter')
    assert.equal(await button('Simulated Execution', preview).getAttribute('aria-expanded'), 'true')
    await button('Request', preview).click()
    assert.equal(await controls.first().getAttribute('aria-expanded'), 'true')
    await visible(preview.getByText(/No operational action has been taken/))
    await visible(hero.getByText(/prototype and synthetic demonstrations/))
    assert.ok(await preview.evaluate(element =>
      element.id === location.hash.slice(1) && element.scrollWidth <= element.clientWidth &&
      document.documentElement.scrollWidth <= document.documentElement.clientWidth))
    const links = hero.getByRole('link')
    assert.deepEqual(await links.allTextContents(), ['Choose a use case', 'Request Architecture Review'])
    assert.equal(await links.first().getAttribute('href'), '/use-cases')
    assert.equal(await links.last().getAttribute('href'), '#contact')
    await links.last().focus()
    await page.keyboard.press('Shift+Tab')
    assert.ok(await button('See it in action', hero).evaluate(element =>
      element === document.activeElement && getComputedStyle(element).outlineStyle !== 'none'))
    await page.keyboard.press('Shift+Tab')
    assert.ok(await links.first().evaluate(element =>
      element === document.activeElement && getComputedStyle(element).outlineStyle !== 'none'))
    await page.keyboard.press('Enter')
    await visible(page.getByRole('heading', { level: 1, name: /Governed workflows/i }))
    assert.equal(page.url(), origin + '/use-cases')
    const scenarios = page.locator('.use-case-card')
    assert.equal(await scenarios.count(), 3)
    assert.deepEqual(await scenarios.evaluateAll(cards => cards.map(card => card.getAttribute('href'))),
      ['/demo/delivery-exception-review', '/demo/fraud-reimbursement-review', command])
    await scenarios.filter({ hasText: 'E.T Agent Command Centre' }).click()
    await visible(page.getByRole('heading', { level: 1, name: /Command Centre/i }))
    assert.equal(page.url(), origin + command)
    await visible(page.locator('#audit-record').getByText('No temporary Decision Record'))
    assert.equal(await page.locator('input[name="decision"]:checked').count(), 0)
    assert.equal(await page.getByLabel('Written rationale').inputValue(), '')
  })
}

test('the Command Centre starts with a fictional case and keyboard navigation to an unmodified plan', async () => {
  for (const viewport of [{ width: 1600, height: 1000 }, { width: 390, height: 844 }, { width: 320, height: 700 }]) {
    await page.setViewportSize(viewport)
    await page.goto(command)
    const start = page.getByRole('region', { name: 'A partnership brief needs your review' })
    const disclosure = start.getByText(/Simulation only.*nothing is sent/)
    const link = start.getByRole('link', { name: 'Start here: review the proposed plan' })
    await visible(disclosure)
    await visible(link)
    const placement = await link.evaluate(element => {
      const rect = element.getBoundingClientRect()
      return { top: rect.top, bottom: rect.bottom, height: innerHeight, scroll: document.documentElement.scrollWidth, width: document.documentElement.clientWidth }
    })
    assert.ok(placement.top >= 0 && placement.bottom <= placement.height && placement.scroll <= placement.width,
      JSON.stringify(placement) + 'Start link should be in the first view without horizontal overflow')
    await link.focus()
    await page.keyboard.press('Enter')
    assert.equal(new URL(page.url()).hash, '#approvals')
    const approvals = page.getByRole('region', { name: 'Human Approvals' })
    assert.ok(await approvals.evaluate(element => document.activeElement === element))
    await visible(approvals.getByRole('heading', { name: 'Plan v1' }))
    assert.equal(await approvals.locator('input[name="decision"]:checked').count(), 0)
    assert.equal(await approvals.getByLabel('Written rationale').inputValue(), '')
    await visible(page.getByText(/No AI model or inference provider is invoked/).first())
  }
})

test('the sidebar marks the visible section after scrolling and keyboard navigation', async () => {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto(command)
    const nav = page.getByRole('navigation', { name: 'Command Centre sections' })
    const active = name => page.waitForFunction(text =>
      document.querySelector('.cc-local-nav [aria-current="location"]')?.textContent === text, name)
    await active('Overview')
    await page.locator('#intelligence').evaluate(el => el.scrollIntoView({ block: 'start', behavior: 'instant' }))
    await active('Intelligence')
    await nav.getByRole('link', { name: 'Work Queue' }).focus()
    await page.keyboard.press('Enter')
    await active('Work Queue')
    await nav.getByRole('link', { name: 'Decision Record' }).focus()
    await page.keyboard.press('Enter')
    await active('Decision Record')
    assert.equal(await nav.locator('[aria-current="location"]').count(), 1)
    assert.equal(await page.locator('#audit-record').evaluate(el => el === document.activeElement), true)
  }
})

test('product and Trust pages disclose the prototype and assurance limits', async () => {
  await page.goto('/product')
  await shown(/public prototype illustrates these responsibilities with browser-local examples/i)
  await shown(/no live AI or operational execution service/i)
  await page.goto('/trust')
  await shown(/provides no certification, attestation or framework-mapping evidence/i)
})

test('walkthrough distinguishes illustrative human approval, simulated execution and sample records', async () => {
  await page.goto('/governance-demo')
  await shown(/invokes no AI model, connects to no live system and creates no approval or production record/i)
  await button(/illustrative human approval/i).click()
  await shown('Human authority required')
  await button(/next/i).click()
  await shown('Execution is simulated here')
  await button(/next/i).click()
  await shown('Sample evidence fields')
})

for (const viewport of [
  { width: 320, height: 568 },
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
]) {
  test('walkthrough opens each selected stage in view at ' + viewport.width + 'px', async () => {
    await page.setViewportSize(viewport)
    await page.goto('/governance-demo')
    const timeline = page.getByRole('list', { name: 'Governance walkthrough stages' })
    const request = button(/request$/i, timeline)
    const analysis = button(/example AI analysis/i, timeline)
    const assertInView = async name => {
      const heading = page.getByRole('heading', { name, exact: true })
      const header = await page.locator('.site-header').boundingBox()
      const box = await heading.boundingBox()
      assert.ok(box && box.y >= header.y + header.height - 1, 'Heading must clear the sticky header')
      assert.ok(box.y + box.height <= viewport.height, 'Heading must be visible without manual scrolling')
      return heading
    }
    assert.equal(await request.getAttribute('aria-expanded'), 'false')
    await request.click()
    assert.equal(await request.getAttribute('aria-expanded'), 'true')
    const panel = page.locator('#' + await request.getAttribute('aria-controls'))
    assert.ok(await panel.evaluate(element => element.previousElementSibling?.localName === 'button'))
    await assertInView('Request')
    assert.ok(await button('Previous', panel).isDisabled())
    await analysis.press('Enter')
    assert.equal(await analysis.getAttribute('aria-expanded'), 'true')
    assert.equal(await request.getAttribute('aria-expanded'), 'false')
    assert.equal(await analysis.evaluate(element => document.activeElement === element), true)
    await assertInView('Example AI analysis')
    await button('Next').press('Enter')
    const policyHeading = await assertInView('Policy Review')
    assert.equal(await policyHeading.evaluate(element => document.activeElement === element), true)
    await button('Previous').click()
    await assertInView('Example AI analysis')
    await analysis.click()
    assert.equal(await analysis.getAttribute('aria-expanded'), 'true')
    await assertInView('Example AI analysis')
    const stages = await timeline.locator('.governance-timeline__button').all()
    assert.equal(stages.length, 8)
    for (const stage of stages) {
      const title = await stage.locator('.governance-timeline__label').innerText()
      await stage.click()
      await assertInView(title)
      assert.equal(await timeline.locator('button[aria-expanded="true"]').count(), 1)
    }
    assert.ok(await button('Next').isDisabled())

    // Mimic scrolling back up until Request is near the lower half, not
    // already parked below the sticky header by an automated click.
    const driftBackToRequest = () => request.evaluate(element => {
      const target = scrollY + element.getBoundingClientRect().top - innerHeight * 0.6
      window.scrollTo({ top: target, behavior: 'instant' })
    })
    const assertRequestAtFront = async () => {
      const header = await page.locator('.site-header').boundingBox()
      const trigger = await request.boundingBox()
      const offset = trigger.y - (header.y + header.height)
      assert.ok(offset >= -1 && offset <= 60, 'Request should move just below the header, offset=' + offset)
      await assertInView('Request')
      const outcome = panel.locator('.walkthrough-stage-detail__title')
      assert.ok(await outcome.isVisible())
    }
    await driftBackToRequest()
    await request.click()
    await assertRequestAtFront()
    await driftBackToRequest()
    await request.click()
    await assertRequestAtFront()
  })
}

test('desktop walkthrough keeps its side-by-side stage list and detail pane', async () => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/governance-demo')
  const timeline = page.getByRole('list', { name: 'Governance walkthrough stages' })
  const analysis = button(/example AI analysis/i, timeline)
  assert.equal(await analysis.getAttribute('aria-expanded'), null)
  await analysis.click()
  assert.equal(await analysis.getAttribute('aria-current'), 'step')
  const detail = page.getByRole('heading', { name: 'Example AI analysis', exact: true })
  const [listBox, detailBox] = await Promise.all([timeline.boundingBox(), detail.boundingBox()])
  assert.ok(detailBox.x > listBox.x + listBox.width, 'Desktop details must remain beside the list')
})

test('courier review requires a human decision, rationale and confirmations, then clears on refresh', async () => {
  await page.goto(courier)
  await shown(/no connection to a live delivery system/i)
  await shown('Execution blocked')
  const nav = page.getByRole('navigation', { name: 'Delivery exception review progress' })
  const record = button(/decision record/i, nav)
  assert.ok(await record.isDisabled())
  await button(/human review/i, nav).click()
  const submit = button('Record demonstration decision')
  const rationale = 'Hold until the missing delivery evidence is reviewed.'
  assert.ok(await submit.isDisabled())
  await page.getByRole('textbox', { name: 'Decision rationale' }).fill(rationale)
  const authority = page.getByRole('checkbox', { name: /I am authorised/ })
  for (const check of await page.getByRole('checkbox').all()) await check.check()
  assert.ok(await submit.isDisabled(), 'A reviewer must select an outcome')
  await page.getByRole('radio', { name: 'Request more evidence' }).check()
  await authority.uncheck()
  assert.ok(await submit.isDisabled(), 'A reviewer must confirm their authority')
  await authority.check()
  await page.getByRole('radio', { name: 'Accepted', exact: true }).check()
  await page.getByRole('textbox', { name: 'Decision rationale' }).fill('   ')
  assert.ok(await submit.isDisabled(), 'A rationale must contain more than whitespace')
  await page.getByRole('textbox', { name: 'Decision rationale' }).fill(rationale)
  await submit.click()
  await visible(page.getByRole('heading', { name: 'Request more evidence' }))
  await shown(rationale)
  await shown('Execution remained blocked')
  await button(/human review/i, nav).click()
  assert.equal(await submit.count(), 0)
  await page.reload()
  assert.ok(await record.isDisabled())
})

test('bank review gates case access, amendment, and risk acknowledgement before creating a temporary record', async () => {
  await page.goto(banking)
  await shown(/no bank account or banking system is connected/i)
  await shown('External execution blocked')
  const nav = page.getByRole('navigation', { name: 'Fraud reimbursement review workflow' })
  const record = button(/decision record/i, nav)
  assert.equal(await button(/human review/i, nav).count(), 0)
  await button('Open review').click()
  await button(/human review/i, nav).click()
  const submit = button('Record temporary demonstration decision')
  await page.getByRole('radio', { name: 'Amend advisory recommendation' }).check()
  await page.getByRole('textbox', { name: 'Human rationale' }).fill('Material evidence remains outstanding.')
  for (const check of await page.getByRole('group', { name: 'Required confirmations' }).getByRole('checkbox').all()) {
    await check.check()
  }
  const risk = page.getByRole('checkbox', { name: /I acknowledge that/ })
  await risk.check()
  await submit.click()
  const alert = page.getByRole('alert')
  assert.match(await alert.innerText(), /Describe the amendment/)
  assert.equal(await record.count(), 0)
  await risk.uncheck()
  await page.getByRole('textbox', { name: /Amendment description/ }).fill('Request specialist review.')
  await submit.click()
  assert.match(await alert.innerText(), /Acknowledge the unresolved risk/)
  assert.equal(await record.count(), 0)
  await risk.check()
  await submit.click()
  await visible(page.getByRole('heading', { name: 'Recommendation amended' }))
  assert.equal(await field(page, 'Reviewer’s amendment').innerText(), 'Request specialist review.')
  await shown(/no external action executed/i)
  await page.reload()
  await button('Open review').click()
  assert.equal(await record.count(), 0)
})

test('phone fraud navigation keeps each stage reachable without horizontal scrolling', async () => {
  for (const width of [320, 390, 430]) {
    await page.setViewportSize({ width, height: 740 })
    await page.goto(banking)
    const nav = page.getByRole('navigation', { name: 'Fraud reimbursement review workflow' })
    const picker = nav.getByRole('combobox', { name: 'Choose a workflow stage' })
    const next = button('Next', nav)
    const previous = button('Previous', nav)
    assert.ok(await next.isDisabled())
    assert.ok(await picker.locator('option[value="review"]').isDisabled())
    await button('Open review').click()
    const ids = ['overview', 'evidence', 'timeline', 'policy', 'circumstances', 'impact', 'recommendation', 'review']
    for (const id of ids) {
      assert.equal(await picker.inputValue(), id)
      await page.waitForFunction((id) => {
        const el = document.getElementById('bank-view-' + id)
        if (!el || document.activeElement !== el) return false
        const rect = el.getBoundingClientRect()
        return rect.top >= 0 && rect.bottom <= innerHeight &&
          el.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2))
      }, id)
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
      if (id !== 'review') {
        assert.ok(await next.isEnabled())
        assert.ok((await next.boundingBox()).height >= 44)
        await next.click()
      }
    }
    assert.ok(await picker.locator('option[value="record"]').isDisabled())
    assert.ok(await next.isDisabled())
    await page.getByRole('textbox', { name: 'Human rationale' }).fill('Ask for more evidence.')
    await previous.click()
    assert.equal(await picker.inputValue(), 'recommendation')
    await picker.selectOption('review')
    assert.equal(await page.getByRole('textbox', { name: 'Human rationale' }).inputValue(), 'Ask for more evidence.')
  }
})

test('banking inbox and Human Review stay reachable on short landscape phones', async () => {
  for (const viewport of [{ width: 780, height: 360 }, { width: 844, height: 390 }]) {
    await page.setViewportSize(viewport)
    await page.goto(banking)
    await visible(page.getByText(/no bank account or banking system is connected/i))
    await button('Open review').click()
    const nav = page.getByRole('navigation', { name: 'Fraud reimbursement review workflow' })
    await nav.getByRole('combobox', { name: 'Choose a workflow stage' }).selectOption('review')
    const heading = page.getByRole('heading', { name: 'Human Review', exact: true })
    await page.waitForFunction(() => {
      const el = document.activeElement
      if (!(el instanceof HTMLElement) || el.id !== 'bank-view-review') return false
      const rect = el.getBoundingClientRect()
      const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)
      return rect.bottom <= innerHeight && el.contains(hit)
    })
    assert.ok(await heading.evaluate(el => document.activeElement === el))
    const rationale = page.getByRole('textbox', { name: 'Human rationale' })
    await rationale.click()
    await rationale.fill('Fictional case requires more evidence.')
    assert.equal(await rationale.inputValue(), 'Fictional case requires more evidence.')
  }
})

test('Command Centre approval is version-bound and checkpoint replay grants no authority', async () => {
  await page.goto(command)
  await shown('No live integrations')
  await shown('Human approval required')
  const submit = button(/Submit human decision/)
  const audit = page.locator('#audit-record')
  await button('Policy Blocked').click()
  assert.ok(await submit.isDisabled())
  await button('All', page.locator('#work-queue')).click()
  await button(/SYN-CMD-001/, page.locator('#work-queue')).click()
  await page.getByRole('radio', { name: 'Approve simulated brief preparation' }).check()
  await submit.click()
  assert.match(await page.getByRole('alert').innerText(), /written rationale/i)
  await visible(audit.getByText('No temporary Decision Record'))
  const rationale = 'Approve preparation of the fictional internal brief only.'
  await page.getByLabel('Written rationale').fill(rationale)
  await submit.click()
  await visible(audit.getByText('Your reason: ' + rationale, { exact: true }))
  await audit.getByText('Technical details: Plan v1 record', { exact: true }).click()
  assert.equal(await field(audit, 'Rationale').innerText(), rationale)
  assert.equal(await field(audit, 'Execution status').innerText(), 'No external execution')
  await button('Try the changed plan', audit).click()
  await visible(audit.getByRole('heading', { name: 'Plan v1 approval no longer applies' }))
  await audit.getByText('Technical details: approval invalidation', { exact: true }).click()
  assert.equal(await field(audit, 'Resulting approval state').innerText(), 'INVALIDATED')
  assert.equal(await field(audit, 'Resulting execution-authority state').innerText(), 'NONE')
  const replay = page.locator('.cc-replay button').filter({ hasText: 'Replay Governance Evaluation' })
  assert.ok(await submit.isDisabled())
  assert.ok(await replay.isDisabled())
  await button('Review Plan v2 example policy result').click()
  assert.ok(await replay.isDisabled())
  assert.ok(await submit.isDisabled())
  await button('Review Plan v2 example impact assessment').click()
  await page.waitForFunction(() => document.activeElement?.id === 'decision-entry')
  await page.getByText('Technical details: optional governance replay', { exact: true }).click()
  await replay.click()
  await shown('MATERIAL GOVERNANCE RESULT: MATCH')
  assert.equal(await field(page, 'Authority Granted By Replay').innerText(), 'NONE')
  assert.equal(await field(page.getByRole('status').filter({ hasText: 'Replay Verification Record' }), 'External Action').innerText(), 'NONE')
  assert.deepEqual(await field(audit, 'Bound plan version').allInnerTexts(), ['v1'])
  assert.equal(await page.getByRole('radio', { name: 'Approve simulated brief preparation' }).isChecked(), false)
  await page.getByRole('radio', { name: 'Decline' }).check()
  await page.getByLabel('Written rationale').fill('Do not expand the fictional reviewer group.')
  await submit.click()
  await visible(audit.getByRole('heading', { name: 'Plan v2: Decline' }))
  await visible(audit.getByText('Your reason: Do not expand the fictional reviewer group.', { exact: true }))
  await page.waitForFunction(() => document.activeElement?.id === 'audit-title')
  await page.reload()
  await visible(audit.getByText('No temporary Decision Record'))
  assert.equal(await replay.count(), 0)
})

for (const viewport of [{ width: 320, height: 568 }, { width: 1440, height: 900 }]) {
  test('homepage demo video stays idle until clicked and closes cleanly at ' + viewport.width + 'px', async () => {
    const mediaPath = '/media/et-agent-approval-demo-v1.mp4'
    const captionsPath = '/media/et-agent-approval-demo-v1.en.vtt'
    let mediaRequests = 0
    let captionRequests = 0
    await page.route(origin + captionsPath, route => {
      assert.equal(route.request().method(), 'GET')
      captionRequests += 1
      return route.continue()
    })
    await page.route(origin + mediaPath, route => {
      assert.equal(route.request().method(), 'GET')
      mediaRequests += 1
      return route.continue()
    })
    await page.setViewportSize(viewport)
    await page.goto('/')
    const trigger = button('See it in action')
    const dialog = page.getByRole('dialog', { name: 'E.T. Agent in action' })
    const video = page.locator('video')
    assert.equal(await video.getAttribute('src'), null)
    assert.equal(mediaRequests, 0)
    assert.equal(captionRequests, 0)
    await trigger.press('Enter')
    await visible(dialog)
    await page.waitForFunction(() => document.querySelector('video').currentTime > 0.2)
    assert.equal(await video.evaluate(player => player.duration), 32)
    assert.ok(mediaRequests > 0)
    const close = button('Close video', dialog)
    assert.equal(await close.evaluate(element => element === document.activeElement), true)
    for (const element of [dialog, video, close]) {
      const box = await element.boundingBox()
      assert.ok(box && box.x >= 0 && box.y >= 0 &&
        box.x + box.width <= viewport.width + 1 && box.y + box.height <= viewport.height + 1)
    }
    const track = video.locator('track[kind="captions"][srclang="en"]')
    assert.equal(await track.getAttribute('label'), 'English')
    await video.evaluate(player => { player.textTracks[0].mode = 'showing' })
    await page.waitForFunction(() => document.querySelector('video track').readyState === 2)
    assert.ok(captionRequests > 0)
    const cues = await video.evaluate(player => Array.from(player.textTracks[0].cues,
      cue => ({ start: cue.startTime, end: cue.endTime, text: cue.text })))
    assert.equal(cues.length, 8)
    for (const [index, cue] of cues.entries()) {
      assert.ok(cue.start >= (index ? cues[index - 1].end : 0))
      assert.ok(cue.end > cue.start && cue.end <= 32)
    }
    const summary = dialog.locator('summary').filter({ hasText: 'Read the transcript' })
    const transcript = dialog.locator('.approval-video__transcript-body')
    assert.equal(await transcript.isVisible(), false)
    await summary.press('Enter')
    assert.equal(await transcript.isVisible(), true)
    const clean = text => text.replace(/\s+/g, ' ').trim()
    assert.equal(clean(await transcript.innerText()), clean(cues.map(cue => cue.text).join(' ')))
    if (viewport.width < 400) await close.click()
    else await page.keyboard.press('Escape')
    await dialog.waitFor({ state: 'hidden' })
    await page.waitForFunction(() => {
      const player = document.querySelector('video')
      return player.paused && !player.hasAttribute('src') &&
        document.activeElement?.textContent?.trim() === 'See it in action'
    })
  })
}

test('fraud accepted record leads with the outcome and keeps audit details optional', async () => {
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto(banking)
    await button('Open review').click()
    const nav = page.getByRole('navigation', { name: 'Fraud reimbursement review workflow' })
    const picker = nav.getByRole('combobox', { name: 'Choose a workflow stage' })
    if (width < 600) await picker.selectOption('recommendation')
    else await button(/advisory recommendation/i, nav).click()
    await button('Continue to Human Review').click()
    const advisory = page.getByRole('heading', { name: /Escalate for customer-circumstance review/ })
    const outcome = page.getByRole('group', { name: 'Outcome' })
    assert.ok((await advisory.boundingBox()).y < (await outcome.boundingBox()).y)
    await page.getByRole('radio', { name: 'Accept advisory recommendation' }).check()
    await page.getByRole('textbox', { name: 'Human rationale' }).fill('Request the missing evidence.')
    for (const check of await page.getByRole('checkbox').all()) await check.check()
    await button('Record temporary demonstration decision').click()
    await visible(page.getByRole('heading', { name: 'Recommendation accepted' }))
    await page.waitForFunction(() => {
      const heading = document.getElementById('bank-view-record')
      const rect = heading.getBoundingClientRect()
      return heading.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2))
    })
    assert.equal(await field(page, 'Reviewer’s reason').innerText(), 'Request the missing evidence.')
    await shown(/no external action executed/i)
    const audit = page.locator('details.bank-record-audit')
    assert.equal(await audit.getAttribute('open'), null)
    assert.equal(await page.getByRole('heading', { name: 'Policy checks before human review' }).isVisible(), false)
    const main = page.getByRole('main')
    await main.focus()
    assert.equal(await main.evaluate(el => getComputedStyle(el).outlineStyle), 'none')
    assert.notEqual(await main.evaluate(el => getComputedStyle(el).boxShadow), 'none')
    await audit.locator('summary').click()
    await visible(page.getByRole('heading', { name: 'Policy checks before human review' }))
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true)
  }
})

test('courier review puts the actual recommendation above the decision on phone and desktop', async () => {
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto(courier)
    const nav = page.getByRole('navigation', { name: 'Delivery exception review progress' })
    await button(/human review/i, nav).click()
    const recommendation = page.getByRole('heading', { name: 'Advisory recommendation' })
    const response = page.getByRole('group', { name: 'Recommendation response' })
    const decision = page.getByRole('group', { name: 'Select a demonstration decision' })
    await visible(recommendation)
    assert.ok((await recommendation.boundingBox()).y < (await response.boundingBox()).y)
    assert.ok((await response.boundingBox()).y < (await decision.boundingBox()).y)
    assert.equal(await response.getByRole('radio', { checked: true }).count(), 0)
    await page.getByRole('radio', { name: 'Request more evidence' }).check()
    await page.getByRole('textbox', { name: 'Decision rationale' }).fill('Await the complete call record.')
    for (const check of await page.getByRole('checkbox').all()) await check.check()
    const submit = button('Record demonstration decision')
    assert.ok(await submit.isDisabled())
    await response.getByRole('radio', { name: 'Amended' }).check()
    await submit.click()
    await visible(page.getByRole('heading', { name: 'Decision Record', exact: true }))
    assert.equal(await field(page, 'Recommendation').innerText(), 'Amended')
  }
})
