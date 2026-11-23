/**
 * 经文/注解块标题：与 BibleMessage 同源，随 gb/big5/en 切换书名与格式。
 * 书名取 verse.name_gb / name_big5 / name_en（bible_data 卷级字段）。
 */

const NAME_KEY = { gb: 'name_gb', big5: 'name_big5', en: 'name_en' }

const CHAPTER_CN = [
  '一', '二', '三', '四', '五', '六', '七', '八', '九', '十',
  '十一', '十二', '十三', '十四', '十五', '十六', '十七', '十八', '十九', '二十',
  '二十一', '二十二', '二十三', '二十四', '二十五', '二十六', '二十七', '二十八', '二十九', '三十',
  '三十一', '三十二', '三十三', '三十四', '三十五', '三十六', '三十七', '三十八', '三十九', '四十',
  '四十一', '四十二', '四十三', '四十四', '四十五', '四十六', '四十七', '四十八', '四十九', '五十',
]

export function chapterChinese(n) {
  return CHAPTER_CN[n - 1] || String(n)
}

export function normalizeVerseLang(lang) {
  if (lang === 'zh' || lang === 'gb') return 'gb'
  if (lang === 'zh_tw' || lang === 'big5') return 'big5'
  if (lang === 'en') return 'en'
  return 'gb'
}

function bookName(row, lang) {
  const key = NAME_KEY[lang] || 'name_gb'
  return String(row?.[key] || row?.name_gb || '').trim()
}

/**
 * @param {{ verse?: object, verses?: object[], queryType?: string, lang?: string, noteNum?: number|null }} opts
 */
export function formatVerseTitle(opts = {}) {
  const lang = normalizeVerseLang(opts.lang)
  const noteNum = opts.noteNum != null && opts.noteNum !== '' ? Number(opts.noteNum) : null
  const queryType = opts.queryType || 'verse'
  const verse = opts.verse || null
  const verses = Array.isArray(opts.verses) ? opts.verses : null

  // 紧凑「书名 章:节 注N」仅当显式要求（注解现与经文同标题，见 compactNoteTitle）
  if (
    opts.compactNoteTitle &&
    noteNum != null &&
    Number.isFinite(noteNum) &&
    noteNum >= 1
  ) {
    const v = verse || (verses && verses[0]) || null
    if (!v) return ''
    const name = bookName(v, lang)
    if (lang === 'en') return `${name} ${v.chapter}:${v.verse} note ${noteNum}`
    if (lang === 'big5') return `${name} ${v.chapter}:${v.verse} 註${noteNum}`
    return `${name} ${v.chapter}:${v.verse} 注${noteNum}`
  }

  if (queryType === 'verse' && verse) {
    const name = bookName(verse, lang)
    const ch = chapterChinese(verse.chapter)
    const vs = verse.verse
    if (lang === 'en') return `${name} ${verse.chapter}:${vs}`
    if (lang === 'big5') return `${name}第${ch}章第${vs}節`
    return `${name}第${ch}章第${vs}节`
  }

  if ((queryType === 'range' || queryType === 'chapter') && verses?.length) {
    const first = verses[0]
    const last = verses[verses.length - 1]
    const name = bookName(first, lang)
    const ch = chapterChinese(first.chapter)
    if (queryType === 'chapter') {
      if (lang === 'en') return `${name} Chapter ${first.chapter}`
      if (lang === 'big5') return `${name}第${ch}章`
      return `${name}第${ch}章`
    }
    if (lang === 'en') return `${name} ${first.chapter}:${first.verse}–${last.verse}`
    if (lang === 'big5') return `${name}第${ch}章第${first.verse}～${last.verse}節`
    return `${name}第${ch}章第${first.verse}～${last.verse}节`
  }
  return ''
}
