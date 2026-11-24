# 进展功能说明

日期：2026-11-24（含 B/C 匹配与直接全文显示）。范围：规则触发 → A/B/C 匹配 → SSE `advance_data`（含正文）→ 前端卡片依次显示。不调模型；不连图谱；不读旧 `graph_annotations` / `organic_advance.json`。

## 做法

1. **数据**：工具 `qa4/tools/build_advance_data.py`（`build` / `verify`）生成 `{QA4_DATA_DIR}/advance/advance_entries.json`（可用 `QA4_ADVANCE_DIR` 覆盖）。同 title 合并；同 name 不同 title 不合并。预期 **83** 条。content 原样保留。
2. **规则触发**（`advance/parse.py` + `step03_rules.py` 2c）：含「进展」且不含「汇集」；晚于生命读经/节期/注解/经文/诗歌/汇集；「什么是|为什么|怎么|如何」开头不触发；主题空或 >30 字不触发。主题抽取沿用现有 `extract_advance_topic`（礼貌词 / 有关关于相关方面 / 所有全部 + 进展字眼）。零命中不短路。
3. **匹配**（`advance/query.py` → `resolve_advance`）：
   - **A 正向**：主题是 title/别名的子串；**双方先去掉所有「的」再比较**（字面归一，不同义/不模糊/不看内容）；精确优先（title 或别名去「的」后恰等于主题去「的」后）亦按归一文本；同条去重。提示行与 `topic` 仍用用户原话主题；篇题原样显示。
   - **B**：仅当 A 零命中；在已抽出主题上剥 `ADVANCE_TOPIC_MODIFIERS`（`advance/parse.py` 常量），再按同一套 A 正向（含去「的」）匹配。修饰语至少含：`在…中/里/当中/之中`、`有什么/有哪些/是怎样的/怎么样/如何/怎样`、`各个时期/不同时期/历来/一直/逐步/逐渐/一路`。
   - **C**：仅当 A、B 皆零命中；看问题文本中出现的篇题/别名（≥2 字），最长优先，被更长命中完全包含的短命中去掉，同条一次。**接受条件**（不满足则当零命中退回原流程）：命中词（篇题或别名）长度 ≥3；**或**命中词长度 ≥2 且主题去掉「的」后长度 ≤ 命中词长度 + 1。短命中若未过主题长度门，但第1层词条表上覆盖该位置的最长词条恰为命中词本身，仍进入下一步（长句嵌入篇题）。**追加拒绝**：对每个候选命中词 h，在问题里找「覆盖 h 所在位置且包含 h 的最长词条」（词条表=`data/lookups/lexicon.json`，与第1层取词同一份）；若该最长词条比 h 长，且它本身不是任何进展篇题/别名，则拒绝 h。拒光后按零命中退回原流程。
   - 提示行：A/B → `按篇题匹配：X`（X=原话主题）；C → `问题中出现的篇题：A、B`。
4. **流水线**：`advance_rule` + `skip_llm`；`advance_data` 的 items 带 `title`/`content`（及繁体字段），对齐注解「正文随事件下发」；不写缓存。
5. **前端**：`AdvanceMessage` 不论单篇/多篇均在卡片内依次显示篇题（居中蓝）＋纲目排版；每篇默认折叠预览（高度对齐注解 `MAP_NOTE_UI.previewMaxHeightPx=220`，「展开全文／收起」互不影响）。简繁与复制走页底 `qa-actions`（复制 row1、简繁 row2，与注解卡同位）。提示行仅保留 `plan.understanding` → `.qa-premise`（与汇集一致）；卡内 tip 在有命中时不显示。小标题/`adv-other` 续行：`padding-left: 3.4em` 与编号行正文起点对齐并加粗。复制：各篇前写篇题、篇间空一行、content 原文（不受折叠影响）。`AdvanceReader` 已删除。

## 数据位置与环境变量

| 用途 | 路径 | 环境变量 |
|------|------|----------|
| 进展篇目目录 | `{QA4_DATA_DIR}/advance/` | `QA4_ADVANCE_DIR`（可选） |

CLI：`python qa4/tools/advance_query.py --question "…" / --topic …`。

## 不纳入的说法

- 含「汇集」；「什么是/为什么/怎么/如何」开头；无「进展」；空主题或 >30 字。
- A/B/C 皆零命中 → 静默退回原流程。
- 不做同义/分词；不调模型；不碰图谱。

## 服务器需同步

`qa4/data/advance/advance_entries.json`（及可选 `_build_meta.json`）。
