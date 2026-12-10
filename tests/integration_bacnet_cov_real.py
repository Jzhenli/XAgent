"""真实设备 COV 集成验证脚本（不依赖 XAgent 包）

用法: python integration_bacnet_cov_real.py
设备: 192.168.20.20 (device,123)，可写点 analog-output,401
"""
import asyncio
from pathlib import Path
import sys

from bacpypes3.app import Application
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.pdu import Address

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

# 独立加载 cov.py
import importlib.util
cov_path = Path(__file__).parent.parent / "src" / "XAgent" / "plugins" / "south" / "bacnet" / "cov.py"
spec = importlib.util.spec_from_file_location("bacnet_cov_real", cov_path)
cov_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cov_mod)
BACnetCOVManager = cov_mod.BACnetCOVManager

LOCAL_IP = "192.168.20.27"
PORT = 47809
TARGET = "192.168.20.20:47808"
OBJID = "analog-output,401"


async def main():
    device = DeviceObject(
        objectIdentifier=("device", 99999),
        objectName="COV-Integration-Test",
        maxApduLengthAccepted=1024,
        segmentationSupported="noSegmentation",
        vendorIdentifier=999,
    )
    npo = NetworkPortObject(f"{LOCAL_IP}:{PORT}", objectIdentifier=("network-port", 1), objectName="NP1")
    app = Application.from_object_list([device, npo])

    acquired = []
    released = []
    values = []

    async def on_value(name, value, property_id):
        values.append((name, value, property_id))
        print(f"    [COV] {name}.{property_id} = {value!r}")

    mgr = BACnetCOVManager(
        app=app,
        address=Address(TARGET),
        on_value=on_value,
        acquire_pid=lambda: (acquired.append(len(acquired) + 1) or len(acquired)),
        release_pid=lambda pid: released.append(pid),
        max_points=0,
        lifetime=120,
        confirmed=True,
        concurrency=20,
    )

    points = [
        {"name": "ao401", "object_type": "analogOutput", "object_instance": 401, "property_id": "presentValue"},
        {"name": "ai301", "object_type": "analogInput", "object_instance": 301, "property_id": "presentValue"},
    ]
    await mgr.start(points)
    print(f"[+] 订阅建立: active={mgr.active_count}, failed={mgr.failed_points}")

    for value in (33.5, 44.5, 55.5):
        await asyncio.wait_for(
            app.write_property(TARGET, OBJID, "presentValue", value, priority=16), timeout=5
        )
        print(f"[*] 写入 {OBJID} = {value}")
        await asyncio.sleep(1.0)

    await asyncio.sleep(1)
    print(f"[*] 收到 {len(values)} 条通知: {values[:10]}")

    await mgr.stop()
    print(f"[+] 退订完成: released={released}")
    app.close()

    assert mgr.active_count == 0
    assert len(values) >= 1, "至少应收到一条 COV 通知"
    assert set(released) == set(acquired)
    print("[PASS] 真实设备 COV 集成验证通过")


if __name__ == "__main__":
    asyncio.run(main())
