"""BACnet multiState 状态文本（state_text）回归测试

覆盖:
- 发现侧: multiState 对象读取 stateText 属性并随发现结果返回, 非 multiState 不读取;
- 转换侧: presentValue 按 1-based 映射 value_text, 越界/缺失/脏数据降级;
- 写侧保持整数语义 (无文本反查), 本文件同时验证 raw_value 原样进入 metadata。
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from XAgent.plugins.south.bacnet.converter import BACnetConverter
from XAgent.xcore.services.device_discovery_service import DeviceDiscoveryService

STATE_TEXT = ["Off", "On", "Auto"]


# ---------- 发现侧 ----------

class FakeDiscoveryPlugin:
    """记录属性读取调用的假插件"""

    def __init__(self):
        self.calls = []

    async def read_property(self, object_type, object_instance, property_name):
        self.calls.append((object_type, object_instance, property_name))
        if property_name == "stateText":
            return list(STATE_TEXT)
        return f"{object_type}_{object_instance}"


def _service() -> DeviceDiscoveryService:
    # 跳过 __init__，避免依赖 bacpypes3 安装；被测逻辑均为实例纯逻辑
    return DeviceDiscoveryService.__new__(DeviceDiscoveryService)


@pytest.mark.parametrize(
    "object_type", ["multiStateInput", "multiStateOutput", "multiStateValue"]
)
def test_discovery_reads_state_text_for_multistate(object_type):
    """实现的三元组类型集合逐一锁定，防漏项"""
    service = _service()
    plugin = FakeDiscoveryPlugin()
    point = asyncio.run(
        service._read_single_object_properties(plugin, object_type, 1)
    )
    assert point is not None
    assert point["state_text"] == STATE_TEXT
    assert (object_type, 1, "stateText") in plugin.calls


def test_discovery_skips_state_text_for_non_multistate():
    service = _service()
    plugin = FakeDiscoveryPlugin()
    point = asyncio.run(
        service._read_single_object_properties(plugin, "analogValue", 1)
    )
    assert point is not None
    assert point["state_text"] is None
    assert all(name != "stateText" for _, _, name in plugin.calls)


def test_discovery_state_text_missing_returns_none():
    class NoStateTextPlugin(FakeDiscoveryPlugin):
        async def read_property(self, object_type, object_instance, property_name):
            if property_name == "stateText":
                return None  # 设备不支持该可选属性
            return f"{object_type}_{object_instance}"

    service = _service()
    point = asyncio.run(
        service._read_single_object_properties(NoStateTextPlugin(), "multiStateValue", 2)
    )
    assert point is not None
    assert point["state_text"] is None


def test_discovery_dirty_state_text_normalized_to_none():
    """stateText 返回非字符串列表时归一化为 None，不进发现结果"""

    class DirtyStateTextPlugin(FakeDiscoveryPlugin):
        async def read_property(self, object_type, object_instance, property_name):
            if property_name == "stateText":
                return ["On", 2]  # 模拟兼容实现返回脏数据
            return f"{object_type}_{object_instance}"

    service = _service()
    point = asyncio.run(
        service._read_single_object_properties(DirtyStateTextPlugin(), "multiStateValue", 3)
    )
    assert point is not None
    assert point["state_text"] is None


# ---------- 转换侧 ----------

def _convert(raw_value, state_text=None):
    converter = BACnetConverter()
    config = {
        "name": "ms1",
        "data_type": "multiStateValue",
        "config": {
            "object_type": "multiStateValue",
            "object_instance": 1,
        },
    }
    if state_text is not None:
        config["config"]["state_text"] = state_text
    return converter.convert(
        {"ms1": raw_value},
        [config],
        {"device_id": "dev1", "connection_status": "connected"},
    )[0]


def test_convert_translates_present_value_to_text():
    point = _convert(2, state_text=STATE_TEXT)
    assert point["metadata"]["state_text"] == STATE_TEXT
    assert point["metadata"]["value_text"] == "On"  # presentValue=2 -> [1]
    assert point["metadata"]["raw_value"] == 2


def test_convert_out_of_range_keeps_state_text_without_text():
    point = _convert(9, state_text=STATE_TEXT)
    assert point["metadata"]["state_text"] == STATE_TEXT
    # 越界降级：不写 value_text 键（与 error_code 的"无值不占位"风格一致）
    assert "value_text" not in point["metadata"]


def test_convert_without_state_text_outputs_nothing():
    point = _convert(1)  # 手动建点/旧点位：config 无 state_text
    assert "state_text" not in point["metadata"]
    assert "value_text" not in point["metadata"]


def test_convert_non_int_raw_value_skips_translation():
    # True/False 覆盖 bool 排除分支（bool 是 int 子类，需显式锁定不翻译）
    for raw in (None, 2.5, "2", True, False):
        point = _convert(raw, state_text=STATE_TEXT)
        assert point["metadata"]["state_text"] == STATE_TEXT
        assert "value_text" not in point["metadata"], f"raw={raw!r} must not translate"


def test_convert_dirty_state_text_degrades_silently():
    point = _convert(1, state_text=["On", 2])  # 非字符串元素视为脏数据
    assert "state_text" not in point["metadata"]
    assert "value_text" not in point["metadata"]
    # 点位值不受影响
    assert point["value"] == 1
