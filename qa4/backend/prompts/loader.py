# -*- coding: utf-8 -*-
"""提示词取用：从 prompts/prompts.py 的 PROMPTS 登记表取模板并填变量。

用法：deps.prompts.get("step8").render(question=..., passages=..., ...)
版本：versions() / version_key() 进回答缓存键与 trace。
"""

from __future__ import annotations

import string
from dataclasses import dataclass
from typing import Any

from prompts.prompts import PROMPTS


class PromptError(RuntimeError):
    pass


class PromptVariableError(PromptError):
    pass


@dataclass(frozen=True)
class PromptTemplate:
    step: str
    version: str
    text: str
    variables: tuple[str, ...]

    def render(self, **values: Any) -> str:
        missing = [v for v in self.variables if v not in values]
        if missing:
            raise PromptVariableError(f"{self.step}@{self.version} 缺少变量：{missing}")
        fields = {f for _, f, _, _ in string.Formatter().parse(self.text) if f}
        unknown = fields - set(self.variables)
        if unknown:
            raise PromptVariableError(f"{self.step}@{self.version} 模板含未登记变量：{sorted(unknown)}")
        return self.text.format(**{k: values[k] for k in self.variables})


class PromptRegistry:
    def __init__(self, prompts: dict | None = None) -> None:
        self._specs = dict(prompts if prompts is not None else PROMPTS)

    def steps(self) -> list[str]:
        return list(self._specs.keys())

    def get(self, step: str) -> PromptTemplate:
        spec = self._specs.get(step)
        if spec is None:
            raise PromptError(f"未登记的提示词步骤：{step}")
        return PromptTemplate(step=step, version=spec.version, text=spec.text, variables=tuple(spec.variables))

    def versions(self) -> dict[str, str]:
        return {s: self._specs[s].version for s in self.steps()}

    def version_key(self) -> str:
        return ";".join(f"{k}={v}" for k, v in sorted(self.versions().items()))

    def placeholder_steps(self) -> list[str]:
        """兼容就绪检查：提示词已全部定稿，恒为空。"""
        return []

    def status(self) -> dict[str, Any]:
        return {"versions": self.versions(), "placeholder_steps": [], "ready": True}
