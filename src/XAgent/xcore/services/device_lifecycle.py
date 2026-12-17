"""设备生命周期协调器。

集中管理设备配置操作的串行化、后台清理任务和清理状态。

设计目标：
- ConfigService 只负责配置 CRUD；
- PluginLifecycle 只负责插件实例生命周期；
- 本协调器负责两者之间的编排，避免生命周期状态散落。
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_CLEANUP_WAIT_TIMEOUT = 30.0


class DeviceLifecycleCoordinator:
    """设备生命周期协调器。"""

    def __init__(self) -> None:
        self._locks: Dict[str, asyncio.Lock] = {}
        self._cleanup_tasks: Dict[str, asyncio.Task] = {}
        self._cleanup_status: Dict[str, Dict[str, Any]] = {}

    @asynccontextmanager
    async def operation(self, asset: str) -> AsyncIterator[None]:
        """串行化同一设备的配置操作。"""
        lock = self._locks.setdefault(asset, asyncio.Lock())
        async with lock:
            # 没有正在运行的 cleanup 时，新操作视为新的生命周期代次，
            # 避免查询到上一次删除/禁用遗留的状态。
            task = self._cleanup_tasks.get(asset)
            if not task or task.done():
                self._cleanup_status.pop(asset, None)
            yield

    async def wait_cleanup(
        self,
        asset: str,
        timeout: float = DEFAULT_CLEANUP_WAIT_TIMEOUT,
    ) -> None:
        """等待该设备已有的后台清理完成；超时只记录并继续。"""
        task = self._cleanup_tasks.get(asset)
        if not task or task.done():
            return
        done, pending = await asyncio.wait({task}, timeout=timeout)
        if pending:
            logger.warning(
                f"Timed out waiting {timeout}s for device cleanup: {asset}"
            )
        for finished in done:
            if finished.cancelled():
                logger.warning(f"Device cleanup task was cancelled: {asset}")
            elif finished.exception():
                logger.warning(
                    f"Device cleanup task failed for {asset}: {finished.exception()}"
                )

    async def wait_all_cleanups(
        self,
        timeout: float = DEFAULT_CLEANUP_WAIT_TIMEOUT,
    ) -> None:
        """等待全部后台清理完成；超时只记录并继续。"""
        tasks = [task for task in self._cleanup_tasks.values() if not task.done()]
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=timeout)
        for finished in done:
            if finished.cancelled():
                logger.warning("A device cleanup task was cancelled")
            elif finished.exception():
                logger.warning(f"Device cleanup task failed: {finished.exception()}")
        if pending:
            logger.warning(
                f"Timed out waiting {timeout}s for {len(pending)} device cleanup task(s)"
            )

    def track_cleanup(
        self,
        asset: str,
        factory: Callable[[], Awaitable[Any]],
    ) -> asyncio.Task:
        """登记后台清理任务；重复登记时复用未完成任务。

        使用 factory 而不是协程对象，避免重复登记时产生未 await 的协程。
        """
        existing = self._cleanup_tasks.get(asset)
        if existing and not existing.done():
            return existing

        self._cleanup_status[asset] = {"status": "running", "error": None}

        async def runner() -> None:
            try:
                await factory()
                self._set_status(asset, "completed")
            except asyncio.CancelledError:
                self._set_status(asset, "cancelled")
                raise
            except Exception as e:
                self._set_status(asset, "failed", str(e))

        task = asyncio.create_task(runner(), name=f"device-cleanup-{asset}")
        self._cleanup_tasks[asset] = task
        task.add_done_callback(
            lambda done: self._cleanup_tasks.pop(asset, None)
            if self._cleanup_tasks.get(asset) is done else None
        )
        return task

    def get_cleanup_status(self, asset: str) -> Dict[str, Any]:
        """返回最近一次清理状态；没有历史清理时返回 none。"""
        status = self._cleanup_status.get(asset)
        if status:
            return dict(status)
        return {"status": "none", "error": None}

    def cleanup_count(self) -> int:
        return sum(1 for task in self._cleanup_tasks.values() if not task.done())

    def _set_status(self, asset: str, status: str, error: Optional[str] = None) -> None:
        self._cleanup_status[asset] = {"status": status, "error": error}
