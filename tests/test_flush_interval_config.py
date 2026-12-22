"""flush_interval 可配置与延迟生效回调测试。

覆盖：
- StorageConfig / StorageConfigUpdate 对 flush_interval 的取值校验
- WriteBehindBuffer.set_flush_interval 的有效值与非法值
- Gateway._on_flush_interval_change 仅在值变化时同步到 buffer
"""
import os
import sys
import tempfile
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest
import yaml
from pydantic import ValidationError
from unittest.mock import patch

from XAgent.xcore.api.routers.config import StorageConfigUpdate
from XAgent.xcore.api.services.config_service import ConfigService
from XAgent.xcore.core.config import ConfigManager, StorageConfig
from XAgent.xcore.gateway import Gateway
from XAgent.xcore.storage.buffer import WriteBehindBuffer


def _storage_cfg(flush_interval=5):
    return SimpleNamespace(storage=SimpleNamespace(flush_interval=flush_interval))


def test_storage_config_validates_flush_interval():
    cfg = StorageConfig(flush_interval=2)
    assert cfg.flush_interval == 2
    for bad in (0, -1, 61):
        with pytest.raises(ValidationError):
            StorageConfig(flush_interval=bad)


def test_storage_config_update_accepts_flush_interval():
    upd = StorageConfigUpdate(flush_interval=2)
    assert upd.flush_interval == 2
    for bad in (0, -1, 61):
        with pytest.raises(ValidationError):
            StorageConfigUpdate(flush_interval=bad)


def test_buffer_set_flush_interval():
    buffer = WriteBehindBuffer.__new__(WriteBehindBuffer)
    buffer.flush_interval = 5.0
    buffer.set_flush_interval(2)
    assert buffer.flush_interval == 2
    with pytest.raises(ValueError):
        buffer.set_flush_interval(0)


def test_gateway_flush_interval_callback_updates_buffer():
    gw = Gateway.__new__(Gateway)
    fake_buffer = WriteBehindBuffer.__new__(WriteBehindBuffer)
    fake_buffer.flush_interval = 5.0

    with patch.object(Gateway, "buffer", fake_buffer):
        # 值未变：不更新
        gw._on_flush_interval_change(_storage_cfg(5), _storage_cfg(5))
        assert fake_buffer.flush_interval == 5.0

        # 值变化：同步到 buffer
        gw._on_flush_interval_change(_storage_cfg(5), _storage_cfg(2))
        assert fake_buffer.flush_interval == 2

        # 旧/新配置为 None：安全返回
        gw._on_flush_interval_change(None, _storage_cfg(1))
        assert fake_buffer.flush_interval == 2
        gw._on_flush_interval_change(_storage_cfg(2), None)
        assert fake_buffer.flush_interval == 2


def test_gateway_flush_interval_callback_without_buffer():
    gw = Gateway.__new__(Gateway)
    with patch.object(Gateway, "buffer", None):
        # buffer 为 None 时安全返回，不抛异常
        gw._on_flush_interval_change(_storage_cfg(5), _storage_cfg(2))


def test_validate_content_rejects_invalid_flush_interval():
    # 以最小合法配置为基础，仅改 storage.flush_interval
    content = (
        "server:\n  host: '0.0.0.0'\n  port: 18080\n"
        "storage:\n  flush_interval: {v}\n"
        "logging:\n  level: INFO\n"
    )
    ok, _, _ = ConfigService.validate_content(None, content.format(v=2))
    assert ok is True
    for bad in ("0", "-1", "61", "2.5", "abc"):
        ok, errs, _ = ConfigService.validate_content(None, content.format(v=bad))
        assert ok is False, f"expected rejection for {bad}"


def test_config_manager_reload_triggers_flush_interval_callback():
    """验证 reload() 以 (old_config, new_config) 调用回调的联动。"""
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = os.path.join(tmp, "config.yaml")
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write("storage:\n  flush_interval: 5\n")
        cm = ConfigManager(config_path=cfg_path)
        cm.load()

        seen = []
        cm.register_reload_callback(lambda old, new: seen.append((old, new)))

        # 修改文件并推进 mtime 以通过守卫
        time.sleep(0.02)
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write("storage:\n  flush_interval: 2\n")
        os.utime(cfg_path, (cm._last_modified + 2, cm._last_modified + 2))

        assert cm.reload() is True
        assert len(seen) == 1
        old_cfg, new_cfg = seen[0]
        assert old_cfg.storage.flush_interval == 5
        assert new_cfg.storage.flush_interval == 2
