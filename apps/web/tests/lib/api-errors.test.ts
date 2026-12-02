import {
  BadBody,
  BadFlag,
  FileFieldSchema,
  SubmitFlagRouteV2,
} from '@rctf/types'
import { beforeAll, beforeEach, describe, expect, mock, test } from 'bun:test'

const success = mock(() => {})
const error = mock((_message: string) => {})

mock.module('$app/environment', () => ({ browser: false }))
mock.module('$lib/toast', () => ({ toast: { success, error } }))

let showApiError!: typeof import('$lib/api').showApiError

beforeAll(async () => {
  ;({ showApiError } = await import('$lib/api'))
})

beforeEach(() => {
  error.mockClear()
})

describe('showApiError', () => {
  test('says why the server rejected a request body', () => {
    showApiError({
      kind: BadBody.kind,
      message: BadBody.message,
      data: {
        reason: 'flag: Too big: expected string to have <=1024 characters',
      },
    })
    expect(error).toHaveBeenCalledWith(
      `${BadBody.message} flag: Too big: expected string to have <=1024 characters`
    )
  })

  test('falls back to the message without a reason', () => {
    showApiError({ kind: BadBody.kind, message: BadBody.message, data: null })
    expect(error).toHaveBeenCalledWith(BadBody.message)
  })

  test('shows other errors as they are', () => {
    showApiError({ kind: BadFlag.kind, message: BadFlag.message })
    expect(error).toHaveBeenCalledWith(BadFlag.message)
  })
})

describe('flag submission checks', () => {
  const issue = (result: { error?: { issues: { message: string }[] } }) =>
    result.error?.issues[0]?.message

  test('say what is wrong with the flag', () => {
    expect(
      issue(SubmitFlagRouteV2.body.safeParse({ flag: 'a'.repeat(1025) }))
    ).toBe('The flag is longer than 1024 characters.')
  })

  test('say what is wrong with the proof file name', () => {
    expect(
      issue(FileFieldSchema.safeParse(new File(['x'], 'a:b.png')))
    ).toContain('The file name is too long')
  })
})
