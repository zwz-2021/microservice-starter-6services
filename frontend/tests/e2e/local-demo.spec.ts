import { test, expect, type Page, type Request } from '@playwright/test'
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { join } from 'node:path'
import type { Stock, User } from '../../src/types'

interface DemoManifest {
  admin: { id: string; username: string }
  users: unknown[]
  requiredPhone: string
  password: string
  products: { id: string; name: string }[]
}

const manifestPath = process.env.E2E_DEMO_MANIFEST
const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173'
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

function readManifest(path: string): DemoManifest {
  let data: unknown
  try { data = JSON.parse(readFileSync(path, 'utf8')) }
  catch { throw new Error('Cannot read the ignored local-demo manifest; no manifest values are logged.') }
  if (!data || typeof data !== 'object') throw new Error('Invalid local-demo manifest structure.')
  const value = data as Partial<DemoManifest>
  if (!value.admin || typeof value.admin.id !== 'string' || typeof value.admin.username !== 'string'
    || typeof value.requiredPhone !== 'string' || typeof value.password !== 'string'
    || !Array.isArray(value.users) || value.users.length !== 50
    || !Array.isArray(value.products) || value.products.length !== 50
    || !value.products.every(product => product && typeof product.id === 'string' && uuidPattern.test(product.id) && typeof product.name === 'string')) {
    throw new Error('Invalid local-demo manifest fields; run the local seed runner before this suite.')
  }
  return value as DemoManifest
}

function waitResponse(page: Page, path: string, method: string) {
  return page.waitForResponse(response => new URL(response.url()).pathname === path && response.request().method() === method)
}

async function login(page: Page, username: string, password: string, portal: 'admin' | 'user') {
  await page.goto(portal === 'admin' ? '/admin/login' : '/login')
  if (portal === 'admin') {
    await page.getByLabel('管理员账号', { exact: true }).fill(username)
    await page.getByLabel('管理员密码', { exact: true }).fill(password)
  } else {
    await page.locator('input[name="username"]').fill(username)
    await page.locator('input[name="password"]').fill(password)
  }
  const responses = Promise.all([
    waitResponse(page, '/api/auth/login', 'POST'),
    waitResponse(page, '/api/users/me', 'GET'),
  ])
  await page.getByRole('button', { name: portal === 'admin' ? '登录管理中心' : /登录拾物/ }).click()
  const [loggedIn, profileResponse] = await responses
  expect(loggedIn.status()).toBe(200)
  expect(profileResponse.status()).toBe(200)
  const token = (await loggedIn.json()).accessToken as string
  const profile = await profileResponse.json() as User
  await expect(page).toHaveURL(portal === 'admin' ? /\/admin$/ : /\/products$/)
  return { token, profile }
}

async function readStock(page: Page, productId: string, headers: Record<string, string>): Promise<Stock> {
  const response = await page.request.get(`/api/admin/inventory/${productId}`, { headers })
  expect(response.status()).toBe(200)
  return await response.json() as Stock
}

async function createOrderFromProduct(page: Page, productId: string): Promise<string> {
  await page.goto(`/products/${productId}`)
  const added = waitResponse(page, '/api/cart/items', 'POST')
  await page.getByRole('button', { name: /加入购物车/ }).click()
  expect((await added).status()).toBe(200)
  await page.getByRole('link', { name: '查看我的购物车' }).click()
  await expect(page.locator('.cart-row')).toHaveCount(1)
  await page.getByRole('button', { name: /创建订单/ }).click()
  await expect(page).toHaveURL(/\/orders\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('heading', { name: '等待付款', exact: true })).toBeVisible({ timeout: 30_000 })
  const id = new URL(page.url()).pathname.split('/').pop()!
  expect(uuidPattern.test(id)).toBe(true)
  return id
}

test('local demo identities complete real storefront transactions and administrator account controls', async ({ browser }) => {
  test.skip(!manifestPath, 'Set E2E_DEMO_MANIFEST to the ignored manifest prepared by the local seed runner.')
  test.setTimeout(180_000)
  const manifest = readManifest(manifestPath!)
  expect(manifest.admin.id === 'admin').toBe(true)
  expect(manifest.admin.username === manifest.admin.id).toBe(true)
  expect(new TextEncoder().encode(manifest.password).length).toBe(6)
  expect(/^1[3-9]\d{9}$/.test(manifest.requiredPhone)).toBe(true)
  const product = manifest.products[0]!
  const adminContext = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1000 } })
  const userContext = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1000 } })
  const admin = await adminContext.newPage()
  const user = await userContext.newPage()
  admin.setDefaultTimeout(15_000)
  user.setDefaultTimeout(15_000)
  const pageErrors: string[] = []
  admin.on('pageerror', error => pageErrors.push(error.message))
  user.on('pageerror', error => pageErrors.push(error.message))
  try {
    // Existing short-password local identities must not weaken public registration.
    await user.goto('/login')
    await user.getByRole('button', { name: '创建新账号', exact: true }).click()
    const registrationUsername = `demo_reg_${randomUUID().slice(0, 8)}`
    await user.locator('input[name="username"]').fill(registrationUsername)
    await user.locator('input[name="password"]').fill(manifest.password)
    await user.locator('input[name="confirmPassword"]').fill(manifest.password)
    let registrationRequests = 0
    const recordRegistration = (request: Request) => {
      if (new URL(request.url()).pathname === '/api/users/register' && request.method() === 'POST') registrationRequests++
    }
    user.on('request', recordRegistration)
    await user.getByRole('button', { name: /创建账号/ }).click()
    await expect(user.getByRole('alert')).toContainText('注册密码长度须为 10–72')
    expect(registrationRequests).toBe(0)
    user.off('request', recordRegistration)
    const rejectedRegistration = await user.request.post('/api/users/register', { data: { username: registrationUsername, password: manifest.password } })
    expect(rejectedRegistration.status()).toBe(400)
    expect((await rejectedRegistration.json()).code).toBe('VALIDATION_ERROR')

    const adminSession = await login(admin, manifest.admin.username, manifest.password, 'admin')
    expect(adminSession.profile.id === manifest.admin.id).toBe(true)
    expect(adminSession.profile.username === manifest.admin.username).toBe(true)
    expect(adminSession.profile.roles).toContain('ADMIN')
    const adminHeaders = { Authorization: `Bearer ${adminSession.token}` }
    const initialStock = await readStock(admin, product.id, adminHeaders)
    expect(initialStock.availableQty).toBeGreaterThanOrEqual(2)
    expect(initialStock.reservedQty).toBe(0)

    const userSession = await login(user, manifest.requiredPhone, manifest.password, 'user')
    expect(userSession.profile.id === manifest.requiredPhone).toBe(true)
    expect(userSession.profile.username === manifest.requiredPhone).toBe(true)
    expect(userSession.profile.roles).toEqual(['USER'])
    const userHeaders = { Authorization: `Bearer ${userSession.token}` }
    const initialCart = await user.request.get('/api/cart', { headers: userHeaders })
    expect(initialCart.status()).toBe(200)
    expect((await initialCart.json()).items).toEqual([])
    expect((await user.request.get(`/api/admin/inventory/${product.id}`, { headers: userHeaders })).status()).toBe(403)

    // Locate the seeded product by its visible catalog name before starting checkout.
    await user.getByLabel('搜索商品', { exact: true }).fill(product.name)
    await user.getByRole('button', { name: '搜索', exact: true }).click()
    await expect(user.getByRole('heading', { name: product.name, exact: true })).toBeVisible()
    await user.getByRole('heading', { name: product.name, exact: true }).click()
    await expect(user).toHaveURL(new RegExp(`/products/${product.id}$`))
    const paidOrderId = await createOrderFromProduct(user, product.id)
    expect(await readStock(admin, product.id, adminHeaders)).toMatchObject({
      availableQty: initialStock.availableQty - 1, reservedQty: 1,
      soldQty: initialStock.soldQty, version: initialStock.version + 1,
    })
    await user.getByRole('button', { name: /模拟付款/ }).click()
    await user.getByRole('button', { name: '确认付款', exact: true }).click()
    await expect(user.getByRole('heading', { name: '已付款', exact: true })).toBeVisible({ timeout: 30_000 })
    await expect(user.locator('.order-metadata')).toContainText('已确认')
    const paidOrderResponse = await user.request.get(`/api/orders/${paidOrderId}`, { headers: userHeaders })
    expect(paidOrderResponse.status()).toBe(200)
    const paidOrder = await paidOrderResponse.json()
    expect(paidOrder.userId === manifest.requiredPhone).toBe(true)
    expect(paidOrder.status).toBe('PAID')
    expect(await readStock(admin, product.id, adminHeaders)).toMatchObject({
      availableQty: initialStock.availableQty - 1, reservedQty: 0,
      soldQty: initialStock.soldQty + 1, version: initialStock.version + 2,
    })
    await expect.poll(async () => (await (await user.request.get('/api/cart', { headers: userHeaders })).json()).items.length, { timeout: 20_000 }).toBe(0)
    await user.goto('/cart')
    await expect(user.getByText('购物车还空着，去找一件喜欢的好物吧。')).toBeVisible()

    const cancelledOrderId = await createOrderFromProduct(user, product.id)
    expect(cancelledOrderId === paidOrderId).toBe(false)
    expect(await readStock(admin, product.id, adminHeaders)).toMatchObject({
      availableQty: initialStock.availableQty - 2, reservedQty: 1,
      soldQty: initialStock.soldQty + 1, version: initialStock.version + 3,
    })
    await admin.goto(`/admin/inventory?productId=${product.id}`)
    await expect(admin.getByTestId('reserved-qty')).toHaveText('1')
    await expect(admin.getByTestId('stock-version')).toHaveText(String(initialStock.version + 3))
    await user.getByRole('button', { name: '取消订单', exact: true }).click()
    await user.getByRole('button', { name: '确认取消', exact: true }).click()
    await expect(user.getByRole('heading', { name: '已取消', exact: true })).toBeVisible({ timeout: 30_000 })
    const finalStock = await readStock(admin, product.id, adminHeaders)
    expect(finalStock).toMatchObject({
      availableQty: initialStock.availableQty - 1, reservedQty: 0,
      soldQty: initialStock.soldQty + 1, version: initialStock.version + 4,
    })
    await admin.getByRole('button', { name: '刷新', exact: true }).click()
    await expect(admin.getByTestId('reserved-qty')).toHaveText('0')
    await expect(admin.getByTestId('stock-version')).toHaveText(String(finalStock.version))
    const publicStockResponse = await user.request.get(`/api/inventory/${product.id}`)
    expect(publicStockResponse.status()).toBe(200)
    const publicStock = await publicStockResponse.json()
    expect(Object.keys(publicStock).sort()).toEqual(['availableQty', 'productId', 'updatedAt'])
    expect(publicStock.availableQty).toBe(finalStock.availableQty)

    await user.goto('/admin/products')
    await expect(user).toHaveURL(/\/admin\/login$/)
    await user.getByLabel('管理员账号', { exact: true }).fill(manifest.requiredPhone)
    await user.getByLabel('管理员密码', { exact: true }).fill(manifest.password)
    await user.getByRole('button', { name: '登录管理中心' }).click()
    await expect(user.getByRole('alert')).toContainText('此入口仅允许管理员登录')

    const currentUserResponse = await user.request.get('/api/users/me', { headers: userHeaders })
    expect(currentUserResponse.status()).toBe(200)
    const currentUser = await currentUserResponse.json() as User
    const statusPath = `/api/admin/users/${encodeURIComponent(manifest.requiredPhone)}/status`
    await admin.goto('/admin/users')
    await admin.getByLabel('用户 ID', { exact: true }).fill(manifest.requiredPhone)
    await admin.getByRole('spinbutton', { name: '当前用户版本' }).fill(String(currentUser.version))
    await admin.getByText('停用账户', { exact: true }).click()
    await expect(admin.getByRole('radio', { name: '停用账户', exact: true })).toBeChecked()
    await admin.getByRole('button', { name: '确认更新', exact: true }).click()
    const disabled = waitResponse(admin, statusPath, 'PATCH')
    await admin.getByRole('button', { name: '确认停用', exact: true }).click()
    const disabledResponse = await disabled
    expect(disabledResponse.status()).toBe(200)
    const disabledUser = await disabledResponse.json() as User
    expect(disabledUser.id === manifest.requiredPhone).toBe(true)
    expect(disabledUser.status).toBe('DISABLED')
    expect(disabledUser.version).toBe(currentUser.version + 1)
    await expect(admin.locator('.result-card')).toContainText('已停用')
    await user.goto('/login')
    await user.locator('input[name="username"]').fill(manifest.requiredPhone)
    await user.locator('input[name="password"]').fill(manifest.password)
    const disabledLogin = waitResponse(user, '/api/auth/login', 'POST')
    await user.getByRole('button', { name: /登录拾物/ }).click()
    expect((await disabledLogin).status()).toBe(401)
    await expect(user.getByRole('alert')).toContainText('登录信息无效或已过期')

    await admin.getByText('启用账户', { exact: true }).click()
    await expect(admin.getByRole('radio', { name: '启用账户', exact: true })).toBeChecked()
    const restored = waitResponse(admin, statusPath, 'PATCH')
    await admin.getByRole('button', { name: '确认更新', exact: true }).click()
    const restoredResponse = await restored
    expect(restoredResponse.status()).toBe(200)
    const restoredUser = await restoredResponse.json() as User
    expect(restoredUser.status).toBe('ACTIVE')
    expect(restoredUser.version).toBe(currentUser.version + 2)
    await expect(admin.locator('.result-card')).toContainText('已启用')
    const restoredSession = await login(user, manifest.requiredPhone, manifest.password, 'user')
    expect(restoredSession.profile.id === manifest.requiredPhone).toBe(true)
    expect(restoredSession.profile.status).toBe('ACTIVE')
    expect(pageErrors).toEqual([])

    const artifactDir = process.env.E2E_ARTIFACT_DIR
    if (artifactDir) {
      mkdirSync(artifactDir, { recursive: true })
      // Evidence deliberately omits usernames, phone numbers, passwords, hashes and tokens.
      writeFileSync(join(artifactDir, 'local-demo-browser-evidence.json'), JSON.stringify({
        suite: 'local demo Vue workflow against six real services', result: 'PASS',
        manifestUsers: manifest.users.length, manifestProducts: manifest.products.length,
        administratorIdentityVerified: true, usernameUserIdentityVerified: true,
        registrationStillRequiresTenBytes: true, ordinaryUserAdminAccessDenied: true,
        userDisableAndRestoreViaUsernameId: true, paidOrderId, cancelledOrderId,
        initialAvailableQty: initialStock.availableQty, finalAvailableQty: finalStock.availableQty,
        initialVersion: initialStock.version, finalVersion: finalStock.version,
      }, null, 2))
    }
  } finally {
    await adminContext.close()
    await userContext.close()
  }
})
