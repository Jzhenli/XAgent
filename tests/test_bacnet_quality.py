"""BACnet 点位质量二态化测试（good/bad）。

覆盖:
- reliability=no-sensor / unknown-device / unreliable-other → bad + 专用错误码;
- statusFlags.fault / out-of-service → bad + 专用错误码;
- 值越界 → bad + 37（原 uncertain 改为 bad）;
- no-fault-detected / 无状态属性 → good（无 error_code）;
- 断连 / 无值 → bad + 10;
- COV 回调正确区分 presentValue / status-flags / reliability;
- plugin._on_cov_value 把状态写入 point.config 供 converter 读取;
- 错误码常量存在且不冲突。
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

from XAgent.plugins.south.bacnet.converter import BACnetConverter
from XAgent.plugins.south.bacnet.constants import INTERNAL_ERROR_CODES
from XAgent.plugins.south.bacnet.cov import BACnetCOVManager
from XAgent.plugins.south.bacnet.plugin import BACnetPlugin


class FakeEnum:
    """模拟 bacpypes3 枚举（asn1 属性）"""

    def __init__(self, text):
        self.asn1 = text
        self.name = text


def _config(**overrides):
    cfg = {
        "name": "ai1",
        "data_type": "analogInput",
        "config": {
            "object_type": "analogInput",
            "object_instance": 1,
            "property_id": "presentValue",
        },
        "metadata": {},
    }
    cfg["config"].update(overrides)
    return cfg


def _convert(converter, value=1.0, config=None):
    result = converter.convert(
        {"ai1": value}, [config or _config()], {"device_id": "dev", "connection_status": "connected"}
    )
    return result[0]


def test_error_codes_defined():
    for code in (32, 33, 34, 35, 36, 37):
        assert code in INTERNAL_ERROR_CODES
    assert INTERNAL_ERROR_CODES[32] == "sensor_fault"
    assert INTERNAL_ERROR_CODES[10] == "communication_disabled"


def test_normal_point_is_good():
    sp = _convert(BACnetConverter())
    assert sp["quality"] == "good"
    assert "error_code" not in sp["metadata"]


@pytest.mark.parametrize("reliability,code", [
    ("no-sensor", 32),
    (FakeEnum("no-sensor-alarm"), 32),
    ("unknown-device", 33),
    ("device-fault", 33),
    ("unreliable-other", 34),
])
def test_reliability_means_bad(reliability, code):
    sp = _convert(BACnetConverter(), config=_config(reliability=reliability))
    assert sp["quality"] == "bad"
    assert sp["metadata"]["error_code"] == code


def test_no_fault_detected_is_good():
    sp = _convert(BACnetConverter(), config=_config(reliability="no-fault-detected"))
    assert sp["quality"] == "good"


@pytest.mark.parametrize("flags,code", [
    (FakeEnum("fault"), 35),
    ("out-of-service", 36),
    (FakeEnum("in-alarm,out-of-service"), 36),
])
def test_status_flags_mean_bad(flags, code):
    sp = _convert(BACnetConverter(), config=_config(status_flags=flags))
    assert sp["quality"] == "bad"
    assert sp["metadata"]["error_code"] == code


def test_runtime_state_takes_priority():
    cfg = _config(reliability="no-sensor")  # 静态配置故障
    cfg["config"]["_runtime_reliability"] = "no-fault-detected"  # 运行时恢复
    sp = _convert(BACnetConverter(), config=cfg)
    assert sp["quality"] == "good"


def test_value_out_of_range_is_bad_not_uncertain():
    cfg = _config(min_value=0, max_value=100)
    sp = _convert(BACnetConverter(), value=200, config=cfg)
    assert sp["quality"] == "bad"
    assert sp["metadata"]["error_code"] == 37


def test_no_value_is_bad_10():
    sp = _convert(BACnetConverter(), value=None)
    assert sp["quality"] == "bad"
    assert sp["metadata"]["error_code"] == 10


def test_disconnected_is_bad_10():
    result = BACnetConverter().convert(
        {"ai1": 1.0}, [_config()], {"device_id": "dev", "connection_status": "disconnected"}
    )
    assert result[0]["quality"] == "bad"
    assert result[0]["metadata"]["error_code"] == 10


@pytest.mark.asyncio
async def test_cov_manager_forwards_all_properties():
    """COV manager 把 status-flags/reliability 也回调给上层（3 参数签名）。"""
    received = []

    async def on_value(name, value, prop_id):
        received.append((name, value, str(prop_id)))
        if len(received) >= 2:
            raise StopAsyncIteration  # 用于终止测试中的消费循环

    mgr = BACnetCOVManager(
        app=object(), address=object(), on_value=on_value,
        acquire_pid=lambda: 1, release_pid=lambda pid: None,
    )

    class FakeSCM:
        def __init__(self):
            self.items = [("status-flags", FakeEnum("fault")), ("present-value", 1.0)]

        async def get_value(self):
            if self.items:
                return self.items.pop(0)
            await asyncio.sleep(10)  # 不再有数据

    task = asyncio.create_task(mgr._consume("ai1", FakeSCM()))
    await asyncio.sleep(0.1)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    assert len(received) == 2
    assert received[0][2] == "status-flags"
    assert received[1][2] == "present-value"


@pytest.mark.asyncio
async def test_plugin_on_cov_value_writes_runtime_state():
    """plugin._on_cov_value 把状态写入 point.config，供 converter 读取。"""
    plugin = BACnetPlugin.__new__(BACnetPlugin)
    point = _config()
    plugin._point_map = {"ai1": {"name": "ai1", "property_id": "presentValue", "config": point}}
    plugin._point_cache = {}
    plugin._asset_name = "test"

    await plugin._on_cov_value("ai1", FakeEnum("no-sensor"), "reliability")
    assert point["_runtime_reliability"].asn1 == "no-sensor"
    assert "ai1" not in plugin._point_cache  # 状态属性不写值缓存

    await plugin._on_cov_value("ai1", FakeEnum("fault"), "status-flags")
    assert point["_runtime_status_flags"].asn1 == "fault"

    await plugin._on_cov_value("ai1", 1.0, "present-value")
    assert plugin._point_cache["ai1"] == 1.0

    # converter 能读到运行时状态并判为 bad
    result = BACnetConverter().convert(
        {"ai1": 1.0}, [point], {"device_id": "dev", "connection_status": "connected"}
    )
    assert result[0]["quality"] == "bad"
    assert result[0]["metadata"]["error_code"] == 32  # no-sensor 优先于 fault


@pytest.mark.asyncio
async def test_refresh_point_state_from_baseline_read():
    """基线读：_refresh_point_state 用 RPM 读状态属性并写入 point.config。"""
    plugin = BACnetPlugin.__new__(BACnetPlugin)
    point = _config()
    plugin._point_map = {
        "ai1": {
            "name": "ai1", "property_id": "presentValue", "config": point,
            "object_type": "analogInput", "object_instance": 1,
        }
    }
    plugin._point_timeout = 1.0
    plugin._host = "192.168.20.141"
    plugin._port = 47808

    class FakeApp:
        async def read_property_multiple(self, address, params):
            return [
                (object(), "status-flags", None, FakeEnum("fault")),
                (object(), "reliability", None, FakeEnum("no-sensor")),
            ]

    plugin._app = FakeApp()
    await plugin._refresh_point_state(
        plugin._point_map["ai1"], "192.168.20.141:47808", "analogInput,1"
    )

    assert point["_runtime_status_flags"].asn1 == "fault"
    assert point["_runtime_reliability"].asn1 == "no-sensor"

    result = BACnetConverter().convert(
        {"ai1": 1.0}, [point], {"device_id": "dev", "connection_status": "connected"}
    )
    assert result[0]["quality"] == "bad"
    assert result[0]["metadata"]["error_code"] == 32


@pytest.mark.asyncio
async def test_refresh_point_state_ignores_failures():
    """状态读取失败不影响主值：异常被吞掉，不抛错。"""
    plugin = BACnetPlugin.__new__(BACnetPlugin)
    point = _config()
    plugin._point_map = {"ai1": {"name": "ai1", "property_id": "presentValue", "config": point}}
    plugin._point_timeout = 1.0

    class FakeApp:
        async def read_property_multiple(self, address, params):
            raise asyncio.TimeoutError()

    plugin._app = FakeApp()
    await plugin._refresh_point_state(
        plugin._point_map["ai1"], "192.168.20.141:47808", "analogInput,1"
    )
    assert "_runtime_status_flags" not in point
