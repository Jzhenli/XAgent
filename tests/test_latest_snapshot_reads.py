"""Stage 3 读路径切换测试：从 latest_values 组装当前值快照。

覆盖:
- get_latest_snapshot: 全量点位、类型、质量、运行态信息从 readings 补取;
- get_latest_readings_by_device: 多设备、空快照回退、active_only 过滤;
- query(asset, limit=1) 快路径走快照，且 latest_values 为空时回退 readings;
- query(limit>1) 仍走 readings 历史;
- get_latest_snapshots 供北向使用;
- WriteBehindBuffer 代理 get_latest_snapshots;
- 北向 fetch_and_send 优先使用 get_latest_snapshots。
"""
import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import aiosqlite
import pytest

from XAgent.xcore.domain.models.reading import Reading
from XAgent.xcore.storage.sqlite import SQLiteStorage
from XAgent.xcore.storage.buffer import WriteBehindBuffer


def _point(name, value, quality="good", error_code=None, value_text=None):
    metadata = {}
    if error_code is not None:
        metadata["error_code"] = error_code
    if value_text is not None:
        metadata["value_text"] = value_text
    return {
        "point_name": name,
        "value": value,
        "quality": quality,
        "metadata": metadata,
    }


def _reading(asset="dev_1", points=None, data=None, status="online", ts=1000.0, tags=None):
    points = points if points is not None else []
    return Reading(
        asset=asset,
        timestamp=ts,
        service_name="bacnet",
        data=data if data is not None else {p["point_name"]: p["value"] for p in points},
        tags=tags if tags is not None else ["tag1"],
        standard_points=points,
        device_status=status,
    )


@pytest.fixture()
def storage():
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "test.db")
        asyncio.run(s.initialize({"database": db_path}))
        yield s, db_path
        asyncio.run(s.close())


def test_get_latest_snapshot_full_points(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(
        points=[_point("p1", 1.5), _point("p2", True), _point("p3", None, quality="bad", error_code=10)],
        ts=1000.0,
    )]))

    snap = asyncio.run(s.get_latest_snapshot("dev_1"))
    assert snap is not None
    assert snap.asset == "dev_1"
    assert snap.data == {"p1": 1.5, "p2": True, "p3": None}
    sp = {p["point_name"]: p for p in snap.standard_points}
    assert sp["p1"]["value"] == 1.5
    assert sp["p3"]["quality"] == "bad"
    assert sp["p3"]["metadata"]["error_code"] == 10
    # 点位 timestamp 暴露的是 changed_at（最后变化时间）
    assert sp["p1"]["timestamp"] == 1000.0
    assert snap.timestamp == 1000.0
    assert snap.service_name == "bacnet"
    assert snap.device_status == "online"
    assert snap.tags == ["tag1"]


def test_snapshot_hides_error_code_when_quality_good(storage):
    """good 质量下即使 error_code 非空也不暴露，与 points/latest 对齐。"""
    s, db_path = storage

    async def _insert():
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO latest_values "
                "(asset, point_name, value, quality, value_text, error_code, changed_at, seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("dev_1", "p1", "1", "good", None, 99, 1000.0, 1000.0),
            )
            await db.commit()
    asyncio.run(_insert())

    snap = asyncio.run(s.get_latest_snapshot("dev_1"))
    sp = {p["point_name"]: p for p in snap.standard_points}
    assert sp["p1"]["quality"] == "good"
    assert "metadata" not in sp["p1"]


def test_snapshot_point_timestamp_is_changed_at_not_seen_at(storage):
    """值未变时 seen_at 前进，但点位 timestamp（changed_at）保持不变。"""
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=2000.0)]))

    snap = asyncio.run(s.get_latest_snapshot("dev_1"))
    sp = {p["point_name"]: p for p in snap.standard_points}
    assert sp["p1"]["timestamp"] == 1000.0  # changed_at 不变
    assert snap.timestamp == 2000.0  # 行级仍为最新 seen_at（兼容）


def test_get_latest_snapshot_returns_none_when_empty(storage):
    s, db_path = storage
    assert asyncio.run(s.get_latest_snapshot("no_such_dev")) is None


def test_query_limit_one_uses_snapshot(storage):
    s, db_path = storage
    # 写两条 readings，快照应反映最新值
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 2)], ts=2000.0)]))

    result = asyncio.run(s.query(asset="dev_1", limit=1))
    assert len(result) == 1
    assert result[0].data["p1"] == 2  # 来自 latest_values 快照
    assert result[0].timestamp == 2000.0


def test_query_limit_one_falls_back_when_no_snapshot(storage):
    s, db_path = storage
    # 独立连接插入 readings 行但不写 latest_values
    async def _insert():
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO readings (asset, timestamp, service_name, data, tags, standard_points, device_status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("old_dev", 1500.0, "legacy", json.dumps({"p1": 9}), "[]", None, "online"),
            )
            await db.commit()
    asyncio.run(_insert())

    result = asyncio.run(s.query(asset="old_dev", limit=1))
    assert len(result) == 1
    assert result[0].data["p1"] == 9  # 回退到 readings


def test_query_limit_many_uses_readings(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 2)], ts=2000.0)]))

    result = asyncio.run(s.query(asset="dev_1", limit=10))
    assert len(result) == 2  # 历史 readings，非快照


def test_get_latest_readings_by_device_multiple(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([
        _reading(asset="dev_1", points=[_point("p1", 1)], ts=1000.0),
        _reading(asset="dev_2", points=[_point("p2", 2)], ts=1000.0),
    ]))
    result = asyncio.run(s.get_latest_readings_by_device())
    assert len(result) == 2
    by_asset = {r.asset: r for r in result}
    assert by_asset["dev_1"].data["p1"] == 1
    assert by_asset["dev_2"].data["p2"] == 2


def test_get_latest_readings_by_device_fallback(storage):
    s, db_path = storage
    async def _insert():
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO readings (asset, timestamp, service_name, data, tags, standard_points, device_status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("old_dev", 1500.0, "legacy", json.dumps({"p1": 9}), "[]", None, "online"),
            )
            await db.commit()
    asyncio.run(_insert())

    result = asyncio.run(s.get_latest_readings_by_device())
    assert len(result) == 1
    assert result[0].asset == "old_dev"
    assert result[0].data["p1"] == 9


def test_get_latest_readings_by_device_active_only(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([
        _reading(asset="dev_1", points=[_point("p1", 1)], ts=1000.0),
        _reading(asset="dev_2", points=[_point("p2", 2)], ts=1000.0),
    ]))
    async def _set_inactive():
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO device_registry (asset, service_name, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?)",
                ("dev_1", "bacnet", "inactive", 0.0, 0.0),
            )
            await db.commit()
    asyncio.run(_set_inactive())

    result = asyncio.run(s.get_latest_readings_by_device(active_only=True))
    assets = {r.asset for r in result}
    assert "dev_1" not in assets
    assert "dev_2" in assets  # 未注册设备按原语义视为 active


def test_get_latest_snapshots_returns_all_devices(storage):
    """get_latest_snapshots 不按字母序截断，避免靠后设备永不上报。"""
    s, db_path = storage
    asyncio.run(s.save_batch([
        _reading(asset="dev_1", points=[_point("p1", 1)], ts=1000.0),
        _reading(asset="dev_2", points=[_point("p2", 2)], ts=1000.0),
    ]))
    result = asyncio.run(s.get_latest_snapshots(limit=1))
    assert len(result) == 2  # limit 不截断设备列表


def test_buffer_proxies_get_latest_snapshots(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    buffer = WriteBehindBuffer(s, batch_size=100)
    result = asyncio.run(buffer.get_latest_snapshots(10))
    assert len(result) == 1
    assert result[0].data["p1"] == 1


def test_north_fetch_uses_snapshots():
    """北向 fetch_and_send 优先调用 get_latest_snapshots。"""
    from XAgent.xcore.plugins.north import NorthPluginBase

    class FakeStorage:
        def __init__(self):
            self.called = []
            self.snap = [Reading(
                asset="dev_1", timestamp=1.0, service_name="test",
                data={"p1": 42}, standard_points=[_point("p1", 42)],
                device_status="online",
            )]

        async def get_latest_snapshots(self, limit):
            self.called.append(("snapshots", limit))
            return self.snap

        async def query(self, **kwargs):
            self.called.append(("query", kwargs))
            return []

    class ConcreteNorth(NorthPluginBase):
        async def _do_connect(self):
            return True

        async def _do_disconnect(self):
            pass

        async def _do_send(self, data):
            return True

        def _create_data_adapter(self):
            return None

    storage = FakeStorage()
    plugin = ConcreteNorth.__new__(ConcreteNorth)
    plugin.storage = storage
    plugin._service_name = "test_north"
    sent = []

    async def fake_send(readings):
        sent.append(readings)
        return len(readings)

    plugin.send = fake_send
    count = asyncio.run(plugin.fetch_and_send(batch_size=10))

    assert count == 1
    assert storage.called == [("snapshots", 10)]
    assert sent[0][0].data["p1"] == 42
