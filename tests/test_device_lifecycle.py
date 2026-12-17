import asyncio
from types import SimpleNamespace

from XAgent.xcore.core.plugin import PluginHandle, PluginStatus
from XAgent.xcore.services.config_service import ConfigService
from XAgent.xcore.services.device_lifecycle import DeviceLifecycleCoordinator


class FakeRepo:
    def __init__(self):
        self.deleted = set()
        self.created = []
        self.enabled = {}

    async def get_device(self, asset):
        if asset in self.deleted:
            return None
        return SimpleNamespace(
            asset=asset,
            plugin_name="bacnet",
            plugin_config={},
            points=[],
            enabled=self.enabled.get(asset, True),
            to_dict=lambda: {"asset": asset},
        )

    async def delete_device(self, asset, user=None):
        self.deleted.add(asset)

    async def create_device(self, device, user=None):
        if device.asset in self.deleted:
            self.deleted.remove(device.asset)
        self.enabled[device.asset] = bool(device.enabled)
        self.created.append(device.asset)
        return device

    async def update_device(self, asset, updates, user=None):
        if "enabled" in updates:
            self.enabled[asset] = bool(updates["enabled"])
        return await self.get_device(asset)

    async def add_point(self, asset, point, user=None):
        pass

    async def update_point(self, asset, point_name, updates, user=None):
        pass

    async def delete_point(self, asset, point_name, user=None):
        pass

    async def add_points(self, asset, points, user=None):
        return {"added": [p["name"] for p in points], "duplicates": []}

    async def delete_points(self, asset, point_names, user=None):
        return {"deleted": point_names, "not_found": []}


class FakeAudit:
    async def log_action(self, **kwargs):
        return None

    async def log_actions(self, actions):
        return None


class FakeInstance:
    def __init__(self, gate=None):
        self.gate = gate
        self.stop_called = 0

    async def stop(self):
        self.stop_called += 1
        if self.gate:
            await self.gate.wait()


class FakeLoader:
    def __init__(self, asset="dev1", gate=None):
        self.instance = FakeInstance(gate)
        self.handles = [
            PluginHandle(
                plugin_id=f"bacnet_{asset}",
                instance_id="old-instance",
                instance=self.instance,
                asset=asset,
            )
        ]
        self.detached = []
        self.stopped_handles = []
        self.unloaded = []
        self.loading_started = asyncio.Event()
        self.loading_blocked = asyncio.Event()
        self.loaded = 0

    def discover_plugins(self):
        return ["bacnet"]

    def get_all_plugins(self):
        plugin_id = self.handles[0].plugin_id if self.handles else "bacnet_dev1"
        return [SimpleNamespace(
            plugin_id=plugin_id,
            config={"asset_name": "dev1"},
        )]

    async def detach_plugin_by_asset(self, asset):
        self.detached.append(asset)
        return list(self.handles)

    async def stop_handle(self, handle):
        self.stopped_handles.append(handle.instance_id)
        await handle.instance.stop()

    async def unload_plugin(self, plugin_id):
        self.unloaded.append(plugin_id)

    async def load_plugin(self, plugin_type, name, config=None):
        self.loading_started.set()
        await self.loading_blocked.wait()
        return SimpleNamespace(
            plugin_id=f"bacnet_{config['asset_name']}",
            instance_id="new-instance",
            instance=FakeInstance(),
            config=config,
        )

    async def start_plugin(self, plugin_id):
        self.loaded += 1
        return True


def make_service(repo, loader, lifecycle):
    return ConfigService(repo, FakeAudit(), loader, lifecycle=lifecycle)


def test_background_delete_tracks_handle_cleanup_and_status():
    async def run():
        gate = asyncio.Event()
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader(gate=gate)
        service = make_service(repo, loader, lifecycle)

        await service.delete_device("dev1", background=True)

        assert "dev1" in repo.deleted
        assert loader.detached == ["dev1"]
        assert lifecycle.cleanup_count() == 1
        assert lifecycle.get_cleanup_status("dev1") == {"status": "running", "error": None}

        create_task = asyncio.create_task(
            service.create_device(SimpleNamespace(
                asset="dev1", plugin_name="bacnet", enabled=False,
                plugin_config={}, points=[], to_dict=lambda: {"asset": "dev1"}
            ))
        )
        await asyncio.sleep(0)
        assert repo.created == [], "同名创建应等待旧实例 cleanup"

        gate.set()
        await create_task
        await asyncio.sleep(0)

        assert repo.created == ["dev1"]
        assert loader.stopped_handles == ["old-instance"]
        assert lifecycle.cleanup_count() == 0
        # 后续 create 是新生命周期操作，历史 cleanup 状态会被重置
        assert lifecycle.get_cleanup_status("dev1")["status"] == "none"

    asyncio.run(run())


def test_delete_serializes_with_real_inflight_reload():
    async def run():
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader()
        service = make_service(repo, loader, lifecycle)

        reload_task = asyncio.create_task(service.reload_device("dev1"))
        await asyncio.wait_for(loader.loading_started.wait(), timeout=1)

        delete_task = asyncio.create_task(
            service.delete_device("dev1", background=True)
        )
        await asyncio.sleep(0)
        assert "dev1" not in repo.deleted, "删除应等待真实在途 reload"

        loader.loading_blocked.set()
        await asyncio.gather(reload_task, delete_task)

        assert "dev1" in repo.deleted
        assert loader.detached == ["dev1"]
        assert loader.loaded == 1

    asyncio.run(run())


def test_wait_cleanup_timeout_does_not_block_forever():
    async def run():
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        gate = asyncio.Event()
        loader = FakeLoader(gate=gate)
        service = make_service(repo, loader, lifecycle)

        await service.delete_device("dev1", background=True)
        await asyncio.wait_for(
            lifecycle.wait_cleanup("dev1", timeout=0.01), timeout=0.5
        )

        assert lifecycle.cleanup_count() == 1
        assert lifecycle.get_cleanup_status("dev1")["status"] == "running"

        gate.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())


def test_background_disable_detaches_and_tracks_cleanup():
    async def run():
        gate = asyncio.Event()
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader(gate=gate)
        service = make_service(repo, loader, lifecycle)

        device = await service.update_device(
            "dev1", {"enabled": False}, background=True
        )

        assert device.enabled is False
        assert loader.detached == ["dev1"]
        assert lifecycle.cleanup_count() == 1
        assert lifecycle.get_cleanup_status("dev1")["status"] == "running"
        assert loader.unloaded == []

        gate.set()
        await lifecycle.wait_cleanup("dev1")
        assert loader.stopped_handles == ["old-instance"]
        assert lifecycle.get_cleanup_status("dev1")["status"] == "completed"

    asyncio.run(run())


def test_sync_disable_keeps_old_behavior():
    async def run():
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader()
        service = make_service(repo, loader, lifecycle)

        device = await service.update_device("dev1", {"enabled": False})

        assert device.enabled is False
        assert loader.detached == []
        assert loader.unloaded == ["bacnet_dev1"]
        assert lifecycle.cleanup_count() == 0
        assert lifecycle.get_cleanup_status("dev1")["status"] == "none"

    asyncio.run(run())


def test_background_flag_on_non_disable_update_does_not_detach():
    async def run():
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader()
        loader.loading_blocked.set()
        service = make_service(repo, loader, lifecycle)

        device = await service.update_device(
            "dev1", {"description": "changed"}, background=True
        )

        assert device.enabled is True
        assert loader.detached == []
        assert lifecycle.cleanup_count() == 0

    asyncio.run(run())


def test_enable_waits_for_background_disable_cleanup():
    async def run():
        gate = asyncio.Event()
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader(gate=gate)
        loader.loading_blocked.set()
        service = make_service(repo, loader, lifecycle)

        await service.update_device("dev1", {"enabled": False}, background=True)
        enable_task = asyncio.create_task(
            service.update_device("dev1", {"enabled": True})
        )
        await asyncio.sleep(0)

        current = await repo.get_device("dev1")
        assert current.enabled is False, "re-enable 应等待旧 cleanup"

        gate.set()
        device = await enable_task
        assert device.enabled is True
        assert loader.stopped_handles == ["old-instance"]
        assert loader.loaded == 1

    asyncio.run(run())


def test_background_disable_falls_back_to_sync_unload_when_detach_fails():
    async def run():
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader()

        async def broken_detach(asset):
            raise RuntimeError("detach failed")

        loader.detach_plugin_by_asset = broken_detach
        service = make_service(repo, loader, lifecycle)

        device = await service.update_device(
            "dev1", {"enabled": False}, background=True
        )

        assert device.enabled is False
        assert loader.unloaded == ["bacnet_dev1"]
        assert lifecycle.cleanup_count() == 0
        assert lifecycle.get_cleanup_status("dev1")["status"] == "none"

    asyncio.run(run())


def test_cleanup_status_is_reset_by_next_operation():
    async def run():
        lifecycle = DeviceLifecycleCoordinator()
        repo = FakeRepo()
        loader = FakeLoader()
        service = make_service(repo, loader, lifecycle)

        await service.update_device("dev1", {"enabled": False}, background=True)
        await loader.instance.stop()
        await lifecycle.wait_cleanup("dev1")
        assert lifecycle.get_cleanup_status("dev1")["status"] == "completed"

        await service.update_device("dev1", {"description": "changed"})

        assert lifecycle.get_cleanup_status("dev1")["status"] == "none"

    asyncio.run(run())


def test_track_cleanup_factory_is_called_only_once():
    async def run():
        lifecycle = DeviceLifecycleCoordinator()
        calls = []

        async def work():
            calls.append("called")
            await asyncio.sleep(0.01)

        first = lifecycle.track_cleanup("dev1", work)
        second = lifecycle.track_cleanup("dev1", work)

        assert first is second
        await first
        assert calls == ["called"]

    asyncio.run(run())
