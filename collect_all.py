#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""جمع‌آوری دوره‌ای تخفیف فروشگاه‌ها برای انتشار در سایت ایستا."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
import importlib.util
import json
import traceback

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("collector_server", ROOT / "server.py")
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)
OUT = ROOT / "products.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def run_one(key, fn):
    started = now()
    try:
        products, pages, errors = fn()
        return key, {
            "ok": not bool(errors),
            "store": key,
            "storeName": collector.LABELS[key],
            "pages": int(pages),
            "products": products,
            "count": len(products),
            "errors": errors[:12],
            "error": "؛ ".join(errors[:2]) if errors else "",
            "updatedAt": now(),
            "startedAt": started,
        }
    except Exception as exc:
        return key, {
            "ok": False, "store": key, "storeName": collector.LABELS[key],
            "pages": 0, "products": [], "count": 0,
            "errors": [str(exc), traceback.format_exc(limit=3)],
            "error": str(exc), "updatedAt": now(), "startedAt": started,
        }


def main():
    previous = {"stores": {}}
    if OUT.exists():
        try:
            previous = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:
            pass
    stores = previous.get("stores", {})
    jobs = {key: collector.COLLECTORS[key] for key in ("ofogh", "shahrvand", "okala", "etka")}
    print("Starting scheduled collection for:", ", ".join(jobs))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(run_one, key, fn): key for key, fn in jobs.items()}
        for future in as_completed(futures):
            key, result = future.result()
            if result["ok"]:
                stores[key] = result
                print(f"{key}: OK — {result['count']} products / {result['pages']} pages")
            else:
                print(f"{key}: FAILED — {result['error']}")
                # Preserve the last successful snapshot, but record the failed attempt separately.
                if key in stores and stores[key].get("ok"):
                    stores[key]["lastAttemptAt"] = result["updatedAt"]
                    stores[key]["lastAttemptError"] = result["error"]
                else:
                    stores[key] = result
    products = [p for item in stores.values() if item.get("ok") for p in item.get("products", [])]
    output = {
        "schemaVersion": 1,
        "updatedAt": now(),
        "products": products,
        "stores": stores,
        "summary": {key: {"ok": bool(stores.get(key, {}).get("ok")),
                          "count": len(stores.get(key, {}).get("products", [])),
                          "pages": stores.get(key, {}).get("pages", 0),
                          "updatedAt": stores.get(key, {}).get("updatedAt")}
                    for key in jobs},
    }
    OUT.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(products)} products to {OUT.name}")


if __name__ == "__main__":
    main()
