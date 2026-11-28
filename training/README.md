# JARVIS's own fine-tuned local brain

JARVIS's offline brain is **Qwen3.5-4B fine-tuned on JARVIS's own tools** (LoRA), run with llama.cpp on the laptop GPU.

## Results (120 held-out requests: phone, PC, TV, reminders, multi-step, follow-ups, chat)

| Model | Right tool | Right tool + arguments | Median time |
| --- | --- | --- | --- |
| **JARVIS Qwen 4B (fine-tuned)** | **98%** | **96%** | **1.1 s** |
| Qwen3.5-4B, untrained | 79% | 69% | 1.0 s |
| Qwen3.5-9B (Ollama, previous local brain) | 76% | 66% | 1.8 s |

The test requests come from the same generator as the training data (different names, songs, apps and phrasings),
so real-world accuracy will be somewhat lower; the gap between the models is the useful signal.

## How it was made
1. `make_dataset.py` builds 3,780 training + 382 test examples from JARVIS's real tool definitions (made-up names,
   no personal data): single and two-step requests, follow-ups that depend on context, retry after a failed tool,
   asking when information is missing, plain chat, Hinglish/Telugu-English and voice-style typos.
2. `make_notebook.py` writes the Colab/Kaggle notebook (Unsloth, 16-bit LoRA r=16 on `unsloth/Qwen3.5-4B`).
   On a free T4 Qwen3.5 must train in float32, so `train_short.py` (160 steps, ~1.7 h) was used: before 82% → after 96%.
3. The LoRA was converted with llama.cpp's `convert_lora_to_gguf.py` (transformers 5.2) and runs as
   `llama-server -m Qwen3.5-4B-Q4_K_M.gguf --lora jarvis-qwen-4b-lora-f16.gguf --jinja -ngl 99` (CUDA build).
4. `bench_final.py` runs the comparison above.

## Files (not in git: large)
```
training/model/jarvis-qwen-4b-lora.zip         trained LoRA (PEFT format)
training/llm/base/Qwen3.5-4B-Q4_K_M.gguf       base model (unsloth/Qwen3.5-4B-GGUF)
training/llm/jarvis-qwen-4b-lora-f16.gguf      LoRA for llama.cpp
training/llm/llamacpp-cuda/                    llama.cpp b12669 CUDA 13 build (+ cudart/cublas from the JARVIS venv)
```
`local.py` uses this model automatically when these files exist (`JARVIS_LOCAL_BACKEND=ollama` forces the old one).
It starts llama-server on first use and gives the model the short tool names it was trained on.

## Known limits
- Text only (no vision projector loaded); the Ollama 9B remains available for screenshots.
- About 36 rarely used tools (journal, missions, mind...) had no training examples.
- Not smarter in general: hard reasoning still goes to Claude.
