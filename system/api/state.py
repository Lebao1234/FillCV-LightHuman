# Quản lý trạng thái phiên làm việc (in-memory run cache) cho server API
"""Lưu trữ tạm thời các phiên xử lý CV (RunData) trong bộ nhớ của tiến trình đơn.

Mỗi phiên được định danh bằng `run_id`, lưu giữ dữ liệu file gốc, ảnh chân dung,
và bản PDF vừa dựng để phục vụ các endpoint xem trước và tải về.
"""
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from infra import settings


# Dữ liệu của một phiên xử lý CV
@dataclass
class RunData:
    run_id: str
    original_bytes: bytes | None = None
    original_name: str = ""
    original_pdf_bytes: bytes | None = None
    photo: bytes | None = None
    raw_photo: bytes | None = None
    pdf_bytes: bytes | None = None
    pdf_name: str = ""
    pdf_cv: dict[str, Any] | None = None
    pdf_lang: str = "vi"
    pdf_fingerprint: str = ""
    checklist: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    project: str = ""
    position: str = ""
    format_mode: str = "template"
    keep_contact: bool = False
    redacted_original_bytes: bytes | None = None
    hf_cache: dict[tuple[str, str, str, bool], tuple[bytes, str, list[dict[str, Any]], str, str]] = field(
        default_factory=dict
    )
    created_at: float = field(default_factory=time.monotonic)
    last_accessed: float = field(default_factory=time.monotonic)

    # Ước lượng dung lượng bộ nhớ nhị phân của phiên (bytes)
    def byte_size(self) -> int:
        cached = (
            len(self.original_pdf_bytes or b"")
            + len(self.redacted_original_bytes or b"")
            + sum(len(v[0]) for v in self.hf_cache.values())
        )
        return (
            len(self.original_bytes or b"")
            + len(self.pdf_bytes or b"")
            + len(self.photo or b"")
            + len(self.raw_photo or b"")
            + cached
        )


# Kho lưu trữ các phiên xử lý CV trong bộ nhớ (có giới hạn số phiên, tổng MB và TTL)
class RunStore:
    def __init__(
        self,
        max_runs: int | None = None,
        ttl_seconds: float | None = None,
        max_bytes: int | None = None,
    ) -> None:
        self._runs: OrderedDict[str, RunData] = OrderedDict()
        self._lock = threading.Lock()
        self._max_runs = max_runs
        self._ttl_seconds = ttl_seconds
        self._max_bytes = max_bytes

    def _limits(self) -> tuple[int, float, int]:
        max_runs = self._max_runs if self._max_runs is not None else settings.max_runs()
        ttl_s = self._ttl_seconds if self._ttl_seconds is not None else settings.run_ttl_minutes() * 60.0
        max_b = self._max_bytes if self._max_bytes is not None else settings.run_store_max_mb() * 1024 * 1024
        return max_runs, ttl_s, max_b

    # Dọn các phiên hết hạn TTL và cắt bớt phiên cũ nhất nếu vượt ngưỡng số lượng hoặc dung lượng RAM
    def _prune(self, now: float) -> None:
        max_runs, ttl_s, max_b = self._limits()
        if ttl_s > 0:
            expired = [k for k, v in self._runs.items() if now - v.last_accessed > ttl_s]
            for k in expired:
                del self._runs[k]
        while len(self._runs) > max_runs:
            self._runs.popitem(last=False)
        if max_b > 0:
            total = sum(v.byte_size() for v in self._runs.values())
            while total > max_b and len(self._runs) > 1:
                _, evicted = self._runs.popitem(last=False)
                total -= evicted.byte_size()

    # Lấy thông tin một phiên theo run_id (cập nhật thời gian truy cập LRU)
    def get(self, run_id: str) -> RunData | None:
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            run = self._runs.get(run_id)
            if run is not None:
                run.last_accessed = now
                self._runs.move_to_end(run_id)
            return run

    # Lưu hoặc cập nhật thông tin phiên
    def set(self, data: RunData) -> None:
        now = time.monotonic()
        data.last_accessed = now
        with self._lock:
            self._runs[data.run_id] = data
            self._runs.move_to_end(data.run_id)
            self._prune(now)

    # Lấy phiên hiện có hoặc tạo mới nếu chưa tồn tại
    def get_or_create(self, run_id: str) -> RunData:
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            if run_id not in self._runs:
                self._runs[run_id] = RunData(run_id=run_id, created_at=now, last_accessed=now)
            else:
                self._runs[run_id].last_accessed = now
                self._runs.move_to_end(run_id)
            self._prune(now)
            return self._runs[run_id]

    # Xoá ảnh chân dung của phiên
    def clear_photo(self, run_id: str) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
            if run and (run.photo is not None or run.raw_photo is not None):
                run.photo = None
                run.raw_photo = None
                return True
            return False

    # Xoá hoàn toàn một phiên
    def remove(self, run_id: str) -> None:
        with self._lock:
            self._runs.pop(run_id, None)


# Đối tượng RunStore duy nhất dùng chung cho toàn bộ server
run_store = RunStore()

