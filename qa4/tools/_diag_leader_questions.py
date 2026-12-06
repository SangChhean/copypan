# -*- coding: utf-8 -*-
"""领导三句：规则层 + 真实 step3（连跑3次）+ 第1层取词摸底。

不调最终回答生成；不改已跟踪文件。

用法（PowerShell）：
  $env:QA4_ENV_FILE = "G:\\copypan\\qa4\\backend\\.env"
  $env:PYTHONPATH = "G:\\copypan\\qa4\\backend;G:\\copypan\\qa4\\tools"
  & G:\\copypan\\qa4\\backend\\.venv\\Scripts\\python.exe G:\\copypan\\qa4\\tools\\_diag_leader_questions.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_BACKEND = _QA4 / "backend"
for p in (_BACKEND, _TOOLS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

QUESTIONS = [
    "在已过的职事信息里，有否讲到「包罗万有的基督」？",
    "已过有信息讲到「马太福音中包罗万有的基督」吗？",
    "在已过的职事信息与节期纲目中，怎么论到「歌中之歌」？",
]

STEP3_RUNS = 3


def _load_env() -> None:
    raw = (os.environ.get("QA4_ENV_FILE") or "").strip()
    if not raw:
        os.environ["QA4_ENV_FILE"] = str(_BACKEND / ".env")
    from config.settings import _load_env_file, reset_settings_cache

    path = Path(os.environ["QA4_ENV_FILE"])
    if path.is_file():
        _load_env_file(path)
    # 真模型；检索对本探针非必需（汇集/进展走本地表；不生成回答）
    os.environ.pop("QA4_LLM_MODE", None)
    os.environ.setdefault("QA4_RETRIEVAL_MODE", "fake")
    os.environ.setdefault("QA4_PROMPT_CHANNEL", "draft")
    os.environ.setdefault("QA4_DATA_DIR", str(_QA4 / "data"))
    os.environ.setdefault("QA4_LOOKUP_DIR", str(_QA4 / "data" / "lookups"))
    os.environ.setdefault(
        "QA4_GRAPH_ANNOTATIONS_DIR", str(_QA4 / "data" / "graph_annotations")
    )
    reset_settings_cache()


def _build_deps() -> Any:
    from config import get_settings
    from core.es_client import FakeEsClient
    from core.neo4j_client import FakeNeo4jClient
    from core.redis_store import MemoryStore
    from pipeline.deps import build_deps

    settings = get_settings(require_runtime=False)
    work = Path(r"G:\PanAI4.0专用\logs") / "diag_leader_questions"
    work.mkdir(parents=True, exist_ok=True)
    settings.traces_db_path = work / "traces.db"
    store = MemoryStore(prefix=f"diag:leader:{int(time.time())}:")
    return build_deps(
        settings,
        store=store,
        es=FakeEsClient(reachable=True),
        neo4j=FakeNeo4jClient(reachable=True),
        traces_db=work / "traces.db",
    )


def _new_ctx(question: str) -> Any:
    from pipeline.context import RequestContext

    return RequestContext(request_id=f"diag-{int(time.time()*1000)}", question_orig=question)


def _rule_probe(question: str, deps: Any) -> dict[str, Any]:
    from pipeline.step03_rules import apply_rule_plan

    out = apply_rule_plan(question, question, deps, bible=getattr(deps, "bible", None))
    plan = out.plan
    hits = list(out.rule_hits or [])
    source = (plan.source if plan else "") or ""
    main = (plan.main_type if plan else "") or ""
    understanding = (plan.understanding if plan else "") or ""
    loc = plan.locator if plan else None
    return {
        "skip_llm": bool(out.skip_llm),
        "early_done": bool(out.early_done),
        "rule_hits": hits,
        "source": source,
        "main_type": main,
        "understanding": understanding,
        "collection_topic": str(getattr(loc, "collection_topic", "") or "") if loc else "",
        "advance_topic": str(getattr(loc, "advance_topic", "") or "") if loc else "",
    }


def _describe_rule(rule: dict[str, Any]) -> str:
    hits = rule.get("rule_hits") or []
    if not hits and not rule.get("skip_llm"):
        return "未命中规则（不短路）"
    parts = []
    for h in hits:
        kind = str(h.get("kind") or "")
        bits = [kind] if kind else []
        for k in ("topic", "match_path", "mode", "hits"):
            if h.get(k) is not None and h.get(k) != "":
                bits.append(f"{k}={h.get(k)}")
        parts.append("{" + ", ".join(bits) + "}")
    sc = []
    if rule.get("skip_llm"):
        sc.append("skip_llm")
    if rule.get("early_done"):
        sc.append("early_done")
    head = "命中 " + ("；".join(parts) if parts else "(无 rule_hits 明细)")
    if rule.get("source"):
        head += f"；source={rule['source']}"
    if rule.get("main_type"):
        head += f"；main_type={rule['main_type']}"
    if sc:
        head += f"；短路={'+'.join(sc)}"
    return head


async def _step3_once(question: str, deps: Any, rule_hits: list) -> dict[str, Any]:
    from pipeline.step03_plan import _run_llm

    ctx = _new_ctx(question)
    ctx.question = question
    ctx.rule_hits = list(rule_hits or [])
    plan = await _run_llm(ctx, deps)
    loc = plan.locator
    return {
        "main_type": plan.main_type,
        "complex": bool(plan.complex),
        "sensitive": bool(plan.sensitive),
        "source": plan.source or "",
        "understanding": plan.understanding or "",
        "degraded": bool(plan.degraded),
        "n_subq": len(plan.subquestions or []),
        "subq": [
            {"qtype": sq.qtype, "text": sq.text} for sq in (plan.subquestions or [])
        ],
        "locator": loc.model_dump() if loc else None,
        "plan": plan,
    }


async def _layer1_once(question: str, deps: Any, plan: Any) -> dict[str, Any]:
    from pipeline.step04_layer1 import run as layer1_run

    ctx = _new_ctx(question)
    ctx.question = question
    ctx.plan = plan
    layers = await layer1_run(ctx, deps)
    words: list[str] = []
    is_entry: dict[str, bool] = {}
    for layer in layers or []:
        for w in layer.layer1 or []:
            if w not in words:
                words.append(w)
            is_entry[w] = bool((layer.layer1_is_entry or {}).get(w))
    return {
        "words": words,
        "is_entry": is_entry,
        "per_subq": [list(l.layer1 or []) for l in (layers or [])],
    }


def _collection_stats(topics: list[str] | str) -> dict[str, Any]:
    from collection.catalog import GROUP_LABELS, reset_catalog
    from collection.query import books_summary_counts, query_collection, query_collection_topics

    reset_catalog()
    if isinstance(topics, str):
        res = query_collection(topics)
        topic_show = topics
    else:
        res = query_collection_topics(topics)
        topic_show = "、".join(topics) if topics else ""
    book_counts, book_total = books_summary_counts(res)
    stages = []
    for g in range(1, 8):
        label = GROUP_LABELS.get(g, f"组{g}")
        n = 0
        for grp in res.groups:
            if grp.group == g:
                n = grp.count
                break
        stages.append({"group": g, "label": label, "msgs": n, "books": book_counts.get(g, 0)})
    return {
        "topic": topic_show,
        "total_msgs": res.total,
        "total_books": book_total,
        "tip": str(res.tip or ""),
        "need_topic": bool(getattr(res, "need_topic", False)),
        "stages": stages,
    }


def _advance_stats(question: str, topic: str) -> dict[str, Any]:
    from advance.catalog import reset_catalog
    from advance.parse import match_advance_question
    from advance.query import resolve_advance

    reset_catalog()
    t = match_advance_question(question) or topic
    r = resolve_advance(question, t)
    return {
        "topic": r.topic or t,
        "match_path": r.match_path,
        "mode": r.mode,
        "tip": r.tip,
        "titles": [h.title for h in r.hits],
    }


def _final_path(
    rule: dict[str, Any],
    step3_rows: list[dict[str, Any]],
    layer1: Optional[dict[str, Any]],
) -> tuple[str, Optional[dict[str, Any]]]:
    """返回 (路径说明, 可选汇集/进展明细)。"""
    src = rule.get("source") or ""
    if src == "collection_rule":
        topic = rule.get("collection_topic") or ""
        return "汇集（规则短路）", {"kind": "collection", **_collection_stats(topic)}
    if src == "advance_rule":
        topic = rule.get("advance_topic") or ""
        q = ""  # filled by caller via detail rebuild
        return "进展（规则短路）", {"kind": "advance", "topic": topic}

    # 模型侧：以第 1 次 step3 为准描述「线上会走哪条」（规则未短路时）
    m0 = step3_rows[0] if step3_rows else {}
    main = m0.get("main_type") or ""
    if main == "汇集":
        from collection.parse import filter_collection_topics

        words = (layer1 or {}).get("words") or []
        topics = filter_collection_topics(words)
        return "汇集（模型分类→第1层主题）", {
            "kind": "collection",
            "topics_from_layer1": topics,
            **_collection_stats(topics),
        }
    if main == "发展":
        # 线上仅 advance_rule 走进展卡；模型判「发展」落入一般检索（本探针不生成回答）
        return (
            "模型判「发展」——线上无进展规则短路时走一般检索/回答（非进展卡）",
            None,
        )
    if main in {"生命读经", "节期纲目", "注解", "话题注解", "诗歌", "经文"}:
        return f"定向取篇（main_type={main}）", None
    return f"一般路径（main_type={main or '—'}；检索+回答，本探针不生成）", None


def _print_collection(detail: dict[str, Any]) -> None:
    print(f"  主题：{detail.get('topic') or '—'}")
    if detail.get("topics_from_layer1") is not None:
        print(f"  第1层过滤后主题：{detail.get('topics_from_layer1')}")
    print(f"  命中篇数：{detail.get('total_msgs')}；书数：{detail.get('total_books')}")
    if detail.get("tip"):
        print(f"  tip：{detail['tip']}")
    print("  七阶段分布（篇数 / 书数）：")
    for s in detail.get("stages") or []:
        print(f"    {s['group']}. {s['label']}: 篇={s['msgs']} 书={s['books']}")


def _print_advance(detail: dict[str, Any]) -> None:
    print(
        f"  主题：{detail.get('topic')}；path={detail.get('match_path')}；"
        f"mode={detail.get('mode')}"
    )
    titles = detail.get("titles") or []
    print(f"  命中篇题（{len(titles)}）：" + ("、".join(titles) if titles else "—"))
    if detail.get("tip"):
        print(f"  tip：{detail['tip']}")


async def _probe_one(i: int, question: str, deps: Any) -> None:
    print("=" * 72)
    print(f"【{i}】{question}")
    print("-" * 72)

    rule = _rule_probe(question, deps)
    print("① 规则层：")
    print(f"  {_describe_rule(rule)}")
    if rule.get("understanding"):
        print(f"  understanding：{rule['understanding']}")

    print(f"② step3 分类（真模型，连跑 {STEP3_RUNS} 次；规则 hits 照常传入提示）：")
    step3_rows: list[dict[str, Any]] = []
    soft_hits = list(rule.get("rule_hits") or [])
    # 若规则本会短路，仍单独看模型分类波动：不传 skip，只带 hits 供对照
    for n in range(1, STEP3_RUNS + 1):
        row = await _step3_once(question, deps, soft_hits)
        step3_rows.append(row)
        print(
            f"  #{n} main_type={row['main_type']} complex={row['complex']} "
            f"sensitive={row['sensitive']} source={row['source']} "
            f"degraded={row['degraded']} subq={row['n_subq']}"
        )
        print(f"     understanding：{row['understanding']}")
        for j, sq in enumerate(row["subq"]):
            print(f"     subq[{j}] ({sq['qtype']}) {sq['text']}")
    types = [r["main_type"] for r in step3_rows]
    if len(set(types)) == 1:
        print(f"  波动：无（三次均为 {types[0]}）")
    else:
        print(f"  波动：有 → {types}")

    print("③ 第1层取词（用第1次 step3 的 Plan，真模型）：")
    layer1 = await _layer1_once(question, deps, step3_rows[0]["plan"])
    words = layer1["words"]
    if not words:
        print("  （空）")
    else:
        tagged = [
            f"{w}{'*' if layer1['is_entry'].get(w) else ''}" for w in words
        ]
        print("  词（*=词条）：" + "、".join(tagged))

    print("④/⑤ 汇集·进展·最终路径：")
    path, detail = _final_path(rule, step3_rows, layer1)
    if rule.get("source") == "advance_rule":
        detail = {
            "kind": "advance",
            **_advance_stats(question, rule.get("advance_topic") or ""),
        }
        path = "进展（规则短路）"
    print(f"  最终路径：{path}")
    if detail and detail.get("kind") == "collection":
        _print_collection(detail)
    elif detail and detail.get("kind") == "advance":
        _print_advance(detail)
    # 额外：规则未走进展时，若问句本身像进展主题，附探测（只报告）
    if not (detail and detail.get("kind") == "advance"):
        from advance.parse import match_advance_question

        at = match_advance_question(question)
        if at:
            extra = _advance_stats(question, at)
            if extra.get("titles"):
                print(
                    "  （附）问句可抽出进展主题但未走进展卡："
                    f"topic={extra['topic']} path={extra['match_path']} "
                    f"titles={extra['titles']}"
                )


async def main() -> int:
    _load_env()
    key = (os.environ.get("QA4_ANTHROPIC_API_KEY") or "").strip()
    if not key or key == "__FILL_ME__":
        print("缺少 QA4_ANTHROPIC_API_KEY（真 step3/第1层需要）；已中止。")
        return 2
    print("装配 deps（真模型 / 假检索）…")
    deps = _build_deps()
    mode = getattr(deps, "llm_mode", "?")
    print(f"llm_mode={mode} prompt_channel={os.environ.get('QA4_PROMPT_CHANNEL')}")
    if mode == "fake":
        print("警告：当前为假模型，step3 波动无参考意义。")

    for i, q in enumerate(QUESTIONS, 1):
        await _probe_one(i, q, deps)
    print("=" * 72)
    print("完成（未调用最终回答生成）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
