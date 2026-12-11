"""latest_values 当前值表测试（Stage 2 双写）。

覆盖:
- save_batch 双写: readings 与 latest_values 同事务写入;
- UPSERT 值变化: value/changed_at 更新, seen_at 更新;
- UPSERT 值未变: value/changed_at 保持, 仅 seen_at 更新;
- quality/error_code/value_text 变化正确;
- 多种值类型 (bool/int/float/str/None) JSON 往返;
- 离线 Reading (standard_points 全 bad) 当前值同步为 bad;
- data 兜底路径 (无 standard_points) 从 data 派生;
- 一次性回填: 空表时从 readings 最新行回填, 非空表不覆盖;
- 回填兼容旧格式行 (data 列) 与新格式行 (standard_points 列)。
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


def _reading(asset="dev_1", points=None, data=None, status="online", ts=1000.0):
    points = points if points is not None else []
    return Reading(
        asset=asset,
        timestamp=ts,
        service_name="test",
        data=data if data is not None else {p["point_name"]: p["value"] for p in points},
        tags=[],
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


def _query_latest(db_path, asset, point_name):
    async def _do():
        async with aiosqlite.connect(db_path) as db:
            async with db.execute(
                "SELECT value, quality, value_text, error_code, changed_at, seen_at "
                "FROM latest_values WHERE asset=? AND point_name=?",
                (asset, point_name),
            ) as cur:
                return await cur.fetchone()
    return asyncio.run(_do())


def test_table_and_index_created(storage):
    s, db_path = storage
    async def _do():
        async with aiosqlite.connect(db_path) as db:
            async with db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='latest_values'"
            ) as cur:
                assert await cur.fetchone() is not None
            async with db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_latest_values_asset'"
            ) as cur:
                assert await cur.fetchone() is not None
    asyncio.run(_do())


def test_save_batch_dual_writes(storage):
    s, db_path = storage
    r = _reading(points=[_point("p1", 10), _point("p2", 20)], ts=1000.0)
    asyncio.run(s.save_batch([r]))

    row = _query_latest(db_path, "dev_1", "p1")
    assert row is not None
    assert json.loads(row[0]) == 10
    assert row[1] == "good"
    assert row[4] == 1000.0  # changed_at
    assert row[5] == 1000.0  # seen_at


def test_upsert_value_change_updates_changed_at(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 2)], ts=2000.0)]))

    row = _query_latest(db_path, "dev_1", "p1")
    assert json.loads(row[0]) == 2
    assert row[4] == 2000.0  # changed_at 随值变化
    assert row[5] == 2000.0


def test_upsert_unchanged_value_keeps_changed_at(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=2000.0)]))

    row = _query_latest(db_path, "dev_1", "p1")
    assert json.loads(row[0]) == 1
    assert row[4] == 1000.0  # changed_at 不变
    assert row[5] == 2000.0  # seen_at 更新


def test_upsert_quality_and_error_code(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1, quality="good")], ts=1000.0)]))
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1, quality="bad", error_code=10)], ts=2000.0)
    ]))

    row = _query_latest(db_path, "dev_1", "p1")
    assert row[1] == "bad"
    assert row[3] == 10


def test_upsert_value_text(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1, value_text="RUN")], ts=1000.0)
    ]))
    row = _query_latest(db_path, "dev_1", "p1")
    assert row[2] == "RUN"


@pytest.mark.parametrize("value", [True, False, 42, 3.14, "abc", None])
def test_value_types_roundtrip(storage, value):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", value)])]))
    row = _query_latest(db_path, "dev_1", "p1")
    assert json.loads(row[0]) == value


def test_offline_reading_syncs_bad_quality(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1, quality="good")], ts=1000.0)]))
    asyncio.run(s.save_batch([
        _reading(
            points=[_point("p1", None, quality="bad", error_code=10)],
            status="offline",
            ts=2000.0,
        )
    ]))
    row = _query_latest(db_path, "dev_1", "p1")
    assert json.loads(row[0]) is None
    assert row[1] == "bad"
    assert row[3] == 10


def test_data_fallback_path(storage):
    s, db_path = storage
    asyncio.run(s.save_batch([_reading(points=[], data={"p1": 99, "p2": 88}, ts=1000.0)]))
    row = _query_latest(db_path, "dev_1", "p1")
    assert row is not None
    assert json.loads(row[0]) == 99
    assert row[1] == "good"


def test_backfill_from_new_format(storage):
    s, db_path = storage
    # 先写 readings，再删除 latest_values 模拟升级场景
    asyncio.run(s.save_batch([_reading(
        points=[_point("p1", 1), _point("p2", 2)], ts=1000.0
    )]))
    async def _clear():
        async with aiosqlite.connect(db_path) as db:
            await db.execute("DELETE FROM latest_values")
            await db.commit()
    asyncio.run(_clear())

    s2 = SQLiteStorage()
    asyncio.run(s2.initialize({"database": db_path}))
    try:
        row = _query_latest(db_path, "dev_1", "p1")
        assert row is not None
        assert json.loads(row[0]) == 1
        assert row[4] == 1000.0  # changed_at = 回填读数的 timestamp
    finally:
        asyncio.run(s2.close())


def test_backfill_from_legacy_data_format(storage):
    s, db_path = storage
    async def _insert_legacy():
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO readings (asset, timestamp, service_name, data, tags, standard_points, device_status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("legacy_dev", 1500.0, "legacy", json.dumps({"p1": 77}), "[]", None, "online"),
            )
            await db.execute("DELETE FROM latest_values")
            await db.commit()
    asyncio.run(_insert_legacy())

    s2 = SQLiteStorage()
    asyncio.run(s2.initialize({"database": db_path}))
    try:
        row = _query_latest(db_path, "legacy_dev", "p1")
        assert row is not None
        assert json.loads(row[0]) == 77
        assert row[1] == "good"
    finally:
        asyncio.run(s2.close())


def test_backfill_skips_when_table_nonempty(storage):
    s, db_path = storage
    # 先建立非空 latest_values
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    # 再用独立连接插入一条更晚的 readings 行
    async def _insert_later():
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                "INSERT INTO readings (asset, timestamp, service_name, data, tags, standard_points, device_status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("dev_1", 2000.0, "test", "", "[]",
                 json.dumps([{"point_name": "p1", "value": 999, "quality": "good"}]), "online"),
            )
            await db.commit()
    asyncio.run(_insert_later())

    s2 = SQLiteStorage()
    asyncio.run(s2.initialize({"database": db_path}))
    try:
        row = _query_latest(db_path, "dev_1", "p1")
        assert json.loads(row[0]) == 1  # 保持原值，不被回填覆盖
    finally:
        asyncio.run(s2.close())


def test_transaction_atomicity_on_failure(storage):
    """latest_values UPSERT 失败时 readings 也应回滚（同事务）。"""
    s, db_path = storage
    async def _do():
        async with aiosqlite.connect(db_path) as db:
            # 制造冲突：用一个 CHECK 约束违规的值使 UPSERT 失败
            await db.execute("CREATE TRIGGER fail_upsert BEFORE INSERT ON latest_values BEGIN SELECT RAISE(ABORT, 'forced'); END")
            await db.commit()
        with pytest.raises(Exception):
            await s.save_batch([_reading(points=[_point("p1", 1)])])
        async with aiosqlite.connect(db_path) as db:
            async with db.execute("SELECT COUNT(*) FROM readings") as cur:
                assert (await cur.fetchone())[0] == 0
    asyncio.run(_do())
