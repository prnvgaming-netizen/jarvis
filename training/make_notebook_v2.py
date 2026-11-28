"""Writes training/JARVIS_Qwen_round2.ipynb: continue training the JARVIS LoRA (round 2) on a free Colab T4."""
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
# JARVIS Qwen 4B — training round 2
Continues from the round-1 LoRA. Upload to the Files panel: `lora.part00`…`lora.part08`, `train2.jsonl.gz`,
`test2.jsonl.gz`, `test.jsonl.gz`. Then Runtime → Run all (T4 GPU). ~2 hours. Downloads `jarvis-qwen-4b-lora-r2.zip`.
""")

code(r'''
%%capture
# 1. Install Unsloth (same as round 1)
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
# 2. Data + the round-1 LoRA (rejoined from 9 MB parts)
import json, gzip, glob, os, zipfile
parts = sorted(glob.glob("lora.part*"))
assert len(parts) == 9, f"expected 9 lora parts, found {len(parts)} - upload them to the Files panel"
with open("lora.zip", "wb") as out:
    for p in parts: out.write(open(p, "rb").read())
zipfile.ZipFile("lora.zip").extractall(".")
def rows(n): return [json.loads(l) for l in gzip.open(n + ".jsonl.gz", "rt", encoding="utf-8") if l.strip()]
train_rows, test_new, test_old = rows("train2"), rows("test2"), rows("test")
print(len(train_rows), "train |", len(test_new), "new test |", len(test_old), "round-1 test | lora files:", os.listdir("jarvis-qwen-4b-lora"))
''')

code(r'''
# 3. Base model + the SAME LoRA shape as round 1, then load the round-1 weights into it
from unsloth import FastLanguageModel
import torch
from safetensors.torch import load_file
from peft import set_peft_model_state_dict
MAX_LEN = 2560
model, tokenizer = FastLanguageModel.from_pretrained(model_name="unsloth/Qwen3.5-4B", max_seq_length=MAX_LEN,
                                                     load_in_4bit=False, load_in_16bit=True, full_finetuning=False)
tok = getattr(tokenizer, "tokenizer", tokenizer)
model = FastLanguageModel.get_peft_model(
    model, r=16, lora_alpha=16, lora_dropout=0, bias="none",
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth", random_state=3407)
sd = load_file("jarvis-qwen-4b-lora/adapter_model.safetensors")
res = set_peft_model_state_dict(model, sd)
missing_lora = [k for k in res.missing_keys if "lora_" in k]
print("round-1 tensors:", len(sd), "| unexpected:", len(res.unexpected_keys), "| lora weights not loaded:", len(missing_lora))
assert not res.unexpected_keys and not missing_lora, "round-1 LoRA did not load cleanly"
''')

code(r'''
# 4. Score BEFORE round 2 (should match round 1 on the old test; the new test shows the gaps)
import re, random
def predicted_tools(text):
    out = []
    for c in text.split("<tool_call>")[1:]:
        m = re.search(r"<function=([\w-]+)>", c) or re.search(r'"name"\s*:\s*"([\w-]+)"', c)
        if m: out.append(m.group(1))
    return out

def score(rows, n=60, show=3, label=""):
    FastLanguageModel.for_inference(model)
    random.seed(0); sample = random.sample(rows, min(n, len(rows)))
    right = 0
    for i, r in enumerate(sample):
        msgs = r["messages"]
        cut = next(j for j, m in enumerate(msgs) if m["role"] == "assistant" and j > 1 and msgs[j-1]["role"] == "user")
        want = [c["function"]["name"] for c in msgs[cut].get("tool_calls", [])]
        prompt = tok.apply_chat_template(msgs[:cut], tools=r["tools"], tokenize=False, add_generation_prompt=True, enable_thinking=False)
        ids = tok(prompt, return_tensors="pt").to("cuda")
        out = model.generate(**ids, max_new_tokens=160, do_sample=False)
        got = predicted_tools(tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=False))
        right += got == want
        if i < show: print(("OK  " if got == want else "MISS"), msgs[cut-1]["content"][:55], "| want", want, "| got", got)
    print(f"{label}: {right}/{len(sample)} = {100*right/len(sample):.0f}%\n")
    return right / len(sample)

before_new = score(test_new, label="NEW skills before")
before_old = score(test_old, label="Round-1 skills before")
''')

code(r'''
# 5. Round-2 training: 150 steps (~1,200 examples), gentler learning rate since it continues from round 1
from datasets import Dataset
from trl import SFTTrainer, SFTConfig
from unsloth.chat_templates import train_on_responses_only
FastLanguageModel.for_training(model)
dataset = Dataset.from_list([{"text": tok.apply_chat_template(r["messages"], tools=r["tools"], tokenize=False, enable_thinking=False)}
                             for r in train_rows]).shuffle(seed=2)
trainer = SFTTrainer(model=model, tokenizer=tok, train_dataset=dataset, args=SFTConfig(
    dataset_text_field="text", max_length=MAX_LEN, per_device_train_batch_size=2, gradient_accumulation_steps=4,
    max_steps=150, warmup_steps=8, learning_rate=1e-4, logging_steps=10, optim="adamw_8bit", weight_decay=0.001,
    lr_scheduler_type="linear", seed=3407, output_dir="outputs", report_to="none", dataset_num_proc=1))
trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n", response_part="<|im_start|>assistant\n")
stats = trainer.train()
print(f"Training took {stats.metrics['train_runtime']/60:.0f} minutes")
''')

code(r'''
# 6. Score AFTER round 2
after_new = score(test_new, label="NEW skills after")
after_old = score(test_old, label="Round-1 skills after")
print(f"NEW skills: {100*before_new:.0f}% -> {100*after_new:.0f}%   |   Round-1 skills: {100*before_old:.0f}% -> {100*after_old:.0f}%")
''')

code(r'''
# 7. Save the round-2 LoRA (no GGUF here: that ran out of RAM on free Colab; it's converted on the laptop)
model.save_pretrained("jarvis-qwen-4b-lora-r2"); tok.save_pretrained("jarvis-qwen-4b-lora-r2")
!zip -qr jarvis-qwen-4b-lora-r2.zip jarvis-qwen-4b-lora-r2 && ls -la jarvis-qwen-4b-lora-r2.zip
from google.colab import files
files.download("jarvis-qwen-4b-lora-r2.zip")
''')

nb = {"cells": cells, "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4", "provenance": []},
                                   "kernelspec": {"display_name": "Python 3", "name": "python3"},
                                   "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 0}
(HERE / "JARVIS_Qwen_round2.ipynb").write_text(json.dumps(nb, indent=1), encoding="utf-8")
print("wrote JARVIS_Qwen_round2.ipynb")
