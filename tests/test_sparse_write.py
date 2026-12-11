"""Stage 4 稀疏写测试：readings 只写变化点。

覆盖:
- write_full_snapshot=True（默认）: 行为与 Stage 3 一致，每轮写全量;
- 稀疏模式首轮: 全量写;
- 稀疏模式值变化: 只写变化点;
- 稀疏模式值未变且未到心跳: 不写 readings，但 latest_values 仍更新;
- 稀疏模式心跳到期: 写全量快照;
- 多设备稀疏快照隔离;
- 稀疏模式下 latest_values 始终全量当前值;
- 回滚脚本: 从 latest_values 重建全量 readings 快照。
"""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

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
        "point_name": name, "value": value, "quality": quality, "metadata": metadata,
    }


def _reading(asset="dev_1", points=None, status="online", ts=1000.0):
    points = points if points is not None else []
    return Reading(
        asset=asset, timestamp=ts, service_name="test",
        data={p["point_name"]: p["value"] for p in points},
        tags=[], standard_points=points, device_status=status,
    )


@pytest.fixture()
def sparse_storage():
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "test.db")
        asyncio.run(s.initialize({
            "database": db_path,
            "write_full_snapshot": False,
            "dedup_heartbeat_interval": 100,
        }))
        yield s, db_path
        asyncio.run(s.close())


@pytest.fixture()
def full_storage():
    s = SQLiteStorage()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "test.db")
        asyncio.run(s.initialize({"database": db_path}))
        yield s, db_path
        asyncio.run(s.close())


def _readings_rows(db_path):
    async def _do():
        async with aiosqlite.connect(db_path) as db:
            async with db.execute(
                "SELECT timestamp, standard_points FROM readings ORDER BY timestamp"
            ) as cur:
                rows = await cur.fetchall()
            return [
                (ts, json.loads(sp) if sp else None)
                for ts, sp in rows
            ]
    return asyncio.run(_do())


def test_full_mode_writes_every_point(full_storage):
    s, db_path = full_storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1), _point("p2", 2)], ts=1000.0)]))
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1), _point("p2", 2)], ts=2000.0)]))
    rows = _readings_rows(db_path)
    assert len(rows) == 2
    assert len(rows[0][1]) == 2


def test_sparse_first_write_full(sparse_storage):
    s, db_path = sparse_storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1), _point("p2", 2)], ts=1000.0)]))
    rows = _readings_rows(db_path)
    assert len(rows) == 1
    assert len(rows[0][1]) == 2  # 首次全量


def test_sparse_only_changed_points(sparse_storage):
    s, db_path = sparse_storage
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1), _point("p2", 2), _point("p3", 3)], ts=1000.0)
    ]))
    # 只有 p2 变化
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1), _point("p2", 99), _point("p3", 3)], ts=2000.0)
    ]))
    rows = _readings_rows(db_path)
    assert len(rows) == 2
    changed = {p["point_name"] for p in rows[1][1]}
    assert changed == {"p2"}
    assert rows[1][1][0]["value"] == 99


def test_sparse_unchanged_skips_readings_but_updates_latest(sparse_storage):
    s, db_path = sparse_storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1000.0)]))
    # 值未变、未到心跳
    result = asyncio.run(s.save_batch([_reading(points=[_point("p1", 1)], ts=1050.0)]))
    rows = _readings_rows(db_path)
    assert len(rows) == 1  # readings 未增加
    assert result == 0  # 返回 0 条写入
    # latest_values 仍更新 seen_at
    async def _do():
        async with aiosqlite.connect(db_path) as db:
            async with db.execute(
                "SELECT seen_at FROM latest_values WHERE asset='dev_1' AND point_name='p1'"
            ) as cur:
                return (await cur.fetchone())[0]
    assert asyncio.run(_do()) == 1050.0


def test_sparse_heartbeat_writes_full(sparse_storage):
    s, db_path = sparse_storage
    # 心跳周期 100s，首次 t=1000，第二次 t=1100 触发全量
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1), _point("p2", 2)], ts=1000.0)
    ]))
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1), _point("p2", 2)], ts=1100.0)
    ]))
    rows = _readings_rows(db_path)
    assert len(rows) == 2
    assert len(rows[1][1]) == 2  # 全量快照


def test_sparse_multiple_assets_isolated(sparse_storage):
    s, db_path = sparse_storage
    asyncio.run(s.save_batch([
        _reading(asset="dev_1", points=[_point("p1", 1)], ts=1000.0),
        _reading(asset="dev_2", points=[_point("p2", 2)], ts=1000.0),
    ]))
    asyncio.run(s.save_batch([
        _reading(asset="dev_1", points=[_point("p1", 1)], ts=1050.0),
        _reading(asset="dev_2", points=[_point("p2", 99)], ts=1050.0),
    ]))
    rows = _readings_rows(db_path)
    # dev_1: 1 条（未变跳过）; dev_2: 2 条（p2 变化）
    assert len(rows) == 3


def test_sparse_latest_always_full(sparse_storage):
    s, db_path = sparse_storage
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1), _point("p2", 2)], ts=1000.0)
    ]))
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 99), _point("p2", 2)], ts=2000.0)
    ]))
    snap = asyncio.run(s.get_latest_snapshot("dev_1"))
    assert snap.data == {"p1": 99, "p2": 2}  # 始终全量


def test_sparse_quality_change_is_change(sparse_storage):
    s, db_path = sparse_storage
    asyncio.run(s.save_batch([_reading(points=[_point("p1", 1, quality="good")], ts=1000.0)]))
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1, quality="bad", error_code=10)], ts=1050.0)
    ]))
    rows = _readings_rows(db_path)
    assert len(rows) == 2
    assert rows[1][1][0]["quality"] == "bad"


def test_rebuild_script_from_latest(sparse_storage):
    """回滚脚本：从 latest_values 重建全量 readings 快照。"""
    s, db_path = sparse_storage
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 1), _point("p2", 2)], ts=1000.0)
    ]))
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 99), _point("p2", 2)], ts=1100.0)
    ]))
    asyncio.run(s.save_batch([
        _reading(points=[_point("p1", 99), _point("p2", 2)], ts=1200.0)
    ]))  # 未变+未到心跳，不写 readings

    # 加载回滚脚本
    script_path = Path(__file__).parent.parent / "scripts" / "rebuild_readings_from_latest.py"
    spec = importlib.util.spec_from_file_location("rebuild_readings", script_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    asyncio.run(mod.rebuild(db_path))

    rows = _readings_rows(db_path)
    assert len(rows) >= 2
    last = rows[-1][1]
    assert len(last) == 2  # 全量快照
    assert {p["point_name"]: p["value"] for p in last} == {"p1": 99, "p2": 2}
