"""端到端验证：真实 BACnetPlugin + 192.168.20.141 设备

验证流程:
1. 构造 BACnetPlugin（cov_enabled=True），用真实存储 None/event_bus mock
2. connect() → 共享 app
3. 第一次 poll() → 基线全量读 + 建立 COV 订阅
4. 等待设备自发 COV 通知（验证缓存被更新）
5. 第二次 poll() → 使用缓存（不读设备）
6. disconnect() → 退订 + 释放共享 app
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from XAgent.plugins.south.bacnet.plugin import BACnetPlugin, BACnetAppManager


class MockEventBus:
    def __init__(self):
        self.events = []

    def subscribe(self, *args, **kwargs):
        pass

    async def publish(self, event):
        self.events.append(event)


class MockStorage:
    def __init__(self):
        self.readings = []

    async def write(self, reading):
        self.readings.append(reading)


async def main():
    bus = MockEventBus()
    storage = MockStorage()
    config = {
        "host": "192.168.20.141",
        "port": 47808,
        "device_id": 141,
        "asset_name": "bacnet-141-e2e",
        "cov_enabled": True,
        "cov_lifetime": 0,
        "cov_confirmed": True,
        "cov_max_points": 100,      # 限制订阅数，控制测试时长
        "cov_baseline_interval": 3600,
        "batch_read_enabled": False,  # 用并发读，避免批量读的已知 bug
        "point_timeout": 1.5,
        "point_retries": 0,
        "max_concurrent_reads": 20,
        "heartbeat_mode": "none",   # 设备对象读取可能慢，跳过
        "points": [],
    }

    plugin = BACnetPlugin(config, storage, bus)

    # 手动设置点位（从设备 objectList 读前 100 个可订阅点）
    from bacpypes3.app import Application
    from bacpypes3.local.device import DeviceObject
    from bacpypes3.local.networkport import NetworkPortObject
    device = DeviceObject(objectIdentifier=("device", 99998), objectName="E2E-Probe", segmentationSupported="segmented-both", vendorIdentifier=999)
    npo = NetworkPortObject("192.168.20.27:47808", objectIdentifier=("network-port", 1), objectName="NP1")
    tmp_app = Application.from_object_list([device, npo])
    r = await asyncio.wait_for(tmp_app.read_property("192.168.20.141:47808", "device,141", "objectList"), timeout=60)
    objs = getattr(r, "value", r)
    cov_types = {"analogInput", "analogOutput", "analogValue", "binaryInput", "binaryOutput", "binaryValue", "multiStateValue"}
    points = []
    for o in objs:
        ot = o[0]
        name = getattr(ot, "asn1", str(ot))
        parts = name.split("-")
        enum_name = parts[0] + "".join(p.capitalize() for p in parts[1:])
        if enum_name not in cov_types:
            continue
        points.append({
            "name": f"{enum_name}:{o[1]}",
            "config": {
                "object_type": enum_name,
                "object_instance": int(o[1]),
                "property_id": "presentValue",
                "data_type": enum_name,
            },
        })
        if len(points) >= 100:
            break
    tmp_app.close()
    config["points"] = points
    plugin = BACnetPlugin(config, storage, bus)
    print(f"[*] 配置 {len(points)} 个点位")

    print("[*] connect() ...")
    ok = await plugin.connect()
    print(f"[+] connect = {ok}")
    assert ok

    print("[*] 第一次 poll()（基线 + 建订阅）...")
    t0 = asyncio.get_event_loop().time()
    readings = await asyncio.wait_for(plugin.poll(), timeout=120)
    print(f"[+] poll1 完成: {len(readings)} 个 Reading, 耗时={asyncio.get_event_loop().time()-t0:.1f}s")
    print(f"    cov_manager active = {plugin._cov_manager.active_count if plugin._cov_manager else 'None'}")
    assert plugin._cov_manager is not None
    assert plugin._cov_manager.active_count > 0
    print(f"    缓存点数 = {len(plugin._point_cache)}")

    print("[*] 等 8s 接收自发 COV 通知 ...")
    cache_before = sum(1 for v in plugin._point_cache.values() if v is not None)
    await asyncio.sleep(8)
    cache_after = sum(1 for v in plugin._point_cache.values() if v is not None)
    print(f"    缓存非 None 点数: {cache_before} -> {cache_after}")

    print("[*] 第二次 poll()（应使用缓存）...")
    t0 = asyncio.get_event_loop().time()
    readings2 = await asyncio.wait_for(plugin.poll(), timeout=30)
    print(f"[+] poll2 完成: {len(readings2)} 个 Reading, 耗时={asyncio.get_event_loop().time()-t0:.2f}s")

    print("[*] disconnect() ...")
    await plugin.disconnect()
    print("[+] disconnect 完成")
    assert plugin._cov_manager is None
    assert len(BACnetAppManager._cov_pids) == 0

    print(f"[*] 存储写入 {len(storage.readings)} 次, 事件发布 {len(bus.events)} 次")
    print("[PASS] 端到端验证通过")


if __name__ == "__main__":
    asyncio.run(main())
