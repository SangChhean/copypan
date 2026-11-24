import { describe, it, expect } from 'vitest'
import { collectionHeadingScrollTop } from './collectionScroll.js'

describe('collectionScroll', () => {
  it('accounts_for_sticky_bar', () => {
    // scroller at 100, target at 400, scrollTop 50, sticky 60
    // next = 400 - 100 + 50 - 60 = 290
    expect(collectionHeadingScrollTop(100, 400, 50, 60)).toBe(290)
  })

  it('never_negative', () => {
    expect(collectionHeadingScrollTop(0, 10, 0, 80)).toBe(0)
  })

  it('no_sticky_same_as_delta', () => {
    expect(collectionHeadingScrollTop(20, 120, 200, 0)).toBe(300)
  })
})
