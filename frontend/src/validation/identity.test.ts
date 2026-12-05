import { describe, expect, it } from 'vitest'
import { credentialInputError, normalizeUserIdentifier } from './identity'

describe('existing account login and registration boundaries', () => {
  it('allows a six-byte local login without lowering the registration minimum', () => {
    const input = { username: 'local_account', password: 'abcdef' }
    expect(credentialInputError(input, 'login')).toBe('')
    expect(credentialInputError(input, 'register')).toContain('10–72')
    expect(credentialInputError({ ...input, password: 'abcdefghij' }, 'register')).toBe('')
  })

  it('checks nonempty and UTF-8 byte limits for both login portals', () => {
    expect(credentialInputError({ username: 'admin', password: '' }, 'login')).not.toBe('')
    expect(credentialInputError({ username: 'admin', password: '文'.repeat(24) }, 'login')).toBe('')
    expect(credentialInputError({ username: 'admin', password: '文'.repeat(25) }, 'login')).toContain('72')
    expect(credentialInputError({ username: 'admin', password: '文'.repeat(3) }, 'register')).toContain('10–72')
  })

  it('does not reinterpret an invalid login username as a user resource UUID', () => {
    expect(credentialInputError({ username: 'account@example.test', password: 'abcdef' }, 'login')).not.toBe('')
    expect(credentialInputError({ username: '11111111-1111-4111-8111-111111111111', password: 'abcdef' }, 'login')).not.toBe('')
  })
})

describe('administrator user identity input', () => {
  it('accepts ordinary UUID users and canonical local username identities', () => {
    expect(normalizeUserIdentifier('11111111-1111-4111-8111-111111111111')).toBe('11111111-1111-4111-8111-111111111111')
    expect(normalizeUserIdentifier(' Admin ')).toBe('admin')
    expect(normalizeUserIdentifier('test_account')).toBe('test_account')
    expect(normalizeUserIdentifier('18800000000')).toBe('18800000000')
  })

  it('rejects invalid or path-like identifiers instead of changing another resource boundary', () => {
    for (const value of ['', 'ab', 'a'.repeat(33), '../admin', 'admin/users', 'user@example.test', '用户名']) {
      expect(normalizeUserIdentifier(value)).toBeNull()
    }
  })
})
