"""Code review 修复的回归测试。

覆盖:
- BUG-1: reliability 枚举 int 0 不再被 or 链跳过；statusFlags int 位掩码正确解析；
         camelCase 枚举名正确归一化。
- BUG-2: COV consumer 遇到 BaseException 类错误时标记 failed，供 retry_failed 恢复。
- BUG-3: SQLite commit 失败后稀疏写内存快照回滚，buffer 重放不丢历史。
- BUG-4: buffer flush 失败后去重基线回滚，期间相同读数不被误跳过。
"""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import aiosqlite
import pytest

from bacpypes3.apdu import ErrorRejectAbortNack

from XAgent.plugins.south.bacnet.converter import BACnetConverter
from XAgent.plugins.south.bacnet.cov import BACnetCOVManager
from XAgent.xcore.domain.models.reading import Reading
from XAgent.xcore.storage.buffer import WriteBehindBuffer
from XAgent.xcore.storage.sqlite import SQLiteStorage


def _convert(extra, value=1.0):
    cfg = {"name": "ai1", "data_type": "analogInput", "config": dict(extra)}
    return BACnetConverter().convert(
        {"ai1": value}, [cfg], {"device_id": "d", "connection_status": "connected"}
    )[0]


def test_reliability_zero_not_skipped():
    sp = _convert({"_runtime_reliability": 0, "reliability": "no-sensor"})
    assert sp["quality"] == "good"
    assert "error_code" not in sp["metadata"]


def test_status_flags_int_bitmask_fault():
    sp = _convert({"_runtime_status_flags": 2})
    assert sp["quality"] == "bad"
    assert sp["metadata"]["error_code"] == 35


def test_status_flags_int_bitmask_out_of_service():
    sp = _convert({"_runtime_status_flags": 8})
    assert sp["quality"] == "bad"
    assert sp["metadata"]["error_code"] == 36


def test_camelcase_enum_normalized():
    assert _convert({"reliability": "noFaultDetected"})["quality"] == "good"
    sp = _convert({"reliability": "noSensor"})
    assert sp["quality"] == "bad"
    assert sp["metadata"]["error_code"] == 32


@pytest.mark.asyncio
async def test_cov_consumer_baseexception_marks_failed():
    received = []

    async def on_value(name, value, prop):
        received.append((name, value, prop))

    mgr = BACnetCOVManager(
        app=object(), address=object(), on_value=on_value,
        acquire_pid=lambda: 1, release_pid=lambda pid: None,
    )

    class ErrorSCM:
        async def get_value(self):
            raise ErrorRejectAbortNack()

    await mgr._consume("p1", ErrorSCM())
    assert "p1" in mgr.failed_points
    assert received == []


@pytest.mark.asyncio
async def test_cov_consumer_baseexception_value_not_forwarded():
    received = []

    async def on_value(name, value, prop):
        received.append((name, value, prop))

    mgr = BACnetCOVManager(
        app=object(), address=object(), on_value=on_value,
        acquire_pid=lambda: 1, release_pid=lambda pid: None,
    )

    class ErrorValueSCM:
        def __init__(self):
            self.emitted = False

        async def get_value(self):
            if not self.emitted:
                self.emitted = True
                return "present-value", ErrorRejectAbortNack()
            await asyncio.sleep(10)

    task = asyncio.create_task(mgr._consume("p1", ErrorValueSCM()))
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    # Error 对象不应被当作点位值回调
    assert all(not isinstance(v, BaseException) for _, v, _ in received)


@pytest.mark.asyncio
async def test_sqlite_commit_failure_rolls_back_sparse_snapshot():
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "t.db")
        await s.initialize({"database": db_path, "write_full_snapshot": False})

        def _p(name, value, ts):
            return Reading(
                asset="dev1", timestamp=ts, service_name="t",
                data={name: value},
                standard_points=[{"point_name": name, "value": value, "quality": "good"}],
                device_status="online",
            )

        await s.save_batch([_p("p1", 1, 1000.0)])
        assert "dev1" in s._last_written_snapshot

        orig_execute = s._db.executemany

        async def failing_execute(*args, **kwargs):
            raise RuntimeError("simulated db failure")

        s._db.executemany = failing_execute
        with pytest.raises(RuntimeError):
            await s.save_batch([_p("p1", 2, 2000.0)])

        s._db.executemany = orig_execute
        # 失败后快照应回滚到 value=1 的状态
        assert s._last_written_snapshot["dev1"]["p1"][0] == "1"

        # 重放相同数据应能写入（判定为变化）
        await s.save_batch([_p("p1", 2, 2000.0)])
        async with aiosqlite.connect(db_path) as db:
            async with db.execute(
                "SELECT standard_points FROM readings WHERE asset='dev1' ORDER BY timestamp"
            ) as cur:
                rows = await cur.fetchall()
        assert len(rows) == 2  # 首轮 + 变化点，历史未丢

        await s.close()


@pytest.mark.asyncio
async def test_buffer_flush_failure_rolls_back_dedup_baseline():
    class FailStorage:
        def __init__(self):
            self.fail = False
            self.saved = []

        async def save_batch(self, readings):
            if self.fail:
                raise RuntimeError("simulated flush failure")
            self.saved.extend(readings)
            return len(readings)

    storage = FailStorage()
    b = WriteBehindBuffer(storage, batch_size=100, dedup_enabled=True)

    def _r(value):
        return Reading(
            asset="dev1", timestamp=1, service_name="t",
            data={"p1": value},
            standard_points=[{"point_name": "p1", "value": value, "quality": "good"}],
            device_status="online",
        )

    await b.write(_r(1))
    assert "dev1" in b._dedup_snapshots

    storage.fail = True
    await b.flush()  # 失败，去重基线应回滚
    assert "dev1" not in b._dedup_snapshots

    storage.fail = False
    await b.write(_r(1))  # 相同值应能再次进入 buffer（不被误跳过）
    assert len(b._buffer) >= 1
