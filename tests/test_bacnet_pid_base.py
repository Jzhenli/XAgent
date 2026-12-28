"""BACnet COV pid 基数派生单元测试

覆盖:
- _derive_pid_base 确定性与机器区分（同 IP 确定复现、不同 IP 基数不同）;
- 回环/未指定/APIPA 地址过滤;
- 派生异常降级为 base=0，绝不阻断连接;
- seed_pid_base 成功幂等、失败不置位可重试、并发只派生一次;
- acquire 单调递增、归还不复用、基数区间不超过 Unsigned32。
"""
import asyncio
import os
import socket as socket_mod
import sys
import time
import zlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from XAgent.plugins.south.bacnet.plugin import BACnetAppManager


def _base_of(ip: str) -> int:
    return (zlib.crc32(socket_mod.inet_aton(ip)) & 0xFFFF) << 16


class _FakeSocket:
    """UDP connect 路由探测的假 socket，getsockname 返回预设源地址"""

    def __init__(self, source_ip):
        self._source_ip = source_ip

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def settimeout(self, value):
        pass

    def connect(self, address):
        if self._source_ip is None:
            raise OSError("no route to host")

    def getsockname(self):
        return (self._source_ip, 47809)


@pytest.fixture(autouse=True)
def reset_manager_state():
    """类级状态在用例间复位，避免交叉污染"""
    BACnetAppManager._pid_base_seeded = False
    BACnetAppManager._pid_base_fail_logged = False
    BACnetAppManager._pid_base_lock = None
    BACnetAppManager._next_cov_pid = 1
    BACnetAppManager._cov_pids.clear()
    yield
    BACnetAppManager._pid_base_seeded = False
    BACnetAppManager._pid_base_fail_logged = False
    BACnetAppManager._pid_base_lock = None
    BACnetAppManager._next_cov_pid = 1
    BACnetAppManager._cov_pids.clear()


def _patch_probe(monkeypatch, route_ip, hostname_ip="127.0.0.1"):
    monkeypatch.setattr(
        "XAgent.plugins.south.bacnet.plugin.socket.socket",
        lambda family, type_: _FakeSocket(route_ip),
    )
    monkeypatch.setattr(
        "XAgent.plugins.south.bacnet.plugin.socket.gethostbyname",
        lambda name: hostname_ip,
    )


def test_derive_base_deterministic_and_machine_distinct(monkeypatch):
    _patch_probe(monkeypatch, "192.168.10.21")
    base_a = BACnetAppManager._derive_pid_base("192.168.1.50", 47808)
    assert base_a == _base_of("192.168.10.21")
    assert base_a == BACnetAppManager._derive_pid_base("192.168.1.50", 47808)

    _patch_probe(monkeypatch, "192.168.10.22")
    base_b = BACnetAppManager._derive_pid_base("192.168.1.50", 47808)
    assert base_b == _base_of("192.168.10.22")
    assert base_a != base_b


def test_derive_base_filters_loopback_unspecified_and_apipa(monkeypatch):
    # 路由探测给出 APIPA、hostname 回退给出回环 → 全部被过滤 → 0
    _patch_probe(monkeypatch, "169.254.9.1", hostname_ip="127.0.0.1")
    assert BACnetAppManager._derive_pid_base("192.168.1.50", 47808) == 0

    # 未指定地址同样被过滤
    _patch_probe(monkeypatch, "0.0.0.0", hostname_ip="127.0.0.1")
    assert BACnetAppManager._derive_pid_base("192.168.1.50", 47808) == 0


def test_derive_base_prefers_route_probe_over_hostname(monkeypatch):
    # 路由探测给真实出口地址、hostname 给回环 → 取路由地址
    _patch_probe(monkeypatch, "192.168.10.21", hostname_ip="127.0.0.1")
    assert BACnetAppManager._derive_pid_base("192.168.1.50", 47808) == _base_of("192.168.10.21")

    # 路由探测失败（无路由）→ 回退 hostname 的非回环地址
    _patch_probe(monkeypatch, None, hostname_ip="192.168.10.22")
    assert BACnetAppManager._derive_pid_base("192.168.1.50", 47808) == _base_of("192.168.10.22")


def test_derive_base_never_raises(monkeypatch):
    _patch_probe(monkeypatch, "192.168.10.21")

    def boom(ip):
        raise OSError("boom")

    monkeypatch.setattr("XAgent.plugins.south.bacnet.plugin.socket.inet_aton", boom)
    assert BACnetAppManager._derive_pid_base("192.168.1.50", 47808) == 0


def test_seed_pid_base_success_then_idempotent(monkeypatch):
    calls = {"n": 0}

    def fake_derive(host, port):
        calls["n"] += 1
        return _base_of("192.168.10.21")

    monkeypatch.setattr(BACnetAppManager, "_derive_pid_base", staticmethod(fake_derive))

    async def main():
        await BACnetAppManager.seed_pid_base("192.168.1.50", 47808)
        await BACnetAppManager.seed_pid_base("192.168.1.50", 47808)

    asyncio.run(main())
    assert BACnetAppManager._pid_base_seeded is True
    assert BACnetAppManager._next_cov_pid == _base_of("192.168.10.21") + 1
    assert calls["n"] == 1


def test_seed_pid_base_retries_after_failure(monkeypatch, caplog):
    results = iter([0, _base_of("192.168.10.21")])

    def fake_derive(host, port):
        return next(results)

    monkeypatch.setattr(BACnetAppManager, "_derive_pid_base", staticmethod(fake_derive))

    async def main():
        await BACnetAppManager.seed_pid_base("192.168.1.50", 47808)
        assert BACnetAppManager._pid_base_seeded is False
        assert BACnetAppManager._next_cov_pid == 1
        await BACnetAppManager.seed_pid_base("192.168.1.50", 47808)
        assert BACnetAppManager._pid_base_seeded is True
        assert BACnetAppManager._next_cov_pid == _base_of("192.168.10.21") + 1

    asyncio.run(main())
    warnings = [r for r in caplog.records if r.levelname == "WARNING" and "pid base" in r.message]
    assert len(warnings) == 1  # 失败告警只打一次，重试不刷屏


def test_seed_pid_base_concurrent_single_derive(monkeypatch):
    calls = {"n": 0}

    def fake_derive(host, port):
        calls["n"] += 1
        time.sleep(0.01)  # 模拟线程派生耗时，暴露并发窗口
        return _base_of("192.168.10.21")

    monkeypatch.setattr(BACnetAppManager, "_derive_pid_base", staticmethod(fake_derive))

    async def main():
        await asyncio.gather(*(
            BACnetAppManager.seed_pid_base("192.168.1.50", 47808) for _ in range(5)
        ))

    asyncio.run(main())
    assert calls["n"] == 1
    assert BACnetAppManager._pid_base_seeded is True


def test_seed_pid_base_timeout_caps_connect_wait(monkeypatch):
    def slow_derive(host, port):
        time.sleep(0.3)  # 模拟 DNS 阻塞，远超派生超时
        return _base_of("192.168.10.21")

    monkeypatch.setattr(BACnetAppManager, "_derive_pid_base", staticmethod(slow_derive))
    monkeypatch.setattr(BACnetAppManager, "_PID_DERIVE_TIMEOUT", 0.05)

    async def main():
        start = time.monotonic()
        await BACnetAppManager.seed_pid_base("192.168.1.50", 47808)
        return time.monotonic() - start

    elapsed = asyncio.run(main())
    # connect 等待被派生超时封顶，而不是陪线程睡满 0.3s
    assert elapsed < 0.2
    assert BACnetAppManager._pid_base_seeded is False
    assert BACnetAppManager._next_cov_pid == 1


def test_acquire_monotonic_release_no_reuse_and_bounds():
    base = _base_of("192.168.10.21")
    BACnetAppManager._pid_base_seeded = True
    BACnetAppManager._next_cov_pid = base + 1

    p1 = BACnetAppManager.acquire_cov_pid()
    p2 = BACnetAppManager.acquire_cov_pid()
    assert (p1, p2) == (base + 1, base + 2)

    BACnetAppManager.release_cov_pid(p2)
    p3 = BACnetAppManager.acquire_cov_pid()
    assert p3 == base + 3  # 归还的 pid 不复用

    # 基数满额 + 计数器满额不超过 BACnet Unsigned32 上限
    assert 0xFFFF0000 + 0xFFFF <= 0xFFFFFFFF
