"""Round 1 vs round 2 LoRA, same llama-server (both adapters loaded, switched by scale), on the round-1 test (120)
and the round-2 test (all of test2). Only checks which tools + arguments the model picks; nothing is executed.

    python bench_r2.py        (llama-server must run with  --lora <r1.gguf> --lora <r2.gguf>  on port 8091)
"""
import json
import random
import sys

import bench_final as B

HERE = B.HERE


def load(name, n=None):
    rows = [json.loads(l) for l in open(HERE / "data" / name, encoding="utf-8") if l.strip()]
    random.seed(42)
    return random.sample(rows, n) if n and n < len(rows) else rows


def use(adapter):
    B.http.post("http://127.0.0.1:8091/lora-adapters",
                json=[{"id": 0, "scale": 1.0 if adapter == 0 else 0.0}, {"id": 1, "scale": 1.0 if adapter == 1 else 0.0}])


sets = {"round-1 test": load("test.jsonl", 120), "round-2 test": load("test2.jsonl")}
results = []
for label, rows in sets.items():
    B.sample = rows
    for adapter, name in ((0, "round 1"), (1, "round 2")):
        use(adapter)
        r = B.run(f"{name} on {label}", B.ask_llamacpp)
        results.append(r)
use(1)
with open(HERE / "bench_results.jsonl", "a", encoding="utf-8") as f:
    for r in results:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print("\nSUMMARY")
for r in results:
    print(f"{r['name']:32s} tool {100 * r['tool'] / r['n']:.0f}%   tool+args {100 * r['args'] / r['n']:.0f}%   median {r['median_s']} s")
sys.exit(0)
