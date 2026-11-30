"""評価モデルの応答に含まれるプロバイダー実測費用だけを集計する。"""
from __future__ import annotations

import math
import threading
from typing import Any


class JudgeCostTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total = 0.0
        self._calls = 0
        self._missing = 0

    def record(self, completion: Any) -> None:
        usage = getattr(completion, "usage", None)
        cost = getattr(usage, "cost", None)
        if cost is None and isinstance(getattr(usage, "model_extra", None), dict):
            cost = usage.model_extra.get("cost")
        with self._lock:
            self._calls += 1
            if isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost) and cost >= 0:
                self._total += cost
            else:
                self._missing += 1

    def total(self) -> float | None:
        with self._lock:
            return self._total if self._calls and not self._missing else None
