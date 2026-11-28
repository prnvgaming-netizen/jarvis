# Shorter training run for the free T4 (fp32 is slow): ~160 steps x 8 examples = ~1,280 examples, about 1.5 hours.
# Runs in the Colab notebook after cells 1-6 (model already has LoRA attached).
from trl import SFTTrainer, SFTConfig
from unsloth.chat_templates import train_on_responses_only

trainer = SFTTrainer(
    model=model, tokenizer=tok, train_dataset=dataset.shuffle(seed=1),
    args=SFTConfig(
        dataset_text_field="text", max_length=MAX_LEN,
        per_device_train_batch_size=2, gradient_accumulation_steps=4,
        max_steps=160, warmup_steps=10, learning_rate=2e-4,
        logging_steps=10, optim="adamw_8bit", weight_decay=0.001, lr_scheduler_type="linear",
        seed=3407, output_dir="outputs", report_to="none", dataset_num_proc=1,
    ),
)
trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n", response_part="<|im_start|>assistant\n")
stats = trainer.train()
print(f"Training took {stats.metrics['train_runtime'] / 60:.0f} minutes")
