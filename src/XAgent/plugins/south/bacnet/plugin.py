"""BACnet South Plugin - Data acquisition and control for BACnet/IP devices using bacpypes3

心跳检测模式说明：
1. device_object (推荐，默认)：
   - 读取设备对象的标准属性（如 objectName, systemStatus）
   - 这是 BACnet 协议的标准做法，所有设备都必须支持
   - 配置示例：
     heartbeat_mode: "device_object"
     heartbeat_property: "objectName"  # 或 "systemStatus", "vendorName" 等
     heartbeat_timeout: 5.0
     heartbeat_retries: 3

2. none：
   - 不单独做心跳检测
   - 仅依赖连接状态和数据读取成功率
   - 配置示例：
     heartbeat_mode: "none"
"""

import asyncio
import logging
import socket
import time
import zlib
from typing import Any, Dict, List, Optional, Set

from XAgent.xcore.plugins.south import SouthPluginBase
from XAgent.xcore.services.bacnet_compat import abort_pending_transactions, patch_bacpypes
from XAgent.xcore.storage.interface import Reading
from XAgent.xcore.transform import StandardDataPoint

from .converter import BACnetConverter
from .constants import (
    BACNET_DATA_TYPES,
    DEFAULT_PORT,
    DEFAULT_DEVICE_ID,
    DEFAULT_TIMEOUT,
    DEFAULT_INTERVAL,
    DEFAULT_RECONNECT_INTERVAL,
    HEARTBEAT_MODE_DEVICE_OBJECT,
    HEARTBEAT_MODE_NONE,
    DEFAULT_HEARTBEAT_MODE,
    DEFAULT_HEARTBEAT_PROPERTY,
    DEFAULT_HEARTBEAT_TIMEOUT,
    DEFAULT_HEARTBEAT_RETRIES,
    DEFAULT_WRITE_TIMEOUT,
    DEFAULT_COV_ENABLED,
    DEFAULT_COV_LIFETIME,
    DEFAULT_COV_CONFIRMED,
    DEFAULT_COV_MAX_POINTS,
    DEFAULT_COV_SUBSCRIBE_CONCURRENCY,
    DEFAULT_COV_SUBSCRIBE_BATCH_SIZE,
    DEFAULT_COV_UNSUBSCRIBE_TIMEOUT,
    DEFAULT_COV_BASELINE_INTERVAL,
)
from .cov import BACnetCOVManager

logger = logging.getLogger(__name__)

BACNET_AVAILABLE = None
_Application = None
_DeviceObject = None
_NetworkPortObject = None
_ErrorRejectAbortNack = None
_Address = None

# COV/基线读都会携带这两个状态属性，统一映射：协议属性名 → point.config 运行时键
STATE_PROP_MAP = {
    "status-flags": "_runtime_status_flags",
    "reliability": "_runtime_reliability",
}


def _unpack_property_value(value: Any) -> Any:
    """bacpypes3 属性值可能是带 .value 的对象或原生值。"""
    return value.value if hasattr(value, "value") else value


def _normalize_property_id(value: Any) -> str:
    """归一化为 presentValue / statusFlags 等小驼峰枚举名。"""
    return str(value).lower().replace("-", "").replace("_", "")


class BACnetAppManager:
    """
    BACnet Application 共享实例管理器
    
    用于设备轮询层的共享 Application 实例管理：
    - 使用固定端口 47809（避开标准端口 47808）
    - 所有 BACnet 设备插件共享同一个 Application 实例
    - 引用计数管理，最后一个设备断开时关闭实例
    
    设备发现层使用独立的临时实例（端口 47808），与此管理器无关。
    """
    
    _shared_app: Optional[Any] = None
    _local_port: int = 47809  # 固定使用 47809（设备轮询专用）
    _lock: Optional[asyncio.Lock] = None  # 延迟创建，确保在有 event loop 时初始化
    _reference_count: int = 0

    # COV subscriberProcessIdentifier 全局池（共享 app 的 _cov_contexts key
    # 是 (address, pid)，多设备插件共存时 pid 必须全局唯一）。
    # 跨部署（多台机器跑同一份代码订阅同一设备）时各进程的 pid 序列都会
    # 从 1 开始计数，在按 pid（而非 地址+pid）索引订阅表的设备上会互相
    # 覆盖订阅；connect 时由 seed_pid_base 按"本机到设备的实际出口源地址"
    # 派生基数错开各机器的 pid 区间。派生失败（如开机网络未就绪）不置位，
    # 后续 connect 自动重试。
    _cov_pids: Set[int] = set()
    _next_cov_pid: int = 1
    _pid_base_seeded: bool = False
    _pid_base_fail_logged: bool = False
    _pid_base_lock: Optional[asyncio.Lock] = None
    _PID_DERIVE_TIMEOUT: float = 5.0  # 派生封顶：getaddrinfo 阻塞不受 sock.settimeout 控制

    @staticmethod
    def _derive_pid_base(host: str, port: Any) -> int:
        """按"本机到该设备的实际出口源地址"派生 pid 基数，失败返回 0。

        对设备地址做 UDP connect 不发送任何报文，仅让内核按路由表选择
        出口网卡并返回源地址 —— 多网卡（Wi-Fi/以太网/VPN/虚拟网卡）环境
        下得到的正是设备实际看到的客户端源地址，不依赖网卡枚举顺序。
        设备能按源地址区分的机器，派生的基数必然不同；设备无法区分的
        机器（NAT 后同源地址），错开 pid 也无意义。

        基数 = CRC32(源IP) 低 16 位 << 16，计数器占用低 16 位：单进程
        累计分配超过 65536 个 pid 才会越过基数区间（仅长期异常重建场景
        可能），合成值不超过 BACnet Unsigned32 上限。两台机器基数碰撞
        概率约 1/65536。
        """
        try:
            port_num = int(port)
        except (TypeError, ValueError):
            port_num = DEFAULT_PORT

        candidates = []
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(1.0)
                sock.connect((host, port_num))
                candidates.append(sock.getsockname()[0])
        except OSError as exc:
            logger.debug(f"pid base route probe failed for {host}:{port_num}: {exc}")
        try:
            candidates.append(socket.gethostbyname(socket.gethostname()))
        except OSError:
            pass

        # 兜底：任何派生异常只降级为 base=0，绝不阻断 connect
        try:
            for ip in candidates:
                if not ip or ip == "0.0.0.0" or ip.startswith(("127.", "169.254.")):
                    continue
                base = (zlib.crc32(socket.inet_aton(ip)) & 0xFFFF) << 16
                logger.info(
                    f"COV pid base {base} derived from local address {ip} "
                    f"(device {host}:{port_num}); deployments get distinct "
                    f"subscriberProcessIdentifier ranges"
                )
                return base
        except Exception as exc:
            logger.warning(f"COV pid base derivation error: {type(exc).__name__}: {exc}")
        return 0

    @classmethod
    async def seed_pid_base(cls, host: str, port: Any) -> None:
        """连接时建立 pid 基数（成功一次后进程内永久生效）。

        派生涉及 DNS/路由探测（阻塞调用），放到线程执行避免卡住事件
        循环，并以 _PID_DERIVE_TIMEOUT 封顶（getaddrinfo 阻塞不受
        sock.settimeout 控制，超时视为本轮失败、下次 connect 重试）；
        锁保证并发 connect 只派生一次。派生失败（如开机时网络未就绪）
        不置位，避免修复静默失效。
        """
        if cls._pid_base_lock is None:
            cls._pid_base_lock = asyncio.Lock()
        async with cls._pid_base_lock:
            if cls._pid_base_seeded:
                return
            try:
                base = await asyncio.wait_for(
                    asyncio.to_thread(cls._derive_pid_base, host, port),
                    timeout=cls._PID_DERIVE_TIMEOUT,
                )
            except asyncio.TimeoutError:
                base = 0
            if base:
                cls._next_cov_pid = base + 1
                cls._pid_base_seeded = True
                return
            if cls._pid_base_fail_logged:
                logger.debug("COV pid base still unavailable, will retry on next connect")
                return
            cls._pid_base_fail_logged = True
            logger.warning(
                "COV pid base unavailable, pids start at 1 (will retry on each "
                "connect); multiple XAgent instances subscribing the same device "
                "may overwrite each other's subscriptions on pid-keyed devices"
            )

    @classmethod
    def acquire_cov_pid(cls) -> int:
        """分配一个全局唯一的 COV subscriberProcessIdentifier"""
        while cls._next_cov_pid in cls._cov_pids:
            cls._next_cov_pid += 1
        pid = cls._next_cov_pid
        cls._cov_pids.add(pid)
        cls._next_cov_pid += 1
        return pid

    @classmethod
    def release_cov_pid(cls, pid: int) -> None:
        cls._cov_pids.discard(pid)

    @classmethod
    async def get_shared_app(cls) -> Any:
        """
        获取共享的 Application 实例
        
        Returns:
            共享的 BACnet Application 实例
        """
        # 确保 Lock 已创建（延迟初始化，在有 event loop 时）
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        
        async with cls._lock:
            if cls._shared_app is None:
                # 首次创建共享实例
                if not _check_bacnet_available():
                    raise RuntimeError("bacpypes3 is not installed")
                
                device_object = _DeviceObject(
                    objectIdentifier=("device", 999),  # 客户端设备ID
                    objectName="XAgent_Shared_BACnet_Client",
                )
                
                # 使用固定端口 47809
                local_address = f"0.0.0.0:{cls._local_port}"
                
                network_port_object = _NetworkPortObject(
                    local_address,
                    objectIdentifier=("network-port", 1),
                    objectName="NetworkPort-Shared",
                )
                
                cls._shared_app = _Application.from_object_list(
                    [device_object, network_port_object]
                )
                
                logger.info(
                    f"Created shared BACnet Application instance "
                    f"on port {cls._local_port} (for device polling)"
                )
            
            cls._reference_count += 1
            logger.debug(
                f"Shared app reference count: {cls._reference_count} "
                f"(port {cls._local_port})"
            )
            return cls._shared_app
    
    @classmethod
    async def release_shared_app(cls) -> None:
        """
        释放共享 Application 实例的引用
        
        使用引用计数管理：
        - 每次设备断开时减少计数
        - 计数为0时关闭并清理实例
        - 防止引用计数变成负数（防御性编程）
        """
        # 确保 Lock 已创建（延迟初始化，在有 event loop 时）
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        
        async with cls._lock:
            # ✅ 检查引用计数，防止负数（防御性编程）
            if cls._reference_count <= 0:
                logger.warning(
                    f"Attempted to release shared app with zero or negative reference count "
                    f"(count={cls._reference_count}, port={cls._local_port}). "
                    f"This may indicate a duplicate release call."
                )
                # 已经没有引用了，直接返回
                return
            
            cls._reference_count -= 1
            logger.debug(
                f"Shared app reference count: {cls._reference_count} "
                f"(port {cls._local_port})"
            )
            
            if cls._reference_count == 0 and cls._shared_app is not None:
                # 所有设备都已断开，关闭并清理实例
                # abort 在途事务与 close 分开 try：即使 abort 失败也必须 close，
                # 否则 UDP socket 泄漏
                try:
                    pending = await abort_pending_transactions(cls._shared_app)
                    if pending:
                        logger.debug(
                            f"Aborted {pending} pending BACnet transactions "
                            f"before closing shared app (port {cls._local_port})"
                        )
                except Exception as e:
                    logger.error(f"Error aborting pending BACnet transactions: {e}")
                try:
                    if hasattr(cls._shared_app, 'close'):
                        # bacpypes3 的 Application.close() 是同步方法，不能 await
                        cls._shared_app.close()
                    logger.info(
                        f"Closed and released shared BACnet Application "
                        f"(port {cls._local_port})"
                    )
                except Exception as e:
                    logger.error(f"Error closing shared app: {e}")
                finally:
                    cls._shared_app = None


def _check_bacnet_available():
    global BACNET_AVAILABLE, _Application, _DeviceObject
    global _NetworkPortObject, _ErrorRejectAbortNack, _Address

    if BACNET_AVAILABLE is not None:
        return BACNET_AVAILABLE

    try:
        from bacpypes3.app import Application
        from bacpypes3.local.device import DeviceObject
        from bacpypes3.local.networkport import NetworkPortObject
        from bacpypes3.apdu import ErrorRejectAbortNack
        from bacpypes3.pdu import Address

        _Application = Application
        _DeviceObject = DeviceObject
        _NetworkPortObject = NetworkPortObject
        _ErrorRejectAbortNack = ErrorRejectAbortNack
        _Address = Address
        BACNET_AVAILABLE = True
        patch_bacpypes()
    except ImportError as e:
        BACNET_AVAILABLE = False
        if "bacpypes3" in str(e):
            logger.warning("bacpypes3 not installed, BACnet plugin will not work. Install with: pip install bacpypes3")
        else:
            # bacpypes3 已安装但导入失败（如二进制依赖与运行环境不符），报"未安装"会误导排查
            logger.warning("bacpypes3 is installed but failed to import, BACnet plugin will not work: %s", e, exc_info=True)
    return BACNET_AVAILABLE


class BACnetPlugin(SouthPluginBase):
    """
    BACnet 南向插件
    
    支持 BACnet/IP 协议，可读写以下对象类型：
    - Analog Input/Output/Value
    - Binary Input/Output/Value
    - Multi-State Input/Output/Value
    
    心跳检测模式：
    - device_object: 读取设备对象的标准属性（推荐，默认）
    - none: 不单独做心跳检测
    """
    
    __plugin_name__ = "bacnet"

    @classmethod
    def config_schema(cls) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "host": {"type": "string", "default": "localhost", "title": "设备IP地址"},
                "device_id": {"type": "integer", "default": 100, "title": "设备ID"},
                "port": {"type": "integer", "default": 47808, "title": "端口号"},
                "timeout": {"type": "number", "default": 3.0, "title": "超时时间(秒)"},
                "interval": {"type": "number", "default": 5, "title": "轮询间隔(秒)"},
                "reconnect_interval": {"type": "number", "default": 5, "title": "重连间隔(秒)"},
                "heartbeat_mode": {"type": "string", "default": "device_object", "enum": ["device_object", "none"], "title": "心跳模式"},
                "heartbeat_property": {"type": "string", "default": "objectName", "title": "心跳属性"},
                "heartbeat_timeout": {"type": "number", "default": 5.0, "title": "心跳超时(秒)"},
                "heartbeat_retries": {"type": "integer", "default": 3, "title": "心跳重试次数"},
                "write_timeout": {"type": "number", "default": 15.0, "title": "写入超时(秒)"},
                "point_timeout": {"type": "number", "default": 3.0, "title": "点位超时(秒)"},
                "point_retries": {"type": "integer", "default": 2, "title": "点位重试次数"},
                "max_concurrent_reads": {"type": "integer", "default": 20, "title": "最大并发读取数"},
                "batch_read_enabled": {"type": "boolean", "default": True, "title": "批量读取开关"},
                "batch_size": {"type": "integer", "default": 50, "title": "批量大小"},
                "cov_enabled": {"type": "boolean", "default": DEFAULT_COV_ENABLED, "title": "启用COV订阅"},
                "cov_lifetime": {"type": "integer", "default": DEFAULT_COV_LIFETIME, "title": "COV订阅有效期(秒,0=永久)"},
                "cov_confirmed": {"type": "boolean", "default": DEFAULT_COV_CONFIRMED, "title": "使用确认型COV通知"},
                "cov_max_points": {"type": "integer", "default": DEFAULT_COV_MAX_POINTS, "title": "COV最大订阅点数(0=不限)"},
                "cov_subscribe_concurrency": {"type": "integer", "default": DEFAULT_COV_SUBSCRIBE_CONCURRENCY, "title": "COV订阅并发数(<=32)"},
                "cov_subscribe_batch_size": {"type": "integer", "default": DEFAULT_COV_SUBSCRIBE_BATCH_SIZE, "title": "COV每批订阅点数(0=不限)"},
                "cov_unsubscribe_timeout": {"type": "number", "default": DEFAULT_COV_UNSUBSCRIBE_TIMEOUT, "title": "COV退订超时(秒)"},
                "cov_baseline_interval": {"type": "number", "default": DEFAULT_COV_BASELINE_INTERVAL, "title": "COV基线全量读间隔(秒)"},
            },
        }

    @classmethod
    def capabilities(cls) -> List[str]:
        return [
            "read_property",
            "write_property",
            "read_property_multiple",
            "who_is",
            "i_am",
        ]

    POINT_TIMEOUT = 3.0
    POINT_RETRIES = 2
    POINT_RETRY_INTERVAL = 0.5
    RECONNECT_CHECK_INTERVAL = 5
    
    DEFAULT_MAX_CONCURRENT_READS = 20
    DEFAULT_BATCH_READ_ENABLED = True
    DEFAULT_BATCH_SIZE = 50
    
    def _create_data_converter(self) -> BACnetConverter:
        """创建数据转换器"""
        return BACnetConverter()

    @staticmethod
    def _safe_int(config: Dict[str, Any], key: str, default: int) -> int:
        try:
            return int(config.get(key, default))
        except (TypeError, ValueError):
            logger.warning(f"Invalid config {key}={config.get(key)!r}, using {default}")
            return default

    @staticmethod
    def _safe_float(config: Dict[str, Any], key: str, default: float) -> float:
        try:
            return float(config.get(key, default))
        except (TypeError, ValueError):
            logger.warning(f"Invalid config {key}={config.get(key)!r}, using {default}")
            return default

    @staticmethod
    def _make_object_identifier(object_type: Any, instance: Any) -> Any:
        """构造 bacpypes3 的 ObjectIdentifier（ReadPropertyMultiple 要求枚举对象）

        bacpypes3 0.0.106 的 read_property_multiple 只接受 ObjectIdentifier
        对象或字符串；字符串会走 parse_object_identifier，但设备回传的 oid
        是枚举对象，用字符串匹配会失败。这里统一用枚举对象构造，保证
        请求与响应里的 oid 可直接比较。
        """
        from bacpypes3.primitivedata import ObjectIdentifier, ObjectType

        normalized = BACnetCOVManager.normalize_object_type(str(object_type))
        enum_value = getattr(ObjectType, normalized, None)
        if enum_value is None:
            raise ValueError(f"unknown BACnet object type: {object_type!r}")
        return ObjectIdentifier((enum_value, int(instance)))
    
    def __init__(self, config: Dict[str, Any], storage: Any, event_bus: Any):
        super().__init__(config, storage, event_bus)
        
        self._host = config.get("host", "localhost")
        self._port = config.get("port", DEFAULT_PORT)
        self._device_id = config.get("device_id", DEFAULT_DEVICE_ID)
        self._timeout = config.get("timeout", DEFAULT_TIMEOUT)
        self._interval = config.get("interval", DEFAULT_INTERVAL)
        self._reconnect_interval = config.get("reconnect_interval", DEFAULT_RECONNECT_INTERVAL)
        
        self._heartbeat_mode = config.get("heartbeat_mode", DEFAULT_HEARTBEAT_MODE)
        self._heartbeat_timeout = config.get("heartbeat_timeout", DEFAULT_HEARTBEAT_TIMEOUT)
        self._heartbeat_retries = config.get("heartbeat_retries", DEFAULT_HEARTBEAT_RETRIES)
        self._heartbeat_property = config.get("heartbeat_property", DEFAULT_HEARTBEAT_PROPERTY)

        self._write_timeout = config.get("write_timeout", DEFAULT_WRITE_TIMEOUT)
        
        self._point_timeout = config.get("point_timeout", self.POINT_TIMEOUT)
        self._point_retries = config.get("point_retries", self.POINT_RETRIES)
        
        self._max_concurrent_reads = config.get("max_concurrent_reads", self.DEFAULT_MAX_CONCURRENT_READS)
        self._batch_read_enabled = config.get("batch_read_enabled", self.DEFAULT_BATCH_READ_ENABLED)
        self._batch_size = config.get("batch_size", self.DEFAULT_BATCH_SIZE)
        
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._device_supports_batch: Optional[bool] = None

        # COV 订阅配置（非法值回落默认值，避免插件整体加载失败）
        self._cov_enabled = config.get("cov_enabled", DEFAULT_COV_ENABLED)
        self._cov_lifetime = self._safe_int(config, "cov_lifetime", DEFAULT_COV_LIFETIME)
        self._cov_confirmed = config.get("cov_confirmed", DEFAULT_COV_CONFIRMED)
        self._cov_max_points = self._safe_int(config, "cov_max_points", DEFAULT_COV_MAX_POINTS)
        self._cov_concurrency = self._safe_int(config, "cov_subscribe_concurrency", DEFAULT_COV_SUBSCRIBE_CONCURRENCY)
        self._cov_batch_size = max(0, self._safe_int(
            config, "cov_subscribe_batch_size", DEFAULT_COV_SUBSCRIBE_BATCH_SIZE
        ))
        self._cov_unsubscribe_timeout = self._safe_float(config, "cov_unsubscribe_timeout", DEFAULT_COV_UNSUBSCRIBE_TIMEOUT)
        self._cov_baseline_interval = self._safe_float(config, "cov_baseline_interval", DEFAULT_COV_BASELINE_INTERVAL)

        self._points: List[Dict[str, Any]] = config.get("points", [])
        self._app: Any = None  # 将使用共享实例
        self._device_online = False
        self._offline_counter = 0
        self._last_reconnect_time: float = 0.0
        self._point_order: List[str] = []
        self._point_map: Dict[str, Dict[str, Any]] = {}
        self._write_points: Dict[str, Dict[str, Any]] = {}

        # COV 运行状态
        self._cov_manager: Optional[BACnetCOVManager] = None
        self._cov_eligible: List[Dict[str, Any]] = []  # 可订阅点位（presentValue）
        self._cov_non_cov_points: Set[str] = set()  # 非 presentValue、需常规轮询的点
        self._point_cache: Dict[str, Any] = {}  # 点位最新值缓存（基线 + COV 更新）
        self._cov_baseline_done = False
        self._last_baseline: float = 0.0
        self._cov_updates_during_baseline: Set[str] = set()

        if not self._points:
            logger.warning(f"No points configured for BACnet device {self._asset_name}")
        elif self._cov_enabled:
            logger.info(f"COV subscription enabled for {self._asset_name}")
    
    async def connect(self) -> bool:
        """
        连接到 BACnet 设备
        
        使用共享的 Application 实例（端口 47809）
        所有 BACnet 设备共享同一个 UDP socket
        """
        if not _check_bacnet_available():
            logger.error("bacpypes3 is not installed. Install it with: pip install bacpypes3")
            return False
        
        app_reference_obtained = False  # 标记变量：跟踪引用是否已获取
        
        try:
            logger.info(f"Connecting to BACnet device at {self._host}:{self._port}...")

            # 多台部署各自进程的 pid 都从 1 计数，先按本机出口地址错开
            # pid 区间（见 _derive_pid_base），必须在任何 COV 订阅前完成
            await BACnetAppManager.seed_pid_base(self._host, self._port)

            # 防御：若外部显式重复 connect（而没走 disconnect），先清理旧订阅，
            # 否则 _setup_point_mappings 清空 _cov_eligible 后旧 manager 无法重建。
            if self._cov_manager is not None:
                try:
                    await self._cov_manager.stop()
                except Exception as e:
                    logger.error(f"Error stopping stale COV manager on connect: {e}")
                finally:
                    self._cov_manager = None
                    self._cov_baseline_done = False

            # 获取共享的 Application 实例
            self._app = await BACnetAppManager.get_shared_app()
            app_reference_obtained = True  # 标记已成功获取引用
            
            # 测试连接
            if await self._test_connection():
                self._connected = True
                self._device_online = True
                self._offline_counter = 0
                
                self._setup_point_mappings()
                
                logger.info(
                    f"Connected to BACnet device {self._asset_name} "
                    f"using shared app (port 47809)"
                )
                return True
            else:
                logger.error(f"Failed to connect to BACnet device at {self._host}:{self._port}")
                self._connected = False
                # 连接失败，释放共享实例引用
                await BACnetAppManager.release_shared_app()
                self._app = None
                await self._create_offline_reading()
                return False
                
        except Exception as e:
            logger.error(f"BACnet connection error: {e}")
            self._connected = False
            
            # 使用标记确保引用计数正确释放
            if app_reference_obtained:
                try:
                    await BACnetAppManager.release_shared_app()
                    logger.debug(f"Released shared app reference after exception for {self._asset_name}")
                except Exception as release_error:
                    logger.debug(f"Error releasing reference during exception handling: {release_error}")
                finally:
                    self._app = None
            
            await self._create_offline_reading()
            return False
    
    async def disconnect(self) -> None:
        """
        断开连接

        先停止 COV 订阅（退订请求需要 app 仍存活），再释放共享 Application 引用。
        """
        # 必须先停 COV：最后一个设备释放共享 app 后会 close UDP socket，
        # 之后再发退订请求会失败并留下设备侧僵尸订阅
        if self._cov_manager:
            try:
                await self._cov_manager.stop()
            except Exception as e:
                logger.error(f"Error stopping COV manager: {e}")
            finally:
                self._cov_manager = None

        if self._app:
            try:
                # 释放共享实例引用
                await BACnetAppManager.release_shared_app()
            except Exception as e:
                logger.error(f"Error releasing shared app: {e}")
            finally:
                self._app = None
                self._connected = False
                self._device_online = False
                self._offline_counter = 0
                self._point_order.clear()
                self._point_map.clear()
                self._write_points.clear()
                self._cov_eligible.clear()
                self._cov_non_cov_points.clear()
                self._point_cache.clear()
                self._cov_baseline_done = False
                logger.info(f"Disconnected from BACnet device {self._asset_name}")
    
    async def poll(self) -> List[Reading]:
        """轮询数据"""
        poll_start = time.time()
        
        if not await self._ensure_connection():
            return await self._create_offline_reading()
        
        if not self._point_order:
            logger.warning("No points configured")
            return []
        
        try:
            if not await self._check_heartbeat():
                # ✅ 只标记设备离线，不释放共享实例引用
                # 共享实例是全局资源，单个设备的心跳失败不应影响其他设备
                self._device_online = False
                self._connected = False
                logger.warning(
                    f"Heartbeat check failed, device {self._asset_name} marked offline "
                    f"(shared app remains active for other devices)"
                )
                
                # ✅ 不调用 release_shared_app()
                # 让 _ensure_connection() 使用现有引用尝试重连
                return await self._create_offline_reading()
            
            self._device_online = True
            self._offline_counter = 0

            raw_data = await self._get_poll_data()
            
            points_data = self.convert_data(raw_data, self._points, context={
                "device_id": self._asset_name,
                "connection_status": "connected"
            })
            
            if not points_data:
                return []
            
            standard_points = [StandardDataPoint(**p) for p in points_data]
            reading = self.create_reading_from_points(standard_points)
            
            if self.storage:
                await self.storage.write(reading)
            
            await self.publish_readings([reading])
            
            poll_duration = time.time() - poll_start
            successful_count = sum(1 for p in points_data if p.get("quality") == "good")
            await self._update_performance_stats(poll_duration, len(self._point_order), successful_count)
            
            logger.info(
                f"Poll completed for {self._asset_name}: "
                f"{len(self._point_order)} points in {poll_duration:.2f}s "
                f"(avg: {self._performance_stats['avg_poll_time']:.2f}s, "
                f"success_rate: {self._performance_stats['success_rate']:.1%})"
            )
            
            return [reading]
            
        except Exception as e:
            logger.error(f"Poll error: {e}")
            return await self._create_offline_reading()

    async def _get_poll_data(self) -> Dict[str, Any]:
        """获取本轮点位数据：COV 启用且订阅健康时用缓存，否则全量读设备"""
        if self._cov_enabled and self._cov_manager and self._cov_manager.has_pending:
            await self._cov_manager.subscribe_next_batch()

        now = time.time()
        cov_active = bool(self._cov_manager and self._cov_manager.active_count > 0)
        cov_pending = bool(self._cov_manager and self._cov_manager.has_pending)
        # COV 关闭时无订阅可依赖，必须每轮全量读设备（不依赖 _cov_manager 为 None）
        need_baseline = (
            not self._cov_enabled
            or not self._cov_baseline_done
            or (now - self._last_baseline >= self._cov_baseline_interval)
            or (not cov_active and not cov_pending)
        )

        if need_baseline:
            # 用"drain"语义消费 COV 脏点：每次取走并清空，避免固定时点 clear
            # 丢失后续 await（_start_cov / retry_failed）期间到达的通知。
            cov_updates = getattr(self, "_cov_updates_during_baseline", None)

            def drain_updates() -> set:
                if cov_updates is None:
                    return set()
                drained = set(cov_updates)
                cov_updates.clear()
                return drained

            def apply_updates(target: Dict[str, Any], names: set) -> None:
                for name in names:
                    if name in self._point_cache:
                        target[name] = self._point_cache[name]

            # 基线读开始前清空历史脏点（上一轮未消费的），它们已体现在快照里。
            # 快照读抛异常时不消费新脏点：point_cache 已是最新，下一轮会重新取快照。
            drain_updates()
            raw_data = await self._read_snapshot()
            # 只更新读到值的点：读失败(None)的点保留上一次的 known-good 值，
            # 但本轮 raw_data 仍返回 None，所以下游 Reading 能看到 bad quality。
            first_batch = drain_updates()  # 快照读期间到达的 COV
            fresh = {k: v for k, v in raw_data.items()
                     if v is not None and k not in first_batch}
            self._point_cache.update(fresh)
            # 本轮输出也要反映 COV 更新（快照读时刻早于通知）
            apply_updates(raw_data, first_batch)

            self._last_baseline = now
            self._cov_baseline_done = True
            if self._cov_enabled:
                if self._cov_manager is None:
                    await self._start_cov()
                elif not self._cov_manager.has_pending and self._cov_manager.failed_points:
                    # 基线时重试之前订阅失败的点，避免它们永远停在基线值
                    await self._cov_manager.retry_failed(self._cov_eligible)
            # 后处理期间到达的 COV 也补进本轮，不留给下一轮（下轮会 drain 丢弃）
            apply_updates(raw_data, drain_updates())
            return raw_data

        # COV 订阅健康且未到基线周期：用缓存 + 未覆盖点降级轮询。
        # 非 presentValue 点、订阅失败点、待订阅点、被 cov_max_points 截断的点
        # 都不会收到 COV 通知，直接返回缓存会停在旧值，必须每轮实时读。
        degraded_names = set(self._cov_non_cov_points)
        if self._cov_manager:
            degraded_names |= self._cov_manager.degraded_points
            eligible_names = {p.get("name") for p in self._cov_eligible}
            tracked = (
                self._cov_manager.active_points
                | self._cov_manager.pending_points
                | self._cov_manager.failed_points
            )
            degraded_names |= eligible_names - tracked
        degraded_names &= set(self._point_order)
        live_data: Dict[str, Any] = {}
        if degraded_names:
            logger.debug(
                f"COV degraded for {self._asset_name}: polling {len(degraded_names)} points"
            )
            live_data = await self._read_points_concurrent(sorted(degraded_names))

        # 快照必须在 await 之后取：读失败点期间到达的 COV 更新也能进入本轮
        raw_data = dict(self._point_cache)
        if degraded_names:
            # 降级点必须以实时读结果为准：
            # - 读到值 → 用新值；
            # - 读失败（包括 BaseException 导致 live_data 缺 key）→ 显式置 None，
            #   让 converter 判 bad，避免旧缓存值伪装成 good。
            for name in degraded_names:
                raw_data[name] = live_data.get(name)
            # cache 只更新非 None，保留 known-good 值供订阅恢复后使用
            self._point_cache.update({k: v for k, v in live_data.items() if v is not None})

        logger.debug(
            f"Using COV cache for {self._asset_name} ({cov_active} subscriptions, "
            f"{len(degraded_names)} degraded)"
        )
        return raw_data

    async def _read_snapshot(self) -> Dict[str, Any]:
        """全量读一次设备点位（写库/事件仍按原有 poll 节奏输出）"""
        if self._device_supports_batch is None and self._batch_read_enabled:
            self._device_supports_batch = await self._probe_device_capabilities()

        if self._device_supports_batch and self._batch_read_enabled:
            logger.debug(f"Using batch read for {self._asset_name}")
            return await self._read_points_batch()
        logger.debug(f"Using concurrent read for {self._asset_name}")
        return await self._read_points_concurrent()

    async def _start_cov(self) -> None:
        """建立 COV 订阅"""
        if not self._cov_enabled or self._app is None or _Address is None:
            return
        if self._cov_manager is not None:
            return
        if not self._cov_eligible:
            logger.warning(f"COV enabled but no eligible points for {self._asset_name}")
            return

        try:
            address = _Address(f"{self._host}:{self._port}")
        except Exception as exc:
            logger.error(f"Failed to build COV address for {self._asset_name}: {exc}")
            return

        manager = BACnetCOVManager(
            app=self._app,
            address=address,
            on_value=self._on_cov_value,
            acquire_pid=BACnetAppManager.acquire_cov_pid,
            release_pid=BACnetAppManager.release_cov_pid,
            max_points=self._cov_max_points,
            lifetime=self._cov_lifetime,
            confirmed=self._cov_confirmed,
            concurrency=self._cov_concurrency,
            unsubscribe_timeout=self._cov_unsubscribe_timeout,
            batch_size=self._cov_batch_size,
        )
        # 先挂 manager 并保留 pending，由后续 poll 按批推进订阅。
        manager.enqueue_points(self._cov_eligible)
        self._cov_manager = manager
        logger.info(
            f"COV manager initialized for {self._asset_name}: "
            f"pending={len(manager.pending_points)}, batch_size={self._cov_batch_size}"
        )

    async def _on_cov_value(
        self, point_name: str, value: Any, property_id: str
    ) -> None:
        """COV 通知回调：更新点位值缓存与运行时状态属性。

        - presentValue：写入点位值缓存（Reading 仍由 poll 周期输出）；
        - status-flags / reliability：写入点位配置的运行时状态，供
          converter 的二态质量评估使用，不写值缓存；
        - 其他属性（如 current-command-priority）：忽略。
        """
        point_info = self._point_map.get(point_name)
        if not point_info:
            return

        # 运行时状态写到 point.config（与 self._points 中的点位字典是同一对象），
        # converter._pick_state 从该字典读取
        runtime_config = point_info.setdefault("config", {})
        prop = str(property_id).lower().replace("_", "-")
        if prop in ("status-flags", "statusflags"):
            runtime_config["_runtime_status_flags"] = value
            logger.debug(f"COV state update: {self._asset_name}/{point_name} status_flags={value!r}")
            return
        if prop == "reliability":
            runtime_config["_runtime_reliability"] = value
            logger.debug(f"COV state update: {self._asset_name}/{point_name} reliability={value!r}")
            return

        configured = _normalize_property_id(point_info.get("property_id", "presentValue"))
        if _normalize_property_id(prop) != configured or configured != "presentvalue":
            return


        self._point_cache[point_name] = value
        if hasattr(self, "_cov_updates_during_baseline"):
            self._cov_updates_during_baseline.add(point_name)
        logger.debug(f"COV value update: {self._asset_name}/{point_name} = {value!r}")

    async def write_setpoint(
        self, asset: str, point: str, value: Any, priority: Optional[int] = None
    ) -> bool:
        """写入点位值

        Args:
            asset: 资产名称
            point: 点位名称
            value: 写入值
            priority: 请求级写优先级（1-16）。显式传入时覆盖点位配置
                write_priority；非法值直接失败而非静默降级；None 时
                使用点位配置（未配置则设备按最低优先级 16 写入）
        """
        if not self._connected or not self._app:
            logger.error("Not connected to BACnet device")
            return False

        write_info = self._write_points.get(point)
        if not write_info:
            logger.error(f"Point {point} not found or not writable")
            return False

        # 请求级 priority 显式覆盖点位配置；校验失败则拒绝写入，
        # 避免调用方以为写入高优先级而实际按默认 16 落盘
        priority_override: Optional[int] = None
        if priority is not None:
            priority_override = self._normalize_write_priority(priority, point)
            if priority_override is None:
                logger.error(
                    f"Point {point}: invalid request-level priority {priority!r}, "
                    f"write aborted"
                )
                return False

        point_config = write_info.get("config")
        raw_value = self._reverse_transform_value(value, point_config) if point_config else value
        if raw_value is None and value is not None:
            logger.error(f"Failed to reverse transform value {value} for point {point}")
            return False

        property_id = write_info.get("property_id", "presentValue")
        standard_type = BACNET_DATA_TYPES.get(write_info.get("object_type"), {}).get("standard_type")

        try:
            device_value = int(raw_value) if standard_type == "int" else raw_value
            success = await self._write_point_value(
                write_info, device_value, priority_override=priority_override
            )
            if success:
                logger.info(f"Successfully wrote {value} to {point}")
                # 只有写 presentValue 时才是点位当前值；其它属性写成功不代表
                # Reading 值变化。缓存保存真正发给设备的原始值。
                if _normalize_property_id(property_id) == "presentvalue":
                    self._point_cache[point] = device_value
                    if hasattr(self, "_cov_updates_during_baseline"):
                        self._cov_updates_during_baseline.add(point)
            else:
                logger.error(f"Failed to write {value} to {point}")
            return success

        except asyncio.TimeoutError:
            # 写超时向上传播（其余异常仍归一化为 False）：
            # 由 CommandExecutor 将命令标记为 FAILED，保持"超时=失败"语义
            raise

        except Exception as e:
            logger.error(f"Write error for {point}: {e}")
            return False
    
    async def _test_connection(self) -> bool:
        """测试连接"""
        if not self._app:
            return False
        
        try:
            if self._heartbeat_mode == HEARTBEAT_MODE_DEVICE_OBJECT:
                return await self._check_device_object()
            return True
        except Exception as e:
            logger.error(f"Connection test failed: {e}")
            return False
    
    async def _check_device_object(self) -> bool:
        """
        通过读取设备对象的标准属性来检查设备是否在线
        
        读取 device 对象的标准属性（如 objectName, systemStatus 等）
        这是 BACnet 协议的标准做法，比读取普通点位更可靠
        """
        if not self._app:
            return False
        
        try:
            device_address = f"{self._host}:{self._port}"
            object_identifier = f"device,{self._device_id}"
            
            response = await asyncio.wait_for(
                self._app.read_property(
                    device_address,
                    object_identifier,
                    self._heartbeat_property
                ),
                timeout=self._heartbeat_timeout
            )
            
            if _ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack):
                logger.warning(
                    f"Device object check failed - "
                    f"device_address={device_address}, "
                    f"device_id={self._device_id}, "
                    f"property={self._heartbeat_property}, "
                    f"error={response}"
                )
                return False
            
            if response is not None:
                logger.debug(f"Device object check successful, {self._heartbeat_property}={response}")
                return True
            else:
                logger.warning("Device object check failed: no response")
                return False
                
        except asyncio.TimeoutError:
            logger.warning(f"Device object check timeout after {self._heartbeat_timeout}s")
            return False
        except Exception as e:
            logger.error(f"Device object check failed: {e}")
            return False
    
    async def _check_heartbeat(self) -> bool:
        """
        执行心跳检测
        
        根据配置的心跳模式选择不同的检测方式：
        - device_object: 读取设备对象的标准属性（推荐）
        - none: 跳过心跳检测
        """
        if self._heartbeat_mode == HEARTBEAT_MODE_NONE:
            return True
        
        if self._heartbeat_mode == HEARTBEAT_MODE_DEVICE_OBJECT:
            for attempt in range(self._heartbeat_retries):
                if await self._check_device_object():
                    return True
                if attempt < self._heartbeat_retries - 1:
                    await asyncio.sleep(1.0)
            return False
        
        return True
    
    async def _ensure_connection(self) -> bool:
        """
        确保连接可用，使用基于时间间隔的重连策略

        - 有共享实例引用时尝试 test_connection 重连（心跳失败场景）
        - 无引用时调用 connect 获取引用（初始状态或 disconnect 后）
        """
        if self._connected and self._app:
            return True

        now = time.time()
        if now - self._last_reconnect_time < self._reconnect_interval:
            return False

        self._last_reconnect_time = now
        self._offline_counter += 1

        if self._app:
            # 心跳失败：用现有引用重连
            logger.info(f"Attempting reconnect for {self._asset_name} (attempt {self._offline_counter})")
            try:
                if await self._test_connection():
                    self._connected = True
                    self._device_online = True
                    self._offline_counter = 0
                    # 设备可能已重启，原 COV 订阅在设备侧已失效；清理本地
                    # 订阅状态并强制下一轮 poll 重新基线 + 重建订阅，
                    # 否则 _get_poll_data 会一直返回 stale 缓存直到基线到期。
                    if self._cov_enabled and self._cov_manager is not None:
                        logger.info(f"Rebuilding COV subscriptions for {self._asset_name} after reconnect")
                        try:
                            # 用 abandon 而非 stop：设备重启后订阅已失效，
                            # 逐个发退订请求会等到 TSM 超时，撑爆 poll 的 30s 超时
                            await self._cov_manager.abandon()
                        except Exception as e:
                            logger.error(f"Error abandoning COV manager on reconnect: {e}")
                        finally:
                            self._cov_manager = None
                            self._cov_baseline_done = False
                            self._point_cache.clear()
                    logger.info(f"Reconnected to {self._asset_name} using existing shared app reference")
                    return True
                logger.warning(f"Reconnect test failed for {self._asset_name}")
                return False
            except Exception as e:
                logger.error(f"Error during reconnect test for {self._asset_name}: {e}")
                return False

        # 初始状态或 disconnect 后：获取引用
        logger.info(f"Attempting initial connect for {self._asset_name} (attempt {self._offline_counter})")
        return await self.connect()
    
    def _setup_point_mappings(self) -> None:
        """设置点位映射"""
        self._point_order.clear()
        self._point_map.clear()
        self._write_points.clear()
        self._cov_eligible.clear()
        self._cov_non_cov_points.clear()
        
        eligible_names: Set[str] = set()
        for point in self._points:
            point_name = point.get("name")
            if not point_name:
                continue
            
            object_type = self._get_point_config(point, "object_type")
            object_instance = self._get_point_config(point, "object_instance")
            writable = self._get_point_config(point, "writable", False)
            
            if not object_type or object_instance is None:
                logger.warning(f"Missing object_type or object_instance for point {point_name}")
                continue
            
            property_id = self._get_point_config(point, "property_id", "presentValue")
            point_info = {
                "name": point_name,
                "object_type": object_type,
                "object_instance": object_instance,
                "property_id": property_id,
                "config": point
            }
            
            self._point_map[point_name] = point_info
            self._point_order.append(point_name)
            
            if writable:
                self._write_points[point_name] = point_info

            # COV 只通知 presentValue，只有这类点位可订阅。
            if self._cov_enabled and _normalize_property_id(property_id) == "presentvalue":
                self._cov_eligible.append(point_info)
                eligible_names.add(point_name)
            elif self._cov_enabled:
                self._cov_non_cov_points.add(point_name)

        if self._cov_enabled:
            logger.debug(
                "COV coverage: "
                f"eligible={len(eligible_names)}, polling={len(self._cov_non_cov_points)}"
            )
    
    async def _read_with_retry(
        self,
        point_info: Dict[str, Any],
        timeout: float,
        max_retries: int,
        retry_interval: float
    ) -> Any:
        """带重试的读取"""
        for attempt in range(max_retries + 1):
            try:
                value = await asyncio.wait_for(
                    self._read_point_value(point_info),
                    timeout=timeout
                )
                return value
            except asyncio.TimeoutError:
                logger.warning(
                    f"Point {point_info['name']} timeout after {timeout}s "
                    f"(attempt {attempt + 1}/{max_retries + 1})"
                )
                if attempt < max_retries:
                    await asyncio.sleep(retry_interval)
            except asyncio.CancelledError:
                raise
            except BaseException as e:
                # bacpypes3 Error/Reject/Abort 继承 BaseException，必须捕获，
                # 否则 gather(return_exceptions=True) 返回的异常让该点缺失。
                logger.error(
                    f"Error reading point {point_info['name']}: "
                    f"{type(e).__name__}: {e!r}"
                )
                if attempt < max_retries:
                    await asyncio.sleep(retry_interval)
        
        return None
    
    async def _read_points_concurrent(
        self, 
        point_names: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        并发读取点位 - 性能优化方案
        
        Args:
            point_names: 要读取的点位名称列表，None表示读取所有点位
        
        Returns:
            点位数据字典
        """
        if point_names is None:
            point_names = self._point_order
        
        if not point_names:
            return {}
        
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrent_reads)
        
        async def read_single_point(point_name: str) -> tuple:
            """读取单个点位（带信号量控制）"""
            async with self._semaphore:
                point_info = self._point_map.get(point_name)
                if not point_info:
                    return (point_name, None)
                
                value = await self._read_with_retry(
                    point_info,
                    self._point_timeout,
                    self._point_retries,
                    self.POINT_RETRY_INTERVAL
                )
                return (point_name, value)
        
        tasks = [read_single_point(name) for name in point_names]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        raw_data = {}
        for result in results:
            # bacpypes3 的 Error/Reject/Abort 继承 BaseException 而非 Exception，
            # gather(return_exceptions=True) 会原样返回，必须用 BaseException 判定，
            # 否则对 Error 对象解包会抛 "cannot unpack non-iterable"。
            if isinstance(result, BaseException):
                logger.error(f"Error in concurrent read: {result}")
                continue
            if not isinstance(result, tuple) or len(result) != 2:
                logger.error(f"Unexpected concurrent read result: {result!r}")
                continue
            point_name, value = result
            raw_data[point_name] = value
        
        return raw_data
    
    async def _probe_device_capabilities(self) -> bool:
        """
        探测设备是否支持ReadPropertyMultiple服务
        
        Returns:
            True: 支持批量读取
            False: 不支持，需要降级
        """
        if not self._app or not self._points:
            self._device_supports_batch = False
            return False
        
        try:
            test_points = self._points[:3]
            
            # bacpypes3 0.0.106 的 read_property_multiple 参数是扁平序列：
            # [oid1, [props1], oid2, [props2], ...]（签名标注 List[Tuple] 是误导）
            parameter_list = []
            for point in test_points:
                object_type = self._get_point_config(point, "object_type")
                object_instance = self._get_point_config(point, "object_instance")
                property_id = self._get_point_config(point, "property_id", "presentValue")
                
                if not object_type or object_instance is None:
                    continue

                parameter_list.append(
                    self._make_object_identifier(object_type, object_instance)
                )
                parameter_list.append([property_id])
            
            if not parameter_list:
                self._device_supports_batch = False
                return False
            
            device_address = f"{self._host}:{self._port}"
            
            logger.info(f"Probing device {self._asset_name} for ReadPropertyMultiple support...")
            
            if not hasattr(self._app, 'read_property_multiple'):
                logger.warning("bacpypes3 library does not support read_property_multiple")
                self._device_supports_batch = False
                return False
            
            response = await asyncio.wait_for(
                self._app.read_property_multiple(
                    device_address,
                    parameter_list
                ),
                timeout=5.0
            )
            
            if response is not None and not (_ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack)):
                logger.info(f"Device {self._asset_name} supports ReadPropertyMultiple")
                self._device_supports_batch = True
                return True
            else:
                logger.warning(f"Device {self._asset_name} returned error for ReadPropertyMultiple")
                self._device_supports_batch = False
                return False
                
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            logger.warning(f"Device {self._asset_name} timeout during capability probe")
            self._device_supports_batch = False
            return False
        except BaseException as e:
            logger.warning(f"Device {self._asset_name} does not support ReadPropertyMultiple: {type(e).__name__}: {e!r}")
            self._device_supports_batch = False
            return False
    
    async def _read_points_batch(self) -> Dict[str, Any]:
        """
        批量读取点位 - 使用ReadPropertyMultiple
        
        Returns:
            点位数据字典
        """
        raw_data = {}
        
        try:
            total_points = len(self._point_order)
            batch_count = (total_points + self._batch_size - 1) // self._batch_size
            
            logger.debug(
                f"Reading {total_points} points in {batch_count} batches "
                f"(batch_size={self._batch_size})"
            )
            
            for batch_idx in range(batch_count):
                start_idx = batch_idx * self._batch_size
                end_idx = min(start_idx + self._batch_size, total_points)
                batch_points = self._point_order[start_idx:end_idx]
                
                # bacpypes3 0.0.106 需要扁平序列 [oid1, [props1], oid2, [props2], ...]
                # 用 ObjectIdentifier 对象，保证响应里的 oid 能直接匹配
                point_to_obj_id: Dict[str, Any] = {}
                parameter_list = []
                for point_name in batch_points:
                    point_info = self._point_map.get(point_name)
                    if not point_info:
                        continue
                    
                    object_type = point_info.get("object_type")
                    object_instance = point_info.get("object_instance")
                    property_id = point_info.get("property_id", "presentValue")

                    try:
                        obj_id = self._make_object_identifier(object_type, object_instance)
                    except ValueError as exc:
                        logger.warning(f"Batch read skipped for {point_name}: {exc}")
                        raw_data[point_name] = None
                        continue
                    point_to_obj_id[point_name] = obj_id
                    parameter_list.append(obj_id)
                    # 基线读同时取状态属性，避免 COV 盲区；设备不支持时
                    # 这些属性不会出现在响应里，不影响主值读取
                    parameter_list.append([property_id, "status-flags", "reliability"])
                
                if not parameter_list:
                    continue
                
                device_address = f"{self._host}:{self._port}"
                
                try:
                    response = await asyncio.wait_for(
                        self._app.read_property_multiple(
                            device_address,
                            parameter_list
                        ),
                        timeout=self._point_timeout * 2
                    )
                    
                    if response is not None and not (_ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack)):
                        # 返回 List[Tuple[oid, property_id, array_index, value]]
                        # 按 oid + property_id 建索引，ErrorType 视为读取失败
                        response_map: Dict[tuple, Any] = {}
                        for item in response:
                            if not isinstance(item, tuple) or len(item) < 4:
                                continue
                            resp_oid, resp_prop, _resp_idx, resp_value = item[:4]
                            if hasattr(resp_value, "errorClass") or type(resp_value).__name__ == "ErrorType":
                                continue
                            response_map[(resp_oid, str(resp_prop))] = resp_value

                        # 预构建 (oid, 归一化属性名) -> value 索引，避免逐点
                        # 遍历响应导致 3000 点 O(n²) 比较
                        response_index: Dict[tuple, Any] = {}
                        for (resp_oid, resp_prop), resp_value in response_map.items():
                            key = (
                                resp_oid,
                                BACnetCOVManager.normalize_object_type(resp_prop),
                            )
                            response_index[key] = resp_value

                        for point_name, obj_id in point_to_obj_id.items():
                            point_info = self._point_map.get(point_name, {})
                            prop_id = point_info.get("property_id", "presentValue")
                            key = (
                                obj_id,
                                BACnetCOVManager.normalize_object_type(str(prop_id)),
                            )
                            matched = response_index.get(key)
                            if matched is not None:
                                raw_data[point_name] = (
                                    matched.value if hasattr(matched, "value") else matched
                                )
                            else:
                                raw_data[point_name] = None
                                logger.debug(f"Point {point_name} not in batch response")

                            # 同步状态属性到 point.config 供 converter 读取
                            runtime_config = point_info.setdefault("config", {})
                            for state_prop, state_key in STATE_PROP_MAP.items():
                                state_val = response_index.get((
                                    obj_id,
                                    BACnetCOVManager.normalize_object_type(state_prop),
                                ))
                                if state_val is not None:
                                    runtime_config[state_key] = _unpack_property_value(state_val)
                    else:
                        logger.warning(
                            f"Batch read failed for batch {batch_idx + 1}/{batch_count}, "
                            f"falling back to concurrent read"
                        )
                        batch_data = await self._read_points_concurrent(batch_points)
                        raw_data.update(batch_data)
                        
                except asyncio.TimeoutError:
                    logger.warning(
                        f"Batch read timeout for batch {batch_idx + 1}/{batch_count}, "
                        f"falling back to concurrent read"
                    )
                    batch_data = await self._read_points_concurrent(batch_points)
                    raw_data.update(batch_data)
                    
                except asyncio.CancelledError:
                    raise
                except BaseException as e:
                    # bacpypes3 Error/Reject/Abort 继承 BaseException，必须捕获
                    logger.error(f"Batch read error: {type(e).__name__}: {e!r}, falling back to concurrent read")
                    batch_data = await self._read_points_concurrent(batch_points)
                    raw_data.update(batch_data)
            
            return raw_data
            
        except asyncio.CancelledError:
            raise
        except BaseException as e:
            logger.error(f"Batch read failed completely: {type(e).__name__}: {e!r}")
            return await self._read_points_concurrent()
    
    async def _read_point_value(self, point_info: Dict[str, Any]) -> Any:
        """读取单个点位值 (bacpypes3)"""
        if not self._app:
            return None
        
        try:
            object_type = point_info.get("object_type")
            object_instance = point_info.get("object_instance")
            property_id = point_info.get("property_id", "presentValue")
            
            device_address = f"{self._host}:{self._port}"
            object_identifier = f"{object_type},{object_instance}"
            
            logger.debug(
                f"Reading point - device: {device_address}, "
                f"object: {object_identifier}, "
                f"property: {property_id}"
            )
            
            # 优先一次 RPM 同时读主值 + 状态属性，避免"先读值再读状态"
            # 两次请求导致基线读耗时翻倍（3000 点实测 1.7s → 4.0s）。
            value = None
            rpm_ok = False
            try:
                obj_id = self._make_object_identifier(object_type, object_instance)
                rpm_response = await self._app.read_property_multiple(
                    device_address,
                    [obj_id, [property_id, "status-flags", "reliability"]],
                )
                if rpm_response and not (
                    _ErrorRejectAbortNack and isinstance(rpm_response, _ErrorRejectAbortNack)
                ):
                    runtime_config = point_info.setdefault("config", {})
                    for item in rpm_response:
                        if not isinstance(item, tuple) or len(item) < 4:
                            continue
                        _oid, resp_prop, _idx, resp_value = item[:4]
                        if hasattr(resp_value, "errorClass") or type(resp_value).__name__ == "ErrorType":
                            continue
                        prop_text = str(resp_prop).lower().replace("_", "-")
                        normalized = BACnetCOVManager.normalize_object_type(str(resp_prop))
                        expected = BACnetCOVManager.normalize_object_type(str(property_id))
                        if normalized == expected:
                            value = _unpack_property_value(resp_value)
                        else:
                            for state_prop, state_key in STATE_PROP_MAP.items():
                                if prop_text in (state_prop, state_prop.replace("-", "")):
                                    runtime_config[state_key] = _unpack_property_value(resp_value)
                                    break
                    rpm_ok = value is not None
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                # bacpypes3 的 Error/Reject/Abort 继承 BaseException，必须捕获才能回退
                logger.debug(f"RPM read failed for {object_identifier}, falling back: {type(exc).__name__}: {exc!r}")

            if not rpm_ok:
                # 回退：设备不支持 RPM 或 RPM 未返回主值时，用单次 ReadProperty
                response = await self._app.read_property(
                    device_address,
                    object_identifier,
                    property_id
                )
                if _ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack):
                    logger.warning(
                        f"Error reading point {point_info.get('name')} - "
                        f"object: {object_identifier}, "
                        f"property: {property_id}, "
                        f"error: {response}"
                    )
                    return None
                value = response.value if hasattr(response, 'value') else response
                # 回退路径补读状态（独立调用，失败不影响主值）
                await self._refresh_point_state(point_info, device_address, object_identifier)

            return value
            
        except asyncio.CancelledError:
            raise
        except BaseException as e:
            logger.error(
                f"Error reading point {point_info.get('name')} - "
                f"object_type: {point_info.get('object_type')}, "
                f"object_instance: {point_info.get('object_instance')}, "
                f"error_type: {type(e).__name__}, "
                f"error: {e!r}"
            )
            logger.debug("Traceback", exc_info=True)
            return None

    async def _refresh_point_state(
        self, point_info: Dict[str, Any], device_address: str, object_identifier: str
    ) -> None:
        """基线读时刷新点位状态属性（statusFlags / reliability）。

        用 ReadPropertyMultiple 一次读 2 个状态属性，减少请求数。
        读失败不影响主值，保留上次状态；状态写到 point 顶层供 converter 读取。
        """
        if not self._app:
            return
        try:
            obj_id = self._make_object_identifier(
                point_info.get("object_type"), point_info.get("object_instance")
            )
        except (ValueError, TypeError):
            return

        runtime_config = point_info.setdefault("config", {})
        props = ["status-flags", "reliability"]
        try:
            response = await asyncio.wait_for(
                self._app.read_property_multiple(device_address, [obj_id, props]),
                timeout=min(self._point_timeout, 1.5),
            )
            if not response or (_ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack)):
                return
            for item in response:
                if not isinstance(item, tuple) or len(item) < 4:
                    continue
                _oid, resp_prop, _idx, resp_value = item[:4]
                if hasattr(resp_value, "errorClass") or type(resp_value).__name__ == "ErrorType":
                    continue
                prop_text = str(resp_prop).lower().replace("_", "-")
                for state_prop, state_key in STATE_PROP_MAP.items():
                    if prop_text in (state_prop, state_prop.replace("-", "")):
                        runtime_config[state_key] = _unpack_property_value(resp_value)
                        break
        except asyncio.CancelledError:
            raise
        except BaseException:
            # RPM 失败（设备不支持 ReadPropertyMultiple）→ 回退到逐个 ReadProperty
            for prop, key in STATE_PROP_MAP.items():
                try:
                    resp = await asyncio.wait_for(
                        self._app.read_property(device_address, object_identifier, prop),
                        timeout=min(self._point_timeout, 1.0),
                    )
                    if _ErrorRejectAbortNack and isinstance(resp, _ErrorRejectAbortNack):
                        continue
                    runtime_config[key] = _unpack_property_value(resp)
                except asyncio.CancelledError:
                    raise
                except BaseException:
                    # 单个状态属性失败不影响其它属性与主值
                    continue
    
    @staticmethod
    def _normalize_write_priority(priority: Any, point_name: Any) -> Optional[int]:
        """校验点位 write_priority 配置，合法返回 1-16 整数，否则返回 None

        BACnet WriteProperty 请求不带 priority 参数时，设备按最低优先级 16 写入。
        配置非法（非整数/越界）时仅告警并回落默认行为，不阻断写入。
        """
        if priority is None or priority == "":
            return None
        # 显式拒绝 bool 与非整值浮点，避免隐式转换的静默意外语义：
        # int(True) == 1 会被当作最高写入优先级，int(8.9) == 8 静默截断
        if isinstance(priority, bool) or (
            isinstance(priority, float) and not priority.is_integer()
        ):
            logger.warning(
                f"Point {point_name}: invalid write_priority {priority!r}, "
                f"falling back to device default (16)"
            )
            return None
        try:
            normalized = int(priority)
        except (TypeError, ValueError):
            logger.warning(
                f"Point {point_name}: invalid write_priority {priority!r}, "
                f"falling back to device default (16)"
            )
            return None
        if not 1 <= normalized <= 16:
            logger.warning(
                f"Point {point_name}: write_priority {normalized} out of range 1-16, "
                f"falling back to device default (16)"
            )
            return None
        return normalized

    async def _write_point_value(
        self,
        point_info: Dict[str, Any],
        value: Any,
        priority_override: Optional[int] = None
    ) -> bool:
        """写入单个点位值 (bacpypes3)

        Args:
            point_info: 点位信息
            value: 写入值
            priority_override: 请求级优先级（已校验），非空时覆盖点位配置
        """
        if not self._app:
            return False

        try:
            object_type = point_info.get("object_type")
            object_instance = point_info.get("object_instance")
            property_id = point_info.get("property_id", "presentValue")

            # 整数语义对象类型（integerValue/positiveIntegerValue/accumulator/multiState*）
            # 做 int 强转，避免上游传入字符串导致 bacpypes3 编码失败
            standard_type = BACNET_DATA_TYPES.get(object_type, {}).get("standard_type")
            if standard_type == "int":
                value = int(value)

            device_address = f"{self._host}:{self._port}"
            object_identifier = f"{object_type},{object_instance}"

            priority = priority_override
            if priority is None:
                priority = self._normalize_write_priority(
                    self._get_point_config(point_info["config"], "write_priority"),
                    point_info.get("name"),
                )
            if priority is not None:
                logger.debug(
                    f"Writing {object_identifier}.{property_id} at priority {priority}"
                )

            response = await asyncio.wait_for(
                self._app.write_property(
                    device_address,
                    object_identifier,
                    property_id,
                    value,
                    priority=priority
                ),
                timeout=self._write_timeout
            )

            if _ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack):
                logger.error(f"Error writing point {point_info.get('name')}: {response}")
                return False

            return True

        except asyncio.TimeoutError:
            logger.error(
                f"Write timeout after {self._write_timeout}s "
                f"for point {point_info.get('name')}"
            )
            # 向上传播：由 CommandExecutor 将命令标记为 FAILED，
            # 避免"超时却返回 COMPLETED(result=False)"造成状态误导
            raise

        except Exception as e:
            logger.error(f"Error writing point {point_info.get('name')}: {e}")
            return False
    
    # ========== 点位发现相关方法 ==========
    
    def get_device_status(self) -> str:
        """
        获取设备状态（重写基类方法）

        对于 BACnet 设备，除了检查基本状态外，还需要检查 _app 是否存在，
        因为所有读取操作都需要 _app。

        Returns:
            "online" 或 "offline"
        """
        if self._running and self._connected and self._device_online and self._app:
            return "online"
        return "offline"

    def _normalize_object_type(self, obj_type: Any) -> str:
        """标准化对象类型名称

        将bacpypes3返回的对象类型转换为标准的小驼峰格式。

        Args:
            obj_type: 原始对象类型（可能是枚举、字符串等）

        Returns:
            标准化的对象类型字符串（小驼峰格式）
        """
        # 转换为字符串
        type_str = str(obj_type)

        # 如果是枚举类型，可能格式为 "ObjectType.analogInput"
        # 需要提取最后一部分
        if '.' in type_str:
            type_str = type_str.split('.')[-1]

        # 如果包含连字符（如 "analog-input"），转换为小驼峰
        if '-' in type_str:
            parts = type_str.split('-')
            type_str = parts[0] + ''.join(word.capitalize() for word in parts[1:])

        # 如果是全大写（如 "ANALOG_INPUT"），转换为小驼峰
        if '_' in type_str and type_str.isupper():
            parts = type_str.split('_')
            type_str = parts[0].lower() + ''.join(word.capitalize() for word in parts[1:])

        # 确保首字母小写（小驼峰格式）
        if type_str and type_str[0].isupper():
            type_str = type_str[0].lower() + type_str[1:]

        return type_str

    async def read_object_list(self) -> List[tuple]:
        """
        读取设备的对象列表
        
        读取设备对象的 objectList 属性，返回所有对象的列表。
        用于点位发现功能。
        
        Returns:
            对象列表，格式为 [(object_type, object_instance), ...]
            例如: [('analogInput', 1), ('analogInput', 2), ('binaryOutput', 5)]
            
        Raises:
            RuntimeError: bacpypes3未安装或设备未连接
            ValueError: 设备不支持objectList读取
        """
        if not BACNET_AVAILABLE:
            raise RuntimeError("bacpypes3 library not installed")
        
        if not self._connected or not self._app:
            raise RuntimeError("Device not connected")
        
        try:
            device_address = f"{self._host}:{self._port}"
            object_identifier = f"device,{self._device_id}"
            
            logger.info(
                f"Reading object list from device {self._asset_name} "
                f"(device_id={self._device_id})"
            )
            
            # 读取设备的 objectList 属性
            response = await asyncio.wait_for(
                self._app.read_property(
                    device_address,
                    object_identifier,
                    "objectList"
                ),
                timeout=self._point_timeout * 3  # 使用更长的超时时间
            )
            
            # 检查错误响应
            if _ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack):
                logger.error(
                    f"Failed to read objectList from device {self._device_id}: {response}"
                )
                raise ValueError(
                    f"Device does not support objectList reading or access denied: {response}"
                )
            
            # 解析对象列表
            object_list = []
            
            if response is None:
                logger.warning(f"Empty objectList response from device {self._device_id}")
                return []
            
            # 解包可能的包装对象，统一处理列表格式
            actual = response.value if hasattr(response, 'value') else response
            if isinstance(actual, list):
                for obj_id in actual:
                    if isinstance(obj_id, tuple) and len(obj_id) == 2:
                        # 记录原始对象类型，用于调试
                        original_type = obj_id[0]
                        converted_type = self._normalize_object_type(obj_id[0])
                        logger.debug(
                            f"Object type conversion: original={original_type} "
                            f"(type={type(original_type).__name__}), "
                            f"converted={converted_type}"
                        )
                        object_list.append((converted_type, int(obj_id[1])))
                    elif isinstance(obj_id, str):
                        # 字符串格式："analogInput,1"
                        parts = obj_id.split(',')
                        if len(parts) == 2:
                            normalized_type = self._normalize_object_type(parts[0].strip())
                            object_list.append((normalized_type, int(parts[1].strip())))
            
            logger.info(
                f"Successfully read {len(object_list)} objects "
                f"from device {self._asset_name}"
            )
            
            return object_list
            
        except asyncio.TimeoutError:
            logger.error(
                f"Timeout reading objectList from device {self._device_id} "
                f"after {self._point_timeout * 3}s"
            )
            raise RuntimeError("Timeout reading object list")
        
        except Exception as e:
            logger.error(
                f"Error reading objectList from device {self._device_id}: {e}",
                exc_info=True
            )
            raise
    
    async def read_property(
        self,
        object_type: str,
        object_instance: int,
        property_name: str
    ) -> Any:
        """
        读取对象的任意属性
        
        通用方法，可读取任意BACnet对象的任意属性。
        用于点位发现功能，读取对象的 objectName, description 等属性。
        
        Args:
            object_type: 对象类型（如 'analogInput', 'binaryOutput'）
            object_instance: 对象实例ID（整数）
            property_name: 属性名称（如 'objectName', 'description', 'presentValue'）
            
        Returns:
            属性值
            
        Raises:
            RuntimeError: bacpypes3未安装或设备未连接
        """
        if not BACNET_AVAILABLE:
            raise RuntimeError("bacpypes3 library not installed")
        
        if not self._connected or not self._app:
            raise RuntimeError("Device not connected")
        
        try:
            device_address = f"{self._host}:{self._port}"
            object_identifier = f"{object_type},{object_instance}"
            
            logger.debug(
                f"Reading property - device: {device_address}, "
                f"object: {object_identifier}, "
                f"property: {property_name}"
            )
            
            # 读取属性
            response = await asyncio.wait_for(
                self._app.read_property(
                    device_address,
                    object_identifier,
                    property_name
                ),
                timeout=self._point_timeout
            )
            
            # 检查错误响应
            if _ErrorRejectAbortNack and isinstance(response, _ErrorRejectAbortNack):
                logger.debug(
                    f"Error reading property {property_name} "
                    f"from {object_identifier}: {response}"
                )
                return None
            
            # 解析响应
            if hasattr(response, 'value'):
                return response.value
            
            return response
            
        except asyncio.TimeoutError:
            logger.debug(
                f"Timeout reading property {property_name} "
                f"from {object_type}:{object_instance} after {self._point_timeout}s"
            )
            return None
        
        except Exception as e:
            logger.debug(
                f"Error reading property {property_name} "
                f"from {object_type}:{object_instance}: {e}"
            )
            return None

