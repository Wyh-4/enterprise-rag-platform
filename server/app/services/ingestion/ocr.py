"""OCR 引擎（深模块 + 适配器）：调用方不知模型生命周期。

- RapidOcrEngine：rapidocr-onnxruntime 惰性加载（首次调用才 import/初始化）；
  空闲超过 OCR_IDLE_UNLOAD_SECONDS（默认 600 秒）自动卸载释放内存（NFR-PER-03）；
  卸载期间调用自动重载；加载/卸载/识别均受锁保护。
- 指标：ocr_model_loaded 仪表（/metrics 可采样）。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Protocol

from ...core.config import get_settings
from ...core.metrics import get_metrics

logger = logging.getLogger(__name__)


class OcrUnavailableError(RuntimeError):
    """OCR 引擎不可用（依赖未安装或识别失败）。"""


class OcrEngine(Protocol):
    def recognize(self, image_bytes: bytes) -> str:
        """图片字节 → 识别文本（失败抛 OcrUnavailableError）。"""
        ...


class RapidOcrEngine:
    """rapidocr-onnxruntime 单例封装：惰性加载 + 空闲自动卸载。"""

    _instance: RapidOcrEngine | None = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._engine = None
        self._lock = threading.Lock()
        self._last_used = 0.0

    @classmethod
    def instance(cls) -> RapidOcrEngine:
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    # ------------------------------------------------------------------ #
    def _idle_seconds(self) -> float:
        return time.monotonic() - self._last_used if self._last_used else 0.0

    def _ensure_loaded(self) -> None:
        """惰性加载；空闲超时先卸载旧实例（内存预算）。"""
        idle_limit = get_settings().ocr_idle_unload_seconds
        if self._engine is not None and self._idle_seconds() > idle_limit:
            logger.info("OCR 空闲 %.0f 秒，卸载模型释放内存", self._idle_seconds())
            self._engine = None
            get_metrics().set_gauge("ocr_model_loaded", 0.0)
            import gc

            gc.collect()
        if self._engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:
                raise OcrUnavailableError(
                    "OCR 引擎未安装：请执行 pip install rapidocr-onnxruntime 后重试"
                ) from exc
            logger.info("首次使用 OCR：加载识别模型")
            self._engine = RapidOCR()
            get_metrics().set_gauge("ocr_model_loaded", 1.0)

    def recognize(self, image_bytes: bytes) -> str:
        with self._lock:
            self._ensure_loaded()
            try:
                result, _elapsed = self._engine(image_bytes)  # type: ignore[misc]
            except Exception as exc:  # noqa: BLE001
                raise OcrUnavailableError(f"OCR 识别失败：{exc}") from exc
            self._last_used = time.monotonic()
        if not result:
            return ""
        return "\n".join(str(item[1]) for item in result if item and len(item) > 1)


def get_ocr_engine() -> OcrEngine:
    """OCR 适配器入口（测试可替换引擎实现）。"""
    return RapidOcrEngine.instance()
