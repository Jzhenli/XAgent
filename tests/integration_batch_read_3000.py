"""真实设备 3000 点批量读压测。"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
from XAgent.plugins.south.bacnet.plugin import BACnetPlugin

TARGET = "192.168.20.141:47808"


class MockBus:
    def subscribe(self, *a, **k): pass
    async def publish(self, e): pass


async def main():
    # 取全量点位
    from bacpypes3.app import Application
    from bacpypes3.local.device import DeviceObject
    from bacpypes3.local.networkport import NetworkPortObject
    dev = DeviceObject(objectIdentifier=("device", 99995), objectName="BatchFull", segmentationSupported="segmented-both", vendorIdentifier=999)
    npo = NetworkPortObject("192.168.20.27:47809", objectIdentifier=("network-port", 1), objectName="NP1")
    tmp = Application.from_object_list([dev, npo])
    r = await asyncio.wait_for(tmp.read_property(TARGET, "device,141", "objectList"), timeout=60)
    objs = getattr(r, "value", r)
    valid = {"analogInput", "analogOutput", "analogValue", "binaryInput", "binaryOutput", "binaryValue", "multiStateValue", "integerValue", "positiveIntegerValue"}
    points = []
    for o in objs:
        ot = o[0]
        name = getattr(ot, "asn1", str(ot))
        parts = name.split("-")
        enum = parts[0] + "".join(p.capitalize() for p in parts[1:])
        if enum not in valid:
            continue
        points.append({"name": f"{enum}:{o[1]}", "config": {"object_type": enum, "object_instance": int(o[1]), "property_id": "presentValue", "data_type": enum}})
    tmp.close()
    print(f"[*] 点位总数: {len(points)}")

    config = {
        "host": "192.168.20.141", "port": 47808, "device_id": 141,
        "asset_name": "batch-full-141", "cov_enabled": False,
        "batch_read_enabled": True, "batch_size": 100,
        "point_timeout": 3.0, "point_retries": 0, "max_concurrent_reads": 20,
        "heartbeat_mode": "none", "points": points,
    }
    plugin = BACnetPlugin(config, None, MockBus())
    assert await plugin.connect()
    plugin._setup_point_mappings()

    t0 = time.time()
    data = await asyncio.wait_for(plugin._read_points_batch(), timeout=180)
    elapsed = time.time() - t0
    non_none = sum(1 for v in data.values() if v is not None)
    print(f"[+] 批量读 {len(data)} 点: 非 None {non_none}, 耗时 {elapsed:.1f}s")

    await plugin.disconnect()
    assert non_none >= len(points) * 0.9, "应读到至少 90% 点位"
    print("[PASS] 全量批量读压测通过")


if __name__ == "__main__":
    asyncio.run(main())
