"""P0-1 回归测试：重连成功后重建 COV 订阅、避免 stale 缓存。"""
import asyncio
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from XAgent.plugins.south.bacnet.plugin import BACnetPlugin


class MockBus:
    def subscribe(self, *a, **k): pass
    async def publish(self, e): pass


class FakeCOVManager:
    def __init__(self):
        self.stopped = 0
        self.abandoned = 0
    async def stop(self):
        self.stopped += 1
    async def abandon(self):
        self.abandoned += 1


@pytest.mark.asyncio
async def test_reconnect_rebuilds_cov():
    plugin = BACnetPlugin(
        {"host": "192.168.20.141", "device_id": 141, "cov_enabled": True,
         "asset_name": "reconnect-test", "heartbeat_mode": "none", "points": []},
        None, MockBus(),
    )
    plugin._app = object()  # 模拟已连接（引用存在）
    plugin._connected = False
    fake_mgr = FakeCOVManager()
    plugin._cov_manager = fake_mgr
    plugin._cov_baseline_done = True
    plugin._point_cache = {"ai301": 42.0}

    async def fake_test():
        return True
    plugin._test_connection = fake_test

    ok = await plugin._ensure_connection()

    assert ok is True
    assert plugin._connected is True
    assert plugin._cov_manager is None
    assert plugin._cov_baseline_done is False
    assert plugin._point_cache == {}
    assert fake_mgr.abandoned == 1  # 走 abandon，不发退订请求
    assert fake_mgr.stopped == 0


@pytest.mark.asyncio
async def test_no_rebuild_when_cov_disabled():
    plugin = BACnetPlugin(
        {"host": "192.168.20.141", "device_id": 141, "cov_enabled": False,
         "asset_name": "no-cov-test", "heartbeat_mode": "none", "points": []},
        None, MockBus(),
    )
    plugin._app = object()
    plugin._connected = False
    plugin._cov_manager = FakeCOVManager()
    plugin._cov_baseline_done = True
    plugin._point_cache = {"ai301": 42.0}

    async def fake_test():
        return True
    plugin._test_connection = fake_test

    ok = await plugin._ensure_connection()
    assert ok is True
    assert plugin._cov_manager is not None  # 未启用 COV 不应被清理
    assert plugin._cov_baseline_done is True
