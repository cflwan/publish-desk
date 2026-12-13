"""Record verified platform outcomes and open one failed version for review."""
import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="查看本地分发记录、登记平台回执或重试失败版本")
    parser.add_argument("batch", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--record", nargs=3, metavar=("平台", "状态", "回执或原因"))
    group.add_argument("--retry", metavar="平台")
    args = parser.parse_args()
    path = args.batch.resolve()
    batch = json.loads(path.read_text(encoding="utf-8"))
    if batch.get("format") != "desk-v1":
        parser.error("请指定 batch.json")
    status = batch["status"]
    if args.record:
        p, result, note = args.record
        if not batch["confirmed"] or p not in status or not note.strip():
            parser.error("请核对已确认平台和回执")
        expected = "已发布" if batch["versions"][p]["mode"] == "publish" else "已存草稿"
        if result not in {expected, "失败", "待核实", "审核中"}:
            parser.error("结果与投递方式不符")
        status[p] = result
        batch.setdefault("history", []).append(dict(platform=p, result=result, note=note,
                                                     time=datetime.now().isoformat(timespec="seconds")))
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    for p, result in status.items():
        print(p, result)
    for entry in batch.get("history", []):
        print(entry["time"], entry["platform"], entry["result"], entry["note"])
    if args.retry:
        if status.get(args.retry) != "失败":
            parser.error("仅重试明确失败的版本，结果待核实时请先检查平台")
        subprocess.run([sys.executable, str(Path(__file__).with_name("workbench_server.py")),
                        "--resume", str(path), "--platforms", args.retry], check=True)


if __name__ == "__main__":
    main()
