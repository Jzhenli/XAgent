"""Storage interface - Abstract storage layer for data persistence"""

import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

from ..domain.models.reading import Reading

logger = logging.getLogger(__name__)


class StorageInterface(ABC):
    @abstractmethod
    async def initialize(self, config: Dict[str, Any]) -> None:
        pass
    
    @abstractmethod
    async def save_batch(self, readings: List[Reading]) -> int:
        pass
    
    @abstractmethod
    async def query(
        self,
        asset: Optional[str] = None,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        limit: int = 100,
        active_only: bool = False
    ) -> List[Reading]:
        pass

    @abstractmethod
    async def query_point_trend(
        self,
        asset: str,
        point_name: str,
        start_time: Optional[float] = None,
        end_time: Optional[float] = None,
        limit: int = 1000
    ) -> List[Dict[str, Any]]:
        """查询单个点位的历史趋势数据

        Returns:
            [{"timestamp": float, "value": Any, "quality": str}]，按时间倒序
        """
        pass
    
    @abstractmethod
    async def delete_old_readings(self, before_timestamp: float) -> int:
        pass
    
    async def delete_old_readings_batch(
        self,
        before_timestamp: float,
        batch_size: int = 10000
    ) -> int:
        return await self.delete_old_readings(before_timestamp)
    
    async def get_storage_size(self) -> Dict[str, Any]:
        return {"status": "not_implemented"}
    
    async def vacuum(self) -> None:
        pass
    
    @abstractmethod
    async def close(self) -> None:
        pass
    
    @abstractmethod
    async def get_stats(self, include_device_status: bool = False) -> Dict[str, Any]:
        pass

    async def get_latest_readings_by_device(self, active_only: bool = False) -> List["Reading"]:
        return []

    async def get_latest_snapshots(self, limit: int = 100) -> List["Reading"]:
        """获取所有设备的当前值快照；默认回退到最新读数查询。"""
        return (await self.get_latest_readings_by_device())[:limit]

    async def get_points_latest(
        self, requests: List[Tuple[str, str]]
    ) -> List[Dict[str, Any]]:
        """批量查询指定点位的最新值；结果与 requests 顺序一致。

        requests: [(asset, point_name), ...]
        每项: {asset, point, found, value, quality, value_text,
               timestamp, seen_at, error_code}；found=False 时值字段为 None。

        基类提供基于 query 的通用回退实现（按 asset 分组，每设备一次查询），
        SQLiteStorage 覆盖为 latest_values 的主键点查。回退路径拿不到
        seen_at（最后采集时间），该字段为 None；quality 与 SQLite 实现
        保持一致，缺省为 "good"。回退路径只读取最新一条 reading 的
        standard_points，若存储实现采用稀疏写入（最新行仅含变化点），
        未变化点位可能被误判为 found=False；SQLiteStorage 覆盖了本方法，
        不受此限制。
        """
        grouped: Dict[str, List[Tuple[int, str]]] = {}
        for idx, (asset, point_name) in enumerate(requests):
            grouped.setdefault(asset, []).append((idx, point_name))

        found_map: Dict[int, Dict[str, Any]] = {}
        for asset, items in grouped.items():
            readings = await self.query(asset=asset, limit=1, active_only=False)
            if not readings:
                continue
            points = readings[0].standard_points or []
            for idx, name in items:
                point = next(
                    (p for p in points
                     if p.get("point_name") == name or p.get("name") == name),
                    None,
                )
                if point is not None:
                    found_map[idx] = {
                        "found": True,
                        "value": point.get("value"),
                        "quality": point.get("quality") or "good",
                        "value_text": point.get("value_text"),
                        "timestamp": point.get("timestamp"),
                        "seen_at": None,
                        # 与 SQLite/快照路径对齐：仅非 good 质量才暴露错误码
                        "error_code": (
                            (point.get("metadata") or {}).get("error_code")
                            if point.get("quality") != "good" else None
                        ),
                    }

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

    @abstractmethod
    async def get_quality_stats(self) -> Dict[str, Any]:
        """获取数据质量统计
        
        Returns:
            数据质量统计字典，包含:
            - good: 良好数据点数
            - bad: 不良数据点数
            - uncertain: 不确定数据点数
            - total: 总数据点数
        """
        pass
    
    @abstractmethod
    async def count_readings_since(self, timestamp: float) -> int:
        """统计指定时间后的采集量
        
        Args:
            timestamp: Unix时间戳
            
        Returns:
            采集量
        """
        pass
    
    @abstractmethod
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
        pass
