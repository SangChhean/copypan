import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { citeSupNoRenumber, createTypewriter, charsForTick, TICK_MS, DONE_POLL_MS, CHARS_PER_TICK } from './typewriter.js'
import { renderCitationsMarkdown } from './streamState.js'

describe('typewriter (3.0 port)', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('queue_drains_chars_per_tick_in_order', async () => {
    expect(CHARS_PER_TICK).toBe(3)
    const texts = []
    const tw = createTypewriter({ onChar: (t) => texts.push(t) })
    tw.push('甲乙丙丁戊己庚')
    expect(tw.getQueueLength()).toBe(7)
    await vi.advanceTimersByTimeAsync(TICK_MS)
    expect(tw.getDisplayed()).toBe('甲乙丙')
    await vi.advanceTimersByTimeAsync(TICK_MS)
    expect(tw.getDisplayed()).toBe('甲乙丙丁戊己')
    await vi.advanceTimersByTimeAsync(TICK_MS)
    expect(tw.getDisplayed()).toBe('甲乙丙丁戊己庚')
    expect(tw.getQueueLength()).toBe(0)
    expect(texts).toEqual(['甲乙丙', '甲乙丙丁戊己', '甲乙丙丁戊己庚'])
  })

  it('done_waits_until_queue_empty_then_stop', async () => {
    const tw = createTypewriter()
    tw.push('一二三')
    const p = tw.waitUntilEmpty()
    let settled = false
    p.then(() => {
      settled = true
    })
    expect(settled).toBe(false)
    await vi.advanceTimersByTimeAsync(TICK_MS * 3 + DONE_POLL_MS)
    await p
    expect(settled).toBe(true)
    expect(tw.getQueueLength()).toBe(0)
    tw.stop()
    expect(tw.isRunning()).toBe(false)
    expect(tw.getDisplayed()).toBe('一二三')
  })

  it('clear_on_new_question_drops_queue_and_text', () => {
    const tw = createTypewriter()
    tw.push('残留')
    tw.tickOnce()
    expect(tw.getDisplayed().length).toBeGreaterThan(0)
    tw.clear()
    expect(tw.getQueueLength()).toBe(0)
    expect(tw.getDisplayed()).toBe('')
    expect(tw.isRunning()).toBe(false)
  })

  it('cite_during_type_keeps_original_numbers_no_renumber', () => {
    const typed = '见[5]与[2]。'
    const html = citeSupNoRenumber(typed)
    expect(html).toContain('data-n="5"')
    expect(html).toContain('[5]')
    expect(html).toContain('data-n="2"')
    expect(html).toContain('[2]')
    expect(html).not.toContain('>[1]<')
    expect(html).not.toMatch(/\[1\]/)

    const final = renderCitationsMarkdown(typed, [
      { n: 5, book_title: '甲' },
      { n: 2, book_title: '乙' },
    ])
    expect(final.body).toContain('>[1]<')
    expect(final.body).toContain('data-n="5"')
    expect(final.plainBody).toContain('[1]')
  })

  it('catches_up_when_backlog_large', async () => {
    expect(charsForTick(10)).toBe(3)
    expect(charsForTick(300)).toBe(3)
    expect(charsForTick(1000)).toBe(10)
    const tw = createTypewriter()
    tw.push('字'.repeat(1000))
    await vi.advanceTimersByTimeAsync(TICK_MS)
    expect(tw.getDisplayed().length).toBe(10)
    expect(tw.getQueueLength()).toBe(990)
  })
})
