"""Run the dataset's MA (Management Accounting) REST API servers.

The provided ``ma_api_server_YYYYMM.py`` scripts all listen on port 5000, so
only one month could run at a time. This launcher imports each script
unchanged and serves it on its own port so all months can run together:

    python scripts/run_ma_servers.py --dataset datasets/OneRecon_DataSet
    # june -> :5001, july -> :5002, august -> :5003

    python scripts/run_ma_servers.py --dataset datasets/OneRecon_DataSet --month august --port 5000
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import threading
from pathlib import Path

MONTHS = {"june": ("Historical Data/june", "202606", 5001),
          "july": ("Historical Data/july", "202607", 5002),
          "august": ("Current Data/august", "202608", 5003)}


def load_app(script: Path):
    spec = importlib.util.spec_from_file_location(script.stem, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # loads the embedded data; does not start the server
    return module.app


def find_script(dataset: Path, month: str) -> Path:
    sub, tag, _ = MONTHS[month]
    candidates = [dataset / sub / f"ma_api_server_{tag}.py", dataset / month / f"ma_api_server_{tag}.py"]
    candidates += list(dataset.rglob(f"ma_api_server_{tag}.py"))
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(f"ma_api_server_{tag}.py not found under {dataset}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", default="datasets/OneRecon_DataSet", help="folder containing the month folders")
    ap.add_argument("--month", choices=list(MONTHS), help="serve only this month")
    ap.add_argument("--port", type=int, help="port (only with --month)")
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args(argv)
    dataset = Path(args.dataset)
    months = [args.month] if args.month else list(MONTHS)
    threads = []
    for m in months:
        port = args.port if (args.port and args.month) else MONTHS[m][2]
        app = load_app(find_script(dataset, m))
        print(f"  MA API {m:<7} -> http://{args.host}:{port}/api/ma/transactions", flush=True)
        t = threading.Thread(target=app.run, kwargs={"host": args.host, "port": port, "debug": False,
                                                     "use_reloader": False}, daemon=True)
        t.start()
        threads.append(t)
    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
