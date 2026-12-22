"""真机验证 Application.confirmation 补丁效果。

设备: 192.168.20.158，本机 192.168.20.27，使用独立端口 47819 避免与运行中的服务冲突。

测试内容:
1. 只读探测设备（读 device objectName），确认真机可达
2. 打补丁后正常读属性，验证补丁不影响正常路径
3. 竞态场景：发起请求后立即取消 future，让真机响应迟到到达，
   验证不再出现 InvalidStateError / "Task exception was never retrieved"
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from bacpypes3.app import Application
from bacpypes3.local.device import DeviceObject
from bacpypes3.local.networkport import NetworkPortObject
from bacpypes3.basetypes import ObjectIdentifier
from bacpypes3.pdu import Address

TARGET = "192.168.20.158"
LOCAL_ADDR = "192.168.20.27:47819"
DEVICE_INSTANCE = 158
DEVICE_OBJID = ObjectIdentifier(f"device,{DEVICE_INSTANCE}")


def make_app():
    dev = DeviceObject(
        objectIdentifier=("device", 99998),
        objectName="confirmation-patch-test",
        vendorIdentifier=999,
    )
    npo = NetworkPortObject(
        LOCAL_ADDR, objectIdentifier=("network-port", 1), objectName="NP1"
    )
    return Application.from_object_list([dev, npo])


async def probe(app, address):
    """只读探测：读 device objectName。"""
    try:
        value = await asyncio.wait_for(
            app.read_property(address, DEVICE_OBJID, "objectName"),
            timeout=4,
        )
        print(f"[probe] OK device,{DEVICE_INSTANCE} objectName = {value!r}")
        return True
    except asyncio.TimeoutError:
        print("[probe] TIMEOUT - device did not respond")
        return False
    except Exception as exc:
        print(f"[probe] FAIL {type(exc).__name__}: {exc}")
        return False


async def main():
    from XAgent.xcore.services.bacnet_compat import patch_bacpypes

    app = make_app()
    address = Address(TARGET)
    try:
        online = await probe(app, address)
        if not online:
            print("[result] device unreachable, skip patch test")
            return

        # 应用补丁
        patch_bacpypes()
        print("[patch] applied")

        # 验证补丁不影响正常读取
        ok = await probe(app, address)
        print(f"[result] normal read after patch: {'OK' if ok else 'FAIL'}")

        # 竞态场景：捕获 asyncio 未处理异常
        errors = []
        loop = asyncio.get_running_loop()
        old_handler = loop.get_exception_handler()

        def handler(loop, context):
            exc = context.get("exception")
            if isinstance(exc, asyncio.InvalidStateError):
                errors.append(exc)
            if old_handler:
                old_handler(loop, context)

        loop.set_exception_handler(handler)
        try:
            for i in range(10):
                # read_property 是 coroutine，用 task 包装；取消 task 会连带
                # 取消其 await 的 app.request() future，模拟 poll task 被取消
                task = asyncio.create_task(
                    app.read_property(address, DEVICE_OBJID, "objectName")
                )
                await asyncio.sleep(0)  # 让 request 真正发出、future 进入 _requests
                task.cancel()  # 模拟 poll task 被取消：future 进入终态
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                await asyncio.sleep(0.2)  # 给真机响应迟到的时间
            await asyncio.sleep(1.0)  # 等待所有迟到响应处理完
        finally:
            loop.set_exception_handler(old_handler)

        print(f"[result] InvalidStateError count: {len(errors)}")

        # 确定性验证：构造终态 future 的迟到响应，补丁应静默处理
        from bacpypes3.apdu import SimpleAckPDU

        fut = loop.create_future()
        fut.cancel()  # 终态
        invoke_id = 77
        req = SimpleAckPDU()
        req.apduInvokeID = invoke_id
        app._requests[address] = [(req, fut)]
        ack = SimpleAckPDU()
        ack.pduSource = address
        ack.apduInvokeID = invoke_id
        try:
            await app.confirmation(ack)
            print("[result] deterministic stale-future case: PASS (no error)")
        except asyncio.InvalidStateError as exc:
            print(f"[result] deterministic stale-future case: FAIL - {exc}")

        print("[result] PASS" if not errors else "[result] FAIL - errors remain")
    finally:
        app.close()


if __name__ == "__main__":
    asyncio.run(main())
