"""真实设备批量读验证：对比 _read_points_batch 与单点读结果一致。

用法: python tests/integration_batch_read_real.py
设备: 192.168.20.141 (device,141)
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from XAgent.plugins.south.bacnet.plugin import BACnetPlugin


class MockBus:
    def subscribe(self, *a, **k):
        pass
    async def publish(self, e):
        pass


async def main():
    config = {
        "host": "192.168.20.141",
        "port": 47808,
        "device_id": 141,
        "asset_name": "batch-test-141",
        "cov_enabled": False,
        "batch_read_enabled": True,
        "batch_size": 50,
        "point_timeout": 2.0,
        "point_retries": 0,
        "max_concurrent_reads": 20,
        "heartbeat_mode": "none",
        "points": [],
    }
    plugin = BACnetPlugin(config, None, MockBus())

    # 从设备读取真实点位作为测试集
    from bacpypes3.app import Application
    from bacpypes3.local.device import DeviceObject
    from bacpypes3.local.networkport import NetworkPortObject
    dev = DeviceObject(objectIdentifier=("device", 99996), objectName="Batch-Probe", segmentationSupported="segmented-both", vendorIdentifier=999)
    npo = NetworkPortObject("192.168.20.27:47809", objectIdentifier=("network-port", 1), objectName="NP1")
    tmp = Application.from_object_list([dev, npo])
    r = await asyncio.wait_for(tmp.read_property("192.168.20.141:47808", "device,141", "objectList"), timeout=60)
    objs = getattr(r, "value", r)
    valid = {"analogInput", "analogOutput", "analogValue", "binaryInput", "binaryOutput", "binaryValue", "multiStateValue", "integerValue", "positiveIntegerValue"}
    points = []
    for o in objs:
        ot = o[0]
        name = getattr(ot, "asn1", str(ot))
        parts = name.split("-")
        enum_name = parts[0] + "".join(p.capitalize() for p in parts[1:])
        if enum_name not in valid:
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
        if len(points) >= 120:
            break
    tmp.close()
    config["points"] = points
    plugin = BACnetPlugin(config, None, MockBus())
    print(f"[*] 测试 {len(points)} 个点位")

    ok = await plugin.connect()
    assert ok
    plugin._setup_point_mappings()

    # 1) 探测是否支持批量
    supports = await plugin._probe_device_capabilities()
    print(f"[*] 批量能力探测: {supports}")
    assert supports, "设备支持 ReadPropertyMultiple 但探测失败"

    # 2) 批量读
    batch_data = await asyncio.wait_for(plugin._read_points_batch(), timeout=60)
    non_none = sum(1 for v in batch_data.values() if v is not None)
    print(f"[+] 批量读: {len(batch_data)} 点, 非 None {non_none}")

    # 3) 单点读（并发）作为基准，取前 20 个点
    sample_names = plugin._point_order[:20]
    single_data = await asyncio.wait_for(plugin._read_points_concurrent(sample_names), timeout=60)
    print(f"[+] 单点读: {len(single_data)} 点")

    matches = 0
    mismatches = []
    for name in sample_names:
        bv = batch_data.get(name)
        sv = single_data.get(name)
        if bv == sv:
            matches += 1
        elif bv is None and sv is None:
            matches += 1
        else:
            mismatches.append((name, bv, sv))
    print(f"[*] 一致性: {matches}/{len(sample_names)}")
    if mismatches:
        print(f"    不一致样本: {mismatches[:5]}")

    await plugin.disconnect()

    assert non_none >= 10, "批量读应读到大部分点位"
    assert matches >= 15, "批量读与单点读结果应基本一致"
    print("[PASS] 批量读验证通过")


if __name__ == "__main__":
    asyncio.run(main())
