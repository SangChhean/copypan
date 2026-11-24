# -*- coding: utf-8 -*-
"""话题注解：map_note 篇题匹配 → 整篇纲目（不调模型、不用向量）。

数据源：本地 map_note_json（一篇一文件，含 b_read）；启动预建读文件。
匹配：四档相关度；同 base（去「第N篇」与末尾（一）（二））跨系列归组；
组内按系列号/分篇/篇号；按组累加（max_exact≤0 不设上限；>0 时不拆组，第 1 组整组保留）；皆无 tip_only。
ES qa4_map_note 仅供通用检索，本路径不依赖。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from retrieval.config import actual_index, params, retrieval_cfg
from retrieval.life_html import escape_text, outline_level
from scripture.ref_enhance import traditional_to_simplified

logger = logging.getLogger("qa4.retrieval")

_SOURCE_FIELDS = [
    "chunk_id",
    "book_title",
    "message_title",
    "message_number",
    "text",
    "source_zh",
]

_MSG_PREFIX_RE = re.compile(r"^第[一二三四五六七八九十百千〇零〇\d]+篇[　\s]*")
_MSG_NUM_RE = re.compile(r"^第(?P<num>[一二三四五六七八九十百千〇零〇\d]+)篇")
_PART_SUFFIX_RE = re.compile(r"[（(][一二三四五六七八九十百千〇零〇\d]+[)）]\s*$")
_CN_DIGITS = {
    "〇": 0,
    "零": 0,
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}
_PUNCT_RE = re.compile(
    r"[\s\u3000，。、；：！？「」『』（）\(\)\[\]【】《》〈〉·\-—_,:;!?\.'\"…／/]+"
)
_HEADER_LINE_RE = re.compile(r"^圣经真理题库")
_CHUNK_ID_RE = re.compile(
    r"^(?P<doc>.+?)_c(?P<n>\d+)(?:_p(?P<p>\d+))?$",
)
_EN_FALLBACK_NOTE = "（English 暂无，显示中文）"
_EN_FALLBACK_NOTE_HTML = (
    f'<div class="reading-en-fallback-note">{_EN_FALLBACK_NOTE}</div>'
)


class AssembleError(ValueError):
    """拼回段落数与篇记录不一致。"""


def topic_notes_params(cfg: Optional[dict] = None) -> dict[str, Any]:
    p = params(cfg)
    raw = dict(p.get("topic_notes") or {})
    # max_exact：≤0 不设上限；>0 为按组累加上限。near_k 保留兼容，不再用于近邻 tip
    return {
        "max_exact": int(raw.get("max_exact", 0)),
        "near_k": int(raw.get("near_k", 5)),
        "scroll_size": int(raw.get("scroll_size", 1000)),
    }


def _cn_num_to_int(s: str) -> int:
    """简易中文/阿拉伯数字 → int（十/十一/二十/二十一/百 内常见写法）。"""
    s = (s or "").strip()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if s.startswith("十"):
        return 10 + _CN_DIGITS.get(s[1:], 0)
    if "百" in s:
        a, _, b = s.partition("百")
        left = _CN_DIGITS.get(a, 1) if a else 1
        return left * 100 + (_cn_num_to_int(b) if b else 0)
    if "十" in s:
        a, _, b = s.partition("十")
        return _CN_DIGITS.get(a, 0) * 10 + (_CN_DIGITS.get(b, 0) if b else 0)
    total = 0
    for ch in s:
        if ch in _CN_DIGITS:
            total = total * 10 + _CN_DIGITS[ch] if total else _CN_DIGITS[ch]
        else:
            return 0
    return total


_SERIES_RE = re.compile(r"第(?P<n>[一二三四五六七八九十百千〇零○\d]+)系列")

# 话题词清理
_TOPIC_LEAD_BIBLE_RE = re.compile(r"^(?:在)?圣经(?:里面|里|中|上)?")
_TOPIC_LEAD_ABOUT_RE = re.compile(r"^(?:关于|有关|涉及|讲到|论到|提到|说到|谈到|对于)")
_TOPIC_LEAD_WITH_RE = re.compile(r"^(?:与|和|跟|同)")
_TOPIC_MID_RELATED_RE = re.compile(r"(?:相关|有关)$")
_TOPIC_TAIL_NOTE_RE = re.compile(
    r"(?:的|相关的|有关的)?(?:注解|注释|脚注|内容|资料|纲目)$"
)
_TOPIC_TAIL_ASPECT_RE = re.compile(r"方面$")
_TOPIC_TAIL_ORAL_RE = re.compile(
    r"(?:都)?(?:有什么|有哪些|有没有|有吗|有多少|讲了什么|怎么说|是什么)$"
)
# 匹配打分禁用词（清理后话题不应再含；contains 也不应用这些噪音）
_TOPIC_STOP_FOR_SCORE = frozenset(
    {"圣经", "关于", "有关", "相关", "对于", "注解", "注释", "脚注", "内容", "资料", "纲目", "方面"}
)


def clean_topic(text: str) -> str:
    """规则层与模型兜底共用：去掉圣经前缀、关于/与…相关、注解尾巴、口语尾巴与标点。"""
    s = _to_simplified(text or "").strip()
    if not s:
        return ""
    for _ in range(8):
        prev = s
        s = _TOPIC_LEAD_BIBLE_RE.sub("", s).strip()
        s = _TOPIC_LEAD_ABOUT_RE.sub("", s).strip()
        s = _TOPIC_LEAD_WITH_RE.sub("", s).strip()
        s = _TOPIC_TAIL_ORAL_RE.sub("", s).strip()
        s = _TOPIC_TAIL_NOTE_RE.sub("", s).strip()
        s = _TOPIC_TAIL_ASPECT_RE.sub("", s).strip()
        s = _TOPIC_MID_RELATED_RE.sub("", s).strip()
        s = s.strip(" 　的了呢吗么啊呀哦噢？?，,。.!！、；;：:")
        if s == prev:
            break
    s = _PUNCT_RE.sub("", s).strip()
    return s


def series_ord(book_title: str) -> int:
    """从 book_title 解析「第N系列」；解析失败排后。"""
    m = _SERIES_RE.search(book_title or "")
    if not m:
        return 10_000
    n = _cn_num_to_int(m.group("n"))
    return n if n > 0 else 10_000


def message_ord(message_title: str, message_number: int = 0) -> int:
    """篇序：优先解析「第N篇」；否则用字段 message_number。"""
    m = _MSG_NUM_RE.match((message_title or "").strip())
    if m:
        n = _cn_num_to_int(m.group("num"))
        if n > 0:
            return n
    try:
        return int(message_number or 0)
    except (TypeError, ValueError):
        return 0


def core_title(message_title: str) -> str:
    """去掉「第N篇」前缀。"""
    t = (message_title or "").strip()
    return _MSG_PREFIX_RE.sub("", t).strip()


def base_title(core_or_title: str) -> str:
    """先去「第N篇」再去末尾「（一）（二）…」。"""
    t = core_title(core_or_title)
    return _PART_SUFFIX_RE.sub("", t).strip()


def part_ord(core_or_title: str) -> int:
    """末尾「（一）（二）…」序；无后缀为 0（排在有分篇之前亦可，通常同组靠系列/篇号）。"""
    t = core_title(core_or_title)
    m = _PART_SUFFIX_RE.search(t)
    if not m:
        return 0
    inner = m.group(0)
    m2 = re.search(r"[（(]([一二三四五六七八九十百千〇零〇\d]+)[)）]", inner)
    if not m2:
        return 0
    n = _cn_num_to_int(m2.group(1))
    return n if n > 0 else 0


_T2S_CC = None


def _to_simplified(text: str) -> str:
    """繁→简：优先 OpenCC（进程内复用），再 zhconv，再本地字表。"""
    global _T2S_CC
    s = text or ""
    if not s:
        return s
    try:
        if _T2S_CC is None:
            from opencc import OpenCC

            _T2S_CC = OpenCC("t2s")
        return _T2S_CC.convert(s)
    except Exception:
        try:
            import zhconv

            return zhconv.convert(s, "zh-cn")
        except Exception:
            return traditional_to_simplified(s)


def normalize_topic(text: str) -> str:
    """繁转简、去标点，供话题词与篇题比较。"""
    s = _to_simplified(text or "").strip()
    s = _PUNCT_RE.sub("", s)
    return s.casefold()


def _doc_id_of(chunk_id: str) -> str:
    m = _CHUNK_ID_RE.match(chunk_id or "")
    if m:
        return m.group("doc")
    # 回退：最后一个 _c 之前
    if "_c" in (chunk_id or ""):
        return chunk_id.rsplit("_c", 1)[0]
    return chunk_id or ""


def chunk_sort_key(chunk_id: str) -> tuple:
    cid = chunk_id or ""
    m = _CHUNK_ID_RE.match(cid)
    if m:
        return (
            m.group("doc"),
            int(m.group("n") or 0),
            int(m.group("p") or 0),
            cid,
        )
    return (_doc_id_of(cid), 0, 0, cid)


def strip_chunk_header(text: str) -> str:
    """去掉每段首行书眉及紧随空行。"""
    raw = text or ""
    lines = raw.split("\n")
    if not lines:
        return ""
    i = 0
    first = lines[0].strip()
    if _HEADER_LINE_RE.match(first) or first.startswith("聖經真理題庫"):
        i = 1
        if i < len(lines) and not lines[i].strip():
            i += 1
    return "\n".join(lines[i:])


def assemble_message_text(
    chunks: list[dict[str, Any]],
    *,
    expected_n: Optional[int] = None,
) -> str:
    """按 (doc_id, _cN, chunk_id) 排序拼回；段落数必须等于 expected_n。"""
    ordered = sorted(chunks, key=lambda d: chunk_sort_key(str(d.get("chunk_id") or "")))
    n = len(ordered)
    exp = int(expected_n) if expected_n is not None else n
    if n != exp:
        raise AssembleError(
            f"拼回段落数 {n} ≠ 该篇段落总数 {exp}（不得只取第一块）"
        )
    parts: list[str] = []
    for d in ordered:
        body = strip_chunk_header(str(d.get("text") or ""))
        if body.strip():
            parts.append(body.rstrip("\n"))
    return "\n".join(parts)


@dataclass
class MapNoteMessage:
    book_title: str
    message_title: str
    message_number: int
    n_chunks: int
    chunks: list[dict[str, Any]] = field(default_factory=list)
    blocks: list[list[str]] = field(default_factory=list)  # [text, type] from map_note_json
    doc_id: str = ""
    core: str = ""
    base: str = ""
    norm_base: str = ""
    norm_core: str = ""
    series_ord: int = 10_000

    def key(self) -> tuple[str, str]:
        return (self.book_title, self.message_title)

    def sort_key(self) -> tuple:
        return (
            int(self.series_ord),
            message_ord(self.message_title, self.message_number),
            self.message_title,
        )

    def outline_and_dujing_lines(self) -> tuple[Optional[str], list[str]]:
        """从 blocks 取读经行（若有）与纲目行（ot*）；无 blocks 时回退 chunks 拼回。"""
        dujing: Optional[str] = None
        outlines: list[str] = []
        if self.blocks:
            for pair in self.blocks:
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    continue
                text, typ = str(pair[0] or "").strip(), str(pair[1] or "").strip()
                if not text:
                    continue
                if typ == "b_read":
                    if dujing is None:
                        dujing = text
                    continue
                if typ.startswith("ot"):
                    outlines.append(text)
            return dujing, outlines
        # 旧 ES chunks 路径（测试夹具）；段落数必须齐全
        body = assemble_message_text(self.chunks, expected_n=self.n_chunks or len(self.chunks))
        for ln in body.splitlines():
            t = ln.strip()
            if t:
                outlines.append(t)
        return None, outlines


@dataclass
class MapNoteTitleCatalog:
    messages: list[MapNoteMessage] = field(default_factory=list)
    by_norm_base: dict[str, list[MapNoteMessage]] = field(default_factory=dict)
    build_ms: float = 0.0
    source_index: str = ""
    n_chunks_loaded: int = 0


_CATALOG: Optional[MapNoteTitleCatalog] = None
_CATALOG_LOCK: Optional[asyncio.Lock] = None
_CATALOG_BUILDING: bool = False
_PREBUILD_TASK: Optional[asyncio.Task] = None


def reset_catalog_for_tests() -> None:
    global _CATALOG, _CATALOG_BUILDING, _PREBUILD_TASK, _T2S_CC
    _CATALOG = None
    _CATALOG_BUILDING = False
    _PREBUILD_TASK = None
    _T2S_CC = None


def get_catalog() -> Optional[MapNoteTitleCatalog]:
    return _CATALOG


def catalog_ready() -> bool:
    return bool(_CATALOG is not None and _CATALOG.messages)


def catalog_status() -> dict[str, Any]:
    cat = _CATALOG
    if cat is not None and cat.messages:
        return {
            "ready": True,
            "building": False,
            "messages": len(cat.messages),
            "chunks": cat.n_chunks_loaded,
            "build_ms": cat.build_ms,
            "source_index": cat.source_index,
        }
    return {
        "ready": False,
        "building": bool(_CATALOG_BUILDING),
        "messages": 0,
        "chunks": 0,
        "build_ms": 0,
        "source_index": "",
    }


def _get_catalog_lock() -> asyncio.Lock:
    global _CATALOG_LOCK
    if _CATALOG_LOCK is None:
        _CATALOG_LOCK = asyncio.Lock()
    return _CATALOG_LOCK


def _group_chunks(raw_docs: list[dict[str, Any]]) -> MapNoteTitleCatalog:
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    meta: dict[tuple[str, str], tuple[str, str, int]] = {}
    for d in raw_docs:
        bt = str(d.get("book_title") or "").strip()
        mt = str(d.get("message_title") or "").strip()
        if not bt or not mt:
            continue
        key = (bt, mt)
        buckets.setdefault(key, []).append(d)
        if key not in meta:
            try:
                mno = int(d.get("message_number") or 0)
            except (TypeError, ValueError):
                mno = 0
            meta[key] = (bt, mt, mno)

    messages: list[MapNoteMessage] = []
    by_base: dict[str, list[MapNoteMessage]] = {}
    for key, chunks in buckets.items():
        bt, mt, mno = meta[key]
        # 去重 chunk_id（scroll 偶发）
        seen: set[str] = set()
        uniq: list[dict[str, Any]] = []
        for c in chunks:
            cid = str(c.get("chunk_id") or c.get("_id") or "")
            if cid and cid in seen:
                continue
            if cid:
                seen.add(cid)
            uniq.append(c)
        core = core_title(mt)
        base = _PART_SUFFIX_RE.sub("", core).strip()
        nb = normalize_topic(base)
        nc = normalize_topic(core) if core != base else nb
        msg = MapNoteMessage(
            book_title=bt,
            message_title=mt,
            message_number=mno,
            n_chunks=len(uniq),
            chunks=uniq,
            core=core,
            base=base,
            norm_base=nb,
            norm_core=nc,
            series_ord=series_ord(bt),
        )
        messages.append(msg)
        by_base.setdefault(nb, []).append(msg)

    messages.sort(key=lambda m: m.sort_key())
    return MapNoteTitleCatalog(messages=messages, by_norm_base=by_base)


def build_catalog_from_docs(docs: list[dict[str, Any]]) -> MapNoteTitleCatalog:
    """测试/离线：直接从文档列表建索引。"""
    cat = _group_chunks(docs)
    cat.n_chunks_loaded = len(docs)
    return cat


def set_catalog_for_tests(cat: MapNoteTitleCatalog) -> None:
    global _CATALOG
    _CATALOG = cat


def _scroll_all_map_note(es: Any, *, scroll_size: int = 1000) -> tuple[list[dict[str, Any]], str]:
    idx = actual_index("map_note")
    body = {
        "size": int(scroll_size),
        "query": {"match_all": {}},
        "_source": list(_SOURCE_FIELDS),
        "sort": ["_doc"],
    }
    # EsClient.search(..., scroll=) 或 FakeSearchES.search
    try:
        resp = es.search(idx, body, scroll="2m")
    except TypeError:
        resp = es.search(idx, body)
    docs: list[dict[str, Any]] = []
    scroll_id = resp.get("_scroll_id")
    while True:
        hits = ((resp.get("hits") or {}).get("hits")) or []
        if not hits:
            break
        for h in hits:
            src = dict(h.get("_source") or {})
            if not src.get("chunk_id"):
                src["chunk_id"] = h.get("_id")
            docs.append(src)
        if not scroll_id:
            break
        if not hasattr(es, "scroll"):
            break
        resp = es.scroll(scroll_id=scroll_id, scroll="2m")
        scroll_id = resp.get("_scroll_id") or scroll_id
    if scroll_id and hasattr(es, "clear_scroll"):
        try:
            es.clear_scroll(scroll_id=scroll_id)
        except Exception:
            pass
    return docs, idx


def _build_catalog_from_dir(root: Any = None) -> MapNoteTitleCatalog:
    from retrieval.map_note_json import build_catalog_from_map_note_json, resolve_map_note_json_dir

    path = resolve_map_note_json_dir(map_note_json_dir=root)
    return build_catalog_from_map_note_json(path)


async def ensure_catalog(
    es: Any = None,
    *,
    cfg: Optional[dict] = None,
    map_note_json_dir: Any = None,
) -> MapNoteTitleCatalog:
    """进程内缓存：读 map_note_json 建篇题索引；并发请求等待同一预建。

    es 参数保留兼容，已忽略。
    """
    global _CATALOG, _CATALOG_BUILDING
    _ = es, cfg
    if _CATALOG is not None and _CATALOG.messages:
        return _CATALOG
    lock = _get_catalog_lock()
    async with lock:
        if _CATALOG is not None and _CATALOG.messages:
            return _CATALOG
        _CATALOG_BUILDING = True
        try:
            cat = await asyncio.to_thread(_build_catalog_from_dir, map_note_json_dir)
            _CATALOG = cat
            return cat
        finally:
            _CATALOG_BUILDING = False


def schedule_catalog_prebuild(
    es: Any = None,
    *,
    cfg: Optional[dict] = None,
    map_note_json_dir: Any = None,
) -> Optional[asyncio.Task]:
    """启动时后台预建（读文件）；请求侧 ensure_catalog 会等待同一把锁。"""
    global _PREBUILD_TASK
    _ = es, cfg
    if catalog_ready():
        return _PREBUILD_TASK

    async def _run() -> None:
        try:
            await ensure_catalog(map_note_json_dir=map_note_json_dir)
        except Exception:
            logger.exception("map_note_json 篇题索引预建失败")

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    if _PREBUILD_TASK is not None and not _PREBUILD_TASK.done():
        return _PREBUILD_TASK
    _PREBUILD_TASK = loop.create_task(_run())
    return _PREBUILD_TASK


def _render_dujing_html(text: str) -> str:
    """沿用节期 feast-dujing：源文已带「读经：」时拆标签；否则补「读经：」。"""
    from retrieval.life_html import _DUJING_SPLIT_RE, is_empty_dujing_line

    raw = (text or "").strip()
    if not raw or is_empty_dujing_line(raw):
        return ""
    m = _DUJING_SPLIT_RE.match(raw)
    if m and (m.group(2) or "").strip():
        label, rest = m.group(1), m.group(2).strip()
        return (
            f'<div class="feast-dujing">'
            f'<span class="feast-dujing-label">{escape_text(label)}：</span>'
            f"{escape_text(rest)}</div>"
        )
    # 无前缀时与节期一致：补「读经：」
    return (
        f'<div class="feast-dujing">'
        f'<span class="feast-dujing-label">读经：</span>'
        f"{escape_text(raw)}</div>"
    )


def render_map_note_outline_html(
    *,
    book_title: str,
    message_title: str,
    body: str = "",
    lang: str = "zh",
    dujing: Optional[str] = None,
    outline_lines: Optional[list[str]] = None,
) -> str:
    """篇题 + 可选读经（feast-dujing）+ 纲目层级；en 空则回退中文并提示。"""
    from core.translate import to_traditional

    _ = book_title
    en_fallback = lang == "en"
    title = core_title(message_title or "") or (message_title or "")
    lines_zh = list(outline_lines) if outline_lines is not None else []
    if not lines_zh and body:
        lines_zh = [ln.rstrip() for ln in body.split("\n") if ln.strip()]
    dujing_zh = (dujing or "").strip() or None
    if lang == "zh_tw":
        title = to_traditional(title) if title else title
        if dujing_zh:
            dujing_zh = to_traditional(dujing_zh)
        joined = "\n".join(lines_zh)
        converted = to_traditional(joined) if joined else ""
        lines_show = converted.split("\n") if converted else list(lines_zh)
        if len(lines_show) != len(lines_zh):
            lines_show = [to_traditional(x) for x in lines_zh]
    else:
        lines_show = list(lines_zh)
    parts: list[str] = []
    if en_fallback:
        parts.append(_EN_FALLBACK_NOTE_HTML)
    if title:
        parts.append(f'<h3 class="feast-title">{escape_text(title)}</h3>')
    if dujing_zh:
        dj = _render_dujing_html(dujing_zh)
        if dj:
            parts.append(dj)
    for raw_zh, raw_show in zip(lines_zh, lines_show):
        raw = (raw_zh or "").rstrip()
        if not raw.strip():
            continue
        text = (raw_show or "").rstrip()
        lv = outline_level(raw)
        if lv <= 0:
            lv = 0
        parts.append(
            f'<div class="feast-outline feast-level{lv}">{escape_text(text)}</div>'
        )
    return "\n".join(parts)


def message_to_direct_block(msg: MapNoteMessage, *, order: int = 0) -> dict[str, Any]:
    """整篇 → 三语 HTML（篇题 / 读经 / 纲目）；折叠头只用 display_title。"""
    dujing, outlines = msg.outline_and_dujing_lines()
    if not outlines and not msg.blocks and msg.chunks:
        try:
            body = assemble_message_text(msg.chunks, expected_n=msg.n_chunks)
            outlines = [ln for ln in body.splitlines() if ln.strip()]
        except AssembleError as e:
            logger.error(
                "map_note 拼回失败 book=%s title=%s: %s",
                msg.book_title,
                msg.message_title,
                e,
            )
            raise
    display = msg.core or core_title(msg.message_title) or msg.message_title
    html_zh = render_map_note_outline_html(
        book_title="",
        message_title=display,
        dujing=dujing,
        outline_lines=outlines,
        lang="zh",
    )
    html_zh_tw = render_map_note_outline_html(
        book_title="",
        message_title=display,
        dujing=dujing,
        outline_lines=outlines,
        lang="zh_tw",
    )
    html_en = render_map_note_outline_html(
        book_title="",
        message_title=display,
        dujing=dujing,
        outline_lines=outlines,
        lang="en",
    )
    mid = msg.doc_id or f"map_note:{msg.book_title}|{msg.message_title}"
    return {
        "index": "map_note_html",
        "id": mid,
        "order": order,
        "book_title": msg.book_title,
        "message_title": msg.message_title,
        "display_title": display,
        "message_number": msg.message_number,
        "n_chunks": msg.n_chunks,
        "html": html_zh,
        "html_zh": html_zh,
        "html_zh_tw": html_zh_tw,
        "html_en": html_en,
        "text": "",
        "source": "map_note_json",
        "content_type": "html",
        "en_status": "missing",
        "has_b_read": bool(dujing),
    }


def _relevance_key(msg: MapNoteMessage, topic_norm: str) -> Optional[tuple]:
    """匹配度排序键（越小越靠前）。

    档：0=base 全同；1=base 以「话题+的」开头；2=base 以话题开头；3=base/core 含话题。
    同档：base 越短越前，再系列号、篇号（（一）（二）相邻）。
    只用预存 norm_base / norm_core，避免每次 OpenCC。
    """
    if not topic_norm or topic_norm in _TOPIC_STOP_FOR_SCORE:
        return None
    nb = msg.norm_base or ""
    nc = msg.norm_core or nb
    if not nb and not nc:
        return None
    if nb == topic_norm:
        tier = 0
    elif nb.startswith(topic_norm + "的"):
        tier = 1
    elif nb.startswith(topic_norm):
        tier = 2
    elif topic_norm in nb or topic_norm in nc:
        tier = 3
    else:
        return None
    return (
        tier,
        len(nb),
        int(msg.series_ord),
        message_ord(msg.message_title, msg.message_number),
        msg.message_title or "",
    )


def _within_group_sort_key(msg: MapNoteMessage) -> tuple:
    """组内：系列号 → 分篇（一）（二）→ 篇号 → 篇题。"""
    return (
        int(msg.series_ord),
        part_ord(msg.message_title),
        message_ord(msg.message_title, msg.message_number),
        msg.message_title or "",
    )


def _group_sort_key(members: list[MapNoteMessage], best_tier: int) -> tuple:
    """组序：档位 → 基础名短 → 组内最前篇系列/篇号 → 篇题文字。"""
    first = members[0]
    nb = first.norm_base or ""
    return (
        int(best_tier),
        len(nb),
        int(first.series_ord),
        message_ord(first.message_title, first.message_number),
        first.base or first.message_title or "",
    )


def _pick_messages_by_groups(
    scored: list[tuple[tuple, MapNoteMessage]],
    *,
    max_exact: int,
) -> list[MapNoteMessage]:
    """按 base 归组后排序，再按组累加至上限（不拆组；第 1 组始终整组保留）。"""
    buckets: dict[str, list[tuple[tuple, MapNoteMessage]]] = {}
    for rk, m in scored:
        key = m.norm_base or normalize_topic(m.base or m.core or m.message_title)
        buckets.setdefault(key, []).append((rk, m))

    groups: list[tuple[tuple, list[MapNoteMessage]]] = []
    for _nb, items in buckets.items():
        members = [m for _rk, m in items]
        members.sort(key=_within_group_sort_key)
        best_tier = min(int(rk[0]) for rk, _m in items)
        groups.append((_group_sort_key(members, best_tier), members))
    groups.sort(key=lambda x: x[0])

    unlimited = int(max_exact) <= 0
    max_n = 0 if unlimited else max(1, int(max_exact))
    picked: list[MapNoteMessage] = []
    for i, (_gk, members) in enumerate(groups):
        if i == 0:
            picked.extend(members)
            continue
        if not unlimited and len(picked) + len(members) > max_n:
            break
        picked.extend(members)
    return picked


def match_topic_to_messages(
    catalog: MapNoteTitleCatalog,
    topic: str,
    *,
    cfg: Optional[dict] = None,
) -> dict[str, Any]:
    """返回 {mode, messages, extra_titles, tip, ...}。mode=hit|none。

    同 base（去「第N篇」与末尾（一）（二））归组；组内系列/篇号；
    组序按匹配度档位；按组累加（max_exact≤0 不设上限；>0 时不拆组，第 1 组整组保留）。
    """
    tn = topic_notes_params(cfg)
    topic = clean_topic(topic)
    st = catalog_status()
    meta: dict[str, Any] = {
        "mode": "by_title",
        "topic": topic,
        "catalog_messages": len(catalog.messages),
        "catalog_build_ms": catalog.build_ms,
        "catalog_ready": bool(st.get("ready")),
        "source_index": catalog.source_index,
        "cost_usd": 0.0,
    }
    if not topic:
        tip = "没有找到与「」相关的纲目"
        meta["match_mode"] = "none"
        meta["tip"] = tip
        meta["tip_only"] = True
        return {"mode": "none", "messages": [], "extra_titles": [], "near": [], "tip": tip, "meta": meta}

    topic_norm = normalize_topic(topic)
    if not topic_norm or topic_norm in _TOPIC_STOP_FOR_SCORE:
        tip = f"没有找到与「{topic}」相关的纲目"
        meta["match_mode"] = "none"
        meta["tip_only"] = True
        return {"mode": "none", "messages": [], "extra_titles": [], "near": [], "tip": tip, "meta": meta}

    scored: list[tuple[tuple, MapNoteMessage]] = []
    for m in catalog.messages:
        rk = _relevance_key(m, topic_norm)
        if rk is None:
            continue
        scored.append((rk, m))
    if not scored:
        tip = f"没有找到与「{topic}」相关的纲目"
        meta["match_mode"] = "none"
        meta["tip_only"] = True
        meta["tip"] = tip
        return {"mode": "none", "messages": [], "extra_titles": [], "near": [], "tip": tip, "meta": meta}

    max_n = int(tn["max_exact"])
    picked = _pick_messages_by_groups(scored, max_exact=max_n)
    meta["match_mode"] = "hit"
    meta["hit_total"] = len(scored)
    meta["shown"] = len(picked)
    meta["tip_only"] = False
    meta["exact_total"] = sum(1 for rk, _ in scored if rk[0] == 0)
    return {
        "mode": "hit",
        "messages": picked,
        "extra_titles": [],
        "near": [],
        "tip": "",
        "meta": meta,
    }


async def search_topic_notes(
    es: Any,
    topic: str,
    *,
    bible: Any = None,
    cfg: Optional[dict] = None,
    catalog: Optional[MapNoteTitleCatalog] = None,
) -> dict[str, Any]:
    """篇题匹配；返回 {hits/blocks 兼容字段经 targeted 组装, meta, mode, tip, ...}。

    不再使用 embedder / knn。bible 参数保留以兼容调用方，未使用。
    """
    _ = bible
    t0 = time.perf_counter()
    if catalog is None:
        catalog = get_catalog()
    if catalog is None:
        try:
            catalog = await ensure_catalog(es, cfg=cfg or retrieval_cfg())
        except Exception as e:
            return {
                "mode": "none",
                "messages": [],
                "blocks": [],
                "tip": f"map_note_json 未就绪：{type(e).__name__}",
                "meta": {
                    "reason": str(e),
                    "match_mode": "none",
                    "tip_only": True,
                    "cost_usd": 0.0,
                },
            }
    matched = match_topic_to_messages(catalog, topic, cfg=cfg)
    meta = dict(matched.get("meta") or {})
    meta["match_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    meta["cost_usd"] = 0.0
    meta["catalog_ready"] = catalog_ready()
    mode = matched["mode"]
    blocks: list[dict[str, Any]] = []
    tip = str(matched.get("tip") or "")
    if mode == "hit":
        for i, msg in enumerate(matched["messages"]):
            try:
                blocks.append(message_to_direct_block(msg, order=i))
            except AssembleError as e:
                meta["assemble_error"] = str(e)
                tip = f"纲目拼回失败：{e}"
                meta["match_mode"] = "error"
                meta["tip_only"] = True
                return {
                    "mode": "error",
                    "messages": matched["messages"],
                    "blocks": [],
                    "extra_titles": [],
                    "tip": tip,
                    "meta": meta,
                }
    return {
        "mode": mode,
        "messages": matched.get("messages") or [],
        "blocks": blocks,
        "extra_titles": [],
        "near": matched.get("near") or [],
        "tip": tip,
        "meta": meta,
    }
