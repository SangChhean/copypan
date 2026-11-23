import { describe, it, expect } from 'vitest'
import {
  BIBLE_MINISTRY_TITLES,
  showBibleMinistryHeader,
  bibleAnswerBodyHasMinistryTitle,
} from './bibleUi.js'

describe('bibleUi', () => {
  it('scripture_answer_hides_ministry_title', () => {
    expect(showBibleMinistryHeader({ hideMinistry: false })).toBe(false)
    expect(showBibleMinistryHeader({ hideMinistry: true })).toBe(false)
    expect(BIBLE_MINISTRY_TITLES).toContain('相关职事信息')
    // 经文本体样例不含小标题
    const body =
      '<div class="bible-verse">神爱世人</div><div class="bible-cross">串珠</div>'
    expect(bibleAnswerBodyHasMinistryTitle(body)).toBe(false)
    expect(bibleAnswerBodyHasMinistryTitle('相关职事信息')).toBe(true)
    expect(bibleAnswerBodyHasMinistryTitle('Related Ministry Messages')).toBe(true)
  })
})
