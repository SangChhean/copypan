import { describe, it, expect } from 'vitest'
import { formatVerseTitle } from './verseTitle.js'

const john = {
  book: 43,
  chapter: 3,
  verse: 16,
  name_gb: '约翰福音',
  name_big5: '約翰福音',
  name_en: 'John',
}

const gen = {
  book: 1,
  chapter: 1,
  verse: 1,
  name_gb: '创世记',
  name_big5: '創世記',
  name_en: 'Genesis',
}

const johnRange = [
  { ...john, verse: 16 },
  { ...john, verse: 17 },
]

describe('formatVerseTitle', () => {
  it('约三16：gb / big5 / en', () => {
    expect(formatVerseTitle({ verse: john, queryType: 'verse', lang: 'gb' })).toBe(
      '约翰福音第三章第16节'
    )
    expect(formatVerseTitle({ verse: john, queryType: 'verse', lang: 'big5' })).toBe(
      '約翰福音第三章第16節'
    )
    expect(formatVerseTitle({ verse: john, queryType: 'verse', lang: 'en' })).toBe('John 3:16')
  })

  it('创一1：三种语言书名', () => {
    expect(formatVerseTitle({ verse: gen, queryType: 'verse', lang: 'zh' })).toBe(
      '创世记第一章第1节'
    )
    expect(formatVerseTitle({ verse: gen, queryType: 'verse', lang: 'zh_tw' })).toBe(
      '創世記第一章第1節'
    )
    expect(formatVerseTitle({ verse: gen, queryType: 'verse', lang: 'en' })).toBe('Genesis 1:1')
  })

  it('约三16-17 范围英文书名', () => {
    expect(
      formatVerseTitle({ verses: johnRange, queryType: 'range', lang: 'en' })
    ).toBe('John 3:16–17')
    expect(
      formatVerseTitle({ verses: johnRange, queryType: 'range', lang: 'gb' })
    ).toBe('约翰福音第三章第16～17节')
  })

  it('注解默认与经文同标题；compactNoteTitle 才用紧凑注N', () => {
    expect(
      formatVerseTitle({ verse: john, queryType: 'verse', lang: 'gb', noteNum: 1 })
    ).toBe('约翰福音第三章第16节')
    expect(
      formatVerseTitle({
        verse: john,
        queryType: 'verse',
        lang: 'gb',
        noteNum: 1,
        compactNoteTitle: true,
      })
    ).toBe('约翰福音 3:16 注1')
    expect(
      formatVerseTitle({
        verse: john,
        queryType: 'verse',
        lang: 'big5',
        noteNum: 1,
        compactNoteTitle: true,
      })
    ).toBe('約翰福音 3:16 註1')
    expect(
      formatVerseTitle({
        verse: john,
        queryType: 'verse',
        lang: 'en',
        noteNum: 1,
        compactNoteTitle: true,
      })
    ).toBe('John 3:16 note 1')
  })

  it('注解标题随语言切换（与经文题型一致）', () => {
    expect(
      formatVerseTitle({ verse: john, queryType: 'verse', lang: 'zh_tw', noteNum: 2 })
    ).toBe('約翰福音第三章第16節')
    expect(
      formatVerseTitle({ verse: john, queryType: 'verse', lang: 'en', noteNum: 2 })
    ).toBe('John 3:16')
  })
})
