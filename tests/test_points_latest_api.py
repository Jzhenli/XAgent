"""批量点位最新值接口测试：存储层点查 + API 路由返回结构。"""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import aiosqlite
import pytest

from XAgent.xcore.domain.models.reading import Reading
from XAgent.xcore.storage.sqlite import SQLiteStorage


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


def _reading(asset="dev_1", points=None, ts=1000.0):
    points = points if points is not None else []
    return Reading(
        asset=asset,
        timestamp=ts,
        service_name="bacnet",
        data={p["point_name"]: p["value"] for p in points},
        tags=["tag1"],
        standard_points=points,
        device_status="online",
    )


@pytest.fixture()
def storage():
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "test.db")
        asyncio.run(s.initialize({"database": db_path}))
        yield s, db_path
        asyncio.run(s.close())


def test_get_points_latest_mixed_devices_and_missing(storage):
    s, _ = storage
    asyncio.run(s.save_batch([
        _reading(asset="dev_1", points=[
            _point("p1", 1.5), _point("p2", True),
            _point("p3", None, quality="bad", error_code=10),
        ], ts=1000.0),
        _reading(asset="dev_2", points=[_point("q1", "abc")], ts=1000.0),
    ]))

    reqs = [
        ("dev_1", "p2"),
        ("dev_2", "q1"),
        ("dev_1", "p1"),
        ("dev_1", "missing"),
        ("dev_1", "p3"),
    ]
    result = asyncio.run(s.get_points_latest(reqs))

    assert len(result) == 5
    assert [(r["asset"], r["point"]) for r in result] == reqs
    assert result[0]["found"] is True
    assert result[0]["value"] is True
    assert result[0]["quality"] == "good"
    assert result[0]["timestamp"] == 1000.0
    assert result[1]["value"] == "abc"
    assert result[2]["value"] == 1.5
    assert result[3]["found"] is False
    assert result[3]["value"] is None
    assert result[4]["found"] is True
    assert result[4]["value"] is None  # 点位存在但值为 null，靠 found 区分
    assert result[4]["quality"] == "bad"
    assert result[4]["error_code"] == 10


def test_get_points_latest_empty_request(storage):
    s, _ = storage
    assert asyncio.run(s.get_points_latest([])) == []


def test_api_route_returns_found_flag(storage):
    from XAgent.xcore.api.routers.data import (
        PointsLatestRequest,
        get_points_latest as route,
    )

    s, _ = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 42)])]))
    req = PointsLatestRequest(points=[
        {"asset": "dev_1", "point": "p1"},
        {"asset": "dev_1", "point": "nope"},
    ])

    resp = asyncio.run(route(req, s))
    assert resp["count"] == 2
    assert resp["points"][0]["found"] is True
    assert resp["points"][0]["value"] == 42
    assert resp["points"][1]["found"] is False


def test_points_latest_request_validation():
    from pydantic import ValidationError
    from XAgent.xcore.api.routers.data import PointsLatestRequest

    with pytest.raises(ValidationError):
        PointsLatestRequest(points=[])
    with pytest.raises(ValidationError):
        PointsLatestRequest(points=[{"asset": "", "point": "p1"}])
    with pytest.raises(ValidationError):
        PointsLatestRequest(points=[{"asset": "dev_1", "point": ""}])
    with pytest.raises(ValidationError):
        PointsLatestRequest(
            points=[{"asset": f"dev_{i}", "point": "p"} for i in range(501)]
        )


def test_base_fallback_groups_by_asset_and_normalizes_quality():
    from XAgent.xcore.storage.interface import StorageInterface

    class FakeQuerier:
        def __init__(self):
            self.calls = []

        async def query(self, asset, limit, active_only):
            self.calls.append(asset)
            return [Reading(
                asset=asset,
                timestamp=1.0,
                service_name="test",
                data={"p1": 1},
                tags=[],
                standard_points=[{"point_name": "p1", "value": 1}],
                device_status=None,
            )]

    fake = FakeQuerier()
    reqs = [("dev_1", "p1"), ("dev_1", "p2"), ("dev_2", "p1")]
    result = asyncio.run(StorageInterface.get_points_latest(fake, reqs))

    assert fake.calls == ["dev_1", "dev_2"]  # 分组后每设备仅查一次
    assert result[0]["found"] is True
    assert result[0]["quality"] == "good"  # 缺省 quality 归一
    assert result[0]["seen_at"] is None
    assert result[1]["found"] is False
    assert result[2]["found"] is True


def test_get_points_latest_timestamp_is_changed_at(storage):
    s, _ = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=2000.0)]))

    result = asyncio.run(s.get_points_latest([("dev_1", "p1")]))
    assert result[0]["timestamp"] == 1000.0  # 值未变，changed_at 不前进
    assert result[0]["seen_at"] == 2000.0    # 最后采集时间前进


def test_get_points_latest_error_code_only_for_bad_quality(storage):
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

    result = asyncio.run(s.get_points_latest([("dev_1", "p1")]))
    assert result[0]["found"] is True
    assert result[0]["error_code"] is None  # good 质量不暴露错误码，与快照一致


def test_get_points_latest_duplicate_and_special_names(storage):
    s, _ = storage
    special = "温度'\"😀"
    asyncio.run(s.save_batch([_reading(points=[
        _point("p1", 1),
        _point(special, 2),
    ])]))

    reqs = [("dev_1", "p1"), ("dev_1", "p1"), ("dev_1", special)]
    result = asyncio.run(s.get_points_latest(reqs))
    assert len(result) == 3
    assert result[0]["value"] == 1
    assert result[1]["value"] == 1  # 重复请求返回一致结果
    assert result[2]["value"] == 2


def test_get_points_latest_near_limit(storage):
    s, _ = storage
    reqs = [("dev_1", f"p{i}") for i in range(500)]
    result = asyncio.run(s.get_points_latest(reqs))
    assert len(result) == 500
    assert all(r["found"] is False for r in result)
