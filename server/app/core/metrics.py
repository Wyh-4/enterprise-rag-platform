"""/api/metrics 的单一来源：计数器/仪表/直方图注册表 + Prometheus 文本渲染。"""

from __future__ import annotations

import threading
import time
from collections import defaultdict

PROCESS_START = time.time()


class MetricsRegistry:
    """线程安全的轻量指标注册表（自实现，不引外部库）。"""

    # 预声明计数器：即使未触发也输出 0 值（Prometheus 惯例，便于告警与验收）
    DECLARED_COUNTERS = (
        "http_requests_total",
        "llm_requests_total",
        "rate_limit_rejections_total",
        "ws_drops_total",
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple], float] = defaultdict(float)
        self._gauges: dict[tuple[str, tuple], float] = defaultdict(float)
        self._histograms: dict[tuple[str, tuple], tuple[list[float], int, float]] = defaultdict(
            lambda: ([], 0, 0.0)
        )

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        with self._lock:
            self._counters[(name, _sorted(labels))] += value

    def set_gauge(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        with self._lock:
            self._gauges[(name, _sorted(labels))] = float(value)

    def observe(self, name: str, value: float, labels: dict[str, str] | None = None,
                buckets: list[float] | None = None) -> None:
        buckets = buckets or [0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
        with self._lock:
            samples, count, total = self._histograms[(name, _sorted(labels))]
            samples.append(value)
            self._histograms[(name, _sorted(labels))] = (samples, count + 1, total + value)

    def render(self, extra: dict[str, str] | None = None) -> str:
        """渲染 Prometheus 文本；extra 为动态补充行（按名称去重）。"""
        with self._lock:
            counters = dict(self._counters)
            gauges = dict(self._gauges)
            histograms = {k: v for k, v in self._histograms.items()}
        lines: list[str] = []
        emitted: set[str] = set()
        # 计数器：0 值也输出（DECLARED_COUNTERS），名称统一 +_total 后缀
        for name in self.DECLARED_COUNTERS:
            samples = [entry for entry in counters.items() if entry[0][0] == name]
            if not samples:
                samples = [((name, ()), 0.0)]
            lines.append(f"# TYPE {name} counter")
            emitted.add(name)
            for (_key, labels), value in sorted(samples):
                lines.append(f"{name}{_label_str(labels)} {value:.0f}")
        for (name, labels), value in sorted(counters.items()):
            if name in emitted:
                continue
            lines.append(f"# TYPE {name} counter")
            emitted.add(name)
            lines.append(f"{name}{_label_str(labels)} {value:.0f}")
        for (name, labels), value in sorted(gauges.items()):
            if name not in emitted:
                lines.append(f"# TYPE {name} gauge")
                emitted.add(name)
            lines.append(_metric_line(name, labels, value))
        for (name, labels), (samples, count, total) in sorted(histograms.items()):
            if name not in emitted:
                lines.append(f"# TYPE {name} histogram")
                emitted.add(name)
            buckets = [0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
            cumulative = 0
            for upper in buckets:
                cumulative += sum(1 for sample in samples if sample <= upper)
                lines.append(
                    f'{name}_bucket{_label_str(labels + (("le", str(upper)),))} {cumulative}'
                )
            lines.append(
                f'{name}_bucket{_label_str(labels + (("le", "+Inf"),))} {len(samples)}'
            )
            lines.append(f"{name}_sum{_label_str(labels)} {total:.6f}")
            lines.append(f"{name}_count{_label_str(labels)} {count}")
        for raw in (extra or {}).values():
            lines.append(raw)
        return "\n".join(lines) + "\n"


def _sorted(labels: dict[str, str] | None) -> tuple:
    if not labels:
        return ()
    return tuple(sorted(labels.items()))


def _label_str(labels: tuple) -> str:
    if not labels:
        return ""
    parts = [f'{key}="{value}"' for key, value in labels]
    return "{" + ",".join(parts) + "}"


def _metric_line(name: str, labels: tuple, value: float) -> str:
    return f"{name}{_label_str(labels)} {value:.6f}"


_metrics: MetricsRegistry | None = None


def get_metrics() -> MetricsRegistry:
    global _metrics
    if _metrics is None:
        _metrics = MetricsRegistry()
    return _metrics


def reset_metrics() -> None:
    """仅测试使用。"""
    global _metrics
    _metrics = MetricsRegistry()
