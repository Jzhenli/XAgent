"""方案A：COV 部分订阅失败时失败点降级轮询测试。

覆盖:
- failed 点被实时轮询，其他点走缓存;
- 失败点实时读返回 None → raw_data 中为 None（converter 判 bad），但 cache 保留 known-good;
- 失败点实时读返回值 → raw_data 与 cache 都更新;
- failed 为空时不触发实时读（纯缓存路径）;
- 订阅恢复（failed 清除）后不再轮询;
- 快照在 await 之后取 → 读期间到达的 COV 更新进入本轮;
- 基线路径不触发失败点轮询（避免重复读）;
- 非 _point_order 中的 failed 点被过滤。
"""
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

from XAgent.plugins.south.bacnet.plugin import BACnetPlugin


class FakeCOVManager:
    def __init__(self, active_count=1, failed=None, pending=None, active=None):
        self.active_count = active_count
        self.failed_points = set(failed or [])
        self.pending_points = set(pending or [])
        self.active_points = set(active or [])
        self.retry_called = 0
        self.batch_calls = 0

    @property
    def has_pending(self):
        return bool(self.pending_points)

    @property
    def degraded_points(self):
        return self.failed_points | self.pending_points

    async def subscribe_next_batch(self):
        self.batch_calls += 1
        return 0

    async def retry_failed(self, point_infos):
        self.retry_called += 1


def _plugin(cov_manager, cache, point_order=None):
    p = BACnetPlugin.__new__(BACnetPlugin)
    p._cov_enabled = True
    p._cov_manager = cov_manager
    p._point_cache = dict(cache)
    p._point_order = point_order if point_order is not None else list(cache)
    p._cov_baseline_done = True
    p._last_baseline = time.time()
    p._cov_baseline_interval = 3600
    p._asset_name = "test"
    p._point_map = {}
    p._cov_eligible = []
    p._cov_non_cov_points = set()
    p._read_calls = []

    async def fake_read(names=None):
        p._read_calls.append(names)
        return p._live_data

    p._live_data = {}
    p._read_points_concurrent = fake_read
    return p


@pytest.mark.asyncio
async def test_failed_point_is_polled():
    mgr = FakeCOVManager(active_count=1, failed={"p1"})
    p = _plugin(mgr, {"p1": 1.0, "p2": 2.0})
    p._live_data = {"p1": 10.0}

    raw = await p._get_poll_data()

    assert p._read_calls == [["p1"]]
    assert raw == {"p1": 10.0, "p2": 2.0}
    assert p._point_cache["p1"] == 10.0


@pytest.mark.asyncio
async def test_pending_point_is_polled():
    mgr = FakeCOVManager(active_count=1, pending={"p2"})
    p = _plugin(mgr, {"p1": 1.0, "p2": 2.0})
    p._live_data = {"p2": 20.0}

    raw = await p._get_poll_data()

    assert mgr.batch_calls == 1
    assert p._read_calls == [["p2"]]
    assert raw == {"p1": 1.0, "p2": 20.0}
    assert p._point_cache["p2"] == 20.0


@pytest.mark.asyncio
async def test_non_cov_and_uncovered_points_are_polled():
    mgr = FakeCOVManager(active_count=1, active={"p_cov"})
    p = _plugin(mgr, {"p_cov": 1.0, "p_status": 2.0, "p_over_limit": 3.0})
    p._cov_eligible = [
        {"name": "p_cov"}, {"name": "p_status"}, {"name": "p_over_limit"}
    ]
    p._cov_non_cov_points = {"p_status"}
    p._live_data = {"p_status": 20.0, "p_over_limit": 30.0}

    raw = await p._get_poll_data()

    assert p._read_calls == [["p_over_limit", "p_status"]]
    assert raw["p_cov"] == 1.0
    assert raw["p_status"] == 20.0
    assert raw["p_over_limit"] == 30.0


@pytest.mark.asyncio
async def test_failed_read_none_marks_bad_but_cache_keeps_good():
    mgr = FakeCOVManager(active_count=1, failed={"p1"})
    p = _plugin(mgr, {"p1": 1.0, "p2": 2.0})
    p._live_data = {"p1": None}  # 实时读失败

    raw = await p._get_poll_data()

    assert raw["p1"] is None  # converter 判 bad
    assert p._point_cache["p1"] == 1.0  # cache 保留 known-good


@pytest.mark.asyncio
async def test_no_failed_points_uses_pure_cache():
    mgr = FakeCOVManager(active_count=2, failed=set())
    p = _plugin(mgr, {"p1": 1.0, "p2": 2.0})

    raw = await p._get_poll_data()

    assert p._read_calls == []
    assert raw == {"p1": 1.0, "p2": 2.0}


@pytest.mark.asyncio
async def test_subscription_recovered_stops_polling():
    mgr = FakeCOVManager(active_count=1, failed={"p1"})
    p = _plugin(mgr, {"p1": 1.0})
    p._live_data = {"p1": 3.0}
    await p._get_poll_data()
    assert len(p._read_calls) == 1

    # 订阅恢复：failed 清除
    mgr.failed_points = set()
    raw = await p._get_poll_data()
    assert len(p._read_calls) == 1  # 没有新增实时读
    assert raw["p1"] == 3.0


@pytest.mark.asyncio
async def test_snapshot_taken_after_await_includes_cov_updates():
    mgr = FakeCOVManager(active_count=1, failed={"p1"})
    p = _plugin(mgr, {"p1": 1.0, "p2": 2.0})
    p._live_data = {"p1": 9.0}

    original_fake_read = p._read_points_concurrent

    async def read_with_cov_update(names=None):
        # 模拟读失败点期间另一个点收到 COV 更新
        p._point_cache["p2"] = 22.0
        return await original_fake_read(names)

    p._read_points_concurrent = read_with_cov_update

    raw = await p._get_poll_data()
    assert raw["p2"] == 22.0  # 快照在 await 之后取，包含新值
    assert raw["p1"] == 9.0


@pytest.mark.asyncio
async def test_baseline_path_does_not_poll_failed_points():
    mgr = FakeCOVManager(active_count=1, failed={"p1"})
    p = _plugin(mgr, {"p1": 1.0})
    p._cov_baseline_done = False  # 触发基线

    async def fake_snapshot():
        return {"p1": 5.0}

    p._read_snapshot = fake_snapshot

    raw = await p._get_poll_data()
    assert p._read_calls == []  # 基线路径不触发降级轮询
    assert raw == {"p1": 5.0}


@pytest.mark.asyncio
async def test_failed_point_not_in_point_order_is_ignored():
    mgr = FakeCOVManager(active_count=1, failed={"p1", "unknown_point"})
    p = _plugin(mgr, {"p1": 1.0}, point_order=["p1"])
    p._live_data = {"p1": 3.0}

    await p._get_poll_data()
    assert p._read_calls == [["p1"]]  # unknown_point 被过滤


@pytest.mark.asyncio
async def test_cov_disabled_polls_every_cycle():
    """COV 关闭时每轮都必须全量读设备，不能返回首轮缓存。"""
    p = _plugin(None, {"p1": 1.0})
    p._cov_enabled = False
    p._cov_manager = None
    p._cov_baseline_done = True       # 首轮已完成，且未到 3600s 基线
    p._last_baseline = time.time()

    async def fake_snapshot():
        p._read_calls.append(None)
        return {"p1": p._live_data["p1"]}

    p._read_snapshot = fake_snapshot
    p._live_data = {"p1": 42.0}

    raw = await p._get_poll_data()
    assert p._read_calls == [None]    # 每轮都真实读设备
    assert raw == {"p1": 42.0}
    assert p._point_cache["p1"] == 42.0
