# -*- coding: utf-8 -*-
"""
QA 流水线核心逻辑。

v2.0（2026-12-20）一般问题这条路：
  问题理解（Sonnet 5.5）→ 多路检索（多条检索句 + 原问题 + 深层词 + 字面匹配）
  → 逐段把关（Haiku 5.5，不够则放宽重试一次）→ 生成（Sonnet 5.5）→ 引文核对（只记录）
  各步函数在 pipeline_v2.py；经文、定向两条路照旧。
v2.3：检索加强（篇题路、索引配额、近重复去除、按要点补缺、邻段）；
  生成改为「排提纲 → 照提纲写」，引文与书目由程序落实（answer_v2.py）。

Firewall 与问题理解并发发起，把关通过后 await。
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import time
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

from back_qa.qa import organic_advance
from back_qa.qa.dependencies import get_redis_client
from back_shared import usage_context

logger = logging.getLogger("qa")


def _get_bible_pipeline_funcs():
    """Lazy import to avoid bible_service <-> qa_service circular import at startup."""
    from back_qa.qa import bible_service

    return bible_service.get_verse, bible_service.run_bible_pipeline


def _resolve_bible_verse_for_pipeline(ctx: dict) -> dict | None:
    """bible 分支 ctx（含 type / book / chapter / verse 或 verse 范围）→ 传给 run_bible_pipeline 的 verse 结构。"""
    from back_qa.qa import bible_service

    t = str(ctx.get("type", "verse")).strip().lower()
    try:
        book = int(ctx["book"])
        chapter = int(ctx["chapter"])
    except (KeyError, TypeError, ValueError):
        return None
    if t == "verse":
        try:
            vnum = int(ctx["verse"])
        except (KeyError, TypeError, ValueError):
            return None
        return bible_service.get_verse(book, chapter, vnum)
    if t == "range":
        try:
            vs = int(ctx["verse_start"])
            ve = int(ctx["verse_end"])
        except (KeyError, TypeError, ValueError):
            return None
        rows = bible_service.get_verse_range(book, chapter, vs, ve)
        return bible_service.composite_verses(rows)
    if t == "chapter":
        rows = bible_service.get_verse_range(book, chapter, None, None)
        return bible_service.composite_verses(rows)
    return None


def _bible_verse_sse_data(ctx: dict) -> Any:
    """verse_data SSE 载荷：单节为单对象；范围/整章为 {verses, query_type}。"""
    from back_qa.qa import bible_service

    t = str(ctx.get("type", "verse")).strip().lower()
    try:
        book = int(ctx["book"])
        chapter = int(ctx["chapter"])
    except (KeyError, TypeError, ValueError):
        return None
    if t == "verse":
        try:
            vnum = int(ctx["verse"])
        except (KeyError, TypeError, ValueError):
            return None
        return bible_service.get_verse(book, chapter, vnum)
    if t == "range":
        try:
            vs = int(ctx["verse_start"])
            ve = int(ctx["verse_end"])
        except (KeyError, TypeError, ValueError):
            return None
        rows = bible_service.get_verse_range(book, chapter, vs, ve)
        if not rows:
            return None
        return {"verses": rows, "query_type": "range"}
    if t == "chapter":
        rows = bible_service.get_verse_range(book, chapter, None, None)
        if not rows:
            return None
        return {"verses": rows, "query_type": "chapter"}
    return None


# ---------------------------------------------------------------------------
# 模型常量
# ---------------------------------------------------------------------------
# v2.0（2026-12-20）：Sonnet、Haiku 都升级到 5.5；可用环境变量临时覆盖
# STEP1_MODEL：问题理解（原 Step 1 概念抽取，经文通道仍用旧 _step1）
# STEP3_MODEL：定向预判、逐段把关（原 Step 3）
# STEP4_MODEL：生成
STEP1_MODEL = os.environ.get("QA_STEP1_MODEL", "claude-sonnet-5-5")
STEP3_MODEL = os.environ.get("QA_JUDGE_MODEL", "claude-haiku-5-5")
STEP4_MODEL = os.environ.get("QA_STEP4_MODEL", "claude-sonnet-5-5")
# 5.5 的思考 token 计入 max_tokens，上限要留足
STEP4_MAX_TOKENS = int(os.environ.get("QA_STEP4_MAX_TOKENS", "16000"))
# 生成时让 Sonnet 5.5 先想清楚论证次序再写（adaptive thinking）；设为 off 则不开
STEP4_THINKING = os.environ.get("QA_STEP4_THINKING", "adaptive")
STEP4_THINKING_EFFORT = os.environ.get("QA_STEP4_THINKING_EFFORT", "medium")
# 「未找到」只缓存 1 天（答出来的仍按 QA_CACHE_TTL，默认 3 天）
NOT_FOUND_CACHE_TTL = int(os.environ.get("QA_NOT_FOUND_TTL", "86400"))


def _is_new_gen_model(model: str) -> bool:
    """5.x 系列（及 opus-4-7）：不接受 temperature。"""
    return bool(re.search(r"-5-\d", model or "")) or (model or "").startswith("claude-opus-4-7")


def _model_extra_kwargs(model: str, temperature: float) -> dict:
    """
    按模型给出额外参数：
    - 旧模型（4.6 / 4.5）：传 temperature
    - 5.x：不传 temperature；Haiku 关掉思考（默认会思考，慢且贵）；Sonnet 用默认
    思考参数走 extra_body，兼容服务器上较旧的 anthropic SDK。
    """
    if not _is_new_gen_model(model):
        return {"temperature": temperature}
    if "haiku" in (model or ""):
        return {"extra_body": {"thinking": {"type": "disabled"}}}
    return {}


def _step4_extra_kwargs() -> dict:
    """一般问题生成用：5.x Sonnet 打开 adaptive thinking，先排论证次序再写。"""
    kw = _model_extra_kwargs(STEP4_MODEL, 0.3)
    if _is_new_gen_model(STEP4_MODEL) and "haiku" not in STEP4_MODEL and STEP4_THINKING == "adaptive":
        kw = {"extra_body": {
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": STEP4_THINKING_EFFORT},
        }}
    return kw

# 检索参数
BM25_TOP_K = 30
DENSE_TOP_K = 30
RRF_K = 60
RERANK_TOP_N = 20

# ES 索引（多索引用逗号分隔）
QA_INDEX = os.environ.get(
    "QA_ES_INDEX",
    "kg-rag_7feasts,kg-rag_bib,kg-rag_cwwl,kg-rag_cwwn,kg-rag_life,kg-rag_map_note,kg-rag_others"
)

# 调试用：最近一次 Step4 发给 LLM 的完整 prompt
_last_step4_prompt = ""

# ---------------------------------------------------------------------------
# LLM 客户端（复用 back_mic 的 CLAUDE_API_KEY）
# ---------------------------------------------------------------------------

_async_claude_client: Any = None


def _get_async_claude_client():
    global _async_claude_client
    if _async_claude_client is None:
        api_key = os.environ.get("CLAUDE_API_KEY", "")
        if not api_key:
            raise RuntimeError("未配置 CLAUDE_API_KEY")
        from anthropic import AsyncAnthropic

        _async_claude_client = AsyncAnthropic(api_key=api_key)
    return _async_claude_client


def _claude_message_text(message: Any) -> str:
    """拼接 Messages API 中所有 type==text 的块（与 ai_search.ai_service._claude_message_text 一致）。"""
    if not message or not getattr(message, "content", None):
        return ""
    parts: list[str] = []
    for block in message.content:
        btype = getattr(block, "type", None)
        if btype == "text":
            t = getattr(block, "text", None)
            if isinstance(t, str) and t.strip():
                parts.append(t)
        elif isinstance(block, dict) and block.get("type") == "text":
            t = block.get("text")
            if isinstance(t, str) and t.strip():
                parts.append(t)
    out = "\n".join(parts).strip()
    if out:
        return out
    # 回退：首块 .text（兼容仅一块或非标准 SDK 表示）
    try:
        b0 = message.content[0]
        t0 = getattr(b0, "text", None) if not isinstance(b0, dict) else b0.get("text")
        if isinstance(t0, str) and t0.strip():
            return t0.strip()
    except (IndexError, TypeError):
        pass
    return ""


async def _call_llm(
    prompt: str,
    model: str,
    temperature: float = 0.0,
    max_tokens: int = 1024,
    system: str = "你是一位专业、精确的助手。请严格按要求的格式输出。",
    extra_kwargs: dict | None = None,
) -> tuple[str, Any]:
    """异步调用 Claude（AsyncAnthropic）。返回 (text, usage)。extra_kwargs 给出时取代默认的模型参数。"""
    client = _get_async_claude_client()
    kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    kwargs.update(extra_kwargs if extra_kwargs is not None else _model_extra_kwargs(model, temperature))
    call = usage_context.begin_call("claude", model)
    try:
        msg = await client.messages.create(**kwargs)
        call.done(getattr(msg, "usage", None), model=getattr(msg, "model", None))
        text = _claude_message_text(msg)
        stop = getattr(msg, "stop_reason", None)
        if stop and stop not in ("end_turn", "stop_sequence"):
            logger.warning("[QA] Claude stop_reason=%s model=%s max_tokens=%s", stop, model, max_tokens)
        if not text:
            blocks = getattr(msg, "content", None) or []
            logger.warning(
                "[QA] Claude 返回空文本 model=%s stop=%s block_types=%s",
                model,
                getattr(msg, "stop_reason", None),
                [getattr(b, "type", type(b).__name__) for b in blocks],
            )
        usage = getattr(msg, "usage", None)
        return text, usage
    except Exception as e:
        logger.error("[QA] LLM 调用失败 model=%s: %s", model, e)
        call.fail()
        raise
    finally:
        call.fail("cancelled")  # 只有被取消时才会走到这里还没记录


# ---------------------------------------------------------------------------
# 费用计算
# ---------------------------------------------------------------------------

# 美元每百万 token（输入/输出）
_PRICING: dict[str, tuple[float, float]] = {
    "claude-opus-4-6":           (5.0,  25.0),
    "claude-opus-4-7":           (5.0,  25.0),
    "claude-sonnet-4-6":         (3.0,   15.0),
    "claude-haiku-4-5-20251001": (1.0,   5.0),
    "claude-sonnet-5-5":         (2.0,   10.0),
    "claude-haiku-5-5":          (0.5,   2.5),
    "claude-opus-5-5":           (4.0,   20.0),
}

def _calc_cost(model: str, usage: Any) -> float:
    """根据 usage 对象计算费用（美元）。"""
    if usage is None:
        return 0.0
    input_tokens = getattr(usage, "input_tokens", 0) or 0
    output_tokens = getattr(usage, "output_tokens", 0) or 0
    in_price, out_price = _PRICING.get(model, (3.0, 15.0))
    return round(
        input_tokens * in_price / 1_000_000 + output_tokens * out_price / 1_000_000,
        6,
    )


# ---------------------------------------------------------------------------
# 缓存
# ---------------------------------------------------------------------------

def _make_cache_key(question: str, history: list[dict] | None = None) -> str:
    from back_shared.version_manifest import PROMPT_VERSION, MODEL_PROFILE, FIREWALL_RULES_VERSION

    hist = history or []
    hist_ser = json.dumps(hist, ensure_ascii=False, separators=(",", ":"))
    raw = f"{question}|{hist_ser}|{PROMPT_VERSION}|{MODEL_PROFILE}|{FIREWALL_RULES_VERSION}"
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    prefix = os.environ.get("QA_REDIS_PREFIX", "qa:cache:")
    return f"{prefix}{h}"


def _read_cache(redis_client, key: str) -> dict | None:
    if redis_client is None:
        return None
    try:
        raw = redis_client.get(key)
        if raw:
            return json.loads(raw)
    except Exception as e:
        logger.warning("[QA] 缓存读取失败: %s", e)
    return None


def _write_cache(redis_client, key: str, value: dict, ttl: int | None = None) -> None:
    if redis_client is None:
        return
    try:
        if ttl is None:
            ttl = int(os.environ.get("QA_CACHE_TTL", "259200"))
        redis_client.setex(key, ttl, json.dumps(value, ensure_ascii=False))
    except Exception as e:
        logger.warning("[QA] 缓存写入失败: %s", e)


# ---------------------------------------------------------------------------
# 监控写入
# ---------------------------------------------------------------------------

_MONITOR_KEY = os.getenv("QA_MONITOR_KEY", "qa:monitor:records")
_MONITOR_MAX = 5000  # 最多保留最近 N 条


def _oa_monitor_fields(record: dict, oa_monitor: dict | None) -> dict:
    """混合问题（生机关联的进展 + 剩余问题）时，把识别信息并入剩余问题的监控记录；费用相加。"""
    if not oa_monitor:
        return record
    record.update(oa_monitor)
    if "total_cost_usd" in record:
        record["total_cost_usd"] = round(
            float(record.get("total_cost_usd") or 0) + float(oa_monitor.get("oa_cost") or 0), 4
        )
    return record


def _write_monitor(redis_client, record: dict) -> None:
    if redis_client is None:
        return
    try:
        import time as _time
        record["ts"] = _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime())
        redis_client.lpush(_MONITOR_KEY, json.dumps(record, ensure_ascii=False))
        redis_client.ltrim(_MONITOR_KEY, 0, _MONITOR_MAX - 1)
    except Exception as e:
        logger.warning("[QA] 监控写入失败: %s", e)


# ---------------------------------------------------------------------------
# JSON 解析工具
# ---------------------------------------------------------------------------

def _safe_parse_json(text: str) -> dict | None:
    """尽力解析 LLM 输出的 JSON，去除 markdown 代码块；支持首尾多余文字。"""
    if not text:
        return None
    s = text.strip()
    # 去除 ```json ... ``` 或 ``` ... ```（可多行）
    s = re.sub(r"^```(?:json)?\s*", "", s, count=1)
    s = re.sub(r"\s*```\s*$", "", s, count=1)
    s = s.strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    # 从首个 { 起用 raw_decode 解析单个对象（忽略尾部杂质）
    i = s.find("{")
    if i >= 0:
        try:
            obj, _end = json.JSONDecoder().raw_decode(s[i:])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            pass
    i2 = s.find("{")
    last = s.rfind("}")
    if i2 >= 0 and last > i2:
        try:
            obj = json.loads(s[i2 : last + 1])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            pass
    return None


# ---------------------------------------------------------------------------
# Firewall（直接调用 back_mic 的 firewall 模块）
# ---------------------------------------------------------------------------

def _ensure_backend_on_path() -> Path:
    """back_qa 运行时使 back_mic/backend 可被 import（kg_rag.firewall）。"""
    root = Path(__file__).resolve().parents[2]
    backend = root / "back_mic" / "backend"
    s = str(backend)
    if s not in sys.path:
        sys.path.insert(0, s)
    return backend


def _load_firewall():
    """加载防火墙数据（复用 back_mic kg_rag firewall）。"""
    try:
        _ensure_backend_on_path()
        from kg_rag.firewall import load_firewall, match_firewall
        load_firewall()
        return match_firewall
    except Exception as e:
        logger.warning("[QA] Firewall 加载失败，跳过: %s", e)
        return None


_match_firewall_fn = None  # 延迟初始化


async def _run_firewall(question: str) -> dict | None:
    """运行防火墙匹配，失败时静默返回 None。"""
    global _match_firewall_fn
    if _match_firewall_fn is None:
        _match_firewall_fn = _load_firewall()
    if _match_firewall_fn is None:
        return None
    try:
        with usage_context.step("firewall"):
            return await _match_firewall_fn(question, _call_llm)
    except Exception as e:
        logger.warning("[QA] Firewall 执行失败: %s", e)
        return None


# ---------------------------------------------------------------------------
# Step 1：概念抽取
# ---------------------------------------------------------------------------

async def _detect_targeted(question: str) -> dict | None:
    """
    用 Haiku 预判意图，返回以下三种之一：
    - {"intent": "targeted", "book_keyword": "...", "message_keyword": "..."}
    - {"intent": "bible", "type": "verse"|"range"|"chapter", "book", "chapter", ...}
    - None（general 或解析失败）
    失败时静默返回 None（降级为完整流水线）。
    """
    from back_qa.qa.prompts import TARGETED_DETECTION

    prompt = TARGETED_DETECTION.format(question=question)

    try:
        with usage_context.step("detect_targeted"):
            raw, _ = await _call_llm(
                prompt,
                STEP3_MODEL,  # Haiku
                temperature=0,
                max_tokens=256,
                system="你是一位书目专家，只输出 JSON，不输出其他任何内容。",
            )
    except Exception as e:
        logger.warning("[QA] 定向预判失败，降级为完整流水线: %s", e)
        return None

    parsed = _safe_parse_json(raw)
    if not parsed:
        logger.warning("[QA] 定向预判 JSON 解析失败，raw=%s", raw[:200])
        return None

    intent = str(parsed.get("intent", "general")).strip().lower()
    if intent == "targeted":
        t = parsed.get("targeted") or {}
        if not isinstance(t, dict):
            return None
        book_keyword = str(t.get("book_keyword", "")).strip()
        message_keyword = str(t.get("message_keyword", "")).strip()
        if book_keyword and message_keyword:
            logger.info("[QA] 定向预判命中 book=%s msg=%s", book_keyword, message_keyword)
            return {
                "intent": "targeted",
                "book_keyword": book_keyword,
                "message_keyword": message_keyword,
            }
    elif intent == "bible":
        b = parsed.get("bible") or {}
        if not isinstance(b, dict):
            return None
        ref_type = str(b.get("type", "")).strip().lower()
        if ref_type not in ("verse", "range", "chapter"):
            if b.get("verse") is not None:
                ref_type = "verse"
            elif b.get("verse_start") is not None and b.get("verse_end") is not None:
                ref_type = "range"
            else:
                ref_type = "chapter"
        book = b.get("book")
        chapter = b.get("chapter")
        if book is None or chapter is None:
            return None
        try:
            bi, ch = int(book), int(chapter)
        except (TypeError, ValueError):
            return None
        if ref_type == "verse":
            verse = b.get("verse")
            if verse is None:
                return None
            try:
                vn = int(verse)
            except (TypeError, ValueError):
                return None
            out = {
                "intent": "bible",
                "type": "verse",
                "book": bi,
                "chapter": ch,
                "verse": vn,
            }
            logger.info(
                "[QA] 经文意图预判 hit verse book=%s chapter=%s verse=%s",
                bi,
                ch,
                vn,
            )
            return out
        if ref_type == "range":
            vs = b.get("verse_start")
            ve = b.get("verse_end")
            if vs is None or ve is None:
                return None
            try:
                vsa, vea = int(vs), int(ve)
            except (TypeError, ValueError):
                return None
            if vsa > vea:
                vsa, vea = vea, vsa
            out = {
                "intent": "bible",
                "type": "range",
                "book": bi,
                "chapter": ch,
                "verse_start": vsa,
                "verse_end": vea,
            }
            logger.info(
                "[QA] 经文意图预判 hit range book=%s chapter=%s %s-%s",
                bi,
                ch,
                vsa,
                vea,
            )
            return out
        if ref_type == "chapter":
            out = {
                "intent": "bible",
                "type": "chapter",
                "book": bi,
                "chapter": ch,
            }
            logger.info("[QA] 经文意图预判 hit chapter book=%s chapter=%s", bi, ch)
            return out

    return None


async def _step1(question: str, neo4j_client, history: list[dict] | None = None) -> dict:
    """
    返回：{
        surface: list[str],
        deep: list[str],
        concepts: list[str],        # surface + deep 去重，供监控与前端展示
        greek_terms_context: str,
        key_verses_context: str,
        rewritten_query: str,
        graph_context: str,
        cost_usd: float,
    }
    """
    from back_qa.qa.prompts import STEP1_CONCEPT_EXTRACTION

    history = history or []
    if history:
        recent = history[-3:]
        lines = [
            f"第{i + 1}轮：{t.get('question', '').strip()}"
            for i, t in enumerate(recent)
            if str(t.get("question", "")).strip()
        ]
        history_questions = (
            "对话历史（仅供理解追问上下文）：\n" + "\n".join(lines) + "\n" if lines else ""
        )
    else:
        history_questions = ""

    concept_names = neo4j_client.get_concept_names()
    concept_list = "\n".join(f"- {name}" for name in concept_names) if concept_names else "（词表暂不可用）"

    prompt = STEP1_CONCEPT_EXTRACTION.format(
        question=question,
        concept_list=concept_list,
        history_questions=history_questions,
    )

    try:
        with usage_context.step("step1"):
            raw, usage = await _call_llm(
                prompt, STEP1_MODEL,
                temperature=0,
                max_tokens=512,
                system="你是一位深研圣经与职事文献的神学助手。请严格按要求的格式输出 JSON，不输出其他内容。",
            )
        cost = _calc_cost(STEP1_MODEL, usage)
    except Exception as e:
        logger.warning("[QA] Step1 LLM 失败，降级为空概念: %s", e)
        return {
            "surface": [], "deep": [], "concepts": [],
            "targeted": None,
            "reasoning": "",
            "greek_terms_context": "", "key_verses_context": "", "graph_context": "",
            "cost_usd": 0.0,
            "rewritten_query": question,
        }

    logger.info("[QA] Step1 raw_len=%d", len(raw or ""))
    parsed = _safe_parse_json(raw)
    surface: list[str] = []
    deep: list[str] = []
    targeted: dict | None = None
    reasoning = ""

    if parsed:
        raw_surface = parsed.get("surface", [])
        raw_deep = parsed.get("deep", [])
        if isinstance(raw_surface, list):
            surface = [str(c).strip() for c in raw_surface if str(c).strip()][:3]
        if isinstance(raw_deep, list):
            deep = [str(c).strip() for c in raw_deep if str(c).strip()][:5]

        # 解析定向查询
        raw_targeted = parsed.get("targeted")
        if isinstance(raw_targeted, dict):
            book_keyword = str(raw_targeted.get("book_keyword", "")).strip()
            message_keyword = str(raw_targeted.get("message_keyword", "")).strip()
            if book_keyword and message_keyword:
                targeted = {
                    "book_keyword": book_keyword,
                    "message_keyword": message_keyword,
                }

        reasoning = str(parsed.get("reasoning", "") or "").strip()

        logger.info(
            "[QA] Step1 surface=%s deep=%s targeted=%s reasoning=%s",
            surface,
            deep,
            targeted,
            reasoning[:100],
        )
    else:
        logger.warning("[QA] Step1 JSON 解析失败，raw=%s", (raw or "")[:200])

    rw_raw = (parsed or {}).get("rewritten_query") if parsed else None
    if rw_raw is None or rw_raw == "":
        rewritten_query = ""
    else:
        rewritten_query = str(rw_raw).strip()
    if not rewritten_query:
        rewritten_query = question

    # concepts = surface + deep 去重，供前端展示
    seen = set()
    concepts = []
    for c in surface + deep:
        if c not in seen:
            seen.add(c)
            concepts.append(c)

    # 从 Neo4j 取 greek_terms 与 key_verses（用全部 concepts）
    greek_terms_context = ""
    key_verses_context = ""

    if concepts:
        try:
            greek_map = neo4j_client.get_greek_terms(concepts)
            if greek_map:
                lines = [f"- {c}：{g}" for c, g in greek_map.items()]
                greek_terms_context = "\n【相关原文参考】\n" + "\n".join(lines) + "\n"
        except Exception as e:
            logger.warning("[QA] get_greek_terms 失败: %s", e)

        try:
            verses_map = neo4j_client.get_key_verses(concepts)
            if verses_map:
                lines = []
                for concept, verse_list in verses_map.items():
                    for sid, stext in verse_list[:3]:
                        lines.append(f"- {sid}：{stext}")
                if lines:
                    key_verses_context = "\n【相关关键经文】\n" + "\n".join(lines) + "\n"
        except Exception as e:
            logger.warning("[QA] get_key_verses 失败: %s", e)

    # 从 Neo4j 取概念内部关系
    graph_context = ""
    if concepts:
        try:
            relations = neo4j_client.get_concept_relations(concepts)
            if relations:
                rel_labels = {
                    "CONTAINS": "包含",
                    "OPPOSES": "对立",
                    "LEADS_TO": "引导",
                    "EXPERIENCES": "经历",
                    "PRACTICED_AS": "实践",
                    "LOCATED_IN": "位于",
                }
                lines = []
                for r in relations:
                    label = rel_labels.get(r["rel"], r["rel"])
                    lines.append(f"- {r['from']} [{label}] {r['to']}")
                graph_context = "\n【概念关系参考】\n" + "\n".join(lines) + "\n"
        except Exception as e:
            logger.warning("[QA] get_concept_relations 失败: %s", e)

    logger.info("[QA] Step1 graph_context=%s", graph_context[:200] if graph_context else "(空)")

    return {
        "surface": surface,
        "deep": deep,
        "concepts": concepts,
        "targeted": targeted,
        "reasoning": reasoning,
        "greek_terms_context": greek_terms_context,
        "key_verses_context": key_verses_context,
        "graph_context": graph_context,
        "rewritten_query": rewritten_query,
        "cost_usd": cost,
    }


# ---------------------------------------------------------------------------
# Step 2：文献检索
# ---------------------------------------------------------------------------

async def _step2(
    rewritten_query: str,
    es_client,
    bm25_top_k: int | None = None,
    dense_top_k: int | None = None,
    rerank_top_n: int | None = None,
) -> list[dict]:
    """BM25 + Dense → RRF → Reranker，返回精排后段落列表。"""
    import back_shared.retrieval as retrieval

    index = QA_INDEX
    tk_bm25 = bm25_top_k if bm25_top_k is not None else BM25_TOP_K
    tk_dense = dense_top_k if dense_top_k is not None else DENSE_TOP_K
    tk_rerank = rerank_top_n if rerank_top_n is not None else RERANK_TOP_N

    bm25_task = retrieval.bm25_search(es_client, rewritten_query, index, top_k=tk_bm25)
    dense_task = retrieval.dense_search(es_client, rewritten_query, index, top_k=tk_dense)

    bm25_results, dense_results = await asyncio.gather(bm25_task, dense_task)
    logger.info("[QA] Step2 BM25=%d Dense=%d", len(bm25_results), len(dense_results))

    merged = await retrieval.rrf_merge(bm25_results, dense_results, k=RRF_K)
    reranked = await retrieval.rerank(merged, rewritten_query, top_n=tk_rerank)
    logger.info("[QA] Step2 reranked=%d", len(reranked))

    return reranked


async def _step2_with_expansion(
    rewritten_query: str,
    deep: list[str],
    es_client,
    bm25_top_k: int | None = None,
    dense_top_k: int | None = None,
    rerank_top_n: int | None = None,
    expansion_top_n: int | None = None,
) -> list[dict]:
    """
    主路检索 + deep 概念扩展检索并发。
    主路：改写检索句 BM25 + Dense → RRF → Reranker（Top 20）
    扩展路：对每个 deep 概念用「改写句 + 概念名」做独立检索，去重后追加
    """
    import back_shared.retrieval as retrieval

    index = QA_INDEX
    exp_rerank = expansion_top_n if expansion_top_n is not None else 5

    async def _expand_one(combined_q: str, concept: str) -> list[dict]:
        bm25 = await retrieval.bm25_search(es_client, combined_q, index, top_k=15)
        dense = await retrieval.dense_search(es_client, combined_q, index, top_k=15)
        merged = await retrieval.rrf_merge(bm25, dense, k=RRF_K)
        reranked = await retrieval.rerank(merged, combined_q, top_n=exp_rerank)
        for doc in reranked:
            doc["expanded_from"] = concept
        return reranked

    main_task = asyncio.create_task(
        _step2(
            rewritten_query,
            es_client,
            bm25_top_k=bm25_top_k,
            dense_top_k=dense_top_k,
            rerank_top_n=rerank_top_n,
        )
    )
    expansion_tasks = []
    for concept in deep:
        combined_query = f"{rewritten_query} {concept}".strip()
        expansion_tasks.append(asyncio.create_task(_expand_one(combined_query, concept)))

    all_results = await asyncio.gather(main_task, *expansion_tasks, return_exceptions=True)

    main_results = all_results[0] if not isinstance(all_results[0], Exception) else []
    if isinstance(all_results[0], Exception):
        logger.warning("[QA] Step2 主路失败: %s", all_results[0])
    logger.info("[QA] Step2 主路=%d 段落", len(main_results))

    main_ids = {r.get("chunk_id") for r in main_results if r.get("chunk_id")}
    expanded: list[dict] = []
    for i, result in enumerate(all_results[1:]):
        if isinstance(result, Exception):
            logger.warning("[QA] 扩展检索失败 deep[%d]: %s", i, result)
            continue
        for doc in result:
            cid = doc.get("chunk_id")
            if cid and cid not in main_ids:
                expanded.append(doc)
                main_ids.add(cid)

    logger.info("[QA] Step2 扩展路=%d 段落（去重后）", len(expanded))
    return main_results + expanded


# 支持定向查询的索引（message_title 字段可靠）
_TARGETED_SUPPORTED_INDICES = {
    "kg-rag_cwwl",
    "kg-rag_life",
    "kg-rag_bib",
    "kg-rag_map_note",
    "kg-rag_others",
    "kg-rag_7feasts",
    "kg-rag_cwwn",
}

# 定向查询单篇段落数上限
_TARGETED_MAX_PASSAGES = 50


def _normalize_unit(s: str) -> str:
    """把篇章单位词统一去掉，只保留数字部分，用于精确匹配。
    注意：只去单位词，保留「第」字和数字，不做 strip 以免影响前缀匹配。
    """
    return (
        s.replace("章", "")
        .replace("篇", "")
        .replace("课", "")
        .replace("题", "")
        .replace("问", "")
    )


async def _step2_targeted(
    book_keyword: str,
    message_keyword: str,
    es_client,
) -> list[dict]:
    """
    定向精确查询，两步走：
    Step A：book_title match book_keyword，按 message_key 聚合（最多 500 个 key），
            每个 key 取一个 message_title，Python 层过滤匹配篇/章号，得到 message_key
    Step B：term message_key 精确取出该章/篇所有段落（上限 50 条）
    返回空列表时调用方降级为语义检索。
    """
    target_indices = ",".join(_TARGETED_SUPPORTED_INDICES)

    # Step A：找 message_key（聚合，避免被 size 截断漏掉靠后的篇）
    body_a = {
        "query": {"match": {"book_title": book_keyword}},
        "size": 0,
        "aggs": {
            "by_message_key": {
                "terms": {"field": "message_key", "size": 500},
                "aggs": {
                    "title": {
                        "terms": {"field": "message_title", "size": 1}
                    }
                },
            }
        },
    }

    try:
        resp_a = await asyncio.to_thread(
            es_client.search, index=target_indices, body=body_a
        )
    except Exception as e:
        logger.warning("[QA] 定向查询 Step A 失败: %s", e)
        return []

    # 从聚合结果里解析所有 message_key + message_title
    buckets = (resp_a.get("aggregations") or {}).get("by_message_key", {}).get("buckets") or []

    normalized_keyword = _normalize_unit(message_keyword)
    message_key = None
    for bucket in buckets:
        mk = bucket.get("key", "")
        # 取该 message_key 下的第一个 message_title
        title_buckets = bucket.get("title", {}).get("buckets") or []
        msg_title = title_buckets[0].get("key", "") if title_buckets else ""
        # 截到「篇/章/课」为止，去掉副标题，再与 message_keyword 归一化比较
        msg_title_for_match = re.sub(
            r"([篇章课]).*$", r"\1", (msg_title or "").strip()
        )
        normalized_title = _normalize_unit(msg_title_for_match)
        if normalized_keyword and (
            normalized_title == normalized_keyword
            or normalized_title.startswith(normalized_keyword + "\u3000")
            or normalized_title.startswith(normalized_keyword + " ")
            or normalized_title.startswith(normalized_keyword + "　")
        ):
            message_key = mk
            logger.info(
                "[QA] 定向查询 Step A 命中 message_key=%s title=%s",
                message_key,
                msg_title,
            )
            break

    if not message_key:
        logger.info(
            "[QA] 定向查询 Step A 未找到匹配的 message_key，book=%s msg=%s",
            book_keyword,
            message_keyword,
        )
        # 兜底：message_title 未命中时，尝试在 book_title 里匹配 message_keyword
        logger.info("[QA] 定向查询 Step A 兜底：尝试从 book_title 匹配 message_keyword")
        try:
            resp_fallback = await asyncio.to_thread(
                es_client.search,
                index=target_indices,
                body={
                    "size": 1,
                    "query": {
                        "wildcard": {
                            "book_title": {
                                "value": f"*{book_keyword}*{message_keyword}*"
                            }
                        }
                    },
                    "_source": ["message_key", "message_title", "book_title"],
                },
            )
            fallback_hits = (resp_fallback.get("hits") or {}).get("hits") or []
            if fallback_hits:
                src = fallback_hits[0].get("_source") or {}
                message_key = src.get("message_key", "")
                logger.info(
                    "[QA] 定向查询 Step A 兜底命中 message_key=%s book_title=%s",
                    message_key,
                    src.get("book_title", ""),
                )
        except Exception as e:
            logger.warning("[QA] 定向查询 Step A 兜底失败: %s", e)

    if not message_key:
        return []

    # Step B：用 message_key 精确取出所有段落
    body_b = {
        "query": {"term": {"message_key": message_key}},
        "size": _TARGETED_MAX_PASSAGES,
        "_source": [
            "chunk_id", "text", "book_title", "author",
            "source_zh", "message_number", "message_title",
            "section_title", "paragraph_type", "tokens",
            "en", "source_en",
        ],
    }

    try:
        resp_b = await asyncio.to_thread(
            es_client.search, index=target_indices, body=body_b
        )
    except Exception as e:
        logger.warning("[QA] 定向查询 Step B 失败: %s", e)
        return []

    hits_b = (resp_b.get("hits") or {}).get("hits") or []
    results = []
    for hit in hits_b:
        src = (hit.get("_source") or {}).copy()
        src["score"] = float(hit.get("_score") or 0.0)
        src["source"] = "targeted"
        src["_index"] = hit.get("_index") or ""
        src.setdefault("chunk_id", hit.get("_id", ""))
        results.append(src)

    logger.info("[QA] 定向查询 Step B message_key=%s 命中=%d 段",
                message_key, len(results))
    return results


# ---------------------------------------------------------------------------
# Step 3：相关性判断
# ---------------------------------------------------------------------------

async def _step3(rewritten_query: str, passages: list[dict]) -> tuple[bool, float]:
    """
    返回 (relevant: bool, cost_usd: float)。
    relevant=False 时调用方写入 step_fail_stage 监控并返回「未找到」。
    """
    from back_qa.qa.prompts import STEP3_RELEVANCE_CHECK

    # 构建段落摘要（每段最多 200 字）
    passage_lines = []
    for i, p in enumerate(passages[:10], 1):
        text = (p.get("text") or "").strip()[:200]
        book = p.get("book_title", "")
        passage_lines.append(f"[{i}] {book}\n{text}")
    passages_text = "\n---\n".join(passage_lines) if passage_lines else "（无检索结果）"

    prompt = STEP3_RELEVANCE_CHECK.format(
        rewritten_query=rewritten_query,
        passages=passages_text,
    )

    try:
        with usage_context.step("step3"):
            raw, usage = await _call_llm(prompt, STEP3_MODEL, temperature=0, max_tokens=512)
        cost = _calc_cost(STEP3_MODEL, usage)
    except Exception as e:
        logger.warning("[QA] Step3 LLM 失败，默认 relevant=True: %s", e)
        return True, 0.0

    parsed = _safe_parse_json(raw)
    if parsed is None:
        logger.warning("[QA] Step3 JSON 解析失败，默认 relevant=True，raw=%s", raw[:200])
        logger.info("[QA] Step3 relevant=True reason=(parse_fallback)")
        return True, cost

    relevant = bool(parsed.get("relevant", True))
    logger.info("[QA] Step3 relevant=%s reason=%s", relevant, parsed.get("reason", ""))
    return relevant, cost


def _build_history_context(history: list[dict]) -> str:
    """取最近 3 轮问答格式化为 Step4 历史块；history 为空返回空串。"""
    if not history:
        return ""
    from back_qa.qa.prompts import HISTORY_CONTEXT_TEMPLATE, HISTORY_TURN_TEMPLATE

    recent = history[-3:]
    turns: list[str] = []
    idx = 0
    for turn in recent:
        q = str(turn.get("question", "")).strip()
        a = str(turn.get("answer", "")).strip()
        if not q and not a:
            continue
        idx += 1
        turns.append(
            HISTORY_TURN_TEMPLATE.format(idx=idx, question=q, answer=a)
        )
    if not turns:
        return ""
    count = len(turns)
    return HISTORY_CONTEXT_TEMPLATE.format(count=count, turns="\n".join(turns))


# ---------------------------------------------------------------------------
# Step 4：答案生成
# ---------------------------------------------------------------------------

def _step4_build_prompt(
    question: str,
    passages: list[dict],
    greek_terms_context: str,
    key_verses_context: str,
    firewall_doc: dict | None,
    history_context: str = "",
    graph_context: str = "",
    understanding_block: str = "",
    extra_rules: str = "",
) -> str:
    """构建 Step4 发给 Claude 的 user prompt（不含 LLM 调用）。"""
    from back_qa.qa.prompts import STEP4_ANSWER_GENERATION, FIREWALL_INSTRUCTION

    passage_lines = []
    for p in passages:
        book = p.get("book_title", "")
        text = (p.get("text") or "").strip()
        source_zh = (p.get("source_zh") or "").strip()
        source_zh_clean = re.sub(
            r"，第[零一二三四五六七八九十百千]+[段节].*$",
            "",
            source_zh,
        ).strip()
        source_zh_clean = source_zh_clean.strip("（）()").strip()
        header = f"[来源：{source_zh_clean or book}]"
        passage_lines.append(f"{header}\n{text}")
    passages_text = "\n---\n".join(passage_lines)

    firewall_instruction = ""
    if firewall_doc:
        firewall_instruction = FIREWALL_INSTRUCTION.format(
            fw_title=firewall_doc.get("title", ""),
            fw_note=firewall_doc.get("note", ""),
            fw_full_text=firewall_doc.get("full_text", ""),
        )

    return STEP4_ANSWER_GENERATION.format(
        history_context=history_context or "",
        question=question,
        passages=passages_text,
        greek_context=greek_terms_context,
        verse_context=key_verses_context,
        graph_context=graph_context,
        firewall_instruction=firewall_instruction,
        understanding_block=understanding_block or "",
        extra_rules=extra_rules or "",
    )


def _extract_step4_sources(raw: str) -> list[str]:
    """从 Step4 原始输出中提取【引用书目】列表（保留编号；按书名去重）。"""
    sources: list[str] = []
    if "【引用书目】" not in raw:
        return sources
    bib_block = raw.split("【引用书目】", 1)[1]
    seen: set[str] = set()
    for line in bib_block.splitlines():
        line = line.strip()
        if not line:
            continue
        # 兼容有无 ➡️（旧缓存可能仍带符号）
        if "➡️" in line:
            after = line.split("➡️", 1)[1].strip()
        elif re.match(r"^\d+", line):
            after = line.strip()
        else:
            continue
        key = re.sub(r"^\d+[\.\s]+", "", after).strip()
        if key and key not in seen:
            seen.add(key)
            sources.append(after)
    return sources


def _extract_book_key(s: str) -> str:
    """提取书目的书名部分作为模糊匹配键，忽略篇章标题。
    如：'李常受文集一九八八年第三册，基督的身体，第一章' → '李常受文集一九八八年第三册'
    如：'撒母耳记生命读经，第三十四篇' → '撒母耳记生命读经'
    如：'倪柝声文集第二辑第十八册，第三章' → '倪柝声文集第二辑第十八册'
    """
    if "，" in s:
        return s.split("，")[0].strip()
    return s.strip()


def _strip_source_en_trailing_segments(source_en: str) -> str:
    """去掉英文来源串末尾的段号/章节号等元数据（书目展示用）。"""
    t = (source_en or "").strip()
    # 从长到短、多轮剥离，避免残留链式后缀（如 ", section 1, par. 2"）
    patterns = (
        r",?\s*paragraph\s+\d+\s*$",
        r",?\s*par(a|agraph)?\.?\s*\d+\s*$",
        r",?\s*section\s+\d+\s*$",
        r",?\s*sect\.?\s*\d+\s*$",
        r",?\s*sec\.?\s*\d+\s*$",
        r",?\s*§\s*\d+\s*$",
        r",?\s*no\.?\s*\d+\s*$",
    )
    for _ in range(8):
        prev = t
        for pat in patterns:
            t = re.sub(pat, "", t, flags=re.IGNORECASE).strip()
        if t == prev:
            break
    return t


def _match_sources_to_english(sources_zh: list[str], passages: list[dict]) -> list[str]:
    """从 passages 里按 source_zh 匹配 source_en，保持编号顺序。
    匹配不上的条目保留中文原文。
    """
    result: list[str] = []
    for src in sources_zh:
        parts = src.split(" ", 1)
        num = parts[0] if len(parts) == 2 else ""
        src_text = parts[1].strip() if len(parts) == 2 else src.strip()
        src_text_clean = re.sub(
            r"，第[零一二三四五六七八九十百千]+[段节].*$",
            "",
            src_text,
        ).strip()
        src_book_key = _extract_book_key(src_text_clean)

        matched_en = None
        for p in passages or []:
            source_zh = (p.get("source_zh") or "").strip("（）()").strip()
            source_zh_clean = re.sub(
                r"，第[零一二三四五六七八九十百千]+[段节].*$",
                "",
                source_zh,
            ).strip()

            # 第一阶段：精确子串匹配
            if source_zh_clean and src_text_clean and source_zh_clean in src_text_clean:
                source_en = (p.get("source_en") or "").strip("（）()").strip()
                if source_en and "missing" not in source_en.lower():
                    matched_en = _strip_source_en_trailing_segments(source_en)
                    break

            # 第二阶段：book_key 模糊匹配（同一本书不同章节）
            p_book_key = _extract_book_key(source_zh_clean)
            if src_book_key and p_book_key and p_book_key == src_book_key:
                source_en = (p.get("source_en") or "").strip("（）()").strip()
                if source_en and "missing" not in source_en.lower():
                    matched_en = _strip_source_en_trailing_segments(source_en)
                    break

        # 第三阶段：规则翻译（map_note / 7feasts）
        if matched_en is None:
            from back_qa.qa.translation_service import translate_source_zh_to_en

            rule_en = translate_source_zh_to_en(src_text)
            if rule_en:
                matched_en = rule_en

        if matched_en:
            result.append(f"{num} {matched_en}".strip())
        else:
            result.append(src)
    return result


async def _step4(
    question: str,
    passages: list[dict],
    greek_terms_context: str,
    key_verses_context: str,
    firewall_doc: dict | None,
    history_context: str = "",
    graph_context: str = "",
    understanding_block: str = "",
    extra_rules: str = "",
) -> tuple[str, list[str], float]:
    """
    返回 (answer: str, sources: list[str], cost_usd: float)。
    sources 从答案中的【引用书目】块提取。
    """
    prompt = _step4_build_prompt(
        question,
        passages,
        greek_terms_context,
        key_verses_context,
        firewall_doc,
        history_context=history_context,
        graph_context=graph_context,
        understanding_block=understanding_block,
        extra_rules=extra_rules,
    )

    global _last_step4_prompt
    _last_step4_prompt = prompt

    with usage_context.step("answer"):
        raw, usage = await _call_llm(
            prompt, STEP4_MODEL,
            temperature=0.3,
            max_tokens=STEP4_MAX_TOKENS,
            extra_kwargs=_step4_extra_kwargs(),
            system="你是一位职事信息问答助手，严格基于所提供的段落作答。回答要有清晰的主线，用原文支撑论述，不编造，不拼凑。",
        )
    cost = _calc_cost(STEP4_MODEL, usage)
    sources = _extract_step4_sources(raw)
    return raw.strip(), sources, cost


# ---------------------------------------------------------------------------
# 生机关联的进展（organic_advance）
# ---------------------------------------------------------------------------

OA_INTENT = "organic_advance"
OA_INTENT_MIXED = "organic_advance_mixed"
# 混合问题：纲目之后、剩余问题回答之前的结果字段（ctx / early 中携带）
_OA_KEYS = ("oa_prefix", "oa_sep", "oa_titles", "oa_cost", "oa_remaining", "oa_monitor")


def _organic_enabled() -> bool:
    return os.environ.get("QA_ORGANIC_ENABLED", "1") != "0"


def _oa_separator(remaining: str, lang: str, traditional: bool) -> str:
    if lang == "en":
        return f"\n\n---\n\n**Regarding: {remaining}**\n\n"
    sep = f"\n\n---\n\n**关于“{remaining}”：**\n\n"
    if traditional:
        from back_qa.qa.translation_service import to_traditional

        sep = to_traditional(sep)
    return sep


def _oa_info(src: dict | None) -> dict | None:
    """从 ctx / early 中取出混合问题的识别信息；非混合返回 None。"""
    if not src or not src.get("oa_prefix"):
        return None
    return {k: src.get(k) for k in _OA_KEYS}


def _oa_combine(info: dict, answer: str) -> str:
    return f"{info['oa_prefix']}{info['oa_sep']}{answer or ''}"


async def _cancel_task(task: "asyncio.Task | None") -> None:
    if task is None or task.done():
        if task is not None and task.done() and not task.cancelled():
            task.exception()  # 取走异常，避免 "Task exception was never retrieved"
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        pass


async def _run_pipeline_until_step4(
    question: str,
    skip_cache: bool,
    request_id: str,
    app: Any,
    history: list[dict],
    debug: bool,
    debug_params: dict | None,
    skip_organic: bool = False,
    oa_monitor: dict | None = None,
) -> tuple[dict | None, dict | None]:
    """
    缓存检查、定向/Step1-2-3、Firewall await，直到 Step4 之前。
    返回 (early_result, ctx)：early 非空则直接作为最终响应；ctx 非空则进入 Step4。

    skip_organic：处理混合问题的剩余问题时为 True，不再做「生机关联的进展」识别。
    oa_monitor：混合问题时由外层传入，并入本次（剩余问题）写入的监控记录。
    混合问题时，返回的 early / ctx 额外携带 _OA_KEYS 各字段，由 run_pipeline / stream_query 拼接。
    """
    start = time.monotonic()

    from back_qa.qa.dependencies import get_es_client, get_redis_client

    neo4j_client = app.state.neo4j_client
    es_client = get_es_client()
    redis_client = get_redis_client()

    cache_key = _make_cache_key(question, history)
    if not skip_cache:
        cached = _read_cache(redis_client, cache_key)
        if cached:
            logger.info("[QA] 缓存命中 request_id=%s", request_id)
            usage_context.mark_cache_hit()
            cached["cache_hit"] = True
            cached["request_id"] = request_id
            _write_monitor(redis_client, _oa_monitor_fields({
                "request_id": request_id,
                "question": question,
                "cache_hit": True,
                "found": cached.get("found", False),
            }, oa_monitor))
            return cached, None

    _bm25_top_k = BM25_TOP_K
    _dense_top_k = DENSE_TOP_K
    _rerank_top_n = RERANK_TOP_N
    _expansion_top_n = 5
    if debug_params:
        _bm25_top_k = int(debug_params.get("bm25_top_k", BM25_TOP_K))
        _dense_top_k = int(debug_params.get("dense_top_k", DENSE_TOP_K))
        _rerank_top_n = int(debug_params.get("rerank_top_n", RERANK_TOP_N))
        _expansion_top_n = int(debug_params.get("expansion_top_n", 5))

    total_cost = 0.0

    skip_targeted = os.environ.get("QA_SKIP_TARGETED") == "1"

    # 生机关联的进展：本地预筛命中词条时，Haiku 判断与 _detect_targeted 并发
    oa_pre = None
    if not skip_organic and _organic_enabled():
        oa_pre = organic_advance.prefilter(question)

    if oa_pre is None:
        precheck_targeted = None if skip_targeted else await _detect_targeted(question)
    else:
        targeted_task = None if skip_targeted else asyncio.create_task(_detect_targeted(question))
        try:
            with usage_context.step("organic_advance"):
                oa = await organic_advance.judge(question, oa_pre, _call_llm)
        except BaseException:
            await _cancel_task(targeted_task)
            raise

        if oa is None:
            precheck_targeted = await targeted_task if targeted_task is not None else None
        else:
            await _cancel_task(targeted_task)
            oa_cost = _calc_cost(STEP3_MODEL, oa.get("usage"))
            prefix = organic_advance.format_articles(
                oa["titles"], oa["traditional"], oa["truncated"]
            )
            remaining = (oa.get("remaining") or "").strip()

            if not remaining:
                elapsed = int((time.monotonic() - start) * 1000)
                _write_monitor(redis_client, {
                    "request_id": request_id,
                    "question": question,
                    "cache_hit": False,
                    "found": True,
                    "intent": OA_INTENT,
                    "oa_titles": oa["titles"],
                    "oa_evidence": oa.get("evidence", ""),
                    "oa_cost": oa_cost,
                    "total_elapsed_ms": elapsed,
                    "total_cost_usd": round(oa_cost, 4),
                })
                logger.info("[QA] 生机关联的进展 直接输出 titles=%s", oa["titles"])
                return {
                    "request_id": request_id,
                    "answer": prefix,
                    "sources": [],
                    "concepts": [],
                    "found": True,
                    "cache_hit": False,
                    "intent": OA_INTENT,
                    "oa_titles": oa["titles"],
                    "passages": [],
                    "total_elapsed_ms": elapsed,
                    "total_cost_usd": round(oa_cost, 4),
                }, None

            # 混合问题：剩余问题照常走一遍（不再识别进展），结果由调用方拼接
            logger.info(
                "[QA] 生机关联的进展 混合 titles=%s remaining=%s", oa["titles"], remaining[:80]
            )
            info = {
                "oa_prefix": prefix,
                "oa_sep": _oa_separator(remaining, oa.get("lang", "zh"), oa.get("traditional", False)),
                "oa_titles": oa["titles"],
                "oa_cost": oa_cost,
                "oa_remaining": remaining,
                "oa_monitor": {
                    "intent": OA_INTENT_MIXED,
                    "oa_titles": oa["titles"],
                    "oa_evidence": oa.get("evidence", ""),
                    "oa_cost": oa_cost,
                    "oa_question": question,
                },
            }
            sub_early, sub_ctx = await _run_pipeline_until_step4(
                remaining, skip_cache, request_id, app, history, debug, debug_params,
                skip_organic=True, oa_monitor=info["oa_monitor"],
            )
            if sub_early is not None:
                sub_early.update(info)
                return sub_early, None
            assert sub_ctx is not None
            sub_ctx.update(info)
            sub_ctx["start"] = start  # 耗时从原问题开始计
            return None, sub_ctx

    # 经文查考：直接返回特殊标记，由 stream_query 处理
    if precheck_targeted and precheck_targeted.get("intent") == "bible":
        bible_ctx = {
            **precheck_targeted,
            "question": question,
            "history": history or [],
            "request_id": request_id,
        }
        return None, bible_ctx

    targeted = (
        precheck_targeted
        if (precheck_targeted and precheck_targeted.get("intent") == "targeted")
        else None
    )

    passages: list[dict] = []
    is_targeted = False
    concepts: list = []
    greek_terms_context = ""
    key_verses_context = ""
    graph_context = ""
    firewall_task = None
    step1_snapshot: dict | None = None
    rewritten_query = question

    if targeted:
        try:
            targeted_passages = await _step2_targeted(
                targeted["book_keyword"],
                targeted["message_keyword"],
                es_client,
            )
            if targeted_passages:
                passages = targeted_passages
                is_targeted = True
                logger.info("[QA] 使用定向查询，共 %d 段", len(passages))
            else:
                logger.info("[QA] 定向查询无结果，降级为完整流水线")
                targeted = None
        except Exception as e:
            logger.warning("[QA] 定向查询异常，降级为完整流水线: %s", e)
            targeted = None

    v2_info: dict = {}
    if not is_targeted:
        # ---------------- v2.0：问题理解 → 多路检索 → 逐段把关（不够则放宽重试一次）----------------
        from back_qa.qa import pipeline_v2 as v2

        with usage_context.step("understand"):
            und_task = asyncio.create_task(v2.understand(question, neo4j_client, history=history))
        firewall_task = asyncio.create_task(_run_firewall(question))

        t0 = time.monotonic()
        und = await und_task
        v2_info["understand_ms"] = int((time.monotonic() - t0) * 1000)
        step1_snapshot = {
            "surface": und.get("surface", []),
            "deep": und.get("deep", []),
            "reasoning": und.get("intent", ""),
        }
        v2_info["understanding"] = {k: und.get(k) for k in (
            "standalone_question", "intent", "shape", "surface", "ministry_terms",
            "deep", "queries", "key_points", "failed")}
        step1_cost = float(und.get("cost_usd", 0) or 0)
        total_cost += step1_cost
        concepts = und.get("concepts", [])
        greek_terms_context = und.get("greek_terms_context", "")
        key_verses_context = und.get("key_verses_context", "")
        graph_context = und.get("graph_context", "")
        rewritten_query = und.get("rewritten_query") or question

        v2_params = {
            "bm25_top_k": _bm25_top_k,
            "dense_top_k": _dense_top_k,
        }
        t0 = time.monotonic()
        try:
            candidates, route_stats = await v2.retrieve(und, es_client, v2_params)
        except Exception as e:
            logger.error("[QA-v2] 检索失败: %s", e)
            candidates, route_stats = [], []
        v2_info["retrieve_ms"] = int((time.monotonic() - t0) * 1000)
        v2_info["routes"] = route_stats
        v2_info["candidates"] = len(candidates)

        t0 = time.monotonic()
        with usage_context.step("passage_judge"):
            jr = await v2.judge(und, candidates)
        step3_cost = float(jr.get("cost_usd", 0) or 0)
        kept = list(jr["keep"])
        verdict = jr["verdict"]
        missing = jr.get("missing", "")
        v2_info["judge"] = {
            "keep_idx": jr.get("keep_idx", []), "verdict": verdict,
            "covered": jr.get("covered", []), "missing": missing, "failed": jr.get("failed", False),
        }
        v2_info["retried"] = False
        seen_ids = {p.get("chunk_id") for p in candidates}

        # v2.3 按判断要点补缺：没覆盖的要点逐点再找一次
        gap_points = v2.uncovered_points(und, jr)
        if gap_points:
            try:
                gap, gap_stats = await v2.retrieve_gaps(und, gap_points, es_client, seen_ids)
            except Exception as e:
                logger.error("[QA-v2] 补缺检索失败: %s", e)
                gap, gap_stats = [], []
            seen_ids |= {p.get("chunk_id") for p in gap}
            v2_info["gap"] = {"points": gap_points, "routes": gap_stats, "candidates": len(gap)}
            if gap:
                und_gap = dict(und)
                und_gap["key_points"] = gap_points
                with usage_context.step("passage_judge"):
                    jg = await v2.judge(und_gap, gap)
                step3_cost += float(jg.get("cost_usd", 0) or 0)
                kept += jg["keep"]
                v2_info["gap"].update({"keep_idx": jg.get("keep_idx", []), "verdict": jg["verdict"],
                                       "missing": jg.get("missing", ""), "failed": jg.get("failed", False)})
                if jg["keep"]:
                    if jg["verdict"] == "够" and len(kept) >= 2:
                        verdict, missing = "够", ""
                    elif len(kept) >= 2:
                        verdict = "部分够"
                        missing = jg.get("missing", "") or missing

        if len(kept) < 2:
            # 放宽重试一次
            v2_info["retried"] = True
            try:
                more, more_stats = await v2.retrieve_retry(und, question, es_client, seen_ids)
            except Exception as e:
                logger.error("[QA-v2] 重试检索失败: %s", e)
                more, more_stats = [], []
            v2_info["retry_routes"] = more_stats
            v2_info["retry_candidates"] = len(more)
            if more:
                with usage_context.step("passage_judge"):
                    jr2 = await v2.judge(und, more)
                step3_cost += float(jr2.get("cost_usd", 0) or 0)
                kept += jr2["keep"]
                v2_info["retry_judge"] = {
                    "keep_idx": jr2.get("keep_idx", []), "verdict": jr2["verdict"],
                    "missing": jr2.get("missing", ""), "failed": jr2.get("failed", False),
                }
                if jr2["verdict"] in ("够", "部分够") and len(kept) >= 2:
                    verdict = jr2["verdict"]
                    missing = jr2.get("missing", "")
        if kept and verdict == "不够":
            # 只有一两段能用：按「部分够」如实回答，不再一律「未找到」
            verdict = "部分够"
            missing = missing or "相关材料很少"
        v2_info["judge_ms"] = int((time.monotonic() - t0) * 1000)
        v2_info["verdict"] = verdict if kept else "不够"
        v2_info["kept"] = len(kept)
        gen_max = v2.PRACTICE_GEN_MAX if und.get("shape") == "practice" else v2.GEN_MAX_PASSAGES
        kept, n_dup = v2._dedupe_near(kept)
        if n_dup:
            v2_info["dedup_kept"] = n_dup
            v2_info["kept"] = len(kept)
        passages = kept[:gen_max]
        if passages:
            t0 = time.monotonic()
            passages, nb_stats = await v2.expand_neighbors(passages, es_client)
            nb_stats["ms"] = int((time.monotonic() - t0) * 1000)
            v2_info["neighbors"] = nb_stats
        relevant = bool(passages)
    else:
        relevant = True
        step3_cost = 0.0
        step1_cost = 0.0
        logger.info("[QA] 定向查询，跳过问题理解与把关")
    total_cost += step3_cost

    if not relevant:
        if firewall_task is not None:
            firewall_task.cancel()
            try:
                await firewall_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        elapsed = int((time.monotonic() - start) * 1000)
        from back_qa.qa.prompts import NOT_FOUND_ANSWER

        und_q = [q.get("q") for q in (v2_info.get("understanding") or {}).get("queries") or [] if q.get("q")]
        nf_answer = NOT_FOUND_ANSWER
        if und_q:
            nf_answer += "\n\n已从这些方面查找：" + "；".join(und_q) + "。"
        _write_monitor(redis_client, _oa_monitor_fields({
            "request_id": request_id,
            "question": question,
            "cache_hit": False,
            "found": False,
            "step_fail_stage": "judge",
            "v": "2.0",
            "shape": (v2_info.get("understanding") or {}).get("shape"),
            "candidates": v2_info.get("candidates"),
            "retried": v2_info.get("retried"),
            "total_elapsed_ms": elapsed,
            "total_cost_usd": round(total_cost, 4),
        }, oa_monitor))
        result = {
            "request_id": request_id,
            "answer": nf_answer,
            "sources": [],
            "concepts": concepts,
            "found": False,
            "cache_hit": False,
            "total_elapsed_ms": elapsed,
            "total_cost_usd": round(total_cost, 4),
        }
        if debug:
            result["debug"] = {
                "targeted": precheck_targeted,
                "surface": (step1_snapshot or {}).get("surface", []) if not is_targeted else [],
                "deep": (step1_snapshot or {}).get("deep", []) if not is_targeted else [],
                "reasoning": (step1_snapshot or {}).get("reasoning", "") if not is_targeted else "",
                "rewritten_query": rewritten_query,
                "firewall": None,
                "step4_prompt": "",
                "retrieved_chunks": [p.get("chunk_id", "") for p in (passages or [])],
                "v2": v2_info,
                "cost_breakdown": {
                    "step0_haiku": 0.0,
                    "step1_opus": round(step1_cost, 6),
                    "step3_haiku": round(step3_cost, 6),
                    "step4_sonnet": 0.0,
                    "total": round(total_cost, 6),
                },
            }
        if not debug:
            _write_cache(redis_client, cache_key, result, ttl=NOT_FOUND_CACHE_TTL)
        return result, None

    firewall_doc = None
    if not is_targeted and firewall_task is not None:
        firewall_doc = await firewall_task

    understanding_block = ""
    extra_rules = ""
    v2_gen: dict | None = None
    if not is_targeted:
        from back_qa.qa.prompts import (
            STEP4_UNDERSTANDING_BLOCK, STEP4_COVERAGE_PARTIAL, STEP4_COVERAGE_FULL, STEP4_EXTRA_RULES,
            STEP4_PRACTICE_GUIDE,
        )
        verdict = v2_info.get("verdict")
        cov = (STEP4_COVERAGE_PARTIAL.format(missing=missing or "部分方面")
               if verdict == "部分够" else STEP4_COVERAGE_FULL)
        if (v2_info.get("understanding") or {}).get("shape") == "practice":
            cov = (cov + "\n" + STEP4_PRACTICE_GUIDE).strip()
        intent = (v2_info.get("understanding") or {}).get("intent") or question
        understanding_block = STEP4_UNDERSTANDING_BLOCK.format(intent=intent, coverage_note=cov)
        extra_rules = STEP4_EXTRA_RULES
        v2_gen = {
            "intent": intent,
            "shape": (v2_info.get("understanding") or {}).get("shape") or "question",
            "coverage_note": (STEP4_COVERAGE_PARTIAL.format(missing=missing or "部分方面")
                              if verdict == "部分够" else ""),
        }

    history_context = _build_history_context(history)
    ctx = {
        "start": start,
        "question": question,
        "rewritten_query": rewritten_query,
        "passages": passages,
        "greek_terms_context": greek_terms_context,
        "key_verses_context": key_verses_context,
        "graph_context": graph_context,
        "firewall_doc": firewall_doc,
        "history_context": history_context,
        "concepts": concepts,
        "total_cost": total_cost,
        "step1_cost": step1_cost,
        "step3_cost": step3_cost,
        "step0_cost": 0.0,
        "cache_key": cache_key,
        "redis_client": redis_client,
        "request_id": request_id,
        "precheck_targeted": precheck_targeted,
        "is_targeted": is_targeted,
        "step1_snapshot": step1_snapshot,
        "debug": debug,
        "debug_params": debug_params,
        "understanding_block": understanding_block,
        "extra_rules": extra_rules,
        "v2": v2_info,
        "v2_gen": v2_gen,
    }
    return None, ctx


async def _iter_step4_stream_tokens(prompt: str, extra_kwargs: dict | None = None) -> AsyncGenerator[tuple[str, Any], None]:
    """
    使用 AsyncAnthropic messages.stream，产出 ("token", text) 与末尾 ("usage", usage|None)。
    """
    client = _get_async_claude_client()
    system = "你是一位职事信息问答助手，严格基于所提供的段落作答。回答要有清晰的主线，用原文支撑论述，不编造，不拼凑。"
    kwargs: dict[str, Any] = dict(
        model=STEP4_MODEL,
        max_tokens=STEP4_MAX_TOKENS,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    kwargs.update(extra_kwargs if extra_kwargs is not None else _step4_extra_kwargs())
    stream = None
    call = usage_context.begin_call("claude", STEP4_MODEL, "answer")
    try:
        async with client.messages.stream(**kwargs) as stream:
            async for text in stream.text_stream:
                if text:
                    call.add_output(text)
                    yield ("token", text)
            try:
                fm = await stream.get_final_message()
                usage = getattr(fm, "usage", None)
                call.done(usage, model=getattr(fm, "model", None))
            except Exception:
                usage = None
            yield ("usage", usage)
    except Exception as e:
        logger.error("[QA] Step4 stream 失败: %s", e)
        call.interrupted(stream)
        yield ("error", str(e))
    finally:
        call.interrupted(stream)  # 用户中途断开；正常结束时已记录，不起作用


STEP4_SYSTEM = "你是一位职事信息问答助手，严格基于所提供的段落作答。回答要有清晰的主线，用原文支撑论述，不编造，不拼凑。"


def _firewall_instruction(firewall_doc: dict | None) -> str:
    if not firewall_doc:
        return ""
    from back_qa.qa.prompts import FIREWALL_INSTRUCTION

    return FIREWALL_INSTRUCTION.format(
        fw_title=firewall_doc.get("title", ""),
        fw_note=firewall_doc.get("note", ""),
        fw_full_text=firewall_doc.get("full_text", ""),
    )


async def _v2_prepare_write(ctx: dict) -> dict:
    """
    v2.3 生成准备：先排提纲（一次调用），再组写作 prompt。
    返回 {"prompt", "kwargs", "plan", "plan_cost", "plan_ms"}；提纲失败时 plan=None，照样能写。
    """
    from back_qa.qa import answer_v2

    gen = ctx.get("v2_gen") or {}
    passages = ctx["passages"]
    plan, plan_cost, plan_ms = None, 0.0, 0
    if answer_v2.PLAN_ON and passages:
        t0 = time.monotonic()
        with usage_context.step("plan"):
            plan, plan_cost, _raw = await answer_v2.make_plan(
                ctx["question"], gen.get("intent", ""), gen.get("shape", ""), gen.get("coverage_note", ""),
                passages, history_context=ctx.get("history_context", ""),
            )
        plan_ms = int((time.monotonic() - t0) * 1000)
    prompt = answer_v2.build_write_prompt(
        ctx["question"], gen.get("intent", ""), gen.get("coverage_note", ""), passages, plan,
        greek_context=ctx.get("greek_terms_context", ""),
        verse_context=ctx.get("key_verses_context", ""),
        graph_context=ctx.get("graph_context", ""),
        firewall_instruction=_firewall_instruction(ctx.get("firewall_doc")),
        history_context=ctx.get("history_context", ""),
        shape=gen.get("shape", ""),
    )
    v2 = ctx.setdefault("v2", {})
    v2["plan"] = answer_v2.plan_summary(plan)
    v2["plan_ms"] = plan_ms
    v2["gen_mode"] = "提纲→写作" if plan else "一次写成"
    return {"prompt": prompt, "kwargs": answer_v2.write_kwargs(bool(plan)), "plan": plan,
            "plan_cost": plan_cost, "plan_ms": plan_ms}


def _finish_v2_info(ctx: dict, answer: str, passages: list[dict]) -> dict:
    """生成之后：做引文核对（只记录，不改答案），返回本次 v2 记录。"""
    info = dict(ctx.get("v2") or {})
    if ctx.get("is_targeted"):
        info["path"] = "targeted"
        return info
    try:
        from back_qa.qa.pipeline_v2 import check_quotes

        info["quote_check"] = check_quotes(answer, passages)
    except Exception as e:
        logger.warning("[QA-v2] 引文核对失败: %s", e)
    return info


def _monitor_record(request_id: str, question: str, elapsed: int, total_cost: float, v2_info: dict) -> dict:
    """监控记录：沿用 3.0 字段，另加 v2 的几个关键数。"""
    und = v2_info.get("understanding") or {}
    qc = v2_info.get("quote_check") or {}
    return {
        "request_id": request_id,
        "question": question,
        "cache_hit": False,
        "found": True,
        "total_elapsed_ms": elapsed,
        "total_cost_usd": round(total_cost, 4),
        "v": "2.3",
        "path": v2_info.get("path", "general"),
        "shape": und.get("shape"),
        "candidates": v2_info.get("candidates"),
        "kept": v2_info.get("kept"),
        "verdict": v2_info.get("verdict"),
        "retried": v2_info.get("retried"),
        "quotes_total": qc.get("total"),
        "quotes_unverified": qc.get("n_unverified"),
        "gap": bool(v2_info.get("gap")),
        "plan": bool(v2_info.get("plan")),
        "quotes_fixed": (v2_info.get("citations") or {}).get("fixed"),
        "quotes_dropped": (v2_info.get("citations") or {}).get("unmatched"),
    }


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

async def run_pipeline(
    question: str,
    skip_cache: bool,
    request_id: str,
    app,
    debug: bool = False,
    debug_params: dict | None = None,
    history: list[dict] | None = None,
) -> dict:
    """四步流水线主入口。"""
    history = history or []

    early, ctx = await _run_pipeline_until_step4(
        question, skip_cache, request_id, app, history, debug, debug_params
    )
    info = _oa_info(early if early is not None else ctx)
    result = await _run_pipeline_rest(early, ctx, request_id, debug)
    if info is None:
        return result

    # 混合问题：纲目 + 分隔段 + 剩余问题的答案；其余字段取剩余问题的
    combined = {k: v for k, v in result.items() if k not in _OA_KEYS}
    combined["answer"] = _oa_combine(info, result.get("answer", ""))
    combined["intent"] = OA_INTENT_MIXED
    combined["found"] = True  # 纲目已找到；剩余问题即使「未找到」，也不能让前端把整段显示成未找到
    combined["oa_titles"] = info["oa_titles"]
    combined["total_cost_usd"] = round(
        float(result.get("total_cost_usd") or 0) + float(info["oa_cost"] or 0), 4
    )
    return combined


async def _run_pipeline_rest(
    early: dict | None,
    ctx: dict | None,
    request_id: str,
    debug: bool,
) -> dict:
    """run_pipeline 在 _run_pipeline_until_step4 之后的部分（提前返回 / 经文 / Step4）。"""
    if early is not None:
        return early
    assert ctx is not None
    if ctx.get("intent") == "bible":
        from back_qa.qa.bible_service import run_bible_pipeline

        verse_obj = _resolve_bible_verse_for_pipeline(ctx)
        if verse_obj is None:
            return {"error": f"找不到经文：{ctx}"}
        # 非流式：收集完整答案
        full_answer = ""
        bibliography: list[str] = []
        async for ev in run_bible_pipeline(verse_obj, ctx["question"], ctx.get("history", [])):
            if ev.get("event") == "token":
                full_answer += str(ev.get("data", ""))
            elif ev.get("event") == "done":
                data = ev.get("data") or {}
                if isinstance(data, dict):
                    bibliography = list(data.get("bibliography", []) or [])

        if ctx.get("oa_monitor"):
            # 经文路径原本不写监控；混合问题时补一条，便于统计「生机关联的进展」次数
            _write_monitor(get_redis_client(), _oa_monitor_fields({
                "request_id": request_id,
                "question": ctx["question"],
                "cache_hit": False,
                "found": True,
                "total_elapsed_ms": 0,
                "total_cost_usd": 0.0,
            }, ctx["oa_monitor"]))

        return {
            "request_id": request_id,
            "answer": full_answer,
            "sources": bibliography,
            "concepts": [],
            "found": True,
            "cache_hit": False,
            "total_elapsed_ms": 0,
            "total_cost_usd": 0.0,
            "bibliography": bibliography,
            "verse": verse_obj,
            "intent": "bible",
        }

    start = ctx["start"]
    total_cost = float(ctx["total_cost"])
    question = ctx["question"]
    passages = ctx["passages"]
    greek_terms_context = ctx["greek_terms_context"]
    key_verses_context = ctx["key_verses_context"]
    graph_context = ctx.get("graph_context", "")
    firewall_doc = ctx["firewall_doc"]
    history_context = ctx["history_context"]
    concepts = ctx["concepts"]
    cache_key = ctx["cache_key"]
    redis_client = ctx["redis_client"]
    precheck_targeted = ctx["precheck_targeted"]
    is_targeted = ctx["is_targeted"]
    step1_snapshot = ctx["step1_snapshot"]
    rewritten_query = ctx.get("rewritten_query", question)

    step4_cost = 0.0
    global _last_step4_prompt
    try:
        if ctx.get("v2_gen"):
            from back_qa.qa import answer_v2

            prep = await _v2_prepare_write(ctx)
            _last_step4_prompt = prep["prompt"]
            with usage_context.step("answer"):
                raw, usage = await _call_llm(
                    prep["prompt"], STEP4_MODEL, max_tokens=STEP4_MAX_TOKENS,
                    extra_kwargs=prep["kwargs"], system=STEP4_SYSTEM,
                )
            answer, sources, cstats = answer_v2.rewrite_full(raw, passages)
            ctx["v2"]["citations"] = cstats
            step4_cost = _calc_cost(STEP4_MODEL, usage) + float(prep["plan_cost"])
        else:
            answer, sources, step4_cost = await _step4(
                question,
                passages,
                greek_terms_context,
                key_verses_context,
                firewall_doc,
                history_context=history_context,
                graph_context=graph_context,
                understanding_block=ctx.get("understanding_block", ""),
                extra_rules=ctx.get("extra_rules", ""),
            )
        total_cost += step4_cost
    except Exception as e:
        logger.error("[QA] Step4 生成失败: %s", e)
        answer = "答案生成失败，请稍后重试。"
        sources = []

    elapsed = int((time.monotonic() - start) * 1000)
    v2_info = _finish_v2_info(ctx, answer, passages)

    result = {
        "request_id": request_id,
        "answer": answer,
        "sources": sources,
        "concepts": concepts,
        "found": True,
        "cache_hit": False,
        "total_elapsed_ms": elapsed,
        "total_cost_usd": round(total_cost, 4),
        "passages": passages,
    }

    if debug:
        result["debug"] = {
            "targeted": precheck_targeted,
            "surface": (step1_snapshot or {}).get("surface", []) if not is_targeted else [],
            "deep": (step1_snapshot or {}).get("deep", []) if not is_targeted else [],
            "reasoning": (step1_snapshot or {}).get("reasoning", "") if not is_targeted else "",
            "rewritten_query": rewritten_query,
            "firewall": firewall_doc,
            "step4_prompt": _last_step4_prompt,
            "retrieved_chunks": [p.get("chunk_id", "") for p in (passages or [])],
            "v2": v2_info,
            "cost_breakdown": {
                "step0_haiku": round(float(ctx.get("step0_cost", 0)), 6),
                "step1_opus": round(float(ctx.get("step1_cost", 0)), 6),
                "step3_haiku": round(float(ctx.get("step3_cost", 0)), 6),
                "step4_sonnet": round(step4_cost, 6),
                "total": round(total_cost, 6),
            },
        }

    if not debug:
        _write_cache(redis_client, cache_key, result)
    _write_monitor(redis_client, _oa_monitor_fields(
        _monitor_record(request_id, question, elapsed, total_cost, v2_info), ctx.get("oa_monitor")))

    return result


async def translate_answer(
    text: str,
    sources: list[str],
    target_lang: str,
    question: str = "",
    cache_key: str = "",
    before_paid: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """按需翻译已生成的简体答案（供 /api/qa/translate 兜底接口使用）。

    - zh_tw：OpenCC + 术语表；命中 `{cache_key}:zh_tw` 则直返
    - en：正文 Gemini 翻译；书目从 Redis zh 缓存 passages 匹配 source_en；命中 `{cache_key}:en` 则直返

    before_paid：真正要调用 Gemini 前执行一次（问答站用来检查并扣次数，超限时抛异常）；繁体、缓存命中不会执行。

    返回 {"answer": str, "sources": list[str]}。任何环节失败抛异常由路由层转 500。
    """
    text = text or ""
    sources = list(sources or [])
    target_lang = (target_lang or "").strip().lower()
    if target_lang not in ("zh_tw", "en"):
        raise ValueError(f"unsupported target_lang: {target_lang}")

    if target_lang == "zh_tw":
        from back_qa.qa.dependencies import get_redis_client
        from back_qa.qa.translation_service import to_traditional

        redis_client = get_redis_client()
        zh_tw_cache_key = f"{cache_key}:zh_tw" if cache_key else None
        if zh_tw_cache_key:
            cached_tw = _read_cache(redis_client, zh_tw_cache_key)
            if cached_tw:
                logger.info("[QA] /translate zh_tw 缓存命中")
                return cached_tw

        # 剥离 【引用书目】 及之后的书目块，仅转换正文；书目走 translated_sources 单独转换，
        # 避免前端 renderAnswer 因 marker 被一起繁化而切分失败导致重复渲染。
        body_text = text or ""
        if "【引用书目】" in body_text:
            body_text = body_text.split("【引用书目】", 1)[0].rstrip()
        translated_answer = await asyncio.to_thread(to_traditional, body_text)
        translated_sources = await asyncio.to_thread(
            lambda src: [to_traditional(s) for s in src],
            sources,
        )
        result = {"answer": translated_answer, "sources": translated_sources}
        logger.info("[QA] /translate zh_tw 完成 chars=%d sources=%d",
                    len(translated_answer), len(translated_sources))
        if zh_tw_cache_key:
            _write_cache(redis_client, zh_tw_cache_key, result)
        return result

    # ---- target_lang == "en" ----
    from back_qa.qa.dependencies import get_redis_client
    from back_qa.qa.translation_service import _gemini_translate, mask_en_citations_for_translation

    redis_client = get_redis_client()
    en_cache_key = f"{cache_key}:en" if cache_key else None
    if en_cache_key:
        cached_en = _read_cache(redis_client, en_cache_key)
        if cached_en:
            logger.info("[QA] /translate en 缓存命中")
            usage_context.mark_cache_hit()
            return cached_en

    body = text or ""
    if "【引用书目】" in body:
        body = body.split("【引用书目】", 1)[0].rstrip()
    if "[References]" in body:
        body = body.split("[References]", 1)[0].rstrip()
    body = body.strip()

    passages_data: list[dict] = []
    if cache_key:
        cached = _read_cache(redis_client, cache_key)
        if cached and isinstance(cached, dict):
            passages_data = cached.get("passages") or []

    en_sources = _match_sources_to_english(sources, passages_data)

    body_for_translation = body
    body_masked, placeholders = mask_en_citations_for_translation(body_for_translation)

    translated_body = ""
    if body_masked.strip():
        if before_paid is not None:
            before_paid()
        try:
            translated_body = await asyncio.to_thread(_gemini_translate, body_masked)
        except Exception as e:
            logger.warning("[QA] /translate en 正文翻译失败: %s", e)
            translated_body = body_for_translation

    # 还原占位符
    for ph, num in placeholders.items():
        translated_body = translated_body.replace(ph, num)

    if en_sources:
        translated_answer = translated_body + "\n\n[References]\n" + "\n".join(en_sources)
    else:
        translated_answer = translated_body

    result = {"answer": translated_answer, "sources": en_sources}
    logger.info("[QA] /translate en 完成 body_chars=%d sources=%d", len(translated_body), len(en_sources))
    if en_cache_key:
        _write_cache(redis_client, en_cache_key, result)
    return result


async def stream_query(
    question: str,
    skip_cache: bool,
    request_id: str,
    app: Any,
    history: list[dict] | None = None,
    debug: bool = False,
    debug_params: dict | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """
    流式问答：Steps 0-3 与 run_pipeline 相同；Step4 使用 Claude stream。
    yield: step / token / done / error

    done 与写入缓存的 total_elapsed_ms 表示首 token 前耗时（TTFT），与前端首包展示口径一致；
    若全程未产出 token 则回退为端到端耗时。
    """
    history = history or []

    early, ctx = await _run_pipeline_until_step4(
        question, skip_cache, request_id, app, history, debug, debug_params
    )
    stream_cache_key = _make_cache_key(question, history)
    # 混合问题（生机关联的进展 + 剩余问题）：先推纲目，再推剩余问题的事件，done 中拼接
    oa = _oa_info(early if early is not None else ctx)
    if oa is not None:
        yield {
            "type": "organic_advance",
            "text": oa["oa_prefix"] + oa["oa_sep"],
            "titles": oa["oa_titles"],
        }

    def _oa_done(done: dict) -> dict:
        """混合问题时改写最后的 done：answer 拼接纲目、费用相加、intent。
        cache_key 用原问题的键（前端据此缓存繁体/英文译文，避免与单问剩余问题的译文串用）。"""
        if oa is None:
            return done
        done["answer"] = _oa_combine(oa, done.get("answer", ""))
        done["cost"] = round(float(done.get("cost") or 0) + float(oa["oa_cost"] or 0), 6)
        done["intent"] = OA_INTENT_MIXED
        done["oa_titles"] = oa["oa_titles"]
        done["found"] = True  # 纲目已找到；剩余问题即使「未找到」，也不能让前端把整段显示成未找到
        done["cache_key"] = stream_cache_key
        return done

    if early is not None:
        done = {
            "type": "done",
            "answer": early.get("answer", ""),
            "sources": early.get("sources", []),
            "found": bool(early.get("found", False)),
            "cache_hit": bool(early.get("cache_hit", False)),
            "concepts": early.get("concepts", []),
            "elapsed_ms": int(early.get("total_elapsed_ms", 0)),
            "cost": float(early.get("total_cost_usd", 0.0)),
            "request_id": early.get("request_id", request_id),
            "cache_key": stream_cache_key,
        }
        if early.get("intent") == OA_INTENT:
            done["intent"] = OA_INTENT
            done["oa_titles"] = early.get("oa_titles", [])
        yield _oa_done(done)
        return

    if ctx and ctx.get("intent") == "bible":
        _, run_bible_pipeline = _get_bible_pipeline_funcs()
        bible_start = time.time()
        redis_client = get_redis_client()

        verse_obj = _resolve_bible_verse_for_pipeline(ctx)
        sse_payload = _bible_verse_sse_data(ctx)
        if verse_obj is None or sse_payload is None:
            yield {"type": "error", "text": f"找不到经文：{ctx}"}
            return
        # 推送 verse_data（单节对象 或 {{verses, query_type}}）
        yield {"type": "verse_data", "data": sse_payload}
        total_cost = float(ctx.get("total_cost", 0))  # Step0 Haiku 成本
        # 经文缓存按本次实际查考的问题写入（混合问题时为剩余问题，与原问题不同）
        bible_cache_key = _make_cache_key(ctx["question"], history)
        bible_text = ""  # 仅混合问题时用于 done 拼接
        # 推送职事信息流
        async for ev in run_bible_pipeline(verse_obj, ctx["question"], ctx.get("history", [])):
            event_type = ev.get("event")
            if event_type == "token":
                if oa is not None:
                    bible_text += str(ev.get("data", ""))
                yield {"type": "token", "text": ev.get("data", "")}
            elif event_type == "done":
                done_data = ev.get("data", {})
                passages_for_cache = done_data.get("passages", []) or []
                if passages_for_cache:
                    bible_cache_doc = {
                        "request_id": ctx.get("request_id", request_id),
                        "answer": "",
                        "sources": done_data.get("bibliography", []),
                        "concepts": [],
                        "found": True,
                        "cache_hit": False,
                        "total_elapsed_ms": 0,
                        "total_cost_usd": 0.0,
                        "passages": passages_for_cache,
                    }
                    _write_cache(redis_client, bible_cache_key, bible_cache_doc)
                pipeline_cost = done_data.get("cost", 0) or 0
                total_cost += pipeline_cost
                elapsed_ms = int((time.time() - bible_start) * 1000)
                if ctx.get("oa_monitor"):
                    # 经文路径原本不写监控；混合问题时补一条，便于统计「生机关联的进展」次数
                    _write_monitor(redis_client, _oa_monitor_fields({
                        "request_id": request_id,
                        "question": ctx["question"],
                        "cache_hit": False,
                        "found": True,
                        "total_elapsed_ms": elapsed_ms,
                        "total_cost_usd": round(total_cost, 4),
                    }, ctx["oa_monitor"]))
                done = {
                    "type": "done",
                    "answer": "",
                    "sources": done_data.get("bibliography", []),
                    "found": True,
                    "concepts": [],
                    "cache_hit": False,
                    "cache_key": stream_cache_key,
                    "request_id": ctx.get("request_id", ""),
                    "elapsed_ms": elapsed_ms,
                    "cost": round(total_cost, 6),
                }
                if oa is not None:
                    done["answer"] = bible_text
                yield _oa_done(done)
            elif event_type == "error":
                yield {"type": "error", "text": ev.get("data", "经文问答出错")}
        return

    assert ctx is not None

    start = ctx["start"]
    total_cost = float(ctx["total_cost"])
    q = ctx["question"]
    passages = ctx["passages"]
    greek_terms_context = ctx["greek_terms_context"]
    key_verses_context = ctx["key_verses_context"]
    graph_context = ctx.get("graph_context", "")
    firewall_doc = ctx["firewall_doc"]
    history_context = ctx["history_context"]
    concepts = ctx["concepts"]
    cache_key = ctx["cache_key"]
    redis_client = ctx["redis_client"]
    precheck_targeted = ctx["precheck_targeted"]
    is_targeted = ctx["is_targeted"]
    step1_snapshot = ctx["step1_snapshot"]
    rewritten_query = ctx.get("rewritten_query", q)

    yield {
        "type": "step",
        "stage": "step1",
        "data": {
            "skipped": is_targeted,
            "concept_count": len(concepts) if concepts else 0,
        },
    }
    yield {
        "type": "step",
        "stage": "step2",
        "data": {"passage_count": len(passages), "targeted": is_targeted},
    }
    _v2 = ctx.get("v2") or {}
    yield {"type": "step", "stage": "step3", "data": {
        "relevant": True,
        "verdict": _v2.get("verdict"),
        "kept": _v2.get("kept"),
        "retried": _v2.get("retried"),
    }}

    global _last_step4_prompt
    rewriter = None
    plan_cost = 0.0
    write_kwargs = None
    if ctx.get("v2_gen"):
        from back_qa.qa import answer_v2

        prep = await _v2_prepare_write(ctx)
        prompt = prep["prompt"]
        write_kwargs = prep["kwargs"]
        plan_cost = float(prep["plan_cost"])
        rewriter = answer_v2.CitationRewriter(passages)
        yield {"type": "step", "stage": "plan", "data": {
            "ok": bool(prep["plan"]), "ms": prep["plan_ms"],
            "sections": len((prep["plan"] or {}).get("sections") or []),
        }}
    else:
        prompt = _step4_build_prompt(
            q,
            passages,
            greek_terms_context,
            key_verses_context,
            firewall_doc,
            history_context=history_context,
            graph_context=graph_context,
            understanding_block=ctx.get("understanding_block", ""),
            extra_rules=ctx.get("extra_rules", ""),
        )
    _last_step4_prompt = prompt

    full_text = ""
    step4_usage = None
    # 与前端一致：耗时为「首 token 发出前」的毫秒数（从流水线 start 到第一次 yield token）
    ttft_ms: int | None = None
    async for item in _iter_step4_stream_tokens(prompt, write_kwargs):
        if isinstance(item, tuple) and len(item) == 2 and item[0] == "error":
            yield {"type": "error", "message": str(item[1])}
            return
        kind, payload = item
        if kind == "token":
            text_out = rewriter.feed(payload) if rewriter is not None else payload
            if not text_out:
                continue
            if ttft_ms is None:
                ttft_ms = int((time.monotonic() - start) * 1000)
            full_text += text_out
            yield {"type": "token", "text": text_out}
        elif kind == "usage":
            step4_usage = payload

    if rewriter is not None:
        tail = rewriter.finish()
        body = (full_text + tail).rstrip()
        bib = rewriter.bibliography()
        bib_text = ("\n\n【引用书目】\n" + "\n".join(bib)) if bib else ""
        # 已发出的正文末尾可能有换行，补发时只补差额
        emit = tail.rstrip() if tail.strip() else ""
        if bib_text:
            emit += bib_text
        if emit:
            if ttft_ms is None:
                ttft_ms = int((time.monotonic() - start) * 1000)
            yield {"type": "token", "text": emit}
        full_text = body + bib_text
        ctx.setdefault("v2", {})["citations"] = rewriter.stats

    step4_cost = _calc_cost(STEP4_MODEL, step4_usage) + plan_cost
    total_cost += step4_cost
    sources = rewriter.bibliography() if rewriter is not None else _extract_step4_sources(full_text)
    answer = full_text.strip()
    if not answer:
        answer = "答案生成失败，请稍后重试。"
        sources = []

    elapsed = ttft_ms if ttft_ms is not None else int((time.monotonic() - start) * 1000)
    v2_info = _finish_v2_info(ctx, answer, passages)

    result = {
        "request_id": request_id,
        "answer": answer,
        "sources": sources,
        "concepts": concepts,
        "found": True,
        "cache_hit": False,
        "total_elapsed_ms": elapsed,
        "total_cost_usd": round(total_cost, 4),
        "passages": passages,
    }
    if debug:
        result["debug"] = {
            "targeted": precheck_targeted,
            "surface": (step1_snapshot or {}).get("surface", []) if not is_targeted else [],
            "deep": (step1_snapshot or {}).get("deep", []) if not is_targeted else [],
            "reasoning": (step1_snapshot or {}).get("reasoning", "") if not is_targeted else "",
            "rewritten_query": rewritten_query,
            "firewall": firewall_doc,
            "step4_prompt": _last_step4_prompt,
            "retrieved_chunks": [p.get("chunk_id", "") for p in (passages or [])],
            "v2": v2_info,
        }

    if not debug:
        _write_cache(redis_client, cache_key, result)
    _write_monitor(redis_client, _oa_monitor_fields(
        _monitor_record(request_id, q, elapsed, total_cost, v2_info), ctx.get("oa_monitor")))

    yield _oa_done({
        "type": "done",
        "answer": answer,
        "sources": sources,
        "found": True,
        "cache_hit": False,
        "concepts": concepts,
        "elapsed_ms": elapsed,
        "cost": round(total_cost, 4),
        "request_id": request_id,
        "cache_key": cache_key,
    })
