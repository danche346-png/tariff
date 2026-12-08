"""Build compact public tariff search indexes from this repository's snapshots."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) / "radar-data"
OUT.mkdir(parents=True, exist_ok=True)
for op, prefix in (("mobile", ""), ("unicom", "lt"), ("telecom", "dx"), ("gb", "gd")):
    base = ROOT / prefix / "data"
    latest = json.loads((base / "latest.json").read_text(encoding="utf-8"))
    rows, errors = [], []
    for sec in latest.get("sections", []):
        region = sec.get("section")
        if not region or not region.isascii() or not region.isalnum():
            continue
        try:
            data = json.loads((base / (region + ".json")).read_text(encoding="utf-8"))
            assert isinstance(data["items"], list)
        except (OSError, ValueError, KeyError, AssertionError) as exc:
            errors.append(region)
            print(op, region, str(exc))
            continue
        for item in data["items"]:
            f = item.get("fields") or {}
            d = item.get("detail") or {}
            if op == "mobile":
                name, fee, flow, cat, code, on, off, voice = (item.get("name"), f.get("资费标准"), f.get("国内通用流量"), f.get("资费类型"), f.get("方案编号"), f.get("上线日期"), f.get("下线日期"), f.get("国内通话"))
                ident = code or name
            else:
                name = item.get("title") or d.get("name")
                fee = str(item.get("fee") if item.get("fee") is not None else d.get("feesStandard") or "") + str(d.get("feeUnit") or "")
                flow = str(d.get("commonData") if d.get("commonData") is not None else "") + str(d.get("dataUnit") or "")
                cat, code, on, off, voice = (item.get("firstLevel"), d.get("reportNo"), d.get("onDate"), d.get("offDate"), d.get("minute"))
                ident = item.get("id") or code or name
            if not name:
                continue
            rows.append([region, ident, name, fee, flow, cat, code, on, off, voice])
    (OUT / (op + ".json")).write_text(json.dumps({"updated": latest.get("updated"), "errors": errors, "rows": rows}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(op, len(rows), "rows;", len(errors), "missing regions")
