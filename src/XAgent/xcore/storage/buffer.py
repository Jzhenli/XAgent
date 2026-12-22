"""Write-Behind Buffer - Batch write optimization for storage layer"""

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime
from dataclasses import dataclass, field

from .interface import StorageInterface, Reading
from ..core.interfaces import ILifecycle

logger = logging.getLogger(__name__)


@dataclass
class BufferStats:
    total_writes: int = 0
    total_flushes: int = 0
    buffer_size: int = 0
    last_flush: Optional[datetime] = None
    pending_count: int = 0
    dedup_skipped: int = 0
    dedup_written: int = 0


class WriteBehindBuffer(ILifecycle):
    def __init__(
        self,
        storage: StorageInterface,
        batch_size: int = 100,
        flush_interval: float = 2.0,
        dedup_enabled: bool = False,
        dedup_heartbeat_interval: float = 300.0
    ):
        self.storage = storage
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self.dedup_enabled = dedup_enabled
        self.dedup_heartbeat_interval = dedup_heartbeat_interval

        self._buffer: List[Reading] = []
        self._lock = asyncio.Lock()
        self._running: bool = False
        self._flush_task: Optional[asyncio.Task] = None
        self._stats = BufferStats(buffer_size=batch_size)
        self._dedup_snapshots: Dict[str, Dict[str, Tuple[Any, str, Any, Any]]] = {}
        self._dedup_timestamps: Dict[str, float] = {}

    @property
    def is_running(self) -> bool:
        """检查缓冲区是否正在运行"""
        return self._running

    async def start(self):
        if self._running:
            return
        
        self._running = True
        self._flush_task = asyncio.create_task(self._flush_loop())
        logger.info(f"Write-Behind Buffer started (batch_size={self.batch_size}, interval={self.flush_interval}s)")

    async def stop(self):
        if not self._running:
            return
        
        self._running = False
        
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
        
        await self.flush()
        logger.info("Write-Behind Buffer stopped")

    def _make_snapshot(self, reading: Reading) -> Optional[Dict[str, Tuple[Any, str, Any, Any]]]:
        """构造用于去重的点位快照；返回 None 表示不参与去重（强制写入）。

        不参与去重的情况：
        - 离线 Reading（device_status != "online"）：掉线状态必须落库
        - 没有 standard_points 的 Reading（如兜底路径）：无法安全比较
        """
        if getattr(reading, "device_status", None) != "online":
            return None
        if not reading.standard_points:
            return None

        snapshot: Dict[str, Tuple[Any, str, Any, Any]] = {}
        for point in reading.standard_points:
            if not isinstance(point, dict):
                continue
            name = point.get("point_name") or point.get("name")
            if not name:
                continue
            value = point.get("value")
            quality = point.get("quality") or "good"
            metadata = point.get("metadata") or {}
            error_code = metadata.get("error_code") if isinstance(metadata, dict) else None
            if error_code is None:
                error_code = point.get("error_code")
            # 与 SQLiteStorage._point_signature 对齐：value_text 变化也要穿透去重
            snapshot[name] = (value, quality, error_code, point.get("value_text"))

        return snapshot or None

    def _should_write(self, reading: Reading) -> bool:
        """判断该 Reading 是否需要写入。调用方须持有 self._lock。"""
        if not self.dedup_enabled:
            return True

        snapshot = self._make_snapshot(reading)
        if snapshot is None:
            # 离线/兜底 Reading 强制写入；清除去重基线，确保恢复上线时
            # 即使值与离线前相同也能落库（状态变化必须可见）
            self._dedup_snapshots.pop(reading.asset, None)
            self._dedup_timestamps.pop(reading.asset, None)
            return True

        asset = reading.asset
        now = time.time()
        last_snapshot = self._dedup_snapshots.get(asset)
        last_time = self._dedup_timestamps.get(asset, 0.0)
        heartbeat_due = (now - last_time) >= self.dedup_heartbeat_interval

        if last_snapshot == snapshot and not heartbeat_due:
            return False

        self._dedup_snapshots[asset] = snapshot
        self._dedup_timestamps[asset] = now
        return True

    async def write(self, reading: Reading) -> bool:
        async with self._lock:
            if not self._should_write(reading):
                self._stats.dedup_skipped += 1
                return True

            self._stats.dedup_written += 1
            self._buffer.append(reading)
            self._stats.pending_count = len(self._buffer)

            if len(self._buffer) >= self.batch_size:
                await self._do_flush()

        return True

    async def write_batch(self, readings: List[Reading]) -> int:
        written = 0
        async with self._lock:
            for reading in readings:
                if not self._should_write(reading):
                    self._stats.dedup_skipped += 1
                    continue
                self._stats.dedup_written += 1
                self._buffer.append(reading)
                written += 1
            self._stats.pending_count = len(self._buffer)

            if len(self._buffer) >= self.batch_size:
                await self._do_flush()

        return written

    async def flush(self) -> int:
        async with self._lock:
            return await self._do_flush()

    async def _do_flush(self) -> int:
        if not self._buffer:
            return 0
        
        readings_to_flush = self._buffer.copy()
        self._buffer.clear()
        self._stats.pending_count = 0
        
        try:
            count = await self.storage.save_batch(readings_to_flush)
            self._stats.total_writes += count
            self._stats.total_flushes += 1
            self._stats.last_flush = datetime.now()
            logger.debug(f"Flushed {count} readings to storage")
            return count
        except Exception as e:
            logger.error(f"Error flushing buffer: {e}")
            # 失败的旧批次必须排在新数据之前，否则重放时较老读数会
            # 覆盖 seen_at/changed_at 造成时间戳倒退
            self._buffer = readings_to_flush + self._buffer
            self._stats.pending_count = len(self._buffer)
            # 去重基线在 write() 时已推进；flush 失败后 buffer 会重放本批，
            # 若不清除对应 asset 的去重状态，期间到达的相同读数会被误跳过。
            for reading in readings_to_flush:
                self._dedup_snapshots.pop(reading.asset, None)
                self._dedup_timestamps.pop(reading.asset, None)
            return 0

    async def _flush_loop(self):
        while self._running:
            try:
                await asyncio.sleep(self.flush_interval)
                await self.flush()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in flush loop: {e}")

    def set_flush_interval(self, interval: float) -> None:
        """运行时更新刷盘间隔；_flush_loop 每轮重新读取该值。"""
        if interval <= 0:
            raise ValueError("flush_interval must be positive")
        self.flush_interval = interval

    def get_stats(self) -> BufferStats:
        return self._stats

    def get_pending_count(self) -> int:
        return len(self._buffer)

    async def query(
        self,
        asset: Optional[str] = None,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        limit: int = 100
    ) -> List[Reading]:
        return await self.storage.query(
            asset=asset,
            start_time=start_time,
            end_time=end_time,
            limit=limit
        )

    async def get_latest_snapshots(self, limit: int = 100) -> List[Reading]:
        return await self.storage.get_latest_snapshots(limit)

    async def get_points_latest(
        self, requests: List[Tuple[str, str]]
    ) -> List[Dict[str, Any]]:
        return await self.storage.get_points_latest(requests)

    async def delete_old_readings(self, before_timestamp: float) -> int:
        return await self.storage.delete_old_readings(before_timestamp)

    async def delete_old_readings_batch(
        self,
        before_timestamp: float,
        batch_size: int = 10000
    ) -> int:
        return await self.storage.delete_old_readings_batch(before_timestamp, batch_size)

    async def get_storage_size(self) -> Dict[str, Any]:
        return await self.storage.get_storage_size()

    async def vacuum_storage(self) -> None:
        return await self.storage.vacuum()

    async def get_stats_from_storage(self) -> Dict[str, Any]:
        return await self.storage.get_stats()
