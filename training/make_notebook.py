"""Writes training/JARVIS_Qwen_finetune.ipynb (run it on a free Google Colab T4)."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
cells = []


def md(s):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip().splitlines(True)})


def code(s):
    cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                  "source": s.strip().splitlines(True)})


md("""
# Fine-tune Qwen3.5-4B into JARVIS's local brain

**Runtime → Change runtime type → T4 GPU**, then **Runtime → Run all**. When cell 2 asks, upload `train.jsonl.gz` and
`test.jsonl.gz` (from `jarvis-py/training/data`). It scores the model before and after training on the held-out test set,
then exports `jarvis-qwen-4b` as a GGUF to download. Total time: about 1.5–2 hours on a free T4.
""")

code(r'''
%%capture
# 1. Install Unsloth (same setup as Unsloth's official Qwen3.5 notebooks)
import os, importlib.util
!pip install --upgrade -qqq uv
if importlib.util.find_spec("torch") is None or "COLAB_" in "".join(os.environ.keys()):
    try: import numpy, PIL; _numpy = f"numpy=={numpy.__version__}"; _pil = f"pillow=={PIL.__version__}"
    except: _numpy = "numpy"; _pil = "pillow"
    !uv pip install -qqq \
        "torch==2.8.0" "triton>=3.3.0" {_numpy} {_pil} torchvision "torchaudio==2.8.0" bitsandbytes xformers==0.0.32.post2 \
        "unsloth_zoo[base] @ git+https://github.com/unslothai/unsloth-zoo" \
        "unsloth[base] @ git+https://github.com/unslothai/unsloth"
    !uv pip install -qqq --no-deps "torchcodec==0.7.0"
elif importlib.util.find_spec("unsloth") is None:
    !uv pip install -qqq unsloth
!uv pip install --upgrade --no-deps "tokenizers>=0.22.0,<=0.23.0" trl==0.22.2 unsloth unsloth_zoo
!uv pip install transformers==5.2.0
!unsloth install-kernels
!uv pip install --no-deps --upgrade "torchao>=0.16.0"
''')

code(r'''
# 2. Upload train.jsonl and test.jsonl
import json, os, gzip
def _have(n): return os.path.exists(n + ".jsonl") or os.path.exists(n + ".jsonl.gz")
if not (_have("train") and _have("test")):
    from google.colab import files
    files.upload()
def _rows(n):
    f = gzip.open(n + ".jsonl.gz", "rt", encoding="utf-8") if os.path.exists(n + ".jsonl.gz") else open(n + ".jsonl", encoding="utf-8")
    return [json.loads(l) for l in f]
train_rows, test_rows = _rows("train"), _rows("test")
print(len(train_rows), "training examples,", len(test_rows), "test examples")
''')

code(r'''
# 3. Load Qwen3.5-4B (16-bit LoRA; Unsloth advises against 4-bit training for Qwen3.5)
from unsloth import FastLanguageModel
import torch
MAX_LEN = 2560
model, tokenizer = FastLanguageModel.from_pretrained(
    model_name = "unsloth/Qwen3.5-4B",
    max_seq_length = MAX_LEN,
    load_in_4bit = False,
    load_in_16bit = True,
    full_finetuning = False,
)
tok = getattr(tokenizer, "tokenizer", tokenizer)   # the text tokenizer (Qwen3.5 ships a vision processor too)
''')

code(r'''
# 4. Score BEFORE training: does it pick the right tool(s) on requests it has never seen?
import re, random
NAMES = sorted({t["function"]["name"] for r in train_rows + test_rows for t in r["tools"]}, key=len, reverse=True)

def predicted_tools(text):
    calls = text.split("<tool_call>")[1:]
    out = []
    for c in calls:
        m = re.search(r"<function=([\w-]+)>", c) or re.search(r'"name"\s*:\s*"([\w-]+)"', c)
        if m: out.append(m.group(1))
    return out

def score(rows, n=80, show=4):
    FastLanguageModel.for_inference(model)
    random.seed(0); sample = random.sample(rows, min(n, len(rows)))
    right = 0
    for i, r in enumerate(sample):
        msgs = r["messages"]
        cut = next(j for j, m in enumerate(msgs) if m["role"] == "assistant" and j > 1 and msgs[j-1]["role"] == "user")
        want = [c["function"]["name"] for c in msgs[cut].get("tool_calls", [])]
        prompt = tok.apply_chat_template(msgs[:cut], tools=r["tools"], tokenize=False,
                                         add_generation_prompt=True, enable_thinking=False)
        ids = tok(prompt, return_tensors="pt").to("cuda")
        out = model.generate(**ids, max_new_tokens=160, do_sample=False)
        text = tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=False)
        got = predicted_tools(text)
        ok = got == want
        right += ok
        if i < show: print(("OK  " if ok else "MISS"), msgs[cut-1]["content"][:60], "| want", want, "| got", got)
    print(f"\nRight tool(s): {right}/{len(sample)} = {100*right/len(sample):.0f}%")
    return right / len(sample)

before = score(test_rows)
''')

code(r'''
# 5. Turn every example into Qwen's chat format (with the tool list), non-thinking like JARVIS's quick answers
from datasets import Dataset
def to_text(r):
    return {"text": tok.apply_chat_template(r["messages"], tools=r["tools"], tokenize=False, enable_thinking=False)}
dataset = Dataset.from_list([to_text(r) for r in train_rows])
lens = sorted(len(tok(t)["input_ids"]) for t in dataset["text"][:300])
print("tokens per example: median", lens[len(lens)//2], "max", lens[-1])
print(dataset[0]["text"][-900:])
''')

code(r'''
# 6. LoRA + train (only the assistant's turns are learned)
from trl import SFTTrainer, SFTConfig
from unsloth.chat_templates import train_on_responses_only
model = FastLanguageModel.get_peft_model(
    model, r = 16, lora_alpha = 16, lora_dropout = 0, bias = "none",
    target_modules = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing = "unsloth", random_state = 3407,
)
trainer = SFTTrainer(
    model = model, tokenizer = tok, train_dataset = dataset,
    args = SFTConfig(
        dataset_text_field = "text", max_length = MAX_LEN,
        per_device_train_batch_size = 2, gradient_accumulation_steps = 4,
        num_train_epochs = 1, warmup_steps = 15, learning_rate = 2e-4,
        logging_steps = 10, optim = "adamw_8bit", weight_decay = 0.001, lr_scheduler_type = "linear",
        seed = 3407, output_dir = "outputs", report_to = "none", dataset_num_proc = 1,
    ),
)
trainer = train_on_responses_only(trainer, instruction_part = "<|im_start|>user\n", response_part = "<|im_start|>assistant\n")
stats = trainer.train()
print(f"Training took {stats.metrics['train_runtime']/60:.0f} minutes")
''')

code(r'''
# 7. Score AFTER training on the same held-out requests
after = score(test_rows)
print(f"\nBefore: {100*before:.0f}%   After: {100*after:.0f}%")
''')

code(r'''
# 8. Save the LoRA (small) and export a GGUF for llama.cpp / Ollama, then download
model.save_pretrained("jarvis-qwen-4b-lora"); tok.save_pretrained("jarvis-qwen-4b-lora")
model.save_pretrained_gguf("jarvis-qwen-4b", tok, quantization_method = "q4_k_m")
!ls -la jarvis-qwen-4b* | head -20
!zip -qr jarvis-qwen-4b-lora.zip jarvis-qwen-4b-lora
import glob
from google.colab import files
for f in glob.glob("jarvis-qwen-4b*/*.gguf") + glob.glob("jarvis-qwen-4b*.gguf") + ["jarvis-qwen-4b-lora.zip"]:
    print("downloading", f); files.download(f)
''')

nb = {"cells": cells, "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4", "provenance": []},
                                   "kernelspec": {"display_name": "Python 3", "name": "python3"},
                                   "language_info": {"name": "python"}},
      "nbformat": 4, "nbformat_minor": 0}
out = HERE / "JARVIS_Qwen_finetune.ipynb"
out.write_text(json.dumps(nb, indent=1), encoding="utf-8")
print("wrote", out)
