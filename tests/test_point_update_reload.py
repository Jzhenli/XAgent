"""点位更新是否需要重载插件的回归测试。

规则：metadata/description/tags 更新不重载；配置字段更新重载；显式 reload 覆盖自动判断。
"""
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from XAgent.xcore.services.config_service import ConfigService, NON_RELOAD_POINT_FIELDS


class FakeRepo:
    def __init__(self):
        self.device = SimpleNamespace(
            points=[{"name": "ai1", "config": {"object_instance": 1},
                     "metadata": {}, "description": "", "tags": []}],
            enabled=True,
        )
        self.updated = []

    async def get_device(self, asset):
        return self.device

    async def update_point(self, asset, point_name, updates, user):
        self.updated.append((asset, point_name, updates, user))
        self.device.points[0].update(updates)


class FakeAudit:
    async def log_action(self, **kwargs):
        pass


def make_service():
    repo = FakeRepo()
    service = ConfigService(repo, FakeAudit(), plugin_loader=object())
    calls = []

    async def fake_reload(device):
        calls.append(device)

    service._reload_device_plugin = fake_reload
    return service, calls


def test_non_reload_fields_do_not_reload_plugin():
    service, calls = make_service()
    asyncio.run(service.update_point("dev", "ai1", {"metadata": {"priority": 8}}))
    assert calls == []

    service, calls = make_service()
    asyncio.run(service.update_point("dev", "ai1", {"description": "x", "tags": ["a"]}))
    assert calls == []


def test_config_fields_reload_plugin():
    service, calls = make_service()
    asyncio.run(service.update_point(
        "dev", "ai1", {"config": {"object_instance": 2}}
    ))
    assert len(calls) == 1


def test_mixed_fields_reload_plugin():
    service, calls = make_service()
    asyncio.run(service.update_point(
        "dev", "ai1", {"metadata": {"priority": 8}, "data_type": "float"}
    ))
    assert len(calls) == 1


def test_explicit_reload_overrides_auto_decision():
    service, calls = make_service()
    asyncio.run(service.update_point("dev", "ai1", {"metadata": {"priority": 8}}, reload=True))
    assert len(calls) == 1

    service, calls = make_service()
    asyncio.run(service.update_point(
        "dev", "ai1", {"config": {"object_instance": 2}}, reload=False
    ))
    assert calls == []


def test_non_reload_fields_constant():
    assert NON_RELOAD_POINT_FIELDS == {"metadata", "description", "tags"}
