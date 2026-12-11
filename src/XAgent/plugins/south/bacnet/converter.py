"""BACnet Data Converter - Converts BACnet device data to standard format"""

import logging
from typing import Any, Dict, List, Optional, Tuple

from .constants import BACNET_DATA_TYPES, INTERNAL_ERROR_CODES
from XAgent.xcore.transform import ScaleOffsetTransformer

logger = logging.getLogger(__name__)


class BACnetConverter:
    """
    BACnet 数据转换器 - 符合 DataConverter 协议
    
    将 BACnet 设备原始数据转换为标准格式。
    """
    
    @staticmethod
    def _get_point_config(point: Dict[str, Any], key: str, default: Any = None) -> Any:
        """获取点位配置字段（优先从 config 子对象读取，兼容顶层读取）"""
        point_config = point.get("config", {})
        if key in point_config:
            return point_config[key]
        if key in point:
            return point[key]
        return default
    
    def __init__(self):
        self._type_mappings = BACNET_DATA_TYPES
    
    def convert(
        self,
        raw_data: Dict[str, Any],
        point_configs: List[Dict[str, Any]],
        context: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        转换原始数据为标准格式
        
        Args:
            raw_data: 原始数据字典
                格式: {point_name: value, ...}
            
            point_configs: 点位配置列表
                格式: [{"name": str, "data_type": str, ...}, ...]
            
            context: 上下文信息
                格式: {
                    "device_id": str,
                    "connection_status": str,
                    "timestamp": float (可选)
                }
        
        Returns:
            标准数据点字典列表
        """
        if not point_configs:
            return []
        
        device_id = context.get("device_id", "unknown")
        connection_status = context.get("connection_status", "connected")
        timestamp = context.get("timestamp")
        
        points = []
        
        for config in point_configs:
            point_name = config.get("name")
            if not point_name:
                continue
            
            raw_value = raw_data.get(point_name)
            data_type = self._get_point_config(config, "data_type", "analogInput")
            
            type_mapping = self._type_mappings.get(data_type, {})
            standard_type = type_mapping.get("standard_type", "float")
            default_unit = type_mapping.get("unit")
            
            scale = self._get_point_config(config, "scale")
            offset = self._get_point_config(config, "offset")
            
            inferred_standard_type = ScaleOffsetTransformer(scale, offset).infer_standard_type(
                standard_type
            )
            
            converted_value = None
            quality = "bad"
            error_code = None
            
            if connection_status != "connected":
                error_code = 10
                if raw_value is not None:
                    converted_value = self._convert_value(
                        raw_value,
                        standard_type,
                        scale,
                        offset
                    )
            elif raw_value is not None:
                converted_value = self._convert_value(
                    raw_value,
                    standard_type,
                    scale,
                    offset
                )
                quality, state_error = self._assess_quality(
                    converted_value,
                    config,
                    connection_status
                )
                if quality != "good" and error_code is None:
                    error_code = state_error
            else:
                error_code = 10
            
            metadata = {
                "object_type": self._get_point_config(config, "object_type"),
                "object_instance": self._get_point_config(config, "object_instance"),
                "property_id": self._get_point_config(config, "property_id", "presentValue"),
                "writable": self._get_point_config(config, "writable", False),
                "raw_value": raw_value
            }

            # multiState 状态文本翻译（读侧展示用；写侧仍为整数枚举）
            # state_text 来自点位 config（发现时从设备 stateText 属性缓存落库）
            state_text, value_text = self._translate_state_text(raw_value, config)
            if state_text is not None:
                metadata["state_text"] = state_text
            if value_text is not None:
                metadata["value_text"] = value_text
            
            if error_code is not None:
                metadata["error_code"] = error_code
                metadata["error_message"] = INTERNAL_ERROR_CODES.get(error_code, "unknown_error")
            
            point_data = {
                "device_id": device_id,
                "point_name": point_name,
                "value": converted_value,
                "data_type": data_type,
                "standard_data_type": inferred_standard_type,
                "unit": self._get_point_config(config, "unit", default_unit),
                "quality": quality,
                "metadata": metadata
            }
            
            if timestamp:
                point_data["timestamp"] = timestamp
            
            points.append(point_data)
        
        return points
    
    def _translate_state_text(
        self,
        raw_value: Any,
        config: Dict[str, Any]
    ) -> Tuple[Optional[List[str]], Optional[str]]:
        """
        multiState 状态文本翻译

        Args:
            raw_value: 原始枚举值（presentValue，1-based）
            config: 点位配置（state_text 为发现时缓存的文本表）

        Returns:
            (state_text, value_text)：配置缺失/脏数据/枚举越界时
            对应项为 None，调用方按需写入 metadata
        """
        state_text = self._get_point_config(config, "state_text")
        if not isinstance(state_text, list) or not state_text:
            return None, None
        if not all(isinstance(t, str) for t in state_text):
            # 轮询热路径：配置类静态错误降级为 debug，避免周期性刷屏
            logger.debug(f"Invalid state_text in point config: {state_text!r}")
            return None, None
        # bool 是 int 子类，显式排除避免 True/False 被当作枚举值
        if not isinstance(raw_value, int) or isinstance(raw_value, bool):
            return state_text, None
        idx = raw_value - 1  # presentValue=1 对应 state_text[0]
        if not 0 <= idx < len(state_text):
            # 轮询热路径：与脏数据分支同为周期性重复，降 debug 防刷屏；
            # 越界可由 metadata 自诊断（有 state_text 无 value_text 即越界）
            logger.debug(
                f"presentValue {raw_value} out of range for state_text "
                f"(len={len(state_text)})"
            )
            return state_text, None
        return state_text, state_text[idx]

    def _convert_value(
        self,
        raw_value: Any,
        standard_type: str,
        scale: Optional[float] = None,
        offset: Optional[float] = None
    ) -> Any:
        """
        转换值类型
        
        Args:
            raw_value: 原始值
            standard_type: 目标数据类型
            scale: 缩放因子
            offset: 偏移量
        
        Returns:
            转换后的值
        """
        if raw_value is None:
            return None

        try:
            transformer = ScaleOffsetTransformer(scale=scale, offset=offset)
            return transformer.forward(raw_value, base_type=standard_type)
        except (ValueError, TypeError) as e:
            logger.warning(f"Value conversion failed for {raw_value}: {e}")
            return None
    
    def _assess_quality(
        self,
        value: Any,
        config: Dict[str, Any],
        connection_status: str
    ) -> Tuple[str, Optional[int]]:
        """评估点位质量（二态：good / bad）。

        BACnet 点位没有"在线/离线"概念，可靠性由 reliability 与 statusFlags
        表达。本项目按下游二值化语义简化：只有 good 算在线，其他一律 bad，
        并给出专用 error_code 说明原因。

        Returns:
            (quality, error_code)：quality 仅 good/bad；error_code 在 bad 时非 None。
        """
        if connection_status != "connected":
            return "bad", 10
        if value is None:
            return "bad", 10

        metadata = config.get("metadata") or {}
        point_config = config.get("config") or {}

        # reliability：优先用 COV 回调写入的运行时状态，其次点位静态配置。
        # 用 is not None 判断而非 or 链，避免枚举值 0（noFaultDetected）被跳过。
        reliability = self._pick_state(
            config, point_config, metadata, "_runtime_reliability", "reliability"
        )
        status_flags = self._pick_state(
            config, point_config, metadata, "_runtime_status_flags", "status_flags"
        )

        # bacpypes3 Reliability 是 int 子类：真实对象带 asn1 文本，优先用文本
        # 判定；裸 int（如静态配置）按 BACnet 规范编号兜底。
        # 规范编号：0=no-fault-detected, 1=no-sensor, 2=over-range,
        # 3=under-range, 4=open-loop, 5=shorted-loop, 6=no-output,
        # 7=unreliable-other, 8=process-error
        reliability_text = ""
        if hasattr(reliability, "asn1") and isinstance(getattr(reliability, "asn1"), str):
            reliability_text = reliability.asn1
        elif isinstance(reliability, int) and not isinstance(reliability, bool):
            if reliability == 0:
                reliability_text = "no-fault-detected"
            else:
                try:
                    from bacpypes3.basetypes import Reliability as BacnetReliability
                    reliability_text = BacnetReliability(reliability).asn1
                except Exception:
                    reliability_text = f"reliability-{reliability}"
        else:
            reliability_text = self._enum_text(reliability)

        normalized_reliability = self._normalize_enum_text(reliability_text)
        if normalized_reliability and normalized_reliability != "nofaultdetected":
            return "bad", self._reliability_error_code(normalized_reliability)

        flags_text = self._status_flags_text(status_flags)
        if "outofservice" in flags_text:
            return "bad", 36
        if "fault" in flags_text:
            return "bad", 35

        min_val = self._get_range_value(metadata, point_config, "min_value", "min")
        max_val = self._get_range_value(metadata, point_config, "max_value", "max")
        if min_val is None and config.get("min_value") is not None:
            min_val = config["min_value"]
        if max_val is None and config.get("max_value") is not None:
            max_val = config["max_value"]
        if min_val is not None and max_val is not None:
            try:
                if not (min_val <= value <= max_val):
                    return "bad", 37
            except TypeError:
                pass

        return "good", None

    @staticmethod
    def _pick_state(
        config: Dict[str, Any],
        point_config: Dict[str, Any],
        metadata: Dict[str, Any],
        runtime_key: str,
        static_key: str,
    ) -> Any:
        """按优先级读取状态；用 is not None 避免枚举值 0 被 or 链跳过。"""
        for source in (config, point_config, metadata):
            value = source.get(runtime_key)
            if value is not None:
                return value
        for source in (point_config, config, metadata):
            value = source.get(static_key)
            if value is not None:
                return value
        return None

    @staticmethod
    def _enum_text(value: Any) -> str:
        """把 bacpypes3 枚举/字符串统一成文本。"""
        if value is None:
            return ""
        for attr in ("asn1", "name"):
            v = getattr(value, attr, None)
            if isinstance(v, str):
                return v
        return str(value)

    @staticmethod
    def _normalize_enum_text(text: str) -> str:
        """归一化枚举文本：去分隔符与大小写，兼容 kebab/snake/camelCase。"""
        if not text:
            return ""
        return text.lower().replace("-", "").replace("_", "").replace(" ", "")

    @staticmethod
    def _status_flags_text(value: Any) -> str:
        """解析 statusFlags：支持枚举对象/字符串/int 位掩码。

        BACnet StatusFlags 位序：bit0=in-alarm, bit1=fault,
        bit2=overridden, bit3=out-of-service。
        """
        if value is None:
            return ""
        if isinstance(value, bool):
            return ""
        if isinstance(value, int):
            flags = []
            if value & 0x01:
                flags.append("in-alarm")
            if value & 0x02:
                flags.append("fault")
            if value & 0x04:
                flags.append("overridden")
            if value & 0x08:
                flags.append("out-of-service")
            return BACnetConverter._normalize_enum_text(",".join(flags))
        return BACnetConverter._normalize_enum_text(BACnetConverter._enum_text(value))

    @staticmethod
    def _reliability_error_code(reliability: str) -> int:
        """BACnet reliability 枚举（已归一化，去分隔符/小写）→ 专用错误码。"""
        lowered = reliability.lower()
        if "nosensor" in lowered:
            return 32
        # 设备级/通信相关问题归 33
        if any(k in lowered for k in ("dev", "communication", "processerror")):
            return 33
        # over-range / under-range / open-loop / shorted-loop / no-output 等
        # 均为"值不可信"，归 34（unreliable_value）
        return 34
    
    @staticmethod
    def _get_range_value(
        metadata: Dict[str, Any],
        point_config: Dict[str, Any],
        primary_key: str,
        fallback_key: str
    ) -> Any:
        """
        安全获取范围值，避免 or 运算符在值为 0 时跳过的问题
        
        Args:
            metadata: 点位 metadata 子对象
            point_config: 点位 config 子对象
            primary_key: 主键名 (如 min_value, max_value)
            fallback_key: 备用键名 (如 min, max)
        
        Returns:
            范围值，未找到则返回 None
        """
        if primary_key in metadata and metadata[primary_key] is not None:
            return metadata[primary_key]
        if fallback_key in metadata and metadata[fallback_key] is not None:
            return metadata[fallback_key]
        if primary_key in point_config and point_config[primary_key] is not None:
            return point_config[primary_key]
        return None
    
    def get_type_mapping(self, data_type: str) -> Dict[str, Any]:
        """获取类型映射信息"""
        return self._type_mappings.get(data_type, {})
    
    def get_standard_data_type(self, bacnet_data_type: str) -> str:
        """获取标准数据类型"""
        type_mapping = self.get_type_mapping(bacnet_data_type)
        return type_mapping.get("standard_type", "float")
