"""BACnet COV (Change of Value) 订阅管理器

订阅设备的 presentValue，收到通知后更新点位值缓存。
bacpypes3 0.0.106 关键约束：
- SubscriptionContextManager 必须用 ObjectIdentifier 对象（不是字符串）订阅，
  否则通知里的枚举对象与字符串不相等，库会静默丢弃通知；
- Application.request 只有 256 个 invokeID 且无节流，超过会死循环，必须限流；
- ErrorRejectAbortNack 继承 BaseException，订阅被拒时不能用 except Exception 捕获。
"""

import asyncio
import logging
from typing import Any, Callable, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


class BACnetCOVManager:
    """单台设备的 COV 订阅管理器"""

    def __init__(
        self,
        app: Any,
        address: Any,
        on_value: Callable[[str, Any], Any],
        acquire_pid: Callable[[], int],
        release_pid: Callable[[int], None],
        max_points: int = 0,
        lifetime: int = 0,
        confirmed: bool = True,
        concurrency: int = 20,
        unsubscribe_timeout: float = 3.0,
    ) -> None:
        self._app = app
        self._address = address
        self._on_value = on_value
        self._acquire_pid = acquire_pid
        self._release_pid = release_pid
        self._max_points = max_points
        self._lifetime = lifetime
        self._confirmed = confirmed
        self._concurrency = max(1, min(concurrency, 32))  # 硬上限，绝不能到 256
        self._unsubscribe_timeout = unsubscribe_timeout

        self._scms: Dict[str, Any] = {}
        self._pids: Dict[str, int] = {}
        self._tasks: Dict[str, asyncio.Task] = {}
        self._failed: Set[str] = set()
        # 连续 decode 错误计数：超过阈值则标记该点失败，让降级轮询接管，
        # 避免畸形通知导致点位永久停在旧缓存值。
        self._decode_errors: Dict[str, int] = {}
        self._max_decode_errors = 10

        self._object_identifier_cls: Optional[Any] = None
        self._object_type_enum: Optional[Any] = None
        self._subscription_ctx_cls: Optional[Any] = None

    def _ensure_types(self) -> None:
        if self._object_identifier_cls is not None:
            return
        from bacpypes3.basetypes import ObjectIdentifier, ObjectType
        from bacpypes3.service.cov import SubscriptionContextManager

        self._object_identifier_cls = ObjectIdentifier
        self._object_type_enum = ObjectType
        self._subscription_ctx_cls = SubscriptionContextManager

    @staticmethod
    def normalize_object_type(object_type: str) -> str:
        """将点位配置里的 object_type 归一化为 bacpypes3 ObjectType 枚举名（小驼峰）。

        兼容配置中可能出现的小驼峰(analogInput)、连字符(analog-input)、
        下划线(analog_input) 三种写法。
        """
        if not object_type:
            return object_type
        if "-" in object_type or "_" in object_type:
            parts = object_type.replace("_", "-").split("-")
            return parts[0] + "".join(p.capitalize() for p in parts[1:])
        return object_type[0].lower() + object_type[1:]

    def _make_object_identifier(self, point_info: Dict[str, Any]) -> Any:
        self._ensure_types()
        object_type = self.normalize_object_type(str(point_info.get("object_type", "")))
        instance = int(point_info.get("object_instance"))
        enum_value = getattr(self._object_type_enum, object_type, None)
        if enum_value is None:
            raise ValueError(f"unknown BACnet object type: {object_type!r}")
        return self._object_identifier_cls((enum_value, instance))

    @property
    def active_count(self) -> int:
        return len(self._scms)

    @property
    def failed_points(self) -> Set[str]:
        return set(self._failed)

    def _take_point(self, name: str) -> tuple:
        """取出并从注册表移除一个点位的 scm / pid / task（幂等）。

        返回 (scm, pid, task)，调用方负责退订 scm。必须在重试/覆盖同一
        点位的订阅前调用，否则旧 scm 会残留在 app._cov_contexts、
        旧 PID 不归还、旧 consumer task 变孤儿。
        """
        scm = self._scms.pop(name, None)
        pid = self._pids.pop(name, None)
        task = self._tasks.pop(name, None)
        if pid is not None:
            self._release_pid(pid)
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
        return scm, pid, task

    async def _release_scm(self, name: str, scm: Any) -> None:
        """退订一个 scm 并吞掉所有异常（用于异常清理路径）"""
        try:
            await asyncio.wait_for(
                scm.__aexit__(None, None, None),
                timeout=self._unsubscribe_timeout,
            )
        except BaseException as exc:
            logger.debug(f"COV unsubscribe during cleanup failed for {name}: "
                         f"{type(exc).__name__}: {exc!r}")

    async def retry_failed(self, point_infos: List[Dict[str, Any]]) -> int:
        """重试之前失败的点位订阅，返回本次新成功的数量"""
        failed = set(self._failed)
        if not failed:
            return 0
        candidates = [p for p in point_infos if p.get("name") in failed]
        succeeded = 0
        sem = asyncio.Semaphore(self._concurrency)

        async def one(info):
            nonlocal succeeded
            async with sem:
                if await self._subscribe(info):
                    succeeded += 1

        await asyncio.gather(*(one(p) for p in candidates), return_exceptions=True)
        if succeeded:
            logger.info(f"COV retry recovered {succeeded} subscriptions")
        return succeeded

    async def start(self, point_infos: List[Dict[str, Any]]) -> None:
        """为点位建立订阅（限流）"""
        self._ensure_types()
        targets = point_infos[: self._max_points] if self._max_points > 0 else point_infos
        if not targets:
            return

        sem = asyncio.Semaphore(self._concurrency)

        async def one(info: Dict[str, Any]) -> bool:
            async with sem:
                return await self._subscribe(info)

        results = await asyncio.gather(*(one(info) for info in targets), return_exceptions=True)
        ok = sum(1 for r in results if r is True)
        logger.info(
            f"COV subscriptions established: {ok}/{len(targets)} "
            f"(confirmed={self._confirmed}, lifetime={self._lifetime})"
        )

    async def _subscribe(self, point_info: Dict[str, Any]) -> bool:
        """建立一个点的订阅；成功返回 True，失败返回 False。

        同名点位若已有残留订阅（例如 consumer 异常退出后的重试），
        先完整清理旧资源再建立新的，避免 PID/scm/task 泄漏。
        """
        name = point_info.get("name", "?")
        old_scm, _old_pid, _old_task = self._take_point(name)
        if old_scm is not None:
            await self._release_scm(name, old_scm)

        pid = self._acquire_pid()
        try:
            objid = self._make_object_identifier(point_info)
        except (ValueError, TypeError, KeyError) as exc:
            self._release_pid(pid)
            self._failed.add(name)
            logger.warning(f"COV subscribe skipped for {name}: {exc}")
            return False

        scm = self._subscription_ctx_cls(
            self._app, self._address, objid, pid, self._confirmed, self._lifetime
        )
        try:
            await scm.__aenter__()
        except BaseException as exc:
            self._release_pid(pid)
            self._failed.add(name)
            logger.warning(f"COV subscribe failed for {name}: {type(exc).__name__}: {exc!r}")
            return False

        self._scms[name] = scm
        self._pids[name] = pid
        self._failed.discard(name)
        self._tasks[name] = asyncio.create_task(self._consume(name, scm))
        logger.debug(f"COV subscribed: {name} -> {objid} (pid={pid})")
        return True

    async def _consume(self, name: str, scm: Any) -> None:
        try:
            while True:
                try:
                    prop_id, value = await scm.get_value()
                except asyncio.CancelledError:
                    raise  # stop() 主动取消，正常退出，不算失败
                except BaseException as exc:
                    # bacpypes3 的 Error/Reject/Abort 继承 BaseException 而非 Exception，
                    # 必须显式捕获，否则 consumer 静默退出且 failed 集合不更新。
                    logger.warning(f"COV get_value failed for {name}: {type(exc).__name__}: {exc!r}")
                    await self._handle_consumer_failure(name, scm)
                    return
                if isinstance(value, BaseException):
                    # 单条畸形通知可忽略；连续失败则判定该订阅不可用，
                    # 进入 failed 集合触发降级轮询/重建，避免点位永久停滞。
                    count = self._decode_errors.get(name, 0) + 1
                    self._decode_errors[name] = count
                    if count == 1 or count % 10 == 0:
                        logger.warning(
                            f"COV decode error for {name} ({count} consecutive): {value!r}"
                        )
                    if count >= self._max_decode_errors:
                        logger.warning(
                            f"COV decode errors reached {count} for {name}, marking failed"
                        )
                        await self._handle_consumer_failure(name, scm)
                        self._decode_errors.pop(name, None)
                        return
                    continue

                # 正常通知：重置连续错误计数
                if self._decode_errors.pop(name, None) is not None:
                    logger.info(f"COV decode recovered for {name}")
                prop_text = str(prop_id)

                # 把所有属性交给上层，由上层决定哪些写入缓存/状态。
                # 保持回调签名为 3 参数以兼容既有调用方与测试。
                await self._on_value(name, value, prop_text)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            logger.warning(f"COV consumer stopped for {name}: {type(exc).__name__}: {exc!r}")
            await self._handle_consumer_failure(name, scm)

    async def _handle_consumer_failure(self, name: str, scm: Any) -> None:
        """consumer 异常退出时清理该点位资源并标记失败，供 retry_failed 重建"""
        old_scm, _pid, _task = self._take_point(name)
        target = old_scm or scm
        await self._release_scm(name, target)
        self._failed.add(name)

    async def abandon(self) -> None:
        """本地放弃所有订阅，不发退订请求。

        用于设备重启/连接中断后的快速清理：此时设备侧订阅已随重启丢失，
        逐个发退订只会等到 TSM 超时（3000 点 / 20 并发 × 数秒 ≈ 数分钟），
        会撑爆 poll 的任务超时。库在 __aexit__(非 None exc_details) 时会
        只删 _cov_contexts 而不发请求，这里直接复用该语义。
        """
        for task in self._tasks.values():
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)

        for name, scm in list(self._scms.items()):
            try:
                # 传非 None exc_details → 库只删 context，不发退订请求
                await scm.__aexit__(True, None, None)
            except BaseException as exc:
                logger.debug(f"COV abandon failed for {name}: {type(exc).__name__}: {exc!r}")
        for pid in self._pids.values():
            self._release_pid(pid)
        self._tasks.clear()
        self._scms.clear()
        self._pids.clear()
        self._decode_errors.clear()
        logger.info("COV subscriptions abandoned locally")

    async def stop(self) -> None:
        """停止所有订阅：取消消费任务 + 并发退订 + 归还 PID"""
        for task in self._tasks.values():
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()

        sem = asyncio.Semaphore(self._concurrency)

        async def unsubscribe(name: str, scm: Any, pid: int) -> None:
            async with sem:
                try:
                    await asyncio.wait_for(
                        scm.__aexit__(None, None, None),
                        timeout=self._unsubscribe_timeout,
                    )
                except BaseException as exc:
                    logger.debug(f"COV unsubscribe failed for {name}: {type(exc).__name__}: {exc!r}")
                finally:
                    self._release_pid(pid)

        if self._scms:
            await asyncio.gather(*(
                unsubscribe(name, scm, self._pids[name])
                for name, scm in self._scms.items()
            ), return_exceptions=True)
        self._scms.clear()
        self._pids.clear()
        self._decode_errors.clear()
        logger.info("COV subscriptions stopped")
