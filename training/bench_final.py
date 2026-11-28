"""Head-to-head on held-out JARVIS requests: trained 4B (llama.cpp) vs untrained 4B vs current Qwen 9B (Ollama).
Nothing is executed: we only check which tool(s) each model chooses, the arguments, and how long it takes."""
import json
import random
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
rows = [json.loads(l) for l in open(HERE / "data" / "test.jsonl", encoding="utf-8")]
random.seed(42)
sample = random.sample(rows, 120)
http = httpx.Client(timeout=300)


def case(r):
    msgs = r["messages"]
    cut = next(j for j, m in enumerate(msgs) if m["role"] == "assistant" and j > 1 and msgs[j - 1]["role"] == "user")
    want = [(c["function"]["name"], c["function"]["arguments"]) for c in msgs[cut].get("tool_calls", [])]
    return msgs[:cut], want


def norm(v):
    return str(v).strip().lower()


def ask_llamacpp(msgs, tools):
    r = http.post("http://127.0.0.1:8091/v1/chat/completions", json={
        "messages": msgs, "tools": tools, "temperature": 0.2, "max_tokens": 200,
        "chat_template_kwargs": {"enable_thinking": False}}).json()
    m = r["choices"][0]["message"]
    out = []
    for c in m.get("tool_calls") or []:
        a = c["function"].get("arguments") or "{}"
        try:
            a = json.loads(a) if isinstance(a, str) else a
        except ValueError:
            a = {}
        out.append((c["function"]["name"], a))
    return out


def ask_ollama(msgs, tools, model="qwen3.5:9b"):
    r = http.post("http://127.0.0.1:11434/api/chat", json={
        "model": model, "messages": msgs, "tools": tools, "stream": False, "think": False, "keep_alive": "5m",
        "options": {"num_ctx": 8192, "temperature": 0.2}}).json()
    return [(c["function"]["name"], c["function"].get("arguments") or {})
            for c in (r.get("message") or {}).get("tool_calls") or []]


def run(name, fn):
    fn(*[case(sample[0])[0], sample[0]["tools"]])  # warm-up, not timed
    ok_t = ok_a = 0
    times, misses = [], []
    for r in sample:
        msgs, want = case(r)
        t0 = time.time()
        try:
            got = fn(msgs, r["tools"])
        except Exception as exc:
            got = [("ERROR", {"e": str(exc)[:60]})]
        times.append(time.time() - t0)
        names_ok = [n for n, _ in got] == [n for n, _ in want]
        args_ok = names_ok and all(all(norm(ga.get(k)) == norm(v) for k, v in wa.items())
                                   for (_, ga), (_, wa) in zip(got, want))
        ok_t += names_ok
        ok_a += args_ok
        if not names_ok:
            misses.append((msgs[-1]["content"][:50], [n for n, _ in want] or "chat", [n for n, _ in got] or "chat"))
    times.sort()
    res = {"name": name, "tool": ok_t, "args": ok_a, "n": len(sample), "median_s": round(times[len(times) // 2], 2),
           "p90_s": round(times[int(len(times) * 0.9)], 2), "misses": misses[:8]}
    print(json.dumps(res, ensure_ascii=False))
    return res


if __name__ == "__main__":
    which = sys.argv[1]
    if which == "trained":
        http.post("http://127.0.0.1:8091/lora-adapters", json=[{"id": 0, "scale": 1.0}])
        res = run("trained 4B (llama.cpp CUDA)", ask_llamacpp)
    elif which == "untrained":
        http.post("http://127.0.0.1:8091/lora-adapters", json=[{"id": 0, "scale": 0.0}])
        res = run("untrained 4B (llama.cpp CUDA)", ask_llamacpp)
        http.post("http://127.0.0.1:8091/lora-adapters", json=[{"id": 0, "scale": 1.0}])
    else:
        res = run("current JARVIS: Qwen 9B (Ollama)", ask_ollama)
    with open(HERE / "bench_results.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
