"""最终三项修复的回归测试。

1. COV 基线脏点 drain 语义：后处理 await 期间的 COV 更新进入本轮 raw_data。
2. latest_values 从稀疏历史库回填：按点位取最近一次出现，补齐未变化点。
3. COV decode 连续错误超阈值 → 标记 failed，触发降级轮询。
"""
import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import aiosqlite
import pytest

from XAgent.plugins.south.bacnet.cov import BACnetCOVManager
from XAgent.plugins.south.bacnet.plugin import BACnetPlugin
from XAgent.xcore.domain.models.reading import Reading
from XAgent.xcore.storage.sqlite import SQLiteStorage


class FakeCOVManager:
    def __init__(self, failed=None):
        self.active_count = 1
        self.failed_points = set(failed or [])

    async def retry_failed(self, infos):
        pass


@pytest.mark.asyncio
async def test_baseline_drains_cov_updates_after_awaits():
    """基线后处理 await 期间到达的 COV 更新也进入本轮 raw_data。"""
    p = BACnetPlugin.__new__(BACnetPlugin)
    p._cov_enabled = True
    p._cov_manager = FakeCOVManager()
    p._point_order = ["p1"]
    p._point_map = {}
    p._cov_eligible = []
    p._point_cache = {"p1": 0.0}
    p._cov_updates_during_baseline = set()
    p._cov_baseline_done = True
    p._last_baseline = 0.0
    p._cov_baseline_interval = 3600
    p._asset_name = "test"

    async def fake_snapshot():
        return {"p1": 1.0}  # 快照读到旧值

    async def fake_start_cov():
        # 后处理期间 COV 通知到达
        p._point_cache["p1"] = 9.0
        p._cov_updates_during_baseline.add("p1")

    p._read_snapshot = fake_snapshot
    p._start_cov = fake_start_cov
    p._cov_manager = None  # 触发 _start_cov 路径

    raw = await p._get_poll_data()
    assert raw["p1"] == 9.0  # COV 更新未被丢失
    assert p._cov_updates_during_baseline == set()


@pytest.mark.asyncio
async def test_backfill_from_sparse_history():
    """稀疏历史库：最新行只含变化点，未变化点从更早行补齐。"""
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "t.db")
        await s.initialize({"database": db})

        def reading(ts, points):
            return Reading(
                asset="dev", timestamp=ts, service_name="bacnet",
                data={p["point_name"]: p["value"] for p in points},
                standard_points=points, device_status="online",
            )

        # 旧全量行：p1=1, p2=2
        await s.save_batch([reading(1000.0, [
            {"point_name": "p1", "value": 1, "quality": "good"},
            {"point_name": "p2", "value": 2, "quality": "good"},
        ])])
        # 稀疏行：只有 p1=3（p2 未变化）
        await s.save_batch([reading(2000.0, [
            {"point_name": "p1", "value": 3, "quality": "good"},
        ])])

        # 模拟升级：清空 latest_values，重新初始化触发回填
        await s._db.execute("DELETE FROM latest_values")
        await s._db.commit()
        await s._backfill_latest_values()

        snap = await s.get_latest_snapshot("dev")
        assert snap.data == {"p1": 3, "p2": 2}  # p2 从旧行补齐
        await s.close()


@pytest.mark.asyncio
async def test_cov_decode_errors_mark_failed():
    """连续 decode 错误超阈值 → 标记 failed。"""
    mgr = BACnetCOVManager(
        app=object(), address=object(),
        on_value=lambda *a: asyncio.sleep(0),
        acquire_pid=lambda: 1, release_pid=lambda pid: None,
    )
    mgr._max_decode_errors = 3

    class BadSCM:
        async def get_value(self):
            return "present-value", RuntimeError("decode failed")

    await mgr._consume("p1", BadSCM())
    assert "p1" in mgr.failed_points


@pytest.mark.asyncio
async def test_cov_decode_error_recovers_on_good_notification():
    """正常通知重置连续错误计数。"""
    from bacpypes3.apdu import ErrorRejectAbortNack

    mgr = BACnetCOVManager(
        app=object(), address=object(),
        on_value=lambda *a: asyncio.sleep(0),
        acquire_pid=lambda: 1, release_pid=lambda pid: None,
    )

    class MixedSCM:
        def __init__(self):
            self.items = [
                ("present-value", ErrorRejectAbortNack()),
                ("present-value", 1.0),
            ]

        async def get_value(self):
            if self.items:
                return self.items.pop(0)
            await asyncio.sleep(10)

    task = asyncio.create_task(mgr._consume("p1", MixedSCM()))
    await asyncio.sleep(0.1)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert "p1" not in mgr.failed_points
    assert mgr._decode_errors.get("p1", 0) == 0
