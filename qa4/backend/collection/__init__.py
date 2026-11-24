# -*- coding: utf-8 -*-
"""汇集：篇目表匹配、分组排序（不连 ES、不调模型）。"""

from collection.catalog import get_catalog, reset_catalog
from collection.query import CollectionResult, query_collection
from collection.parse import extract_collection_topic, match_collection_question

__all__ = [
    "CollectionResult",
    "extract_collection_topic",
    "get_catalog",
    "match_collection_question",
    "query_collection",
    "reset_catalog",
]
