"""Application.confirmation 补丁测试：迟到响应不应触发 InvalidStateError。

用假 Application 类验证补丁逻辑，不污染真实 bacpypes3 类（避免影响其他测试）。
"""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from XAgent.xcore.services.bacnet_compat import _patch_application_confirmation


class FakeApplication:
    """模拟 bacpypes3 Application 的 _requests 结构与 confirmation。"""

    def __init__(self):
        self._requests = {}
        self.confirmation_calls = 0

    async def confirmation(self, apdu):
        """模拟库实现：按 invokeID 匹配后 set_result，终态 future 会抛 InvalidStateError。"""
        self.confirmation_calls += 1
        source = apdu.pduSource
        if source not in self._requests:
            return
        for req, fut in self._requests[source]:
            if req.apduInvokeID == apdu.apduInvokeID:
                fut.set_result(apdu)  # 终态 future 在此抛 InvalidStateError
                return


def _apdu(source="dev1", invoke_id=1):
    return SimpleNamespace(pduSource=source, apduInvokeID=invoke_id)


def test_patch_drops_done_future_before_confirmation():
    """已终态 future 在 confirmation 前被清理，迟到响应匹配不到，不抛异常。"""
    original = FakeApplication.confirmation
    _patch_application_confirmation(FakeApplication)

    app = FakeApplication()
    loop = asyncio.new_event_loop()
    try:
        done_future = loop.create_future()
        done_future.set_result("already done")
        req = SimpleNamespace(apduInvokeID=1)
        app._requests["dev1"] = [(req, done_future)]

        apdu = _apdu("dev1", 1)
        # 补丁应清理终态 future 后调用原 confirmation；原实现找不到匹配，静默返回
        loop.run_until_complete(app.confirmation(apdu))

        assert app._requests == {}  # 终态条目被清理
    finally:
        FakeApplication.confirmation = original  # 恢复，避免污染
        loop.close()


def test_patch_keeps_alive_future():
    """活跃 future 不被清理，正常响应仍可 set_result。"""
    original = FakeApplication.confirmation
    _patch_application_confirmation(FakeApplication)

    app = FakeApplication()
    loop = asyncio.new_event_loop()
    try:
        alive_future = loop.create_future()
        req = SimpleNamespace(apduInvokeID=2)
        app._requests["dev2"] = [(req, alive_future)]

        apdu = _apdu("dev2", 2)
        loop.run_until_complete(app.confirmation(apdu))

        assert alive_future.done() and alive_future.result() is apdu
        assert len(app._requests["dev2"]) == 1  # 活跃条目保留
    finally:
        FakeApplication.confirmation = original
        loop.close()


def test_patch_partial_cleanup_keeps_alive_futures():
    """同一 source 下 done/alive 混合时，只清理 done，保留 alive。"""
    original = FakeApplication.confirmation
    _patch_application_confirmation(FakeApplication)

    app = FakeApplication()
    loop = asyncio.new_event_loop()
    try:
        done_future = loop.create_future()
        done_future.set_result("done")
        alive_future = loop.create_future()
        req_done = SimpleNamespace(apduInvokeID=10)
        req_alive = SimpleNamespace(apduInvokeID=11)
        app._requests["dev4"] = [(req_done, done_future), (req_alive, alive_future)]

        # 响应匹配 alive 的 invokeID，应正常 set_result
        loop.run_until_complete(app.confirmation(_apdu("dev4", 11)))

        remaining = app._requests["dev4"]
        assert len(remaining) == 1
        assert remaining[0][1] is alive_future
        assert alive_future.done() and alive_future.result() is not None
    finally:
        FakeApplication.confirmation = original
        loop.close()


def test_patch_catches_invalid_state_error_fallback():
    """极窄窗口：检查后 future 被取消，set_result 抛错被兜底吞掉。"""
    # 构造一个 confirmation 直接对终态 future set_result 的场景，
    # 且 future 在补丁检查之后才变为终态——用自定义类模拟。
    class RacyApp(FakeApplication):
        async def confirmation(self, apdu):
            self.confirmation_calls += 1
            # 此时 future 尚未 done，补丁的清理不会移除它
            fut = self._requests[apdu.pduSource][0][1]
            fut.cancel()  # 检查之后才取消
            fut.set_result(apdu)  # 抛 InvalidStateError

    original = RacyApp.confirmation
    _patch_application_confirmation(RacyApp)

    app = RacyApp()
    loop = asyncio.new_event_loop()
    try:
        fut = loop.create_future()
        req = SimpleNamespace(apduInvokeID=3)
        app._requests["dev3"] = [(req, fut)]

        # 不应抛出 InvalidStateError
        loop.run_until_complete(app.confirmation(_apdu("dev3", 3)))
    finally:
        RacyApp.confirmation = original
        loop.close()
