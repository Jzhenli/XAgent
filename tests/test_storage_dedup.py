"""WriteBehindBuffer 写库去重测试。

覆盖:
- dedup_enabled=False 时行为与原有逻辑一致（全量写入）;
- 相同点位快照连续写入时只写首条，后续跳过;
- 值变化、quality 翻转、error_code 变化都会触发写入;
- 心跳周期到达后即使值未变化也强制写入;
- 离线 Reading 穿透去重，不掉线状态;
- 无 standard_points 的 Reading 穿透去重;
- 多设备按 asset 隔离快照;
- write_batch 与 write 共用同一去重判断;
- 统计计数 dedup_skipped/dedup_written 正确累计。
"""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

from XAgent.xcore.domain.models.reading import Reading
from XAgent.xcore.storage.buffer import BufferStats, WriteBehindBuffer


class MockStorage:
    def __init__(self):
        self.batches = []

    async def save_batch(self, readings):
        self.batches.append(list(readings))
        return len(readings)


def _point(name, value, quality="good", error_code=None):
    metadata = {}
    if error_code is not None:
        metadata["error_code"] = error_code
    return {
        "point_name": name,
        "value": value,
        "quality": quality,
        "metadata": metadata,
    }


def _reading(asset="dev_1", points=None, status="online", ts=None):
    points = points if points is not None else [_point("p1", 1)]
    return Reading(
        asset=asset,
        timestamp=ts if ts is not None else time.time(),
        service_name="test",
        data={p["point_name"]: p["value"] for p in points},
        tags=[],
        standard_points=points,
        device_status=status,
    )


@pytest.mark.asyncio
async def test_dedup_disabled_writes_everything():
    storage = MockStorage()
    buffer = WriteBehindBuffer(storage, batch_size=100, dedup_enabled=False)

    for _ in range(3):
        assert await buffer.write(_reading())

    assert len(buffer._buffer) == 3
    assert buffer.get_stats().dedup_skipped == 0
    assert buffer.get_stats().dedup_written == 3


@pytest.mark.asyncio
async def test_same_snapshot_is_skipped():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    assert await buffer.write(_reading())
    assert await buffer.write(_reading())
    assert await buffer.write(_reading())

    assert len(buffer._buffer) == 1
    stats = buffer.get_stats()
    assert stats.dedup_written == 1
    assert stats.dedup_skipped == 2


@pytest.mark.asyncio
async def test_value_change_triggers_write():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    await buffer.write(_reading(points=[_point("p1", 1)]))
    await buffer.write(_reading(points=[_point("p1", 2)]))

    assert len(buffer._buffer) == 2
    assert buffer.get_stats().dedup_written == 2


@pytest.mark.asyncio
async def test_quality_change_triggers_write():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    await buffer.write(_reading(points=[_point("p1", 1, quality="good")]))
    await buffer.write(_reading(points=[_point("p1", 1, quality="bad")]))

    assert len(buffer._buffer) == 2


@pytest.mark.asyncio
async def test_error_code_change_triggers_write():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    await buffer.write(_reading(points=[_point("p1", 1, error_code=None)]))
    await buffer.write(_reading(points=[_point("p1", 1, error_code=10)]))

    assert len(buffer._buffer) == 2


@pytest.mark.asyncio
async def test_heartbeat_forces_write():
    buffer = WriteBehindBuffer(
        MockStorage(), batch_size=100, dedup_enabled=True,
        dedup_heartbeat_interval=0.01
    )

    await buffer.write(_reading())
    await asyncio.sleep(0.02)
    await buffer.write(_reading())

    assert len(buffer._buffer) == 2


@pytest.mark.asyncio
async def test_offline_reading_bypasses_dedup():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    await buffer.write(_reading(status="online"))
    await buffer.write(_reading(status="offline"))
    await buffer.write(_reading(status="offline"))

    # 离线 Reading 全部穿透去重
    assert len(buffer._buffer) == 3


@pytest.mark.asyncio
async def test_empty_standard_points_bypasses_dedup():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    await buffer.write(_reading(points=[]))
    await buffer.write(_reading(points=[]))

    assert len(buffer._buffer) == 2


@pytest.mark.asyncio
async def test_snapshots_isolated_per_asset():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    await buffer.write(_reading(asset="dev_1"))
    await buffer.write(_reading(asset="dev_2"))
    await buffer.write(_reading(asset="dev_1"))
    await buffer.write(_reading(asset="dev_2"))

    assert len(buffer._buffer) == 2


@pytest.mark.asyncio
async def test_write_batch_uses_same_dedup_logic():
    buffer = WriteBehindBuffer(MockStorage(), batch_size=100, dedup_enabled=True)

    first = await buffer.write_batch([_reading(), _reading()])
    second = await buffer.write_batch([_reading(), _reading()])

    assert first == 1
    assert second == 0
    assert len(buffer._buffer) == 1


@pytest.mark.asyncio
async def test_batch_size_flush_still_works():
    storage = MockStorage()
    buffer = WriteBehindBuffer(storage, batch_size=2, dedup_enabled=True)

    await buffer.write(_reading(points=[_point("p1", 1)]))
    await buffer.write(_reading(points=[_point("p1", 2)]))

    assert len(buffer._buffer) == 0
    assert len(storage.batches) == 1
    assert len(storage.batches[0]) == 2


@pytest.mark.asyncio
async def test_stats_dataclass_has_dedup_fields():
    stats = BufferStats()
    assert stats.dedup_skipped == 0
    assert stats.dedup_written == 0
