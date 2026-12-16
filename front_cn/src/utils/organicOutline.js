/**
 * 「生机关联的进展」纲目：后端在每篇正文里插入一对看不见的标记，前端据此先显示简要、可展开完整内容。
 *   <!--OA_MORE-->  简要部分之后、展开部分之前
 *   <!--OA_END-->   这篇正文最后
 * front_cn 与 front_qa 各有一份，内容相同，修改时请同步。
 */
const OA_MORE = '<!--OA_MORE-->'
const OA_END = '<!--OA_END-->'

/**
 * 拆成可折叠的各篇与其后的正文（混合问题中另一半的回答）。
 * 没有标记时 folds 为空、tail 为全文。
 */
export function parseOaAnswer(text) {
  const src = text || ''
  const folds = []
  let pos = 0
  for (;;) {
    const more = src.indexOf(OA_MORE, pos)
    const end = more === -1 ? -1 : src.indexOf(OA_END, more)
    if (end === -1) break
    folds.push({ brief: src.slice(pos, more), rest: src.slice(more + OA_MORE.length, end) })
    pos = end + OA_END.length
  }
  return { folds, head: src.slice(0, pos), tail: src.slice(pos) }
}

/** 去掉标记，还原完整内容（复制、翻译、朗读、对话历史、反馈都用这个） */
export function stripOaMarks(text) {
  return (text || '').replace(/\n*<!--OA_(?:MORE|END)-->/g, '')
}
