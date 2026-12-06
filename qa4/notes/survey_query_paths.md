# 问答路径摸底（main_type × 检索 × 生成 × 规则定向 × 模型短路）

日期：2026-11-25。只读代码与配置；不调模型。  
基准对照题型：**真理**（行为上与旧名「默认」等价，见 `pipeline/schemas.py:42-43,65-77`）。  
提示词：stable `CURRENT` 多为占位；本机 draft 通道用 `v0.1`/`v0.2`（`prompts/registry.json`）。生成结构差异以 draft `step8_v0.1.txt` 为准（`step8_v1.0.txt` 为占位，`registry.json:61-67`）。

---

## 总表

| main_type | ① 枚举/提示出处 | ② 检索 vs 真理 | ③ 生成 vs 真理 | ④ 规则定向 | ⑤ 模型判中后是否短路 |
|-----------|-----------------|----------------|----------------|------------|----------------------|
| 真理 | `QType.真理` `schemas.py:23`；提示词一般类 `step3_v0.2.txt:16`（同 `v0.1:16`） | （基准）第1层≤3/整题≤8（`step5_caps.json:23-25`）；第2–5层 caps 与「默认」同 3/2/2/2 total8（`step5_caps.json:13-14`）；scope=`default`（`retrieval.json:245`）；把关走 step7 模型+可放宽重试（非 `is_layer1_only_type`，`schemas.py:59-62`；`step07_judge.py:83-90`） | draft：`真理：按材料主要内容组织，先概述，再逐项要点`（`step8_v0.1.txt:58`） | 无专用规则 | 否 → 一般 4→5→6→7→8（`orchestrator.py:691-728`） |
| 默认 | `QType.默认` `schemas.py:22`（旧名）；`behavior_alias`→「默认」（`schemas.py:65-77`）；提示词要求改用「真理」（`step3_v0.2.txt:17`） | **同默认/真理**（caps `step5_caps.json:13`；scope `retrieval.json:244`） | 提示词按「真理」写；代码无单独分支。**同默认**（结构上等同真理写法） | 无 | 否（同一般路径） |
| 列举 | `schemas.py:24`；`step3_v0.2.txt:16` | caps **同真理**（`step5_caps.json:15`）；`behavior_alias`→默认（`schemas.py:43,75-76`）；scope **同默认**（`retrieval.json:246`） | 异于真理：概述＋并列项目逐项（`step8_v0.1.txt:44-48`）；单词语问句亦按列举（同文件:45-48） | 无 | 否 |
| 人物与历史 | `schemas.py:26`；`step3_v0.2.txt:16` | caps/scope **同真理**（`step5_caps.json:16`；`retrieval.json:247`）；行为别名→默认（`schemas.py:43`） | 异：按时间顺序；问人物先交代是谁（`step8_v0.1.txt:56`） | 无 | 否 |
| 预表与象征 | `schemas.py:27`；`step3_v0.2.txt:16` | caps/scope **同真理**（`step5_caps.json:17`；`retrieval.json:248`）；别名→默认 | 异：先圣经出处再职事预表/表征（`step8_v0.1.txt:57`） | 无 | 否 |
| 定义 | `schemas.py:13`；`step3_v0.2.txt:16` | 层数：跑第5步；caps **异** revelation4/intrinsic3/experience2/practice2（`step5_caps.json:6`）；scope **同默认**（`retrieval.json:238`）；step4 对定义/比较注入 3a 定义（`step04_layer1.py:250-259`） | 异：先定义再素质→经历→彰显；缺材料须写明（`step8_v0.1.txt:39-41`） | 无 | 否 |
| 比较 | `schemas.py:14`；`step3_v0.2.txt:16` | caps **异** 4/2/2/1（`step5_caps.json:7`）；第1层 per-subq 上限 4（`step5_caps.json:24`；`step04_layer1.py:87-90`）；`compare_objects` 强制进第1层（`step04_layer1.py:102-149`）；第5步对象保护截断（`step05_layers.py:96-123`；`caps.py:5-6`）；scope **同默认**（`retrieval.json:239`）；把关：缺一边→部分够（`step07_judge.py:40-42,123-126`） | 异：按维度两边对照，不先讲完一边（`step8_v0.1.txt:42-43`） | 无 | 否 |
| 个人经历 | `schemas.py:15`；`step3_v0.2.txt:16` | caps **异** 2/2/4/3（`step5_caps.json:8`）；scope=default 但 **soft_priority** `text_cwwl,text_cwwn,text_life`（`retrieval.json:249`；应用 `retrieval/scope.py:53-59`） | 异：以经历叙述为主（`step8_v0.1.txt:49`） | 无 | 否 |
| 团体实行 | `schemas.py:16`；`step3_v0.2.txt:16` | caps **异** 3/1/2/4（`step5_caps.json:9`）；soft_priority `text_cwwl` + 年区间 1985–1993（`retrieval.json:250`；`scope.py:60-64`） | 异：以做法为主并注年代（`step8_v0.1.txt:50`） | 无 | 否 |
| 召会生活 | `schemas.py:17`；`step3_v0.2.txt:16` | caps **异** 4/1/3/4（`step5_caps.json:10`）；按 **angle** 换 soft_priority（处理与实行 / 真理原则 / 经文根据 / 个人经历与操练）（`retrieval.json:251-258`；`scope.py:56-59`）。真理原则一行的 soft_priority 含纲目类逻辑索引与 `text_cwwl`（配置行 `retrieval.json:255`，此处不抄索引字面名） | 异：前提→各子问题原话→过渡与〔归纳〕（`step8_v0.1.txt:51`） | 无 | 否 |
| 汇集 | `schemas.py:18`；`step3_v0.2.txt:16` | **模型路径不走 ES 检索/第5–7–8 回答**：第1层取词→`filter_collection_topics`→本地篇目表（`orchestrator.py:375-446`）。规则路径亦不调模型（`orchestrator.py:322-373`）。caps 配置存在但模型汇集跳过 step5（`step5_caps.json:11` 仅若误入一般路径才用） | 提示词有「汇集：分组列出，不展开议论」（`step8_v0.1.txt:52`），但模型/规则汇集 **跳过 step8 生成**（`orchestrator.py:370-373,436-445`） | **有**：`collection.parse.match_collection_question`；编排 `step03_rules.apply_rule_plan` → `source=collection_rule`（`step03_rules.py:1624-1644`） | **是**：`main_type=="汇集"`（`orchestrator.py:376`） |
| 发展 | `schemas.py:21`；`step3_v0.2.txt:16` | 若走一般路径：caps **异** 4/2/2/1（`step5_caps.json:12`）；scope **同默认**（`retrieval.json:241`）。**规则进展**不走 ES：本地 `resolve_advance`（`orchestrator.py:447-503`） | 提示词：按阶段顺序排列（`step8_v0.1.txt:53`）；规则进展 **跳过 step8**（`orchestrator.py:496-503`）。**模型判「发展」无进展卡分支**→落入一般 4–8（编排仅 `advance_rule`，`orchestrator.py:448`） | **有**：`advance.parse.match_advance_question` + `advance.query.resolve_advance`；`source=advance_rule`（`step03_rules.py:1647-1680`） | **否**（仅规则 `advance_rule` 短路；模型「发展」不短路） |
| 话语检索 | `schemas.py:25`；`step3_v0.2.txt:16` | **异**：跳过第5步（`schemas.is_layer1_only_type` `schemas.py:59-62`；`orchestrator.py:697-702`；`step5_caps.json:19`）；scope 登记为核实说法/话语检索→default（`retrieval.json:242-243`）；把关：`is_verify_like` 有原话/近似即够（`step07_judge.py:34-39`）；**不放宽重试**（`step07_judge.py:83-90`） | 异：先答有无再列原话；近似须标注（`step8_v0.1.txt:54`） | 无 | 否 |
| 核实说法 | `schemas.py:19`（旧名≡话语检索，`schemas.py:40-41,54-56`） | **同话语检索**（`behavior_alias`→核实说法，`schemas.py:73-74`） | 提示词用「话语检索」名；行为同左 | 无 | 否 |
| 反找经文 | `schemas.py:20`；`step3_v0.2.txt:16` | **异**：跳过第5步（`schemas.py:59-62`）；检索 `plan.main_type=="反找经文"`→`run_reverse`（`step06_retrieve.py:390-394`）；scope=`reverse`，来源 graph/3a/bible_vector（`retrieval.json:260`；`scope.py:46-48`）；不放宽重试（`step07_judge.py:83-90`） | 异：列经文并说明与真理关系（`step8_v0.1.txt:55`） | 无专用「反找」规则触发函数（未找到独立 rule source）；纯模型题型 | 否 |
| 生命读经 | `schemas.py:29`；取具体对象 `step3_v0.2.txt:15` | **定向**：跳过 4/5/7；`run_targeted`（`orchestrator.py:504-510`）；配置 `skip_step45_types`（`step5_caps.json:20`） | **不走 step8 通用生成**：reading_json 直接下发（`orchestrator.py:652-678`） | **有**：`match_life_locator`（`step03_rules.py:468`）；歧义 `resolve_life_ambiguous`；`source=life_rule`（`:1294-1346`） | 规则短路；模型判中且 locator 核对过 → 定向分支（非「汇集式」清单短路） |
| 节期纲目 | `schemas.py:30`；`step3_v0.2.txt:15` | 同定向跳过 4/5/7（`orchestrator.py:504-510`；`step5_caps.json:20`） | reading_json 直接下发（`orchestrator.py:652-678`） | **有**：`match_feast_locator`（`step03_rules.py:732`）；`source=feast_rule`（`:1348+`） | 规则短路；模型→定向 |
| 注解 | `schemas.py:31`；`step3_v0.2.txt:15` | 定向取篇；可结构化 verse/notes（`orchestrator.py:532-650`） | 跳过通用 step8 生成（`orchestrator.py:612-650`） | **有**：`match_single_note`（`:876`）、`match_notes_refs`（`:901`）；`source=notes_rule`（`:1462-1525`） | 规则短路；模型→定向 |
| 话题注解 | `schemas.py:32`；`step3_v0.2.txt:15`；postprocess 收成注解+`note_topic`（`step03_plan.py:130-141`） | 定向；exact→HTML / near→tip_only（`orchestrator.py:513-531`） | 不走通用生成（同上） | **有**：`match_topic_notes`（`step03_rules.py:976`）；`source=topic_notes_rule`（`:1440+`） | 规则短路；模型→收成注解后定向 |
| 诗歌 | `schemas.py:33`；`step3_v0.2.txt:15` | 定向（`orchestrator.py:504+`；`step5_caps.json:20`） | 结构化诗歌事件，跳过通用生成（`orchestrator.py:582+`） | **有**：`hymn.parse.parse_hymn_refs`（调用于 `step03_rules.py:1599`）；`source=hymn_rule`（`:1619-1621`）；歌词另路 `lyrics` / `find_lyrics`（`:1682+`） | 规则短路；模型→定向 |
| 经文 | `schemas.py:34`；`step3_v0.2.txt:15` | 定向；结构化经文，**不调职事回答**（`orchestrator.py:599-610`） | 跳过 step8 生成（`skip_llm`，`:610`） | **有**：`scripture.normalize.parse_refs`（`step03_rules.py:1528-1590`）；`source=scripture_rule`（`_plan_scripture` `:1094-1102`） | 规则短路；模型→定向 |

---

## ④ 规则层定向一览（触发函数 → 文件）

编排入口：`apply_rule_plan`（`pipeline/step03_rules.py:1274`），短路条件 `skip_llm` / `early_done`（`step03_plan.try_rule_short_circuit` `:335-345`）。

| 通道 | source | 触发/匹配函数 | 计划工厂 / source |
|------|--------|---------------|-------------------|
| 生命读经 | `life_rule` | `match_life_locator`（`step03_rules.py:468`）；歧义 `resolve_life_ambiguous` | `_plan_life`（`:533`） |
| 节期纲目 | `feast_rule` | `match_feast_locator`（`:732`） | `_plan_feast`（`:816`） |
| 话题注解 | `topic_notes_rule` | `match_topic_notes`（`:976`） | `_plan_topic_notes`（`:1022`） |
| 注解 | `notes_rule` | `match_single_note`（`:876`）、`match_notes_refs`（`:901`） | `_plan_notes`（`:915`） |
| 经文 | `scripture_rule` | `scripture.normalize.parse_refs`（调用 `:1532-1589`） | `_plan_scripture`（`:1094`） |
| 诗歌首数 | `hymn_rule` | `hymn.parse.parse_hymn_refs`（`:1599`） | `_plan_hymn`（`:1182`） |
| 歌词 | `lyrics_rule` 等 | `hymn.lyrics.find_lyrics`（`:1682+`） | `_plan_lyrics_single` 等（`:1214`） |
| 汇集 | `collection_rule` | `collection.parse.match_collection_question`（`:1625`） | 内联 `Plan`（`:1636-1643`） |
| 进展 | `advance_rule` | `advance.parse.match_advance_question` + `advance.query.resolve_advance`（`:1648-1653`） | 内联 `Plan`（`:1669-1678`） |

`TARGETED_TYPES` 集合（编排定向取篇）：生命读经、节期纲目、注解、话题注解、诗歌、经文（`schemas.py:37`）。汇集/进展为结构化短路，**不在**该集合内。

---

## ⑤ 模型分类后的短路（相对「继续 4–8」）

| 条件 | 是否短路 | 依据 |
|------|----------|------|
| `main_type == "汇集"` | **是**（第1层→本地清单；跳过推荐词/ES 把关/回答生成） | `orchestrator.py:375-446` |
| `source == "advance_rule"` | **是**（规则进展；非「模型判发展」） | `orchestrator.py:447-503` |
| `main_type == "发展"`（模型） | **否** | 未找到 `elif main_type == "发展"` 分支；落入 `else` 一般路径（`:691+`） |
| `main_type in TARGETED_TYPES` | 走定向取篇（跳过 4/5/7；多数跳过通用 step8） | `orchestrator.py:504+` |
| 其余一般类（真理、话语检索等） | 否 | `orchestrator.py:691-728` |

缓存：汇集/发展结构化结果不可被「仅 answer」旧缓存替代（`orchestrator.py:180-192`；`step09_record.py:92-95`）——这是缓存策略，不是模型短路。

---

## 取量（相对真理）

一般路径取量由是否拆分决定，**未按题型区分**：拆分 `per_subquestion_cap`，不拆 `unsplit_question_cap`（`step06_retrieve.py:39`）。反找经文走 `run_reverse` 另计（同文件 `:390-394`；`retrieval.json:277-279`）。定向取篇用量见各 `retrieval.json` targeted 段（如话题注解 `max_exact`，`:230-233`）。

---

## 未找到 / 备注

- stable `step3_v1.0.txt` / `step8_v1.0.txt`：**占位**，无题型枚举与结构表（`step3_v1.0.txt:1-3`；`step8_v1.0.txt:1-3`）。线上若 `QA4_PROMPT_CHANNEL=draft` 才用上表 draft 差异。
- 「反找经文」无独立 `*_rule` source 字符串：规则层未找到同名短路；依赖模型分类 + `step06` reverse。
- 模型判「发展」是否应进进展卡：代码现状为**否**；进展卡仅 `advance_rule`。
