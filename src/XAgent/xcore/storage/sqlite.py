"""SQLite Storage Implementation with async support"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import aiosqlite

from .interface import StorageInterface, Reading
from ..utils.constants import DataConstants
from ..transform.standard_point import to_storage_point

logger = logging.getLogger(__name__)


class SQLiteStorage(StorageInterface):
    def __init__(self):
        self._db: Optional[aiosqlite.Connection] = None
        self._database_path: str = ""
        self._wal_mode: bool = True
        self._initialized: bool = False
        self._write_full_snapshot: bool = True
        self._full_snapshot_interval: float = 300.0
        self._last_written_snapshot: Dict[str, Dict[str, Tuple[Any, str, Any, Any]]] = {}
        self._last_full_snapshot_time: Dict[str, float] = {}
        self._last_device_status: Dict[str, Optional[str]] = {}

    async def initialize(self, config: Dict[str, Any]) -> None:
        self._database_path = config.get("database", "./data/xagent.db")
        self._wal_mode = config.get("wal_mode", True)
        self._write_full_snapshot = bool(config.get("write_full_snapshot", True))
        self._full_snapshot_interval = float(config.get("dedup_heartbeat_interval", 300))
        
        db_path = Path(self._database_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        
        self._db = await aiosqlite.connect(self._database_path)
        
        if self._wal_mode:
            await self._db.execute("PRAGMA journal_mode=WAL")
        
        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset TEXT NOT NULL,
                timestamp REAL NOT NULL,
                service_name TEXT NOT NULL,
                data TEXT NOT NULL,
                tags TEXT,
                standard_points TEXT,
                device_status TEXT,
                created_at REAL DEFAULT (strftime('%s', 'now'))
            )
        """)
        
        await self._create_metadata_tables()

        # 迁移必须在建表之后执行：全新库首次启动时表尚不存在，
        # 先迁移会因 "no such table" 抛错并被静默吞掉，导致
        # CREATE TABLE 未覆盖的列（version/created_by 等）永久缺失
        await self._migrate_add_columns()

        await self._db.execute("""
            CREATE INDEX IF NOT EXISTS idx_readings_asset
            ON readings(asset)
        """)
        
        await self._db.execute("""
            CREATE INDEX IF NOT EXISTS idx_readings_timestamp 
            ON readings(timestamp)
        """)
        
        await self._db.execute("""
            CREATE INDEX IF NOT EXISTS idx_readings_service 
            ON readings(service_name)
        """)

        # 复合索引：趋势查询 WHERE asset=? AND timestamp 范围 + ORDER BY timestamp DESC，
        # 消除 TEMP B-TREE 排序
        await self._db.execute("""
            CREATE INDEX IF NOT EXISTS idx_readings_asset_timestamp
            ON readings(asset, timestamp DESC)
        """)

        await self._db.commit()

        # 一次性回填：新表为空时从 readings 最新快照初始化当前值，
        # 避免升级后前端读到空值。失败不阻断启动。
        await self._backfill_latest_values()

        self._initialized = True
        logger.info(f"SQLite storage initialized: {self._database_path}")

    async def _create_metadata_tables(self) -> None:
        assert self._db is not None
        await self._db.executescript("""
            CREATE TABLE IF NOT EXISTS device_registry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset TEXT NOT NULL UNIQUE,
                name TEXT,
                description TEXT,
                service_name TEXT NOT NULL,
                plugin_name TEXT,
                plugin_config TEXT,
                config_hash TEXT,
                enabled BOOLEAN DEFAULT TRUE,
                status TEXT DEFAULT 'active',
                metadata TEXT,
                tags TEXT,
                config_path TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                deleted_at REAL,
                version INTEGER DEFAULT 1,
                created_by TEXT,
                updated_by TEXT,
                last_reload_at REAL,
                reload_count INTEGER DEFAULT 0
            );
            
            CREATE TABLE IF NOT EXISTS point_registry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset TEXT NOT NULL,
                point_name TEXT NOT NULL,
                description TEXT,
                data_type TEXT,
                unit TEXT,
                config TEXT,
                metadata TEXT,
                tags TEXT,
                enabled BOOLEAN DEFAULT TRUE,
                config_hash TEXT,
                status TEXT DEFAULT 'active',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                deleted_at REAL,
                standard_data_type TEXT,
                version INTEGER DEFAULT 1,
                created_by TEXT,
                updated_by TEXT,
                UNIQUE(asset, point_name)
            );
            
            CREATE TABLE IF NOT EXISTS plugin_registry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                type TEXT NOT NULL,
                version TEXT,
                description TEXT,
                enabled BOOLEAN DEFAULT TRUE,
                defaults TEXT,
                capabilities TEXT,
                config_path TEXT,
                status TEXT DEFAULT 'registered',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            
            CREATE TABLE IF NOT EXISTS service_registry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                display_name TEXT,
                description TEXT,
                protocol TEXT NOT NULL,
                connection_config TEXT NOT NULL,
                adapter_config TEXT,
                upload_config TEXT,
                command_config TEXT,
                enabled INTEGER DEFAULT 1,
                status TEXT DEFAULT 'offline',
                priority INTEGER DEFAULT 0,
                metadata TEXT,
                tags TEXT,
                statistics TEXT,
                config_hash TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                created_by TEXT,
                updated_by TEXT
            );
            
            CREATE INDEX IF NOT EXISTS idx_device_asset ON device_registry(asset);
            CREATE INDEX IF NOT EXISTS idx_device_status ON device_registry(status);
            CREATE INDEX IF NOT EXISTS idx_device_enabled ON device_registry(enabled);
            CREATE INDEX IF NOT EXISTS idx_device_plugin ON device_registry(plugin_name);
            CREATE INDEX IF NOT EXISTS idx_point_asset ON point_registry(asset);
            CREATE INDEX IF NOT EXISTS idx_point_status ON point_registry(status);
            CREATE INDEX IF NOT EXISTS idx_point_enabled ON point_registry(enabled);
            CREATE INDEX IF NOT EXISTS idx_plugin_name ON plugin_registry(name);
            CREATE INDEX IF NOT EXISTS idx_plugin_type ON plugin_registry(type);
            CREATE INDEX IF NOT EXISTS idx_service_name ON service_registry(name);
            CREATE INDEX IF NOT EXISTS idx_service_protocol ON service_registry(protocol);
            CREATE INDEX IF NOT EXISTS idx_service_enabled ON service_registry(enabled);
            CREATE INDEX IF NOT EXISTS idx_service_status ON service_registry(status);

            CREATE TABLE IF NOT EXISTS panel_registry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                panel_id TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                description TEXT,
                data TEXT NOT NULL DEFAULT '{}',
                enabled BOOLEAN DEFAULT TRUE,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_panel_id ON panel_registry(panel_id);
            CREATE INDEX IF NOT EXISTS idx_panel_enabled ON panel_registry(enabled);
            CREATE INDEX IF NOT EXISTS idx_panel_type ON panel_registry(type);
            CREATE INDEX IF NOT EXISTS idx_panel_created ON panel_registry(created_at);
            CREATE INDEX IF NOT EXISTS idx_panel_updated ON panel_registry(updated_at);

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at REAL NOT NULL
            );

            -- 点位当前值快照：与 readings（变化历史）分离，作为"当前值"的真相源。
            -- value 用 JSON 文本存储以兼容 bool/int/float/str/None 等类型；
            -- changed_at 为值变化时间，seen_at 为最后采集时间。
            CREATE TABLE IF NOT EXISTS latest_values (
                asset      TEXT NOT NULL,
                point_name TEXT NOT NULL,
                value      TEXT,
                quality    TEXT NOT NULL DEFAULT 'good',
                value_text TEXT,
                error_code INTEGER,
                changed_at REAL NOT NULL,
                seen_at    REAL NOT NULL,
                PRIMARY KEY (asset, point_name)
            );
            CREATE INDEX IF NOT EXISTS idx_latest_values_asset ON latest_values(asset);
            
            CREATE TABLE IF NOT EXISTS mapping_registry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                service_name TEXT NOT NULL,
                mapping_type TEXT NOT NULL,
                internal_name TEXT NOT NULL,
                external_id TEXT,
                device_id TEXT,
                description TEXT,
                enabled INTEGER DEFAULT 1,
                created_at REAL,
                updated_at REAL,
                UNIQUE(service_name, mapping_type, internal_name)
            );
            
            CREATE INDEX IF NOT EXISTS idx_mapping_service ON mapping_registry(service_name);
            CREATE INDEX IF NOT EXISTS idx_mapping_type ON mapping_registry(mapping_type);
            CREATE INDEX IF NOT EXISTS idx_mapping_internal ON mapping_registry(internal_name);
            CREATE INDEX IF NOT EXISTS idx_mapping_external ON mapping_registry(external_id);
            
            CREATE TABLE IF NOT EXISTS config_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                config TEXT,
                config_hash TEXT,
                change_type TEXT,
                changed_by TEXT,
                changed_at REAL,
                previous_version INTEGER,
                created_at REAL NOT NULL DEFAULT (strftime('%s','now')),
                UNIQUE(entity_type, entity_id, version)
            );
            
            CREATE INDEX IF NOT EXISTS idx_config_versions_entity ON config_versions(entity_type, entity_id);

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                user TEXT,
                ip_address TEXT,
                details TEXT,
                old_value TEXT,
                new_value TEXT,
                timestamp REAL NOT NULL,
                success BOOLEAN DEFAULT TRUE,
                error_message TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_audit_logs_action ON audit_logs(action);
            CREATE INDEX IF NOT EXISTS idx_audit_logs_entity ON audit_logs(entity_type, entity_id);
            CREATE INDEX IF NOT EXISTS idx_audit_logs_time ON audit_logs(timestamp);
        """)
        logger.info("Metadata tables created/verified")

    async def _migrate_add_columns(self) -> None:
        """Add new columns to existing table if they don't exist."""
        if not self._db:
            return
        try:
            async with self._db.execute("PRAGMA table_info(readings)") as cursor:
                columns = [row[1] for row in await cursor.fetchall()]
            
            if "standard_points" not in columns:
                await self._db.execute("ALTER TABLE readings ADD COLUMN standard_points TEXT")
                logger.info("Added standard_points column to readings table")
            
            if "device_status" not in columns:
                await self._db.execute("ALTER TABLE readings ADD COLUMN device_status TEXT")
                logger.info("Added device_status column to readings table")
            
            async with self._db.execute("PRAGMA table_info(device_registry)") as cursor:
                device_columns = [row[1] for row in await cursor.fetchall()]
            
            device_new_columns = {
                'name': 'TEXT',
                'description': 'TEXT',
                'plugin_name': 'TEXT',
                'plugin_config': 'TEXT',
                'enabled': 'BOOLEAN DEFAULT TRUE',
                'metadata': 'TEXT',
                'tags': 'TEXT',
                'config_path': 'TEXT',
                'version': 'INTEGER DEFAULT 1',
                'created_by': 'TEXT',
                'updated_by': 'TEXT',
                'last_reload_at': 'REAL',
                'reload_count': 'INTEGER DEFAULT 0'
            }
            
            for col_name, col_type in device_new_columns.items():
                if col_name not in device_columns:
                    await self._db.execute(f"ALTER TABLE device_registry ADD COLUMN {col_name} {col_type}")
                    logger.info(f"Added {col_name} column to device_registry table")
            
            async with self._db.execute("PRAGMA table_info(point_registry)") as cursor:
                point_columns = [row[1] for row in await cursor.fetchall()]
            
            point_new_columns = {
                'description': 'TEXT',
                'config': 'TEXT',
                'metadata': 'TEXT',
                'tags': 'TEXT',
                'enabled': 'BOOLEAN DEFAULT TRUE',
                'standard_data_type': 'TEXT',
                'version': 'INTEGER DEFAULT 1',
                'created_by': 'TEXT',
                'updated_by': 'TEXT'
            }
            
            for col_name, col_type in point_new_columns.items():
                if col_name not in point_columns:
                    await self._db.execute(f"ALTER TABLE point_registry ADD COLUMN {col_name} {col_type}")
                    logger.info(f"Added {col_name} column to point_registry table")

        except Exception as e:
            logger.warning(f"Migration check failed (this is normal for new databases): {e}")

    async def _backfill_latest_values(self) -> None:
        """每次启动从 readings 幂等补齐 latest_values 缺失的点位。

        按 (asset, point_name) 取最近一次出现的值（后出现覆盖先出现），
        兼容稀疏历史库：最新行只含变化点时，未变化点从更早行补齐。
        INSERT OR IGNORE 不覆盖正常双写已写入的当前值。

        兼容两种历史行格式：standard_points JSON 数组；或旧格式 data JSON 字典。
        回填失败只记录告警，不阻断服务启动。
        """
        if not self._db:
            return
        try:
            # 不再用 COUNT 守卫：稀疏库升级时可能只回填部分点位，
            # 若因某资产已回填一行就跳过，缺失点永远补不全。
            # 改为每次启动都扫描并从 readings 补齐（INSERT OR IGNORE 不覆盖
            # 正常双写 already 写入的当前值），保证幂等且最终一致。

            # 按 (asset, 每个点位) 取最近一次出现的值，兼容稀疏历史库：
            # 稀疏写后最新一行只含变化点，未变化点要从更早的行取。
            # 用 Python 合并（SQLite 的 json_each 在旧版本可能不可用）：
            # 按时间正序扫描，后出现的点位覆盖先出现的。
            async with self._db.execute("""
                SELECT asset, timestamp, data, standard_points
                FROM readings
                WHERE standard_points IS NOT NULL OR data IS NOT NULL
                ORDER BY asset, timestamp ASC
            """) as cursor:
                rows = await cursor.fetchall()

            # asset -> point_name -> (timestamp, point_dict)，后出现覆盖先出现
            latest_points: Dict[str, Dict[str, Tuple[float, Dict[str, Any]]]] = {}
            for asset, timestamp, data_json, standard_points_json in rows:
                points: List[Dict[str, Any]] = []
                if standard_points_json:
                    try:
                        parsed = json.loads(standard_points_json)
                        if isinstance(parsed, list):
                            points = [p for p in parsed if isinstance(p, dict)]
                    except (json.JSONDecodeError, TypeError):
                        pass
                if not points and data_json:
                    try:
                        parsed_data = json.loads(data_json)
                        if isinstance(parsed_data, dict):
                            points = [
                                {"point_name": name, "value": value, "quality": "good"}
                                for name, value in parsed_data.items()
                            ]
                    except (json.JSONDecodeError, TypeError):
                        pass
                asset_points = latest_points.setdefault(asset, {})
                for point in points:
                    name = point.get("point_name") or point.get("name")
                    if name:
                        asset_points[name] = (timestamp, point)

            values = []
            for asset in sorted(latest_points):
                for name, (timestamp, point) in latest_points[asset].items():
                    quality = point.get("quality") or "good"
                    metadata = point.get("metadata") or {}
                    error_code = metadata.get("error_code") if isinstance(metadata, dict) else None
                    if error_code is None:
                        error_code = point.get("error_code")
                    values.append((
                        asset,
                        name,
                        json.dumps(point.get("value"), sort_keys=True),
                        quality,
                        point.get("value_text"),
                        error_code,
                        timestamp,
                        timestamp,
                    ))

            if values:
                await self._db.executemany("""
                    INSERT OR IGNORE INTO latest_values
                        (asset, point_name, value, quality, value_text, error_code, changed_at, seen_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, values)
                await self._db.commit()
                logger.info(f"Backfilled {len(values)} points into latest_values")
        except Exception as e:
            logger.warning(f"Failed to backfill latest_values: {e}")

    def _point_signature(self, point: Dict[str, Any]) -> Tuple[Any, str, Any, Any]:
        """点位签名：用于判断相对上次写入是否变化。"""
        metadata = point.get("metadata") or {}
        error_code = metadata.get("error_code") if isinstance(metadata, dict) else None
        if error_code is None:
            error_code = point.get("error_code")
        return (
            json.dumps(point.get("value"), sort_keys=True),
            point.get("quality") or "good",
            error_code,
            point.get("value_text"),
        )

    def _select_points_for_readings(
        self, asset: str, slim_points: List[Dict[str, Any]], timestamp: float,
        device_status: Optional[str] = None
    ) -> Optional[List[Dict[str, Any]]]:
        """决定 readings 写入哪些点位；返回 None 表示本轮不写 readings。

        稀疏模式（write_full_snapshot=False）：
        - 首次写入 / 无上次快照 → 全量写；
        - 有变化点 → 只写变化点；
        - 无变化点但距上次全量写超过心跳周期 → 全量写（趋势/回填基线）；
        - 无变化点且未到心跳 → 不写 readings（latest_values 仍全量 UPSERT）。
        全量模式：始终写全量。
        """
        if self._write_full_snapshot or not slim_points:
            return slim_points

        current_snapshot: Dict[str, Tuple[Any, str, Any, Any]] = {}
        for p in slim_points:
            if not isinstance(p, dict):
                continue
            name = p.get("point_name") or p.get("name")
            if name:
                current_snapshot[name] = self._point_signature(p)
        last_snapshot = self._last_written_snapshot.get(asset)
        status_changed = device_status != self._last_device_status.get(asset)

        changed = []
        if last_snapshot is None or status_changed:
            # 首次写入 / 设备状态跃迁：全量，并记录全量快照时间
            self._last_full_snapshot_time[asset] = timestamp
            changed = list(slim_points)
        else:
            for point in slim_points:
                name = point.get("point_name") or point.get("name")
                if not name:
                    continue
                if self._point_signature(point) != last_snapshot.get(name):
                    changed.append(point)

        self._last_written_snapshot[asset] = current_snapshot
        self._last_device_status[asset] = device_status

        if changed:
            if last_snapshot is not None and not status_changed:
                logger.info(
                    f"Sparse write for {asset}: changed_points={len(changed)}/{len(slim_points)}"
                )
            return changed

        # 无变化点：心跳周期到达则写全量快照
        last_full = self._last_full_snapshot_time.get(asset, 0.0)
        if timestamp - last_full >= self._full_snapshot_interval:
            self._last_full_snapshot_time[asset] = timestamp
            return list(slim_points)

        return None

    async def save_batch(self, readings: List[Reading]) -> int:
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")
        
        if not readings:
            return 0
        
        # 稀疏写状态在 _select_points_for_readings 中会被推进；若后续 commit
        # 失败，buffer 会重放同一批 readings，届时新快照会误判"无变化"而
        # 丢弃历史数据。保存旧状态，提交失败时回滚。
        snapshot_backup = {
            asset: dict(snap) for asset, snap in self._last_written_snapshot.items()
        }
        full_time_backup = dict(self._last_full_snapshot_time)
        device_status_backup = dict(self._last_device_status)

        values = []
        latest_values = []
        skipped = 0
        readings_written = 0
        for reading in readings:
            try:
                # 瘦身落库：data 列不再存储（可从 standard_points 派生），写入空字符串
                # 占位（表结构为 NOT NULL，不能用 NULL）；standard_points 仅保留
                # point_name/value/quality（异常行附 error_code）。
                # 仅当 standard_points 为空时保留 data，避免信息丢失（如离线兜底路径）。
                slim_points = None
                if reading.standard_points:
                    # 剔除无法识别的脏元素，保留好点；全为脏元素时退回保留 data
                    slim_points = [
                        to_storage_point(p)
                        for p in reading.standard_points
                        if isinstance(p, dict)
                    ]

                # 稀疏写决策：决定 readings 写哪些点（或本轮不写）
                points_for_readings = self._select_points_for_readings(
                    reading.asset, slim_points or [], reading.timestamp,
                    device_status=reading.device_status
                )

                if points_for_readings is not None:
                    if points_for_readings:
                        standard_points_json = json.dumps(points_for_readings)
                        data_json = ""
                    else:
                        # 稀疏模式下空点位列表：保留 data 兜底
                        standard_points_json = None
                        data_json = json.dumps(reading.data) if reading.data else ""
                    values.append((
                        reading.asset,
                        reading.timestamp,
                        reading.service_name,
                        data_json,
                        json.dumps(reading.tags),
                        standard_points_json,
                        reading.device_status
                    ))
                    readings_written += 1

                # 双写当前值：优先用 slim_points，否则从 data 派生（离线兜底路径）。
                # value 用 JSON 文本存储；changed_at 由 UPSERT 的 CASE 决定是否更新，
                # seen_at 每次写库都更新为本次采集时间。
                latest_points = slim_points
                if not latest_points and reading.data:
                    latest_points = [
                        {"point_name": name, "value": value, "quality": "good"}
                        for name, value in reading.data.items()
                    ]
                for point in latest_points or []:
                    if not isinstance(point, dict):
                        continue
                    name = point.get("point_name") or point.get("name")
                    if not name:
                        continue
                    quality = point.get("quality") or "good"
                    metadata = point.get("metadata") or {}
                    error_code = metadata.get("error_code") if isinstance(metadata, dict) else None
                    if error_code is None:
                        error_code = point.get("error_code")
                    latest_values.append((
                        reading.asset,
                        name,
                        json.dumps(point.get("value"), sort_keys=True),
                        quality,
                        point.get("value_text"),
                        error_code,
                        reading.timestamp,
                        reading.timestamp,
                    ))
            except Exception as e:
                skipped += 1
                logger.warning(f"Error serializing reading (asset={reading.asset}): {e}")
        
        if skipped > 0:
            logger.warning(f"Skipped {skipped}/{len(readings)} readings due to serialization errors")
        
        # 稀疏模式下可能所有 reading 都被判定为"无需写 readings"，
        # 但 latest_values 仍须 UPSERT；两者都为空才是真正的序列化失败。
        if not values and not latest_values:
            raise RuntimeError(f"All {len(readings)} readings failed to serialize")
        
        try:
            if values:
                await self._db.executemany(
                    """
                    INSERT INTO readings (asset, timestamp, service_name, data, tags, standard_points, device_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    values
                )
            if latest_values:
                await self._db.executemany(
                    """
                    INSERT INTO latest_values
                        (asset, point_name, value, quality, value_text, error_code, changed_at, seen_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(asset, point_name) DO UPDATE SET
                        quality    = excluded.quality,
                        value_text = excluded.value_text,
                        error_code = excluded.error_code,
                        value      = CASE WHEN latest_values.value = excluded.value
                                          THEN latest_values.value ELSE excluded.value END,
                        changed_at = CASE WHEN latest_values.value = excluded.value
                                          THEN latest_values.changed_at ELSE excluded.seen_at END,
                        seen_at    = excluded.seen_at
                    """,
                    latest_values
                )
            await self._db.commit()
        except Exception as e:
            # 回滚内存快照，避免 buffer 重放时误判为"无变化"而丢失历史
            self._last_written_snapshot = snapshot_backup
            self._last_full_snapshot_time = full_time_backup
            self._last_device_status = device_status_backup
            logger.error(f"Error saving batch: {e}")
            raise
        
        logger.debug(f"Saved {readings_written} readings to SQLite")
        return readings_written

    async def query(
        self,
        asset: Optional[str] = None,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        limit: int = 100,
        active_only: bool = False
    ) -> List[Reading]:
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")

        # 当前值快路径：指定 asset + limit=1 + 无时间范围 + 非 active_only
        # → 从 latest_values 组装全量快照（前端点位展示、聚合回查走此路径）。
        # latest_values 为空时返回 None，自然回退到下方 readings 查询。
        if asset and limit == 1 and start_time is None and end_time is None and not active_only:
            snapshot = await self.get_latest_snapshot(asset)
            if snapshot is not None:
                return [snapshot]

        conditions = []
        params = []
        
        if asset:
            conditions.append("r.asset = ?")
            params.append(asset)
        
        if start_time is not None:
            conditions.append("r.timestamp >= ?")
            params.append(start_time)
        
        if end_time is not None:
            conditions.append("r.timestamp <= ?")
            params.append(end_time)
        
        if active_only:
            conditions.append("d.status = 'active'")
        
        where_clause = " AND ".join(conditions) if conditions else "1=1"
        params.append(limit)
        
        if active_only:
            query = f"""
                SELECT r.asset, r.timestamp, r.service_name, r.data, r.tags, r.standard_points, r.device_status
                FROM readings r
                INNER JOIN device_registry d ON r.asset = d.asset
                WHERE {where_clause}
                ORDER BY r.timestamp DESC
                LIMIT ?
            """
        else:
            query = f"""
                SELECT r.asset, r.timestamp, r.service_name, r.data, r.tags, r.standard_points, r.device_status
                FROM readings r
                WHERE {where_clause}
                ORDER BY r.timestamp DESC
                LIMIT ?
            """
        
        readings = []
        async with self._db.execute(query, params) as cursor:
            async for row in cursor:
                readings.append(self._parse_reading_row(row))

        return readings

    @staticmethod
    def _parse_reading_row(row) -> Reading:
        """将 readings 行转换为 Reading（单次解析，新旧格式兼容）

        新格式行 data 列为空字符串占位（表结构 NOT NULL），从 standard_points
        派生 {point_name: value}；旧格式行（含 data 列）直接使用原值。
        """
        standard_points: List[Dict[str, Any]] = []
        if row[5]:
            try:
                parsed = json.loads(row[5])
                if isinstance(parsed, list):
                    # 与 get_latest_snapshot 快路径对齐：点位带 timestamp，
                    # 前端展示"最后变化时间"时两条路径形状一致
                    standard_points = [
                        {**p, "timestamp": p.get("timestamp", row[1])}
                        for p in parsed if isinstance(p, dict)
                    ]
            except (json.JSONDecodeError, TypeError):
                pass

        data: Dict[str, Any] = {}
        if row[3]:
            try:
                parsed_data = json.loads(row[3])
                if isinstance(parsed_data, dict):
                    data = parsed_data
            except (json.JSONDecodeError, TypeError):
                pass
        if not data and standard_points:
            for p in standard_points:
                if not isinstance(p, dict):
                    continue
                name = p.get("point_name") or p.get("name")
                if name:
                    data[name] = p.get("value")

        return Reading(
            asset=row[0],
            timestamp=row[1],
            service_name=row[2],
            data=data,
            tags=json.loads(row[4]) if row[4] else [],
            standard_points=standard_points,
            device_status=row[6]
        )

    async def query_point_trend(
        self,
        asset: str,
        point_name: str,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        limit: int = 1000
    ) -> List[Dict[str, Any]]:
        """查询单个点位的历史趋势数据（服务端过滤，避免返回全量行 JSON）

        外层按 (asset, timestamp DESC) 索引流式扫描 + LIMIT 短路；标量子查询
        json_each/json_extract 从 standard_points 提取指定点位的 value/quality，
        EXISTS 过滤未命中行（避免返回 NULL 值行）。

        Args:
            asset: 设备 asset
            point_name: 点位名（匹配 standard_points 中的 point_name 或 name 键）
            start_time: 开始时间戳（含），None 表示不限
            end_time: 结束时间戳（含），None 表示不限
            limit: 返回条数上限

        Returns:
            [{"timestamp": float, "value": Any, "quality": str}]，按时间倒序
        """
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")

        query = """
            SELECT r.timestamp,
              (SELECT json_extract(p.value, '$.value') FROM json_each(r.standard_points) p
                WHERE json_extract(p.value, '$.point_name') = ?1
                   OR json_extract(p.value, '$.name') = ?1 LIMIT 1),
              (SELECT json_extract(p.value, '$.quality') FROM json_each(r.standard_points) p
                WHERE json_extract(p.value, '$.point_name') = ?1
                   OR json_extract(p.value, '$.name') = ?1 LIMIT 1)
            FROM readings r
            WHERE r.asset = ?2
              AND (?3 IS NULL OR r.timestamp >= ?3)
              AND (?4 IS NULL OR r.timestamp <= ?4)
              AND EXISTS (SELECT 1 FROM json_each(r.standard_points) p
                          WHERE json_extract(p.value, '$.point_name') = ?1
                             OR json_extract(p.value, '$.name') = ?1)
            ORDER BY r.timestamp DESC
            LIMIT ?5
        """
        params = [point_name, asset, start_time, end_time, limit]

        trend_points = []
        async with self._db.execute(query, params) as cursor:
            async for row in cursor:
                trend_points.append({
                    "timestamp": row[0],
                    "value": row[1],
                    "quality": row[2] or "good"
                })

        return trend_points

    async def delete_old_readings(self, before_timestamp: float) -> int:
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")
        
        async with self._db.cursor() as cursor:
            await cursor.execute(
                "DELETE FROM readings WHERE timestamp < ?",
                (before_timestamp,)
            )
            deleted = cursor.rowcount
            await self._db.commit()
        
        logger.info(f"Deleted {deleted} readings before {before_timestamp}")
        return deleted

    async def delete_old_readings_batch(
        self,
        before_timestamp: float,
        batch_size: int = 10000
    ) -> int:
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")
        
        total_deleted = 0
        
        while True:
            async with self._db.cursor() as cursor:
                await cursor.execute(
                    """
                    DELETE FROM readings 
                    WHERE id IN (
                        SELECT id FROM readings 
                        WHERE timestamp < ? 
                        LIMIT ?
                    )
                    """,
                    (before_timestamp, batch_size)
                )
                deleted = cursor.rowcount
                await self._db.commit()
                total_deleted += deleted
                
                if deleted < batch_size:
                    break
                
                await asyncio.sleep(0.1)
        
        if total_deleted > 0:
            logger.info(f"Batch deleted {total_deleted} readings before {before_timestamp}")
        return total_deleted

    async def get_storage_size(self) -> Dict[str, Any]:
        if not self._initialized or not self._db:
            return {"status": "not_initialized"}
        
        db_path = Path(self._database_path)
        db_size = db_path.stat().st_size if db_path.exists() else 0
        
        wal_path = Path(str(db_path) + "-wal")
        wal_size = wal_path.stat().st_size if wal_path.exists() else 0
        
        shm_path = Path(str(db_path) + "-shm")
        shm_size = shm_path.stat().st_size if shm_path.exists() else 0
        
        async with self._db.execute("SELECT COUNT(*) FROM readings") as cursor:
            row = await cursor.fetchone()
            total_count = row[0] if row else 0
        
        return {
            "status": "ok",
            "database_file": self._database_path,
            "database_size_bytes": db_size,
            "database_size_mb": round(db_size / (1024 * 1024), 2),
            "wal_size_bytes": wal_size,
            "shm_size_bytes": shm_size,
            "total_size_bytes": db_size + wal_size + shm_size,
            "total_size_mb": round((db_size + wal_size + shm_size) / (1024 * 1024), 2),
            "total_readings": total_count
        }

    async def vacuum(self) -> None:
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")
        
        logger.info("Starting VACUUM operation...")
        await self._db.execute("VACUUM")
        await self._db.commit()
        logger.info("VACUUM completed")

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None
            self._initialized = False
            logger.info("SQLite storage closed")

    async def get_stats(self, include_device_status: bool = False) -> Dict[str, Any]:
        if not self._initialized or not self._db:
            return {"status": "not_initialized"}
        
        async with self._db.execute("SELECT COUNT(*) FROM readings") as cursor:
            row = await cursor.fetchone()
            total_count = row[0] if row else 0
        
        async with self._db.execute(
            "SELECT MIN(timestamp), MAX(timestamp) FROM readings"
        ) as cursor:
            row = await cursor.fetchone()
            min_ts, max_ts = row if row else (None, None)
        
        async with self._db.execute(
            "SELECT COUNT(DISTINCT asset) FROM readings"
        ) as cursor:
            row = await cursor.fetchone()
            asset_count = row[0] if row else 0
        
        result = {
            "status": "ok",
            "total_readings": total_count,
            "unique_assets": asset_count,
            "time_range": {
                "start": min_ts,
                "end": max_ts
            }
        }
        
        if include_device_status:
            async with self._db.execute(
                "SELECT COUNT(*) FROM device_registry WHERE status = 'active'"
            ) as cursor:
                row = await cursor.fetchone()
                active_devices = row[0] if row else 0
            
            async with self._db.execute(
                "SELECT COUNT(*) FROM device_registry WHERE status = 'deleted'"
            ) as cursor:
                row = await cursor.fetchone()
                deleted_devices = row[0] if row else 0
            
            result["devices"] = {
                "active": active_devices,
                "deleted": deleted_devices,
                "total": active_devices + deleted_devices
            }
        
        return result

    async def get_latest_readings_by_device(self, active_only: bool = False) -> List[Reading]:
        """按设备返回当前值快照。

        优先从 latest_values 组装全量当前值（Stage 3）；若某设备尚无当前值
        （如升级过渡期），回退到 readings 最新行，保证兼容。
        """
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")

        # 确定设备列表：以 latest_values 为准，回退补上 readings 中有但
        # latest_values 中还没有的设备。
        async with self._db.execute("SELECT DISTINCT asset FROM latest_values") as cursor:
            latest_assets = {row[0] for row in await cursor.fetchall()}
        async with self._db.execute("SELECT DISTINCT asset FROM readings") as cursor:
            reading_assets = {row[0] for row in await cursor.fetchall()}
        all_assets = latest_assets | reading_assets

        if active_only:
            async with self._db.execute(
                "SELECT asset FROM device_registry WHERE status = 'active'"
            ) as cursor:
                active_assets = {row[0] for row in await cursor.fetchall()}
            # 兼容原语义：未在 registry 中的设备（d.asset IS NULL）也算 active
            async with self._db.execute(
                "SELECT asset FROM device_registry"
            ) as cursor:
                registered_assets = {row[0] for row in await cursor.fetchall()}
            all_assets = {
                a for a in all_assets
                if a in active_assets or a not in registered_assets
            }

        readings = []
        for asset in sorted(all_assets):
            if asset in latest_assets:
                snap = await self.get_latest_snapshot(asset)
                if snap is not None:
                    readings.append(snap)
                    continue
            # 回退：readings 最新行
            async with self._db.execute(
                """
                SELECT r.asset, r.timestamp, r.service_name, r.data, r.tags,
                       r.standard_points, r.device_status
                FROM readings r
                WHERE r.asset = ?
                ORDER BY r.timestamp DESC
                LIMIT 1
                """,
                (asset,),
            ) as cursor:
                row = await cursor.fetchone()
                if row:
                    readings.append(self._parse_reading_row(row))

        return readings

    @staticmethod
    def _parse_latest_value_row(row: Sequence[Any]) -> Dict[str, Any]:
        """解析 latest_values 的一行，返回归一化字段字典。

        row: (point_name, value, quality, value_text, error_code, changed_at, seen_at)
        raw_quality 保留原始值，供调用方判断是否需要携带 error_code。
        """
        point_name, value_json, quality, value_text, error_code, changed_at, seen_at = row
        try:
            value = json.loads(value_json) if value_json else None
        except (json.JSONDecodeError, TypeError):
            value = None
        return {
            "point_name": point_name,
            "value": value,
            "quality": quality or "good",
            "raw_quality": quality,
            "value_text": value_text,
            "error_code": error_code,
            "changed_at": changed_at,
            "seen_at": seen_at,
        }

    async def get_latest_snapshot(self, asset: str) -> Optional[Reading]:
        """从 latest_values 组装单台设备的当前值全量快照 Reading。

        device_status / service_name / tags 属于运行态信息，latest_values 不存储，
        从 readings 最新行补取。若该资产无当前值则返回 None（调用方回退）。
        """
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")

        async with self._db.execute(
            """
            SELECT point_name, value, quality, value_text, error_code, changed_at, seen_at
            FROM latest_values WHERE asset = ? ORDER BY point_name
            """,
            (asset,),
        ) as cursor:
            rows = await cursor.fetchall()
        if not rows:
            return None

        data: Dict[str, Any] = {}
        standard_points: List[Dict[str, Any]] = []
        latest_seen = 0.0
        for row in rows:
            parsed = self._parse_latest_value_row(row)
            point_name = parsed["point_name"]
            data[point_name] = parsed["value"]
            point: Dict[str, Any] = {
                "point_name": point_name,
                "value": parsed["value"],
                "quality": parsed["quality"],
            }
            if parsed["value_text"] is not None:
                point["value_text"] = parsed["value_text"]
            # changed_at 暴露给前端作为"最后变化时间"（去重/稀疏写下比 seen_at 更贴切）
            if parsed["changed_at"] is not None:
                point["timestamp"] = parsed["changed_at"]
            metadata: Dict[str, Any] = {}
            if parsed["raw_quality"] != "good" and parsed["error_code"] is not None:
                metadata["error_code"] = parsed["error_code"]
            if metadata:
                point["metadata"] = metadata
            standard_points.append(point)
            latest_seen = max(latest_seen, parsed["seen_at"] or 0.0)

        # 运行态信息从 readings 最新行补取
        service_name = "latest_values"
        tags: List[str] = []
        device_status = None
        async with self._db.execute(
            """
            SELECT service_name, tags, device_status FROM readings
            WHERE asset = ? ORDER BY timestamp DESC LIMIT 1
            """,
            (asset,),
        ) as cursor:
            meta = await cursor.fetchone()
        if meta:
            service_name, tags_json, device_status = meta
            if tags_json:
                try:
                    tags = json.loads(tags_json)
                except (json.JSONDecodeError, TypeError):
                    tags = []

        return Reading(
            asset=asset,
            timestamp=latest_seen,
            service_name=service_name,
            data=data,
            tags=tags,
            standard_points=standard_points,
            device_status=device_status,
        )

    async def get_points_latest(
        self, requests: List[Tuple[str, str]]
    ) -> List[Dict[str, Any]]:
        """批量查询点位最新值：按 asset 分组走主键点查，保持请求顺序。"""
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")
        if not requests:
            return []

        grouped: Dict[str, List[Tuple[int, str]]] = {}
        for idx, (asset, point_name) in enumerate(requests):
            grouped.setdefault(asset, []).append((idx, point_name))

        found_map: Dict[int, Dict[str, Any]] = {}
        for asset, items in grouped.items():
            names = list({name for _, name in items})
            placeholders = ",".join("?" for _ in names)
            async with self._db.execute(
                "SELECT point_name, value, quality, value_text, error_code, changed_at, seen_at "
                f"FROM latest_values WHERE asset = ? AND point_name IN ({placeholders})",
                [asset] + names,
            ) as cursor:
                rows = await cursor.fetchall()
            row_map: Dict[str, Dict[str, Any]] = {}
            for row in rows:
                parsed = self._parse_latest_value_row(row)
                row_map[parsed["point_name"]] = {
                    "found": True,
                    "value": parsed["value"],
                    "quality": parsed["quality"],
                    "value_text": parsed["value_text"],
                    "timestamp": parsed["changed_at"],
                    "seen_at": parsed["seen_at"],
                    # 与 get_latest_snapshot 对齐：仅非 good 质量才暴露错误码
                    "error_code": (
                        parsed["error_code"] if parsed["raw_quality"] != "good" else None
                    ),
                }
            for idx, name in items:
                if name in row_map:
                    found_map[idx] = row_map[name]

        results: List[Dict[str, Any]] = []
        for idx, (asset, point_name) in enumerate(requests):
            if idx in found_map:
                results.append({"asset": asset, "point": point_name, **found_map[idx]})
            else:
                results.append({
                    "asset": asset, "point": point_name, "found": False,
                    "value": None, "quality": None, "value_text": None,
                    "timestamp": None, "seen_at": None, "error_code": None,
                })
        return results

    async def get_latest_snapshots(self, limit: int = 100) -> List[Reading]:
        """获取所有设备当前值快照（北向周期上报用）。

        limit 保留以兼容接口，但不截断：按字母序截断会导致靠后的设备
        永远不上报。设备数量控制应由北向发送层处理。
        """
        return await self.get_latest_readings_by_device()

    async def get_quality_stats(self) -> Dict[str, Any]:
        """获取数据质量统计

        Returns:
            数据质量统计字典，包含：
            - good: 良好数据点数
            - bad: 不良数据点数
            - uncertain: 不确定数据点数
            - total: 总数据点数
        """
        if not self._initialized or not self._db:
            return {"good": 0, "bad": 0, "uncertain": 0, "total": 0}

        try:
            # 先获取总记录数，决定使用哪种策略
            async with self._db.execute("SELECT COUNT(*) FROM readings") as cursor:
                row = await cursor.fetchone()
                total_records = row[0] if row else 0

            # 轻量级网关场景：数据量通常不大，使用智能策略
            if total_records < DataConstants.QUALITY_STATS_THRESHOLD:
                # 数据量小：完整扫描
                return await self._get_quality_stats_full_scan()
            else:
                # 数据量大：采样统计（最近N条）
                return await self._get_quality_stats_sample()

        except Exception as e:
            logger.error(f"Failed to get quality stats: {e}")
            return {"good": 0, "bad": 0, "uncertain": 0, "total": 0}

    def _process_quality_rows(self, rows: Sequence[Sequence[Any]]) -> Dict[str, int]:
        """处理质量统计行数据的公共方法

        Args:
            rows: 数据库查询结果行

        Returns:
            质量统计字典
        """
        stats = {"good": 0, "bad": 0, "uncertain": 0, "total": 0}

        # 遍历每条记录的standard_points
        for row in rows:
            if row[0]:
                try:
                    # 解析JSON数据
                    points = json.loads(row[0])

                    # 统计每个数据点的质量
                    for point in points:
                        quality = point.get("quality", "good").lower()
                        stats["total"] += 1

                        if quality == "good":
                            stats["good"] += 1
                        elif quality == "bad":
                            stats["bad"] += 1
                        elif quality == "uncertain":
                            stats["uncertain"] += 1
                        else:
                            # 未知质量标记为uncertain
                            stats["uncertain"] += 1
                except (json.JSONDecodeError, TypeError) as e:
                    # JSON解析失败，跳过该记录
                    logger.warning(f"Failed to parse standard_points: {e}")
                    continue

        return stats

    async def _get_quality_stats_full_scan(self) -> Dict[str, int]:
        """完整扫描统计（适用于小数据量）

        Returns:
            数据质量统计字典
        """
        assert self._db is not None
        async with self._db.execute(
            "SELECT standard_points FROM readings WHERE standard_points IS NOT NULL"
        ) as cursor:
            rows = list(await cursor.fetchall())

        stats = self._process_quality_rows(rows)
        logger.debug(f"Quality stats (full scan): {stats}")
        return stats

    async def _get_quality_stats_sample(self) -> Dict[str, int]:
        """采样统计（适用于大数据量）

        Returns:
            数据质量统计字典
        """
        # 只统计最近N条记录
        assert self._db is not None
        async with self._db.execute(
            f"""SELECT standard_points FROM readings
               WHERE standard_points IS NOT NULL
               ORDER BY timestamp DESC
               LIMIT {DataConstants.QUALITY_STATS_SAMPLE_LIMIT}"""
        ) as cursor:
            rows = list(await cursor.fetchall())

        stats = self._process_quality_rows(rows)
        logger.debug(f"Quality stats (sample): {stats}")
        return stats
    
    async def count_readings_since(self, timestamp: float) -> int:
        """统计指定时间后的采集量
        
        Args:
            timestamp: Unix时间戳
            
        Returns:
            采集量
        """
        if not self._initialized or not self._db:
            return 0
        
        try:
            async with self._db.execute(
                "SELECT COUNT(*) FROM readings WHERE timestamp >= ?",
                (timestamp,)
            ) as cursor:
                result = await cursor.fetchone()
                return result[0] if result else 0
        except Exception as e:
            logger.error(f"Failed to count readings since {timestamp}: {e}")
            return 0
    
    async def count_readings_in_range(
        self,
        start_time: float,
        end_time: float
    ) -> int:
        """统计时间范围内的采集量
        
        Args:
            start_time: 开始时间戳
            end_time: 结束时间戳
            
        Returns:
            采集量
        """
        if not self._initialized or not self._db:
            return 0
        
        try:
            async with self._db.execute(
                "SELECT COUNT(*) FROM readings WHERE timestamp >= ? AND timestamp < ?",
                (start_time, end_time)
            ) as cursor:
                result = await cursor.fetchone()
                return result[0] if result else 0
        except Exception as e:
            logger.error(f"Failed to count readings in range: {e}")
            return 0
    
    def get_connection(self) -> Optional[aiosqlite.Connection]:
        """Get the internal database connection.
        
        [DEPRECATED] This method exposes internal implementation details
        and breaks the StorageInterface abstraction. Use StorageInterface
        methods instead.
        """
        import warnings
        warnings.warn(
            "get_connection() is deprecated. Use StorageInterface methods instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return self._db

    @property
    def is_initialized(self) -> bool:
        return self._initialized
    
    async def export_config_tables(self, output_db_path: str) -> Dict[str, Any]:
        """导出配置表到新数据库（不包含历史数据）
        
        使用逐表复制的方式，避免长时间锁定数据库
        
        Args:
            output_db_path: 输出数据库路径
            
        Returns:
            导出结果，包含表数量、记录数等信息
        """
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")
        
        # 配置表列表（不包含历史数据表）
        config_tables = [
            'device_registry',
            'point_registry',
            'plugin_registry',
            'service_registry',
            'rule_registry',
            'channel_registry',
            'pipeline_registry',
            'panel_registry',
            'config_versions',
            'audit_logs',
            'mapping_registry'
        ]
        
        output_db = None
        stats: Dict[str, Any] = {"tables": 0, "records": 0, "table_details": {}}
        
        try:
            # 创建输出数据库
            output_db = await aiosqlite.connect(output_db_path)
            await output_db.execute("PRAGMA journal_mode=WAL")
            
            # 导出每个表
            for table in config_tables:
                try:
                    # 检查表是否存在
                    async with self._db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                        (table,)
                    ) as cursor:
                        if not await cursor.fetchone():
                            continue
                    
                    # 获取表结构
                    async with self._db.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                        (table,)
                    ) as cursor:
                        row = await cursor.fetchone()
                        if not row or not row[0]:
                            continue
                        
                        # 创建表
                        await output_db.execute(row[0])
                    
                    # 读取数据并写入（分批处理，避免长时间锁定）
                    batch_size = 1000
                    total_count = 0

                    # 获取列名
                    async with self._db.execute(f"PRAGMA table_info({table})") as cursor:
                        columns_info = await cursor.fetchall()
                        columns = [row[1] for row in columns_info]

                    # 检查是否有id列（用于基于主键的分页）
                    has_id_column = any(col[1] == 'id' for col in columns_info)

                    if has_id_column:
                        # 使用基于主键的分页（性能更好）
                        last_id = 0
                        while True:
                            async with self._db.execute(
                                f"SELECT * FROM {table} WHERE id > ? ORDER BY id LIMIT ?",
                                (last_id, batch_size)
                            ) as cursor:
                                rows = list(await cursor.fetchall())

                                if not rows:
                                    break

                                # 构建INSERT语句
                                placeholders = ','.join(['?' for _ in columns])
                                await output_db.executemany(
                                    f"INSERT INTO {table} VALUES ({placeholders})",
                                    rows
                                )

                                total_count += len(rows)
                                last_id = rows[-1][0]  # 更新last_id为最后一条记录的id
                    else:
                        # 回退到LIMIT OFFSET方式（兼容没有id列的表）
                        offset = 0
                        async with self._db.execute(f"SELECT COUNT(*) FROM {table}") as cursor:
                            count_row = await cursor.fetchone()
                            total_records = count_row[0] if count_row else 0

                        while offset < total_records:
                            async with self._db.execute(
                                f"SELECT * FROM {table} LIMIT ? OFFSET ?",
                                (batch_size, offset)
                            ) as cursor:
                                rows = list(await cursor.fetchall())

                                if not rows:
                                    break

                                # 构建INSERT语句
                                placeholders = ','.join(['?' for _ in columns])
                                await output_db.executemany(
                                    f"INSERT INTO {table} VALUES ({placeholders})",
                                    rows
                                )

                                total_count += len(rows)
                                offset += batch_size
                    
                    # 导出索引
                    async with self._db.execute(
                        "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
                        (table,)
                    ) as cursor:
                        async for row in cursor:
                            if row[0]:
                                try:
                                    await output_db.execute(row[0])
                                except:
                                    pass
                    
                    stats["tables"] += 1
                    stats["records"] += total_count
                    stats["table_details"][table] = total_count
                    
                    logger.debug(f"Exported table {table}: {total_count} records")
                        
                except Exception as e:
                    logger.error(f"Failed to export table {table}: {e}")
                    continue
            
            await output_db.commit()
            
            logger.info(f"Config tables exported: {stats}")
            return stats
            
        except Exception as e:
            logger.error(f"Failed to export config tables: {e}")
            raise
        finally:
            # 关闭输出数据库
            if output_db:
                try:
                    await output_db.close()
                except Exception as e:
                    logger.warning(f"Failed to close output database: {e}")
    
    async def import_config_tables(self, source_db_path: str) -> Dict[str, Any]:
        """从外部数据库导入配置表
        
        使用逐表复制的方式，避免长时间锁定数据库
        
        Args:
            source_db_path: 源数据库路径
            
        Returns:
            导入结果，包含表数量、记录数等信息
        """
        if not self._initialized or not self._db:
            raise RuntimeError("Storage not initialized")
        
        if not Path(source_db_path).exists():
            raise FileNotFoundError(f"Source database not found: {source_db_path}")
        
        # 配置表列表
        config_tables = [
            'device_registry',
            'point_registry',
            'plugin_registry',
            'service_registry',
            'rule_registry',
            'channel_registry',
            'pipeline_registry',
            'panel_registry',
            'config_versions',
            'audit_logs',
            'mapping_registry'
        ]
        
        source_db = None
        stats: Dict[str, Any] = {"tables": 0, "records": 0, "table_details": {}}
        
        try:
            # 打开源数据库
            source_db = await aiosqlite.connect(source_db_path)
            
            # 开始事务
            await self._db.execute("BEGIN TRANSACTION")
            
            # 禁用外键约束
            await self._db.execute("PRAGMA foreign_keys=OFF")
            
            # 导入每个表
            for table in config_tables:
                await self._db.execute(f"SAVEPOINT import_{table}")
                try:
                    # 检查源表是否存在
                    async with source_db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                        (table,)
                    ) as cursor:
                        if not await cursor.fetchone():
                            await self._db.execute(f"RELEASE SAVEPOINT import_{table}")
                            continue
                    
                    # 清空目标表
                    await self._db.execute(f"DELETE FROM main.{table}")

                    # 分批读取并写入
                    batch_size = 1000
                    total_count = 0

                    # 获取列名
                    async with source_db.execute(f"PRAGMA table_info({table})") as cursor:
                        columns_info = await cursor.fetchall()
                        columns = [row[1] for row in columns_info]

                    # 检查是否有id列（用于基于主键的分页）
                    has_id_column = any(col[1] == 'id' for col in columns_info)

                    if has_id_column:
                        # 使用基于主键的分页（性能更好）
                        last_id = 0
                        while True:
                            async with source_db.execute(
                                f"SELECT * FROM {table} WHERE id > ? ORDER BY id LIMIT ?",
                                (last_id, batch_size)
                            ) as cursor:
                                rows = list(await cursor.fetchall())

                                if not rows:
                                    break

                                # 构建INSERT语句
                                placeholders = ','.join(['?' for _ in columns])
                                await self._db.executemany(
                                    f"INSERT INTO main.{table} VALUES ({placeholders})",
                                    rows
                                )

                                total_count += len(rows)
                                last_id = rows[-1][0]  # 更新last_id为最后一条记录的id
                    else:
                        # 回退到LIMIT OFFSET方式（兼容没有id列的表）
                        offset = 0
                        async with source_db.execute(f"SELECT COUNT(*) FROM {table}") as cursor:
                            count_row = await cursor.fetchone()
                            total_records = count_row[0] if count_row else 0

                        while offset < total_records:
                            async with source_db.execute(
                                f"SELECT * FROM {table} LIMIT ? OFFSET ?",
                                (batch_size, offset)
                            ) as cursor:
                                rows = list(await cursor.fetchall())

                                if not rows:
                                    break

                                # 只导入目标表实际存在的列，兼容源库为旧版本
                                # （列数少于目标表）时的导入；缺失列保持默认值。
                                async with self._db.execute(
                                    f"PRAGMA table_info(main.{table})"
                                ) as target_cur:
                                    target_columns = {
                                        row[1] for row in await target_cur.fetchall()
                                    }
                                common_columns = [c for c in columns if c in target_columns]
                                if not common_columns:
                                    raise RuntimeError(
                                        f"No matching columns for table {table}"
                                    )
                                column_indexes = [columns.index(c) for c in common_columns]
                                trimmed_rows = [
                                    tuple(row[i] for i in column_indexes) for row in rows
                                ]
                                placeholders = ','.join(['?' for _ in common_columns])
                                column_names = ', '.join(common_columns)
                                await self._db.executemany(
                                    f"INSERT INTO main.{table} ({column_names}) VALUES ({placeholders})",
                                    trimmed_rows
                                )

                                total_count += len(rows)
                                offset += batch_size
                    
                    stats["tables"] += 1
                    stats["records"] += total_count
                    stats["table_details"][table] = total_count
                    
                    logger.debug(f"Imported table {table}: {total_count} records")
                    await self._db.execute(f"RELEASE SAVEPOINT import_{table}")

                except Exception as e:
                    # 回滚该表的 SAVEPOINT，避免 DELETE 被外层 commit 提交导致数据丢失
                    try:
                        await self._db.execute(f"ROLLBACK TO SAVEPOINT import_{table}")
                        await self._db.execute(f"RELEASE SAVEPOINT import_{table}")
                    except Exception:
                        pass
                    logger.error(f"Failed to import table {table}: {e}")
                    continue
            
            # 启用外键约束
            await self._db.execute("PRAGMA foreign_keys=ON")
            
            # 提交事务
            await self._db.commit()
            
            logger.info(f"Config tables imported: {stats}")
            return stats
            
        except Exception as e:
            logger.error(f"Failed to import config tables: {e}")
            # 回滚事务
            try:
                await self._db.rollback()
            except Exception as rollback_error:
                logger.warning(f"Failed to rollback: {rollback_error}")
            raise
        finally:
            # 关闭源数据库
            if source_db:
                try:
                    await source_db.close()
                except Exception as e:
                    logger.warning(f"Failed to close source database: {e}")
