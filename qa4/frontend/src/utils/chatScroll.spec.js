import { describe, it, expect } from 'vitest'
import {
  computeChatScrollTarget,
  QA_SCROLL_MARGIN_TOP,
} from './chatScroll.js'

describe('chatScroll', () => {
  it('new_question_returns_scroll_top_near_question_top', () => {
    const target = computeChatScrollTarget('new_question', {
      containerScrollTop: 0,
      containerClientHeight: 500,
      containerScrollHeight: 2000,
      questionOffsetTop: 1200,
      marginTop: QA_SCROLL_MARGIN_TOP,
    })
    expect(target).not.toBeNull()
    expect(target.scrollTop).toBe(1200 - QA_SCROLL_MARGIN_TOP)
    // 不是滚到底
    expect(target.scrollTop).toBeLessThan(2000 - 500)
  })

  it('new_question_clamps_to_max_scroll', () => {
    const target = computeChatScrollTarget('new_question', {
      containerClientHeight: 400,
      containerScrollHeight: 500,
      questionOffsetTop: 480,
      marginTop: 8,
    })
    expect(target.scrollTop).toBe(100) // max = 500-400
  })

  it('new_question_second_turn_uses_its_own_question_top', () => {
    const first = computeChatScrollTarget('new_question', {
      containerClientHeight: 600,
      containerScrollHeight: 3000,
      questionOffsetTop: 40,
    })
    const second = computeChatScrollTarget('new_question', {
      containerClientHeight: 600,
      containerScrollHeight: 3000,
      questionOffsetTop: 1800,
    })
    expect(first.scrollTop).toBe(40 - QA_SCROLL_MARGIN_TOP)
    expect(second.scrollTop).toBe(1800 - QA_SCROLL_MARGIN_TOP)
    expect(second.scrollTop).not.toBe(first.scrollTop)
  })

  it('content_growth_does_not_scroll_to_bottom', () => {
    const target = computeChatScrollTarget('content_growth', {
      containerScrollTop: 100,
      containerClientHeight: 500,
      containerScrollHeight: 2000,
      questionOffsetTop: 200,
    })
    expect(target).toBeNull()
  })

  it('answer_done_does_not_scroll_to_bottom', () => {
    const target = computeChatScrollTarget('answer_done', {
      containerScrollTop: 100,
      containerClientHeight: 500,
      containerScrollHeight: 2500,
      questionOffsetTop: 200,
    })
    expect(target).toBeNull()
  })
})
