"""BACnet 写路径请求级 priority 回归测试

覆盖:
- write_setpoint 请求级 priority 显式覆盖点位配置 write_priority;
- 请求级非法 priority 直接失败（不静默降级到设备默认 16）;
- priority=None 时回退点位静态配置;
- CommandExecutor 分发层从 command.parameters 透传 priority;
- 请求携带 priority 打到 3 参数插件时显式失败（TypeError 上抛）。
"""
import asyncio
import os
import sys
import pytest
from typing import Any, Dict, Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from XAgent.plugins.south.bacnet.plugin import BACnetPlugin
from XAgent.xcore.api.models.command import CommandStatus, ControlCommand
from XAgent.xcore.api.services.command_executor import CommandExecutor
from XAgent.xcore.core.plugin import PluginType


class FakeBACnetApp:
    """记录 write_property 调用参数的假应用"""

    def __init__(self):
        self.calls = []

    async def write_property(
        self, device_address, object_identifier, property_id, value, priority=None
    ):
        self.calls.append(
            {
                "device_address": device_address,
                "object_identifier": object_identifier,
                "property_id": property_id,
                "value": value,
                "priority": priority,
            }
        )
        return object_identifier


def _plugin(write_priority: Any = None) -> BACnetPlugin:
    plugin = BACnetPlugin.__new__(BACnetPlugin)
    plugin._connected = True
    plugin._app = FakeBACnetApp()
    plugin._host = "192.168.1.10"
    plugin._port = 47808
    plugin._write_timeout = 5.0
    config: Dict[str, Any] = {"object_type": "analogValue", "object_instance": 1}
    if write_priority is not None:
        config["write_priority"] = write_priority
    plugin._write_points = {
        "temp_setpoint": {
            "name": "temp_setpoint",
            "object_type": "analogValue",
            "object_instance": 1,
            "property_id": "presentValue",
            "config": config,
        }
    }
    # 恒等反变换，绕开 transformer 依赖
    plugin._reverse_transform_value = lambda value, point_config: value
    plugin._point_cache = {}
    plugin._cov_updates_during_baseline = set()

    async def noop_on_write_completed(asset, data, tags=None):
        return True

    plugin.on_write_completed = noop_on_write_completed
    return plugin


def test_request_level_priority_overrides_point_config():
    plugin = _plugin(write_priority=16)
    result = asyncio.run(
        plugin.write_setpoint("dev1", "temp_setpoint", 24.5, priority=8)
    )
    assert result is True
    assert plugin._app.calls[0]["priority"] == 8


def test_request_level_priority_none_falls_back_to_config():
    plugin = _plugin(write_priority=5)
    result = asyncio.run(
        plugin.write_setpoint("dev1", "temp_setpoint", 24.5, priority=None)
    )
    assert result is True
    assert plugin._app.calls[0]["priority"] == 5


def test_invalid_request_level_priority_fails_write():
    plugin = _plugin(write_priority=None)
    for bad in (20, 0, "abc", True, 8.9):
        result = asyncio.run(
            plugin.write_setpoint("dev1", "temp_setpoint", 24.5, priority=bad)
        )
        assert result is False, f"priority={bad!r} should abort the write"
    assert plugin._app.calls == [], "write_property must not be called"


def test_no_priority_uses_device_default():
    plugin = _plugin(write_priority=None)
    result = asyncio.run(
        plugin.write_setpoint("dev1", "temp_setpoint", 24.5, priority=None)
    )
    assert result is True
    assert plugin._app.calls[0]["priority"] is None


def test_successful_write_updates_raw_cache_without_write_completed():
    plugin = _plugin(write_priority=16)
    calls = []

    async def record_write_completed(asset, data, tags=None):
        calls.append((asset, data))

    plugin.on_write_completed = record_write_completed
    plugin._reverse_transform_value = lambda value, point_config: value * 2

    result = asyncio.run(
        plugin.write_setpoint("dev1", "temp_setpoint", 24.5, priority=8)
    )

    assert result is True
    assert plugin._app.calls[0]["value"] == 49.0
    # 缓存保存设备原始值，后续 converter 才会做 scale/offset 正变换
    assert plugin._point_cache["temp_setpoint"] == 49.0
    assert "temp_setpoint" in plugin._cov_updates_during_baseline
    # 写完成通知统一由 CommandExecutor / COMMAND_RECEIVED 触发，插件不重复调用
    assert calls == []


def test_non_present_value_write_does_not_update_point_cache():
    plugin = _plugin(write_priority=None)
    plugin._reverse_transform_value = lambda value, point_config: value
    plugin._write_points["status_flags"] = {
        "name": "status_flags",
        "object_type": "analogValue",
        "object_instance": 2,
        "property_id": "status-flags",
        "config": {"object_type": "analogValue", "object_instance": 2},
    }

    result = asyncio.run(
        plugin.write_setpoint("dev1", "status_flags", 1)
    )

    assert result is True
    assert plugin._app.calls[0]["value"] == 1
    assert plugin._point_cache == {}


def test_failed_write_does_not_update_cache():
    plugin = _plugin(write_priority=None)
    calls = []

    async def record_write_completed(asset, data, tags=None):
        calls.append((asset, data))

    plugin.on_write_completed = record_write_completed

    async def failed_write(*args, **kwargs):
        return False

    plugin._write_point_value = failed_write

    result = asyncio.run(
        plugin.write_setpoint("dev1", "temp_setpoint", 24.5)
    )

    assert result is False
    assert plugin._point_cache == {}
    assert calls == []


def test_dispatcher_passes_priority_from_parameters():
    executor = CommandExecutor.__new__(CommandExecutor)
    executor.default_timeout = 5.0

    received = {}
    completed = []

    class FakePluginInstance:
        @staticmethod
        async def write_setpoint(asset, point, value, priority=None):
            received.update(asset=asset, point=point, value=value, priority=priority)
            return True

        @staticmethod
        async def on_write_completed(asset, data, tags=None):
            completed.append((asset, data))

    class FakePluginInfo:
        plugin_id = "bacnet_dev1"
        name = "bacnet"
        instance = FakePluginInstance()

    class FakeLoader:
        @staticmethod
        def get_plugins_by_type(_plugin_type):
            return [FakePluginInfo]

    executor._plugin_loader = FakeLoader()

    command = ControlCommand(
        command_id="cmd-1",
        target_service="bacnet",
        target_asset="dev1",
        operation="write_setpoint",
        parameters={"point": "temp_setpoint", "value": 24.5, "priority": 8},
    )
    result = asyncio.run(executor._dispatch_to_plugin(command))

    assert result is True
    assert received == {
        "asset": "dev1",
        "point": "temp_setpoint",
        "value": 24.5,
        "priority": 8,
    }
    assert completed == [("dev1", {"temp_setpoint": 24.5})]


def test_failed_command_does_not_emit_write_completed():
    executor = CommandExecutor.__new__(CommandExecutor)
    executor.default_timeout = 5.0
    completed = []

    class FakePluginInstance:
        @staticmethod
        async def write_setpoint(asset, point, value, priority=None):
            return True

        @staticmethod
        async def on_write_completed(asset, data, tags=None):
            completed.append((asset, data))

    class FakePluginInfo:
        plugin_id = "bacnet_dev1"
        name = "bacnet"
        instance = FakePluginInstance()

    class FakeLoader:
        @staticmethod
        def get_plugins_by_type(_plugin_type):
            return [FakePluginInfo]

    executor._plugin_loader = FakeLoader()
    command = ControlCommand(
        command_id="cmd-hard-timeout",
        target_service="bacnet",
        target_asset="dev1",
        operation="write_setpoint",
        parameters={"point": "temp_setpoint", "value": 24.5},
        status=CommandStatus.FAILED,
    )

    assert asyncio.run(executor._dispatch_to_plugin(command)) is True
    assert completed == []


def test_write_completed_sync_failure_does_not_fail_command():
    executor = CommandExecutor.__new__(CommandExecutor)
    executor.default_timeout = 5.0

    class FakePluginInstance:
        @staticmethod
        async def write_setpoint(asset, point, value, priority=None):
            return True

        @staticmethod
        async def on_write_completed(asset, data, tags=None):
            raise RuntimeError("storage unavailable")

    class FakePluginInfo:
        plugin_id = "bacnet_dev1"
        name = "bacnet"
        instance = FakePluginInstance()

    class FakeLoader:
        @staticmethod
        def get_plugins_by_type(_plugin_type):
            return [FakePluginInfo]

    executor._plugin_loader = FakeLoader()
    command = ControlCommand(
        command_id="cmd-sync-fail",
        target_service="bacnet",
        target_asset="dev1",
        operation="write_setpoint",
        parameters={"point": "temp_setpoint", "value": 24.5},
    )

    assert asyncio.run(executor._dispatch_to_plugin(command)) is True


def test_dispatcher_omits_priority_for_legacy_3arg_plugin():
    """请求未携带 priority 时，旧式 3 参数签名插件保持兼容"""
    executor = CommandExecutor.__new__(CommandExecutor)
    executor.default_timeout = 5.0

    received = {}

    class LegacyPluginInstance:
        @staticmethod
        async def write_setpoint(asset, point, value):
            received.update(asset=asset, point=point, value=value)
            return True

    class FakePluginInfo:
        plugin_id = "modbus_dev1"
        name = "modbus_tcp"
        instance = LegacyPluginInstance()

    class FakeLoader:
        @staticmethod
        def get_plugins_by_type(_plugin_type):
            return [FakePluginInfo]

    executor._plugin_loader = FakeLoader()

    command = ControlCommand(
        command_id="cmd-2",
        target_service="modbus_tcp",
        target_asset="dev1",
        operation="write_setpoint",
        parameters={"point": "p1", "value": 1},
    )
    result = asyncio.run(executor._dispatch_to_plugin(command))

    assert result is True
    assert received == {"asset": "dev1", "point": "p1", "value": 1}


def test_dispatcher_priority_on_legacy_3arg_plugin_fails():
    """请求携带 priority 打到未声明该参数的 3 参数插件时，
    调用以 TypeError 失败并向上传播，由 _execute_command 标记命令 FAILED"""
    executor = CommandExecutor.__new__(CommandExecutor)
    executor.default_timeout = 5.0

    class LegacyPluginInstance:
        @staticmethod
        async def write_setpoint(asset, point, value):
            return True

    class FakePluginInfo:
        plugin_id = "knx_dev1"
        name = "knx"
        instance = LegacyPluginInstance()

    class FakeLoader:
        @staticmethod
        def get_plugins_by_type(_plugin_type):
            return [FakePluginInfo]

    executor._plugin_loader = FakeLoader()

    command = ControlCommand(
        command_id="cmd-3",
        target_service="knx",
        target_asset="dev1",
        operation="write_setpoint",
        parameters={"point": "p1", "value": 1, "priority": 8},
    )

    with pytest.raises(TypeError):
        asyncio.run(executor._dispatch_to_plugin(command))
