# -*- coding: utf-8 -*-
"""翻译接口的字数上限：繁体不限，英文 20,000 字（back_qa、back_cn 两边一致）。不发网络请求。"""
import os
import unittest
from unittest import mock

from pydantic import ValidationError

# 两个后端导入时要求有 JWT 密钥；只在导入时给假值
_FAKE = "unit-test-only-not-a-real-secret-0123456789"
with mock.patch.dict(os.environ, {"CN_JWT_SECRET": _FAKE, "QA_JWT_SECRET": _FAKE}):
    from back_cn.routers.qa_router import TranslateRequest as CnTranslateRequest
    from back_qa.qa.qa_router import TranslateRequest as QaTranslateRequest


class TranslateRequestLimitTest(unittest.TestCase):
    def test_limit(self):
        for model in (QaTranslateRequest, CnTranslateRequest):
            with self.subTest(model=model.__module__):
                self.assertEqual(len(model(text="字" * 60000, target_lang="zh_tw").text), 60000)
                self.assertEqual(len(model(text="字" * 60000, target_lang=" ZH_TW ").text), 60000)
                model(text="字" * 20000, target_lang="en")
                for kw in (
                    {"text": "字" * 20001, "target_lang": "en"},
                    {"text": " ", "target_lang": "zh_tw"},
                    {"text": "字", "target_lang": "fr"},
                ):
                    with self.assertRaises(ValidationError):
                        model(**kw)


if __name__ == "__main__":
    unittest.main()
