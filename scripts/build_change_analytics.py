#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build honest four-carrier change analytics from retained public history logs.

History files are change-event logs, not daily snapshots. Dates without an event
are emitted as null (unknown / no recorded event), never fabricated as zero.
All timestamps and windows are normalized to Asia/Shanghai.
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Asia/Shanghai")
ZERO = {"added": 0, "removed": 0, "modified": 0, "restored": 0}
SITES = (
    {"id": "mobile", "name": "中国移动", "short": "移动", "dir": "data", "shift": 0, "color": "#2565c4"},
    {"id": "unicom", "name": "中国联通", "short": "联通", "dir": "lt/data", "shift": 8, "color": "#c84543"},
    {"id": "telecom", "name": "中国电信", "short": "电信", "dir": "dx/data", "shift": 8, "color": "#137d9f"},
    {"id": "gb", "name": "中国广电", "short": "广电", "dir": "gd/data", "shift": 8, "color": "#8553ab"},
)
REGION_NAMES = {
    "quanguo": "全国公示", "beijing": "北京", "tianjin": "天津", "hebei": "河北",
    "shanxi": "山西", "neimenggu": "内蒙古", "liaoning": "辽宁", "jilin": "吉林",
    "heilongjiang": "黑龙江", "shanghai": "上海", "jiangsu": "江苏", "zhejiang": "浙江",
    "anhui": "安徽", "fujian": "福建", "jiangxi": "江西", "shandong": "山东",
    "henan": "河南", "hubei": "湖北", "hunan": "湖南", "guangdong": "广东",
    "guangxi": "广西", "hainan": "海南", "chongqing": "重庆", "sichuan": "四川",
    "guizhou": "贵州", "yunnan": "云南", "xizang": "西藏", "shaanxi": "陕西",
    "gansu": "甘肃", "qinghai": "青海", "ningxia": "宁夏", "xinjiang": "新疆",
    "shenzhen": "深圳",
}
KINDS = ("added", "removed", "modified", "restored")


def parse_history_timestamp(raw: str, shift_hours: int = 0) -> datetime | None:
    """Parse naive source timestamp and convert it to Beijing wall time."""
    try:
        dt = datetime.strptime(str(raw)[:19], "%Y-%m-%d %H:%M:%S")
        return dt + timedelta(hours=shift_hours)
    except (TypeError, ValueError):
        return None


def as_count(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _item_name(item) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        return str(item.get("name") or item.get("title") or "").strip()
    return ""


def _fee(detail: dict) -> str:
    for key in ("资费标准", "feesStandard"):
        value = detail.get(key)
        if value not in (None, ""):
            unit = detail.get("feeUnit") or ""
            return str(value) + str(unit)
    if detail.get("fee") not in (None, ""):
        return str(detail.get("fee")) + str(detail.get("feeUnit") or "")
    return ""


def _off_date(detail: dict, block: dict, name: str) -> str:
    dates = block.get("removed_dates") or {}
    value = dates.get(name) if isinstance(dates, dict) else ""
    value = value or detail.get("下线日期") or detail.get("offDate") or ""
    return str(value)[:10] if value else ""


def _load_shard(data_dir: Path, local_dt: datetime, cache: dict) -> dict:
    filename = local_dt.strftime("%Y-%m-%d-%H-%M-%S") + ".json"
    path = data_dir / "hist" / filename
    key = str(path)
    if key not in cache:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            cache[key] = value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            cache[key] = {}
    return cache[key]


def _removed_rows(site: dict, data_dir: Path, raw_ts: str, local_dt: datetime,
                  region: str, block: dict, detail_block: dict, limit_left: int) -> tuple[list, int]:
    expected = as_count(block.get("removed"))
    if expected <= 0:
        return [], 0

    names = []
    seen = set()

    def add_name(value):
        name = _item_name(value)
        if name and name not in seen:
            seen.add(name)
            names.append(name)

    for item in block.get("removed_names") or []:
        add_name(item)

    details = detail_block.get("removed_details") or {}
    if isinstance(details, dict):
        for name in details:
            add_name(name)

    list_items = detail_block.get("removed_list") or block.get("removed_list") or []
    list_map = {}
    if isinstance(list_items, list):
        for item in list_items:
            name = _item_name(item)
            if name:
                add_name(name)
                if isinstance(item, dict):
                    list_map[name] = item

    if len(names) > expected:
        names = names[:expected]

    rows = []
    for name in names[:limit_left]:
        detail = details.get(name) if isinstance(details, dict) else None
        if not isinstance(detail, dict):
            detail = list_map.get(name) or {}
        rows.append({
            "operator": site["id"],
            "operatorName": site["name"],
            "region": region,
            "regionName": REGION_NAMES.get(region, region),
            "date": local_dt.strftime("%Y-%m-%d"),
            "timestamp": local_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "name": name,
            "fee": _fee(detail),
            "offDate": _off_date(detail, block, name),
            "reportNo": str(detail.get("方案编号") or detail.get("reportNo") or ""),
            "count": 1,
            "detailAvailable": bool(detail),
            "nationalScope": region == "quanguo",
            "historyTimestamp": raw_ts,
        })

    remainder = max(0, expected - len(names))
    if remainder and len(rows) < limit_left:
        rows.append({
            "operator": site["id"],
            "operatorName": site["name"],
            "region": region,
            "regionName": REGION_NAMES.get(region, region),
            "date": local_dt.strftime("%Y-%m-%d"),
            "timestamp": local_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "name": "另有 %s 条（原始明细截断或分片缺失）" % remainder,
            "fee": "",
            "offDate": "",
            "reportNo": "",
            "count": remainder,
            "detailAvailable": False,
            "placeholder": True,
            "nationalScope": region == "quanguo",
            "historyTimestamp": raw_ts,
        })
    return rows, expected


def load_site(repo_root: Path, site: dict, now_local: datetime,
              detail_limit: int = 4000) -> dict:
    data_dir = repo_root / site["dir"]
    history_path = data_dir / "history.json"
    latest_path = data_dir / "latest.json"
    result = {
        "id": site["id"], "name": site["name"], "short": site["short"],
        "color": site["color"], "events": [], "removalItems": [],
        "historyStart": None, "historyEnd": None, "historyRecords": 0,
        "historyError": None, "latestUpdated": None, "latestAgeHours": None,
        "removalItemsTruncated": False, "removalItemsTotal": 0,
        "regionNames": dict(REGION_NAMES),
    }
    try:
        latest = json.loads(latest_path.read_text(encoding="utf-8"))
        if isinstance(latest, dict):
            result["regionNames"].update({
                str(x.get("section")): str(x.get("name") or x.get("section"))
                for x in (latest.get("sections") or [])
                if isinstance(x, dict) and x.get("section")
            })
            raw_updated = latest.get("updated") or latest.get("timestamp")
            updated_dt = parse_history_timestamp(raw_updated, 8)
            if updated_dt:
                result["latestUpdated"] = updated_dt.strftime("%Y-%m-%d %H:%M:%S")
                result["latestAgeHours"] = round(max(0, (now_local.replace(tzinfo=None) - updated_dt).total_seconds()) / 3600, 1)
    except (OSError, ValueError):
        result["historyError"] = "未读取到最新数据摘要"

    try:
        history = json.loads(history_path.read_text(encoding="utf-8"))
        if not isinstance(history, list):
            raise ValueError("history.json 不是数组")
    except (OSError, ValueError) as exc:
        result["historyError"] = result["historyError"] or ("历史记录读取失败：" + str(exc)[:160])
        return result

    result["historyRecords"] = len(history)
    parsed = []
    shard_cache = {}
    remaining = detail_limit
    detail_cutoff = (now_local.date() - timedelta(days=29)).isoformat()
    for entry in history:
        if not isinstance(entry, dict):
            continue
        raw_ts = entry.get("ts")
        local_dt = parse_history_timestamp(raw_ts, site["shift"])
        if not local_dt:
            continue
        event = {
            "date": local_dt.strftime("%Y-%m-%d"),
            "timestamp": local_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "counts": dict(ZERO),
            "records": 1,
            "regions": {},
        }
        has_block = False
        for region, block in entry.items():
            if region in ("ts", "recovered") or not isinstance(block, dict):
                continue
            has_block = True
            counts = {kind: as_count(block.get(kind)) for kind in KINDS}
            for kind, count in counts.items():
                event["counts"][kind] += count
            event["regions"][region] = counts

            removed = counts["removed"]
            if removed and event["date"] >= detail_cutoff:
                shard = _load_shard(data_dir, local_dt, shard_cache)
                detail_block = shard.get(region, {}) if isinstance(shard, dict) else {}
                if not isinstance(detail_block, dict):
                    detail_block = {}
                rows, used = _removed_rows(site, data_dir, raw_ts, local_dt, region,
                                           block, detail_block, remaining)
                result["removalItems"].extend(rows)
                remaining = max(0, remaining - len(rows))
                # Counts come from source counters, not the number of detail rows.
                event["regions"][region]["detailCount"] = used
        if has_block:
            parsed.append(event)

    parsed.sort(key=lambda x: (x["timestamp"], x["date"]))
    result["events"] = parsed
    if parsed:
        result["historyStart"] = parsed[0]["date"]
        result["historyEnd"] = parsed[-1]["date"]
    result["removalItems"].sort(key=lambda x: (x["timestamp"], x["operator"], x["region"]), reverse=True)
    result["removalItems"] = result["removalItems"][:detail_limit]
    result["removalItemsTotal"] = sum(
        e["counts"]["removed"] for e in parsed
        if e["date"] >= (now_local.date() - timedelta(days=29)).isoformat()
    )
    result["removalItemsTruncated"] = remaining == 0
    return result


def _sum_events(events: list, start: date, end: date, history_start: str | None,
                latest_age_hours: float | None) -> dict:
    selected = [e for e in events if start.isoformat() <= e["date"] <= end.isoformat()]
    counts = dict(ZERO)
    for event in selected:
        for kind in KINDS:
            counts[kind] += as_count(event["counts"].get(kind))
    event_days = sorted({e["date"] for e in selected})
    partial = bool(history_start and history_start > start.isoformat())
    stale = latest_age_hours is None or latest_age_hours > 48
    partial = partial or stale
    status = "unavailable" if not events else ("partial" if partial else ("recorded" if selected else "no-record"))
    return {
        **counts,
        "records": len(selected),
        "eventDays": len(event_days),
        "eventDates": event_days,
        "windowStart": start.isoformat(),
        "windowEnd": end.isoformat(),
        "historyStart": history_start,
        "partial": partial,
        "stale": stale,
        "status": status,
    }


def _alert_for_site(events: list, start: date, latest_age_hours: float | None) -> dict:
    by_day = defaultdict(int)
    for event in events:
        if start.isoformat() <= event["date"]:
            by_day[event["date"]] += as_count(event["counts"].get("removed"))
    values = list(by_day.values())
    if latest_age_hours is None or latest_age_hours > 48:
        return {"status": "stale", "message": "最新数据超过48小时未更新，暂停异常判断", "alerts": []}
    if len(values) < 7:
        return {"status": "insufficient", "message": "近30天可用变更日期不足7天，暂不判断异常", "observedDays": len(values), "alerts": []}
    median = statistics.median(values)
    deviations = [abs(x - median) for x in values]
    mad = statistics.median(deviations)
    threshold = max(20, int(median + 3 * max(mad, 1)))
    alerts = [
        {"date": day, "removed": count, "threshold": threshold}
        for day, count in sorted(by_day.items(), reverse=True)
        if count >= threshold and count > 0
    ]
    return {
        "status": "alert" if alerts else "normal",
        "message": ("发现批量移出波动，建议人工复核" if alerts else "暂未发现超过动态阈值的批量移出"),
        "observedDays": len(values),
        "median": median,
        "threshold": threshold,
        "alerts": alerts[:8],
    }


def build_analytics(repo_root: Path | str = ROOT, now: datetime | None = None) -> dict:
    repo_root = Path(repo_root)
    now_local = now.astimezone(TZ) if now and now.tzinfo else (now.replace(tzinfo=TZ) if now else datetime.now(TZ))
    today = now_local.date()
    start7 = today - timedelta(days=6)
    start30 = today - timedelta(days=29)
    start90 = today - timedelta(days=89)

    sites = [load_site(repo_root, site, now_local) for site in SITES]
    summaries = {}
    daily_maps = {}
    province = defaultdict(lambda: {"removed": 0, "byOperator": defaultdict(int)})
    alerts = []
    all_removal_items = []

    for site in sites:
        events = site["events"]
        history_start = site["historyStart"]
        age = site["latestAgeHours"]
        summaries[site["id"]] = {
            "today": _sum_events(events, today, today, history_start, age),
            "last7": _sum_events(events, start7, today, history_start, age),
            "last30": _sum_events(events, start30, today, history_start, age),
            "historyStart": history_start,
            "historyEnd": site["historyEnd"],
            "historyRecords": site["historyRecords"],
            "latestUpdated": site["latestUpdated"],
            "latestAgeHours": age,
            "historyError": site["historyError"],
        }

        by_day = defaultdict(lambda: dict(ZERO))
        for event in events:
            by_day[event["date"]]
            for kind in KINDS:
                by_day[event["date"]][kind] += as_count(event["counts"].get(kind))
            if start30.isoformat() <= event["date"] <= today.isoformat():
                for region, counts in event["regions"].items():
                    if region == "quanguo":
                        continue
                    removed = as_count(counts.get("removed"))
                    if removed:
                        province[region]["removed"] += removed
                        province[region]["byOperator"][site["id"]] += removed
        daily_maps[site["id"]] = by_day
        alerts.append({
            "operator": site["id"], "operatorName": site["name"],
            **_alert_for_site(events, start30, age),
        })
        all_removal_items.extend(site["removalItems"])

    daily = []
    for offset in range(89, -1, -1):
        day = today - timedelta(days=offset)
        day_key = day.isoformat()
        carriers = {}
        for site in sites:
            day_data = daily_maps[site["id"]].get(day_key)
            carriers[site["id"]] = (
                {**day_data, "recorded": True} if day_data is not None else None
            )
        daily.append({
            "date": day_key,
            "recordedOperators": [k for k, v in carriers.items() if v is not None],
            "carriers": carriers,
        })

    province_rank = []
    for key, value in province.items():
        province_rank.append({
            "region": key,
            "name": REGION_NAMES.get(key, key),
            "removed": value["removed"],
            "byOperator": dict(value["byOperator"]),
        })
    province_rank.sort(key=lambda x: (-x["removed"], x["name"]))

    all_removal_items.sort(key=lambda x: (x["timestamp"], x["operator"], x["region"]), reverse=True)
    details_total = sum(summaries[site["id"]]["last30"]["removed"] for site in sites)
    details_limit = 4000
    details_truncated = len(all_removal_items) > details_limit or any(s["removalItemsTruncated"] for s in sites)
    all_removal_items = [
        x for x in all_removal_items
        if start30.isoformat() <= x["date"] <= today.isoformat()
    ][:details_limit]

    return {
        "schema": 1,
        "generatedAt": now_local.strftime("%Y-%m-%d %H:%M:%S"),
        "timezone": "Asia/Shanghai",
        "asOf": today.isoformat(),
        "windows": {
            "today": today.isoformat(),
            "last7Start": start7.isoformat(),
            "last30Start": start30.isoformat(),
            "last90Start": start90.isoformat(),
        },
        "operators": [
            {k: site[k] for k in ("id", "name", "short", "color")}
            for site in sites
        ],
        "summaries": summaries,
        "daily": daily,
        "provinceRank": province_rank[:30],
        "alerts": alerts,
        "removalItems": all_removal_items,
        "removalItemsTotal": details_total,
        "removalItemsTruncated": details_truncated,
        "methodology": {
            "counts": "直接累计各运营商 history.json 中的 added/removed/modified/restored 计数，不按明细数组长度反推。",
            "scope": "运营商卡片和趋势包含全国公示板块及省级板块的事件计数；跨板块不做全局去重，代表公示板块记录数，不等于唯一套餐数。",
            "provinceRank": "省份排行榜仅累计省级板块，不含 quanguo 全国公示板块。",
            "missingDays": "历史文件只记录发生变更的批次；没有事件记录的日期在曲线中留空，不伪造为0。",
            "partialHistory": "子站历史目前仅保留有限的变更批次；覆盖起点晚于统计窗口时显示为部分覆盖，统计值仅代表已保留记录。",
            "restored": "补录沿用原始 history 的 restored 计数口径。",
            "removalMeaning": "移出公示表示监测记录从公示差异中移出，不必然等于实际渠道停售。",
        },
    }


def main(argv=None):
    argv = argv or sys.argv[1:]
    out_dir = Path(argv[0]) if argv else ROOT
    out_dir.mkdir(parents=True, exist_ok=True)
    data = build_analytics(ROOT)
    path = out_dir / "change-analytics.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    print("change analytics: %s; generated=%s; details=%d; provinces=%d" % (
        path, data["generatedAt"], len(data["removalItems"]), len(data["provinceRank"])))
    for op in data["operators"]:
        s = data["summaries"][op["id"]]
        print("%s today=%s last7=%s last30=%s history=%s..%s" % (
            op["short"], s["today"]["removed"], s["last7"]["removed"], s["last30"]["removed"],
            s["historyStart"], s["historyEnd"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
