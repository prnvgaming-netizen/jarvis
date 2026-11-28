"""Round-2 fine-tuning of the JARVIS Qwen3.5-4B LoRA on this laptop's RTX 5050 (QLoRA: 4-bit base, bf16 LoRA).

    .tvenv\\Scripts\\python.exe train_local_r2.py [--steps 150] [--eval 40]

Continues from the round-1 LoRA (llm/lora/jarvis-qwen-4b-lora), trains on data/train2.jsonl (new skills + round-1
replay), scores the held-out tests before and after, and saves llm/lora/jarvis-qwen-4b-lora-r2.
"""
import argparse
import json
import random
import re
import time
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForImageTextToText, AutoTokenizer, BitsAndBytesConfig

HERE = Path(__file__).resolve().parent
BASE = HERE / "llm" / "hf" / "Qwen3.5-4B"
LORA_IN = HERE / "llm" / "lora" / "jarvis-qwen-4b-lora"
LORA_OUT = HERE / "llm" / "lora" / "jarvis-qwen-4b-lora-r2"
MAX_LEN = 2560

ap = argparse.ArgumentParser()
ap.add_argument("--steps", type=int, default=150)
ap.add_argument("--accum", type=int, default=8)
ap.add_argument("--lr", type=float, default=1e-4)
ap.add_argument("--eval", type=int, default=40)
ap.add_argument("--skip-before", action="store_true")
ap.add_argument("--round", type=int, default=2, help="3 = continue from the round-2 LoRA on train3/test3")
ap.add_argument("--resume", type=int, default=0, help="resume from the <out>-ckpt saved at this step")
args = ap.parse_args()
if args.round == 3:
    LORA_IN = HERE / "llm" / "lora" / "jarvis-qwen-4b-lora-r2"
    LORA_OUT = HERE / "llm" / "lora" / "jarvis-qwen-4b-lora-r3"


try:  # keep Windows awake while this process runs (released automatically when it exits)
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
except Exception:
    pass


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def rows(name):
    return [json.loads(l) for l in open(HERE / "data" / name, encoding="utf-8") if l.strip()]


if args.round == 3:
    train_rows, test_new, test_old = rows("train3.jsonl"), rows("test3.jsonl"), rows("test2.jsonl")
else:
    train_rows, test_new, test_old = rows("train2.jsonl"), rows("test2.jsonl"), rows("test.jsonl")
log(f"data: {len(train_rows)} train, {len(test_new)} new test, {len(test_old)} round-1 test")

tok = AutoTokenizer.from_pretrained(str(LORA_IN))
bnb = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16,
                         bnb_4bit_use_double_quant=True)
log("loading base model in 4-bit ...")
model = AutoModelForImageTextToText.from_pretrained(str(BASE), quantization_config=bnb, dtype=torch.bfloat16,
                                                    device_map={"": 0})
model.config.use_cache = False
if getattr(model.model, "visual", None) is not None:  # text-only training: the vision tower is dead weight on 8 GB
    model.model.visual = None
    torch.cuda.empty_cache()
torch.cuda.set_per_process_memory_fraction(0.9)  # stay inside VRAM: spilling to shared RAM is ~10x slower
model = PeftModel.from_pretrained(model, str(LORA_IN), is_trainable=True)
trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
log(f"round-1 LoRA loaded, trainable params: {trainable:,}  |  GPU memory {torch.cuda.memory_allocated() / 2**30:.1f} GB")
assert trainable > 1_000_000, "LoRA weights are not trainable"


# ------------------------------------------------------------------ scoring (same rule as the notebooks)
def predicted_tools(text):
    out = []
    for c in text.split("<tool_call>")[1:]:
        m = re.search(r"<function=([\w-]+)>", c) or re.search(r'"name"\s*:\s*"([\w-]+)"', c)
        if m:
            out.append(m.group(1))
    return out


@torch.no_grad()
def score(rs, n, label):
    model.eval()
    model.config.use_cache = True
    random.seed(0)
    sample = random.sample(rs, min(n, len(rs)))
    right, misses = 0, []
    for r in sample:
        msgs = r["messages"]
        cut = next(j for j, m in enumerate(msgs) if m["role"] == "assistant" and j > 1 and msgs[j - 1]["role"] == "user")
        want = [c["function"]["name"] for c in msgs[cut].get("tool_calls", [])]
        prompt = tok.apply_chat_template(msgs[:cut], tools=r["tools"], tokenize=False, add_generation_prompt=True,
                                         enable_thinking=False)
        ids = tok(prompt, return_tensors="pt").to("cuda")
        out = model.generate(**ids, max_new_tokens=140, do_sample=False)
        got = predicted_tools(tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=False))
        right += got == want
        if got != want and len(misses) < 4:
            misses.append((msgs[cut - 1]["content"][:50], want, got))
    model.config.use_cache = False
    log(f"{label}: {right}/{len(sample)} = {100 * right / len(sample):.0f}%   misses: {misses}")
    return right / len(sample)


# ------------------------------------------------------------------ examples -> tokens, loss only on JARVIS's turns
HEAD = "<|im_start|>assistant\n"


def encode(r):
    text = tok.apply_chat_template(r["messages"], tools=r["tools"], tokenize=False, enable_thinking=False)
    enc = tok(text, return_offsets_mapping=True, truncation=True, max_length=MAX_LEN)
    spans, i = [], 0
    while (s := text.find(HEAD, i)) != -1:
        e = text.find("<|im_end|>", s)
        e = len(text) if e == -1 else e + len("<|im_end|>")
        spans.append((s + len(HEAD), e))
        i = e
    labels = [tid if any(a <= st < b for a, b in spans) else -100
              for tid, (st, _) in zip(enc["input_ids"], enc["offset_mapping"])]
    return enc["input_ids"], labels


if args.skip_before:  # measured already: 9/10 and 10/10 with --eval 10
    before_new, before_old = 0.9, 1.0
else:
    before_new = score(test_new, args.eval, "NEW skills before")
    before_old = score(test_old, args.eval, "Round-1 skills before")

random.seed(2)
order = random.sample(train_rows, len(train_rows))
model.train()
model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
model.enable_input_require_grads()
params = [p for p in model.parameters() if p.requires_grad]
opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.001)
sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 8) * max(0.0, 1 - s / args.steps))
log(f"training {args.steps} steps x {args.accum} examples ...")
t0, k, run = time.time(), 0, 0.0
if args.resume:  # same data order + LR schedule as the paused run; only the optimizer moments restart
    from peft import set_peft_model_state_dict
    from safetensors.torch import load_file
    set_peft_model_state_dict(model, load_file(str(LORA_OUT) + "-ckpt/adapter_model.safetensors"))
    k = args.resume * args.accum
    for _ in range(args.resume):
        sched.step()
    log(f"resumed from checkpoint at step {args.resume}")
for step in range(args.resume, args.steps):
    for _ in range(args.accum):
        ids, labels = encode(order[k % len(order)])
        k += 1
        # logits only where the next token is one of JARVIS's (248k vocab x full length overflowed 8 GB)
        lab = torch.tensor(labels, device="cuda")
        keep = (lab[1:] != -100).nonzero().squeeze(1)
        if keep.numel() == 0:
            continue
        out = model(input_ids=torch.tensor([ids], device="cuda"), logits_to_keep=keep)
        loss = torch.nn.functional.cross_entropy(out.logits[0].float(), lab[keep + 1])
        (loss / args.accum).backward()
        run += loss.item() / args.accum
        del out, loss
    torch.nn.utils.clip_grad_norm_(params, 1.0)
    opt.step()
    sched.step()
    opt.zero_grad(set_to_none=True)
    if step < 3 or (step + 1) % 10 == 0:
        el = time.time() - t0
        log(f"step {step + 1}/{args.steps}  loss {run / 10:.4f}  {el / 60:.1f} min, ~{el / (step + 1) * (args.steps - step - 1) / 60:.0f} min left  "
            f"| peak GPU {torch.cuda.max_memory_allocated() / 2**30:.1f} GB")
        run = 0.0
    if (step + 1) % 20 == 0:  # checkpoint: a crash or sleep never loses more than 20 steps
        model.save_pretrained(str(LORA_OUT) + "-ckpt")
        torch.cuda.empty_cache()

after_new = score(test_new, args.eval, "NEW skills after")
after_old = score(test_old, args.eval, "Round-1 skills after")
log(f"RESULT  new skills {100 * before_new:.0f}% -> {100 * after_new:.0f}%   round-1 skills {100 * before_old:.0f}% -> {100 * after_old:.0f}%")
model.save_pretrained(str(LORA_OUT))
tok.save_pretrained(str(LORA_OUT))
(LORA_OUT / "scores.json").write_text(json.dumps({"before_new": before_new, "after_new": after_new,
                                                   "before_old": before_old, "after_old": after_old}), encoding="utf-8")
log("saved", LORA_OUT)
