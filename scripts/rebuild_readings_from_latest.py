"""从 latest_values 重建 readings 全量快照（Stage 4 回滚辅助）。

用途：当启用稀疏写（write_full_snapshot=false）后需要回滚到旧版代码时，
旧版从 readings 最新行读取"全量快照"。本脚本为每个 asset 从 latest_values
组装一条全量 Reading 写入 readings，使旧版代码能读到完整当前值。

用法:
    python scripts/rebuild_readings_from_latest.py --db <path> [--dry-run]

注意:
- 可重复执行：每次执行会追加一条新时间戳的快照行（旧行保留）；
- 不修改 latest_values；
- 建议在执行前备份数据库文件。
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import aiosqlite


async def rebuild(db_path: str, dry_run: bool = False) -> None:
    if not Path(db_path).exists():
        raise FileNotFoundError(db_path)

    async with aiosqlite.connect(db_path) as db:
        async with db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='latest_values'") as cur:
            if not await cur.fetchone():
                raise RuntimeError("latest_values table does not exist; nothing to rebuild from")

        async with db.execute(
            "SELECT DISTINCT asset FROM latest_values ORDER BY asset"
        ) as cur:
            assets = [row[0] for row in await cur.fetchall()]

        now = time.time()
        rebuilt = 0
        for asset in assets:
            async with db.execute(
                """
                SELECT point_name, value, quality, value_text, error_code, changed_at
                FROM latest_values WHERE asset = ? ORDER BY point_name
                """,
                (asset,),
            ) as cur:
                rows = await cur.fetchall()
            if not rows:
                continue

            standard_points = []
            data = {}
            for point_name, value_json, quality, value_text, error_code, changed_at in rows:
                try:
                    value = json.loads(value_json) if value_json else None
                except (json.JSONDecodeError, TypeError):
                    value = None
                data[point_name] = value
                point = {
                    "point_name": point_name,
                    "value": value,
                    "quality": quality or "good",
                }
                if changed_at is not None:
                    point["timestamp"] = changed_at  # 与 sqlite.get_latest_snapshot 一致
                if value_text is not None:
                    point["value_text"] = value_text
                if quality != "good" and error_code is not None:
                    point["metadata"] = {"error_code": error_code}
                standard_points.append(point)

            service_name = "latest_values"
            tags: list = []
            device_status = None
            async with db.execute(
                "SELECT service_name, tags, device_status FROM readings "
                "WHERE asset = ? ORDER BY timestamp DESC LIMIT 1",
                (asset,),
            ) as cur:
                meta = await cur.fetchone()
            if meta:
                service_name, tags_json, device_status = meta
                if tags_json:
                    try:
                        tags = json.loads(tags_json)
                    except (json.JSONDecodeError, TypeError):
                        tags = []

            if dry_run:
                print(f"[DRY-RUN] {asset}: {len(standard_points)} points, ts={now}")
                continue

            await db.execute(
                """
                INSERT INTO readings
                    (asset, timestamp, service_name, data, tags, standard_points, device_status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset,
                    now,
                    service_name,
                    "",  # 新格式：data 从 standard_points 派生
                    json.dumps(tags),
                    json.dumps(standard_points),
                    device_status,
                ),
            )
            rebuilt += 1
            print(f"[OK] {asset}: rebuilt {len(standard_points)} points")

        if not dry_run:
            await db.commit()
            print(f"Done: {rebuilt} device snapshots written to readings")
        else:
            print(f"Done (dry-run): {len(assets)} devices would be rebuilt")


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild readings snapshots from latest_values")
    parser.add_argument("--db", required=True, help="Path to xagent.db")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    args = parser.parse_args()

    asyncio.run(rebuild(args.db, args.dry_run))


if __name__ == "__main__":
    main()
