"""真实 3000 点设备 COV 订阅压测脚本

用法:
  python tests/integration_cov_3000pts.py 100    # 订阅前 100 点
  python tests/integration_cov_3000pts.py 0      # 全量订阅（约 2980 点）
"""
import asyncio
import sys
import time
from pathlib import Path
from collections import Counter

from bacpypes3.app import Application
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.pdu import Address

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
import importlib.util
cov_path = Path(__file__).parent.parent / "src" / "XAgent" / "plugins" / "south" / "bacnet" / "cov.py"
spec = importlib.util.spec_from_file_location("bacnet_cov_3000", cov_path)
cov_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cov_mod)
BACnetCOVManager = cov_mod.BACnetCOVManager

LOCAL_IP = "192.168.20.27"
PORT = 47809
TARGET = "192.168.20.141:47808"
DEVICE_OBJ = "device,141"

# 可订阅的对象类型（COV 通常只支持 AI/AO/AV/BI/BO/BV/MSV）
COV_TYPES = {
    "analog-input", "analog-output", "analog-value",
    "binary-input", "binary-output", "binary-value",
    "multi-state-value", "integer-value", "positive-integer-value",
}


async def get_points(app, limit):
    r = await asyncio.wait_for(app.read_property(TARGET, DEVICE_OBJ, "objectList"), timeout=60)
    objs = getattr(r, "value", r)
    points = []
    for o in objs:
        ot = o[0]
        name = getattr(ot, "asn1", str(ot))
        if name not in COV_TYPES:
            continue
        obj_type = name.replace("-", "").lower()
        # 转成小驼峰枚举名
        parts = name.split("-")
        enum_name = parts[0] + "".join(p.capitalize() for p in parts[1:])
        points.append({
            "name": f"{name}:{o[1]}",
            "object_type": enum_name,
            "object_instance": int(o[1]),
            "property_id": "presentValue",
        })
        if limit > 0 and len(points) >= limit:
            break
    return points


async def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 100

    device = DeviceObject(
        objectIdentifier=("device", 99999),
        objectName="COV-Stress-Test",
        maxApduLengthAccepted=1024,
        segmentationSupported="segmented-both",
        vendorIdentifier=999,
    )
    npo = NetworkPortObject(f"{LOCAL_IP}:{PORT}", objectIdentifier=("network-port", 1), objectName="NP1")
    app = Application.from_object_list([device, npo])

    print(f"[*] 读取设备点位列表 (limit={limit}) ...")
    all_points = await get_points(app, limit)
    print(f"[+] 可订阅点位: {len(all_points)}")

    acquired = []
    released = []
    notifications = []

    def acquire():
        acquired.append(len(acquired) + 1)
        return len(acquired)

    async def on_value(name, value, prop_id):
        if prop_id == "present-value":
            notifications.append((name, value))

    mgr = BACnetCOVManager(
        app=app,
        address=Address(TARGET),
        on_value=on_value,
        acquire_pid=acquire,
        release_pid=lambda pid: released.append(pid),
        max_points=0,
        lifetime=0,
        confirmed=True,
        concurrency=20,
    )

    print("[*] 建立订阅（限流 20）...")
    t0 = time.time()
    await asyncio.wait_for(mgr.start(all_points), timeout=180)
    elapsed = time.time() - t0
    print(f"[+] 订阅完成: active={mgr.active_count}, failed={len(mgr.failed_points)}, 耗时={elapsed:.1f}s")
    if mgr.failed_points:
        print(f"    失败样本: {list(mgr.failed_points)[:10]}")

    # 读取部分点的当前值，验证订阅后基线读仍正常
    sample = all_points[:3]
    for p in sample:
        oid = f"{p['object_type']},{p['object_instance']}"
        try:
            v = await asyncio.wait_for(app.read_property(TARGET, oid, "presentValue"), timeout=5)
            print(f"    基线读 {oid} = {v!r}")
        except BaseException as exc:
            print(f"    基线读 {oid} 失败: {type(exc).__name__}: {exc!r}")

    print("[*] 等待 10s 观察自发通知 ...")
    await asyncio.sleep(10)
    print(f"[*] 收到 {len(notifications)} 条 presentValue 通知")
    if notifications:
        print(f"    样本: {notifications[:5]}")

    print("[*] 退订 ...")
    t0 = time.time()
    await asyncio.wait_for(mgr.stop(), timeout=180)
    elapsed = time.time() - t0
    print(f"[+] 退订完成: 耗时={elapsed:.1f}s, released={len(released)}")
    assert mgr.active_count == 0
    assert set(released) == set(acquired)
    print("[PASS] 订阅/退订压测通过")
    app.close()


if __name__ == "__main__":
    asyncio.run(main())
