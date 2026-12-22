"""BACnet COV 订阅管理器单元测试

只依赖 bacpypes3 + pytest，不依赖 XAgent 项目模块。
"""
import asyncio
import sys
from pathlib import Path
from types import ModuleType

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

# cov.py 本身只依赖 bacpypes3，独立加载避免 XAgent 包 __init__ 触发缺失依赖
def _load_cov_module():
    module_path = Path(__file__).parent.parent / "src" / "XAgent" / "plugins" / "south" / "bacnet" / "cov.py"
    spec = __import__("importlib.util", fromlist=["spec_from_file_location"]).spec_from_file_location(
        "bacnet_cov_under_test", module_path
    )
    module = __import__("importlib.util", fromlist=["module_from_spec"]).module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cov_mod = _load_cov_module()
BACnetCOVManager = cov_mod.BACnetCOVManager


class FakeSCM:
    def __init__(self, app, address, objid, pid, confirmed, lifetime):
        self.objid = objid
        self.pid = pid
        self.confirmed = confirmed
        self.lifetime = lifetime
        self.entered = False
        self.exited = False
        self.exit_details = None
        self.queue = asyncio.Queue()

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, *args):
        self.exited = True
        self.exit_details = args

    async def get_value(self):
        item = await self.queue.get()
        if isinstance(item, BaseException):
            raise item
        return item

    async def put(self, item):
        await self.queue.put(item)


@pytest.fixture(autouse=True)
def patch_scm(monkeypatch):
    from bacpypes3.basetypes import ObjectIdentifier, ObjectType

    def fake_ensure_types(self):
        if self._object_identifier_cls is not None:
            return
        self._object_identifier_cls = ObjectIdentifier
        self._object_type_enum = ObjectType
        self._subscription_ctx_cls = FakeSCM

    monkeypatch.setattr(BACnetCOVManager, "_ensure_types", fake_ensure_types)


def make_manager(on_value=None, max_points=0, concurrency=20, batch_size=0):
    acquired = []
    released = []
    values = []

    def acquire():
        pid = len(acquired) + 1
        acquired.append(pid)
        return pid

    def release(pid):
        released.append(pid)

    async def default_on_value(name, value, property_id):
        values.append((name, value))

    mgr = BACnetCOVManager(
        app=object(),
        address=object(),
        on_value=on_value or default_on_value,
        acquire_pid=acquire,
        release_pid=release,
        max_points=max_points,
        concurrency=concurrency,
        batch_size=batch_size,
    )
    return mgr, acquired, released, values


def test_normalize_object_type():
    n = BACnetCOVManager.normalize_object_type
    assert n("analogInput") == "analogInput"
    assert n("analog-input") == "analogInput"
    assert n("analog_input") == "analogInput"
    assert n("multiStateValue") == "multiStateValue"
    assert n("multi-state-value") == "multiStateValue"


def test_object_identifier_uses_enum():
    from bacpypes3.basetypes import ObjectType

    mgr, _, _, _ = make_manager()
    oid = mgr._make_object_identifier({"object_type": "analogInput", "object_instance": 301})
    assert oid == (ObjectType.analogInput, 301)
    oid2 = mgr._make_object_identifier({"object_type": "analog-output", "object_instance": 401})
    assert oid2 == (ObjectType.analogOutput, 401)


def test_subscribe_and_notify():
    async def run():
        mgr, acquired, released, values = make_manager()
        points = [
            {"name": "ai301", "object_type": "analogInput", "object_instance": 301, "property_id": "presentValue"},
            {"name": "ao401", "object_type": "analogOutput", "object_instance": 401, "property_id": "presentValue"},
        ]
        await mgr.start(points)
        assert mgr.active_count == 2
        assert len(acquired) == 2
        assert "ai301" not in mgr.failed_points

        scm = mgr._scms["ai301"]
        scm_ao = mgr._scms["ao401"]
        await scm.put(("present-value", 42.5))
        await asyncio.sleep(0.05)
        assert ("ai301", 42.5) in values

        await mgr.stop()
        assert mgr.active_count == 0
        assert sorted(released) == sorted(acquired)
        # stop() 必须对每个 scm 调用 __aexit__（FakeSCM 里置 exited=True）
        assert scm.exited is True, "ai301 scm 未退订"
        assert scm_ao.exited is True, "ao401 scm 未退订"

    asyncio.run(run())


def test_subscribe_failure_degrades(monkeypatch):
    from bacpypes3.basetypes import ObjectIdentifier, ObjectType

    class FailingSCM(FakeSCM):
        async def __aenter__(self):
            raise RuntimeError("subscribe rejected")

    def failing_ensure_types(self):
        if self._object_identifier_cls is not None:
            return
        self._object_identifier_cls = ObjectIdentifier
        self._object_type_enum = ObjectType
        self._subscription_ctx_cls = FailingSCM

    async def run():
        monkeypatch.setattr(BACnetCOVManager, "_ensure_types", failing_ensure_types)
        mgr, acquired, released, _ = make_manager()
        points = [{"name": "bad", "object_type": "analogInput", "object_instance": 1}]
        await mgr.start(points)
        assert mgr.active_count == 0
        assert "bad" in mgr.failed_points
        assert len(acquired) == 1
        assert len(released) == 1

    asyncio.run(run())


def test_max_points_limit():
    async def run():
        mgr, acquired, _, _ = make_manager(max_points=3)
        points = [
            {"name": f"p{i}", "object_type": "analogInput", "object_instance": i}
            for i in range(10)
        ]
        await mgr.start(points)
        assert mgr.active_count == 3
        assert len(acquired) == 3
        await mgr.stop()

    asyncio.run(run())


def test_concurrency_cap():
    async def run():
        mgr, _, _, _ = make_manager(concurrency=100)
        assert mgr._concurrency == 32  # 硬上限，防 invokeID 耗尽
    asyncio.run(run())


def test_batched_subscription_progresses_by_batch():
    async def run():
        mgr, acquired, _, _ = make_manager(batch_size=3)
        points = [
            {"name": f"p{i}", "object_type": "analogInput", "object_instance": i}
            for i in range(7)
        ]

        assert await mgr.start_batched(points) == 3
        assert mgr.active_count == 3
        assert len(mgr.pending_points) == 4
        assert mgr.degraded_points == {"p3", "p4", "p5", "p6"}

        assert await mgr.subscribe_next_batch() == 3
        assert mgr.active_count == 6
        assert len(mgr.pending_points) == 1

        assert await mgr.subscribe_next_batch() == 1
        assert mgr.active_count == 7
        assert mgr.pending_points == set()
        assert mgr.degraded_points == set()
        assert len(acquired) == 7
        await mgr.stop()

    asyncio.run(run())


def test_capacity_error_stops_further_subscription(monkeypatch):
    from bacpypes3.basetypes import ObjectIdentifier, ObjectType

    class CapacityError(Exception):
        errorClass = "resources"
        errorCode = "no-space-to-add-list-element"

    class CapacitySCM(FakeSCM):
        async def __aenter__(self):
            raise CapacityError("no space")

    def capacity_ensure_types(self):
        if self._object_identifier_cls is not None:
            return
        self._object_identifier_cls = ObjectIdentifier
        self._object_type_enum = ObjectType
        self._subscription_ctx_cls = CapacitySCM

    async def run():
        monkeypatch.setattr(BACnetCOVManager, "_ensure_types", capacity_ensure_types)
        mgr, acquired, _, _ = make_manager(batch_size=1)
        points = [
            {"name": f"p{i}", "object_type": "analogInput", "object_instance": i}
            for i in range(6)
        ]

        await mgr.start_batched(points)
        assert mgr._capacity_reached is True
        assert mgr.active_count == 0
        assert mgr.pending_points == set()
        assert mgr.failed_points == {"p0", "p1", "p2", "p3", "p4", "p5"}
        assert len(acquired) == 1
        assert await mgr.retry_failed(points) == 0

    asyncio.run(run())


def test_scm_constructor_error_releases_pid_and_keeps_point_degraded(monkeypatch):
    from bacpypes3.basetypes import ObjectIdentifier, ObjectType

    class BrokenSCM:
        def __init__(self, app, address, objid, pid, confirmed, lifetime):
            raise RuntimeError("constructor failed")

    def broken_ensure_types(self):
        if self._object_identifier_cls is not None:
            return
        self._object_identifier_cls = ObjectIdentifier
        self._object_type_enum = ObjectType
        self._subscription_ctx_cls = BrokenSCM

    async def run():
        monkeypatch.setattr(BACnetCOVManager, "_ensure_types", broken_ensure_types)
        mgr, acquired, released, _ = make_manager(batch_size=1)
        point = {"name": "p1", "object_type": "analogInput", "object_instance": 1}

        assert await mgr.start_batched([point]) == 0
        assert mgr.active_count == 0
        assert mgr.failed_points == {"p1"}
        assert mgr.degraded_points == {"p1"}
        assert len(acquired) == 1
        assert len(released) == 1

    asyncio.run(run())


def test_object_identifier_error_degrades():
    async def run():
        mgr, acquired, released, _ = make_manager()
        points = [{"name": "bad_type", "object_type": "unknownType", "object_instance": 1}]
        await mgr.start(points)
        assert mgr.active_count == 0
        assert "bad_type" in mgr.failed_points
        assert len(released) == 1
    asyncio.run(run())


def test_refresh_task_failure_degrades_to_polling(monkeypatch):
    from bacpypes3.basetypes import ObjectIdentifier, ObjectType

    class RenewalFailureSCM(FakeSCM):
        def __init__(self, app, address, objid, pid, confirmed, lifetime):
            super().__init__(app, address, objid, pid, confirmed, lifetime)
            self.refresh_subscription_task = None

        def create_refresh_task(self):
            async def fail():
                raise RuntimeError("renew failed")

            self.refresh_subscription_task = asyncio.create_task(fail())

    def renewal_ensure_types(self):
        if self._object_identifier_cls is not None:
            return
        self._object_identifier_cls = ObjectIdentifier
        self._object_type_enum = ObjectType
        self._subscription_ctx_cls = RenewalFailureSCM

    async def run():
        monkeypatch.setattr(BACnetCOVManager, "_ensure_types", renewal_ensure_types)
        mgr, acquired, released, _ = make_manager()
        points = [{"name": "p1", "object_type": "analogInput", "object_instance": 1}]

        await mgr.start(points)
        scm = mgr._scms["p1"]

        scm.create_refresh_task()
        await asyncio.sleep(0.1)

        assert mgr.active_count == 0
        assert mgr.failed_points == {"p1"}
        assert mgr.degraded_points == {"p1"}
        assert len(released) == 1
        assert scm.exited is True
        assert scm.exit_details == (True, None, None)

    asyncio.run(run())


def test_consumer_failure_still_uses_normal_unsubscribe():
    async def run():
        mgr, acquired, released, _ = make_manager()
        points = [{"name": "p1", "object_type": "analogInput", "object_instance": 1}]
        await mgr.start(points)

        scm = mgr._scms["p1"]
        await scm.put(RuntimeError("malformed notification"))
        await asyncio.sleep(0.1)

        assert mgr.failed_points == {"p1"}
        assert scm.exited is True
        assert scm.exit_details == (None, None, None)

    asyncio.run(run())


def test_stale_refresh_failure_does_not_degrade_new_subscription():
    async def run():
        mgr, acquired, released, _ = make_manager()
        points = [{"name": "p1", "object_type": "analogInput", "object_instance": 1}]
        await mgr.start(points)

        old_scm = mgr._scms["p1"]
        new_scm = FakeSCM(mgr._app, mgr._address, old_scm.objid, 999, False, 0)
        await new_scm.__aenter__()
        mgr._scms["p1"] = new_scm
        mgr._pids["p1"] = 999

        async def fail():
            raise RuntimeError("stale renew failed")

        failed_task = asyncio.create_task(fail())
        await asyncio.sleep(0)
        mgr._on_refresh_task_done("p1", old_scm, failed_task)
        await asyncio.sleep(0.1)

        assert mgr._scms["p1"] is new_scm
        assert mgr.failed_points == set()
        assert mgr.degraded_points == set()
        assert released == []

        await new_scm.__aexit__()

    asyncio.run(run())


def test_stop_cancels_inflight_refresh_task():
    async def run():
        mgr, acquired, released, _ = make_manager()
        points = [{"name": "p1", "object_type": "analogInput", "object_instance": 1}]
        await mgr.start(points)

        scm = mgr._scms["p1"]

        async def pending_refresh():
            await asyncio.Event().wait()

        scm.refresh_subscription_task = asyncio.create_task(pending_refresh())
        await asyncio.sleep(0)

        await mgr.stop()

        assert scm.refresh_subscription_task.cancelled() is True
        assert scm.exited is True
        assert len(released) == 1

    asyncio.run(run())


def test_abandon_cancels_inflight_refresh_task():
    async def run():
        mgr, acquired, released, _ = make_manager()
        points = [{"name": "p1", "object_type": "analogInput", "object_instance": 1}]
        await mgr.start(points)

        scm = mgr._scms["p1"]

        async def pending_refresh():
            await asyncio.Event().wait()

        scm.refresh_subscription_task = asyncio.create_task(pending_refresh())
        await asyncio.sleep(0)

        await mgr.abandon()

        assert scm.refresh_subscription_task.cancelled() is True
        assert scm.exited is True
        assert len(released) == 1

    asyncio.run(run())


def test_retry_failed_recovers():
    class FlakySCM(FakeSCM):
        attempts = 0

        async def __aenter__(self):
            FlakySCM.attempts += 1
            if FlakySCM.attempts == 1:
                raise RuntimeError("temporary failure")
            self.entered = True
            return self

    async def run():
        from bacpypes3.basetypes import ObjectIdentifier, ObjectType

        def flaky_ensure_types(self):
            if self._object_identifier_cls is not None:
                return
            self._object_identifier_cls = ObjectIdentifier
            self._object_type_enum = ObjectType
            self._subscription_ctx_cls = FlakySCM

        import pytest as _pytest
        original = BACnetCOVManager._ensure_types
        BACnetCOVManager._ensure_types = flaky_ensure_types
        try:
            mgr, _, _, _ = make_manager()
            points = [{"name": "flaky", "object_type": "analogInput", "object_instance": 1}]
            await mgr.start(points)
            assert mgr.active_count == 0
            assert "flaky" in mgr.failed_points
            recovered = await mgr.retry_failed(points)
            assert recovered == 1
            assert mgr.active_count == 1
            assert "flaky" not in mgr.failed_points
            await mgr.stop()
        finally:
            BACnetCOVManager._ensure_types = original
            FlakySCM.attempts = 0

    asyncio.run(run())


def test_consumer_failure_then_retry_no_leak():
    """P0-2 回归：consumer 异常退出后 retry 不应泄漏 PID 和僵尸 SCM"""
    class ErrorSCM(FakeSCM):
        instances = []

        def __init__(self, *args):
            super().__init__(*args)
            ErrorSCM.instances.append(self)

    async def run():
        from bacpypes3.basetypes import ObjectIdentifier, ObjectType

        def err_ensure(self):
            if self._object_identifier_cls is not None:
                return
            self._object_identifier_cls = ObjectIdentifier
            self._object_type_enum = ObjectType
            self._subscription_ctx_cls = ErrorSCM

        mgr, acquired, released, _ = make_manager()
        points = [{"name": "p", "object_type": "analogInput", "object_instance": 1}]
        original = BACnetCOVManager._ensure_types
        BACnetCOVManager._ensure_types = err_ensure
        try:
            await mgr.start(points)
            assert mgr.active_count == 1
            scm1 = mgr._scms["p"]
            # 模拟 consumer 收到异常 → 走清理路径
            await scm1.put(RuntimeError("device sent malformed notification"))
            await asyncio.sleep(0.1)
            assert "p" in mgr.failed_points
            assert mgr.active_count == 0
            assert len(released) == 1  # 旧 PID 必须归还

            # retry 重建，PID 不泄漏
            recovered = await mgr.retry_failed(points)
            assert recovered == 1
            assert mgr.active_count == 1
            assert len(acquired) == 2
            assert len(released) == 1  # 新 PID 仍在用
            assert scm1.exited is True  # 旧 scm 已退订

            await mgr.stop()
            assert len(released) == 2
            assert set(released) == set(acquired)
        finally:
            BACnetCOVManager._ensure_types = original
            ErrorSCM.instances.clear()

    asyncio.run(run())


def test_2000_points_subscribe_stress():
    """2000 点订阅压测：验证限流下不死循环、PID 唯一、退订全部归还"""
    async def run():
        mgr, acquired, released, _ = make_manager(concurrency=20)
        points = [
            {"name": f"p{i}", "object_type": "analogInput", "object_instance": i}
            for i in range(2000)
        ]
        await asyncio.wait_for(mgr.start(points), timeout=30)
        assert mgr.active_count == 2000
        assert len(acquired) == 2000
        assert len(set(acquired)) == 2000  # PID 全局唯一

        await asyncio.wait_for(mgr.stop(), timeout=30)
        assert mgr.active_count == 0
        assert len(released) == 2000
        assert set(released) == set(acquired)

    asyncio.run(run())
