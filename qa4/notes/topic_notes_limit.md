# 话题注解条数上限

日期：2026-11-24。Srey 决定：**不设上限**。

## 原上限位置与取值

| 位置 | 原值 | 作用 |
|------|------|------|
| `qa4/backend/config/retrieval.json` → `params.topic_notes.max_exact` | **10** | 配置默认 |
| `retrieval/topic_notes.py` → `topic_notes_params()` | 默认 `int(raw.get("max_exact", 10))`（已改默认 0） | 读配置 |
| `retrieval/topic_notes.py` → `_pick_messages_by_groups(..., max_exact=)` | 按组累加，超过则停止（第 1 组整组保留） | 实际截断 |
| `match_topic_to_messages` | 调用上述 pick | 命中装配 |

前端：`renderDirectHtml` / `MAP_NOTE_UI` 仅为折叠预览高度，**不截条数**。未发现字数或 SSE 事件大小对注解条数的硬截断；`direct_chunk_chars`（默认 800）只影响单块切分推送，不丢篇。

## 现行约定

- `max_exact ≤ 0`：**不设上限**（配置已改 `0`）。
- `max_exact > 0`：仍可按组累加截断（单测保留对 `10` 的行为断言）。
