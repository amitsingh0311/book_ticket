"""Combine raw k6 results and sampled resource peaks into small CSV files."""
import csv
import json
import re
import sys
from pathlib import Path


def write_table(path, rows):
    if not rows:
        return
    with path.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def summarize(folder):
    results, resources = [], []
    for path in sorted(folder.glob("phase7*.json")):
        r = json.loads(path.read_text())
        t = r["http_req_duration"]
        results.append(dict(
            run=path.stem, scenario=r["mode"], requests=r["http_reqs"]["count"],
            req_s=round(r["http_reqs"]["rate"], 2),
            unexpected=r["unexpected"]["count"],
            **{f"http_{n}": r.get(f"status_{n}", {}).get("count", 0)
               for n in [0, 200, 201, 202, 409, 429, 500, 502, 503, 504, "other"]},
            **{f"p{n}_ms": round(t[f"p({n})"], 1) for n in (50, 95, 99)}))
    for path in sorted(folder.glob("phase7*samples.csv")):
        peaks = {}
        with path.open() as f:
            for stamp, db, name, cpu, mem in csv.reader(f):
                amount, unit = re.fullmatch(r"([.\d]+)(\w+)", mem.split()[0]).groups()
                mib = float(amount) * dict(B=1/1048576, KiB=1/1024, MiB=1, GiB=1024)[unit]
                peak = peaks.setdefault(name, dict(container=name, samples=0, peak_cpu_pct=0,
                                                   peak_memory_mib=0, stack_peak_db_sessions=0))
                peak["samples"] += 1
                peak["peak_cpu_pct"] = max(peak["peak_cpu_pct"], float(cpu.rstrip("%")))
                peak["peak_memory_mib"] = max(peak["peak_memory_mib"], round(mib, 1))
                peak["stack_peak_db_sessions"] = max(peak["stack_peak_db_sessions"], int(db))
        resources.extend(peaks.values())
    write_table(folder / "requests.csv", results)
    write_table(folder / "resources.csv", resources)


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
