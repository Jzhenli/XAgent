"""第二轮 review 修复的回归测试。

覆盖:
- reliability int 枚举错误码映射（noSensor=1→32, unknownDevice=2→33）
- device_status 跃迁在稀疏写中强制写全量
- get_latest_snapshots 不按 limit 截断设备
- flush 失败重放顺序（旧批次在前）
- 离线强制写入清除去重基线
- COV 资格归一化（present-value / present_value）
"""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import aiosqlite
import pytest

from XAgent.plugins.south.bacnet.converter import BACnetConverter
from XAgent.plugins.south.bacnet.plugin import BACnetPlugin
from XAgent.xcore.domain.models.reading import Reading
from XAgent.xcore.storage.buffer import WriteBehindBuffer
from XAgent.xcore.storage.sqlite import SQLiteStorage


def _convert(reliability):
    cfg = {"name": "ai1", "config": {"reliability": reliability}}
    return BACnetConverter().convert(
        {"ai1": 1.0}, [cfg], {"device_id": "d", "connection_status": "connected"}
    )[0]


def test_reliability_int_error_codes():
    """按 BACnet 规范编号：1=no-sensor→32；2/3/4=range/loop→34。"""
    assert _convert(0)["quality"] == "good"
    r = _convert(1)
    assert r["quality"] == "bad" and r["metadata"]["error_code"] == 32
    for code in (2, 3, 4, 5, 6, 7):
        r = _convert(code)
        assert r["quality"] == "bad" and r["metadata"]["error_code"] == 34


@pytest.mark.asyncio
async def test_device_status_transition_forces_full_snapshot():
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "t.db")
        await s.initialize({"database": db, "write_full_snapshot": False})

        def r(ts, status):
            return Reading(
                asset="dev", timestamp=ts, service_name="t",
                data={"p1": 1, "p2": 2},
                standard_points=[
                    {"point_name": "p1", "value": 1, "quality": "good"},
                    {"point_name": "p2", "value": 2, "quality": "good"},
                ],
                device_status=status,
            )

        await s.save_batch([r(1000, "online")])
        await s.save_batch([r(1005, "offline")])  # 值不变但状态变化
        async with aiosqlite.connect(db) as db_conn:
            async with db_conn.execute(
                "SELECT timestamp, standard_points FROM readings ORDER BY timestamp"
            ) as cur:
                rows = await cur.fetchall()
        assert len(rows) == 2
        import json
        offline_points = json.loads(rows[1][1])
        assert len(offline_points) == 2  # 状态跃迁应写全量，而非只写变化点
        await s.close()


@pytest.mark.asyncio
async def test_get_latest_snapshots_not_truncated():
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        await s.initialize({"database": os.path.join(tmp, "t.db")})
        for asset in ("dev_a", "dev_b", "dev_c"):
            await s.save_batch([Reading(
                asset=asset, timestamp=1.0, service_name="t", data={"p": 1},
                standard_points=[{"point_name": "p", "value": 1, "quality": "good"}],
                device_status="online",
            )])
        result = await s.get_latest_snapshots(limit=1)
        assert len(result) == 3
        await s.close()


@pytest.mark.asyncio
async def test_flush_failure_replay_order():
    class FailStorage:
        def __init__(self):
            self.fail = True
            self.saved = []

        async def save_batch(self, readings):
            if self.fail:
                raise RuntimeError("fail")
            self.saved.extend(readings)
            return len(readings)

    store = FailStorage()
    b = WriteBehindBuffer(store, batch_size=100, dedup_enabled=False)

    def r(ts):
        return Reading(asset="d", timestamp=ts, service_name="t", data={},
                       standard_points=[{"point_name": "p", "value": ts, "quality": "good"}],
                       device_status="online")

    await b.write(r(1.0))
    await b.flush()  # 失败，旧批次回到 buffer
    await b.write(r(2.0))  # 新数据
    store.fail = False
    await b.flush()
    timestamps = [x.timestamp for x in store.saved]
    assert timestamps == [1.0, 2.0]  # 旧批次必须排在新数据之前


@pytest.mark.asyncio
async def test_offline_clears_dedup_baseline():
    b = WriteBehindBuffer(None, batch_size=100, dedup_enabled=True)
    online = Reading(asset="d", timestamp=1, service_name="t", data={},
                     standard_points=[{"point_name": "p", "value": 1, "quality": "good"}],
                     device_status="online")
    await b.write(online)
    assert "d" in b._dedup_snapshots

    offline = Reading(asset="d", timestamp=2, service_name="t", data={},
                      standard_points=[{"point_name": "p", "value": None, "quality": "bad"}],
                      device_status="offline")
    await b.write(offline)
    assert "d" not in b._dedup_snapshots  # 离线清除基线，上线时值相同也能写


def test_cov_eligibility_normalized():
    """真实调用 _setup_point_mappings，验证 presentValue 各写法的订阅资格。"""
    p = BACnetPlugin.__new__(BACnetPlugin)
    p._cov_enabled = True
    p._point_map = {}
    p._point_order = []
    p._write_points = {}
    p._cov_eligible = []
    p._cov_non_cov_points = set()

    p._points = [
        {"name": f"p{i}", "data_type": "analogInput",
         "config": {"object_type": "analogInput", "object_instance": i + 1,
                    "property_id": pid}}
        for i, pid in enumerate(
            ("presentValue", "present-value", "present_value", "presentvalue", "description")
        )
    ]
    p._setup_point_mappings()

    eligible_names = {pt["name"] for pt in p._cov_eligible}
    # 前 4 种 presentValue 写法都应可订阅，description 不可订阅
    assert eligible_names == {"p0", "p1", "p2", "p3"}
    assert "p4" not in eligible_names
