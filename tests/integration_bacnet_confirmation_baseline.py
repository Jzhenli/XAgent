"""对照实验（确定性）：不打补丁时，终态 future 收到迟到响应会抛 InvalidStateError。

与 integration_bacnet_confirmation_real.py 使用同一真机 app，
但确定性构造竞态：把已取消的 future 放进 _requests，直接触发 confirmation。
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from bacpypes3.app import Application
from bacpypes3.apdu import SimpleAckPDU
from bacpypes3.basetypes import ObjectIdentifier
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.pdu import Address

TARGET = "192.168.20.158"
LOCAL_ADDR = "192.168.20.27:47820"
DEVICE_OBJID = ObjectIdentifier("device,158")


def make_app():
    dev = DeviceObject(
        objectIdentifier=("device", 99997),
        objectName="confirmation-baseline-test",
        vendorIdentifier=999,
    )
    npo = NetworkPortObject(
        LOCAL_ADDR, objectIdentifier=("network-port", 1), objectName="NP1"
    )
    return Application.from_object_list([dev, npo])


async def main():
    # 不调用 patch_bacpypes()，使用库原始 confirmation
    app = make_app()
    address = Address(TARGET)
    try:
        loop = asyncio.get_running_loop()

        # 确定性构造：一个已取消的 future + 匹配的请求条目放在 _requests 里
        fut = loop.create_future()
        fut.cancel()  # 终态
        invoke_id = 77
        req = SimpleAckPDU()
        req.apduInvokeID = invoke_id
        app._requests[address] = [(req, fut)]

        # 构造一个匹配的迟到响应
        ack = SimpleAckPDU()
        ack.pduSource = address
        ack.apduInvokeID = invoke_id

        try:
            await app.confirmation(ack)
            print("[baseline] NO ERROR - unexpected (original confirmation should raise)")
        except asyncio.InvalidStateError as exc:
            print(f"[baseline] REPRODUCED InvalidStateError: {exc}")
    finally:
        app.close()


if __name__ == "__main__":
    asyncio.run(main())
