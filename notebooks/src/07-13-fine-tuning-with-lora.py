# %% [markdown]
# # Fine-tuning with LoRA: a ticket-triage model
#
# Companion notebook for the **Fine-tuning with LoRA** lesson in Phase 7 of the PyPath course.
#
# The task: read a customer's message to an online homeware shop and reply with JSON giving its topic
# (one of eight) and whether it's urgent. You will:
#
# 1. Measure a small open chat model, prompted with instructions only (the baseline).
# 2. Build a chat-formatted training set with the prompt tokens masked out of the loss.
# 3. Fine-tune it with LoRA, training about 2% of its weights.
# 4. Compare it with the base model on later tickets, then save the adapter and merge it.
#
# **The model:** [SmolLM2-360M-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct) from
# Hugging Face, 362 million parameters, released under the **Apache 2.0** licence, which allows commercial
# use. Check the licence of any model before you build on it; they differ a lot.
#
# Choose *Runtime → Change runtime type → T4 GPU* first. The whole notebook takes roughly 15 minutes on a T4.
# Exercises have check cells that print ✓; solutions are at the bottom.

# %%
# Colab includes torch and transformers; peft (Hugging Face's adapter library) may need installing.
import importlib.util
import subprocess
import sys

if importlib.util.find_spec("peft") is None:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "peft"], check=True)

# %%
import json
import math
import os
import time

import numpy as np
import pandas as pd
import torch
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

DATA_URL = "https://raw.githubusercontent.com/itschu/python-course-beginner-to-advanced/main/public/data/"
MODEL_ID = "HuggingFaceTB/SmolLM2-360M-Instruct"
device = "cuda" if torch.cuda.is_available() else "cpu"
# bf16 needs an Ampere-or-newer GPU (compute capability 8+); a T4 is 7.5, so it trains in float32
use_bf16 = device == "cuda" and torch.cuda.get_device_capability()[0] >= 8
DTYPE = torch.bfloat16 if use_bf16 else torch.float32
torch.manual_seed(0)
print("device:", device, "| dtype:", DTYPE)


def check(name, condition):
    try:
        ok = bool(condition())
    except Exception as error:
        ok, name = False, f"{name} ({type(error).__name__})"
    print(("✓ " if ok else "✗ ") + name)

# %% [markdown]
# ## The data
#
# `tickets.csv` has 4,000 synthetic messages from September to November 2024, each labelled with a topic and
# an urgency flag by a support agent (about 4% of topics are mislabelled, as in real life). We split **by
# time**: train on September and October, test on November, because that's how the model would be used.

# %%
tickets = pd.read_csv(DATA_URL + "tickets.csv", parse_dates=["created_at"])
CATEGORIES = sorted(tickets["category"].unique())
train_df = tickets[tickets["created_at"] < "2024-11-01"].reset_index(drop=True)
test_df = tickets[tickets["created_at"] >= "2024-11-01"].sample(300, random_state=0).reset_index(drop=True)
print(f"train {len(train_df):,} tickets, test {len(test_df)} (a sample of November, to keep evaluation quick)")
print(train_df["category"].value_counts(normalize=True).round(3).to_string())

SYSTEM = (
    "You triage customer messages for an online homeware shop. Reply with JSON only, in the form "
    '{"category": "<one of the categories>", "urgent": true or false}. Categories: ' + ", ".join(CATEGORIES) + ". "
    "A message is urgent if the customer is upset, has a deadline, or reports a safety problem."
)


def messages(text, answer=None):
    chat = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]
    if answer is not None:
        chat.append({"role": "assistant", "content": answer})
    return chat


def target(row):
    return json.dumps({"category": row["category"], "urgent": bool(row["urgent"])})


print(target(train_df.iloc[0]))

# %% [markdown]
# ## Chat templates
#
# A chat model was trained on conversations written in one exact format, with special tokens marking who is
# speaking. Fine-tuning data **must** use the same format, so always build it with the tokenizer's own
# `apply_chat_template` rather than by hand. SmolLM2 uses the "ChatML" format:

# %%
tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
example = train_df.iloc[0]
print(tokenizer.apply_chat_template(messages(example["text"], target(example)), tokenize=False))

# %% [markdown]
# ## Loss masking
#
# The model should learn to write the *answer*, not to predict the system prompt and the customer's message.
# So each example has `labels` equal to its token ids, except that every prompt position is set to **-100**,
# the value PyTorch's cross-entropy ignores. The answer ends with the end-of-turn token, so the model also
# learns when to stop.
#
# **Exercise 1.** Write `build_example(prompt_ids, full_ids, max_len)`. `full_ids` is the whole conversation
# and starts with `prompt_ids`. Return `(input_ids, labels)`: `input_ids` is `full_ids`, and `labels` is a copy
# with the prompt positions replaced by -100. If the example is longer than `max_len`, cut tokens from the
# **start** of the prompt (keep the end, where the answer is), and raise `ValueError` if even the answer
# alone doesn't fit.

# %%
def build_example(prompt_ids, full_ids, max_len):
    ...  # YOUR CODE HERE

# %%
def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


check("Exercise 1", lambda: build_example([1, 2, 3], [1, 2, 3, 7, 8], 10) == ([1, 2, 3, 7, 8], [-100, -100, -100, 7, 8])
      and build_example([1, 2, 3], [1, 2, 3, 7, 8], 4) == ([2, 3, 7, 8], [-100, -100, 7, 8])
      and _raises(lambda: build_example([1, 2, 3], [1, 2, 3, 7, 8, 9], 2)))

# %% [markdown]
# The next cell tokenises every training ticket with your `build_example`, so it needs Exercise 1.

# %%
def tokenize(row, max_len=256):
    prompt = tokenizer.apply_chat_template(messages(row["text"]), tokenize=False, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(messages(row["text"], target(row)), tokenize=False)
    prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    full_ids = tokenizer(full, add_special_tokens=False)["input_ids"]
    assert full_ids[:len(prompt_ids)] == prompt_ids, "the prompt must tokenise the same on its own"
    return build_example(prompt_ids, full_ids, max_len)


train_examples = [tokenize(row) for _, row in train_df.iterrows()]
lengths = [len(ids) for ids, _ in train_examples]
answer_share = np.mean([sum(l != -100 for l in labels) / len(labels) for _, labels in train_examples])
print(f"{len(train_examples):,} examples, {min(lengths)}-{max(lengths)} tokens; "
      f"only {answer_share:.0%} of tokens are in the answer, and only those are trained on")

# %% [markdown]
# ## The baseline: the base model with instructions only
#
# Always measure what you'd get without fine-tuning. The `evaluate` function generates greedily (temperature
# 0: there's one right answer), parses the JSON, and scores it. Batched generation needs the padding on the
# **left**, so every prompt ends right where generation starts.

# %%
def load_model():
    return AutoModelForCausalLM.from_pretrained(MODEL_ID, dtype=DTYPE).to(device)


@torch.no_grad()
def predict(model, texts, batch_size=16, max_new_tokens=32):
    model.eval()
    tokenizer.padding_side = "left"
    outputs = []
    for i in range(0, len(texts), batch_size):
        prompts = [tokenizer.apply_chat_template(messages(t), tokenize=False, add_generation_prompt=True)
                   for t in texts[i:i + batch_size]]
        batch = tokenizer(prompts, return_tensors="pt", padding=True, add_special_tokens=False).to(device)
        generated = model.generate(**batch, max_new_tokens=max_new_tokens, do_sample=False,
                                   pad_token_id=tokenizer.pad_token_id)
        outputs += tokenizer.batch_decode(generated[:, batch["input_ids"].shape[1]:], skip_special_tokens=True)
    return outputs


def evaluate(model, df):
    start = time.perf_counter()
    raw = predict(model, df["text"].tolist())
    parsed = [parse_triage(r) for r in raw]
    valid = np.array([p is not None for p in parsed])
    category = np.array([p is not None and p["category"] == c for p, c in zip(parsed, df["category"])])
    urgent_pred = np.array([p is not None and p["urgent"] for p in parsed])
    urgent_true = df["urgent"].to_numpy().astype(bool)
    return {
        "valid JSON": valid.mean(),
        "category accuracy": category.mean(),
        "urgent recall": urgent_pred[urgent_true].mean(),
        "urgent precision": urgent_pred[urgent_pred].mean() if urgent_pred.any() else float("nan"),
        "seconds": time.perf_counter() - start,
    }, raw

# %% [markdown]
# **Exercise 2.** Models don't always return clean JSON. Write `parse_triage(text)`: find the first `{` and the
# last `}` in `text`, parse what's between them (inclusive) with `json.loads`, and return a dict with keys
# `"category"` and `"urgent"`, but only if the category is one of `CATEGORIES` and `urgent` is a real boolean.
# Return `None` for anything else, including text that isn't valid JSON. `evaluate` uses it, so the
# baseline below needs this exercise.

# %%
def parse_triage(text):
    ...  # YOUR CODE HERE

# %%
check("Exercise 2", lambda: parse_triage('{"category": "wrong_item", "urgent": false}') == {"category": "wrong_item", "urgent": False}
      and parse_triage('Sure! {"category": "refund_status", "urgent": true} Hope that helps')["urgent"] is True
      and parse_triage('{"category": "refunds", "urgent": true}') is None
      and parse_triage('{"category": "wrong_item", "urgent": "no"}') is None
      and parse_triage("I think it's about a refund") is None)

# %%
base = load_model()
print(f"base model parameters: {sum(p.numel() for p in base.parameters()):,}")
base_scores, base_raw = evaluate(base, test_df)
print({k: round(float(v), 3) for k, v in base_scores.items()})
for text, out in list(zip(test_df["text"], base_raw))[:3]:
    print(f"\n{text[:80]!r}\n  -> {out!r}")

# %% [markdown]
# Read the raw outputs, not just the scores: a 360M-parameter model following instructions alone usually
# struggles to stick to the eight exact category names. That's the gap fine-tuning is good at closing.
#
# ## LoRA
#
# LoRA freezes every original weight matrix $W$ and learns a low-rank update beside it:
# $W x + \frac{\alpha}{r} B A x$, where $A$ is $r \times d_{in}$ and $B$ is $d_{out} \times r$. $B$ starts
# at zero, so the adapted model starts out identical to the base model. Here, rank 16 on every linear layer
# of the attention and MLP blocks:

# %%
lora_config = LoraConfig(
    r=16,
    lora_alpha=32,               # the update is scaled by alpha / r = 2
    lora_dropout=0.05,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    task_type="CAUSAL_LM",
)
model = get_peft_model(base, lora_config)
model.print_trainable_parameters()

# %% [markdown]
# ### Training
#
# A plain PyTorch loop, as in the training-loops lesson. Each batch is padded on the right to its longest
# example; padding positions get label -100 and attention mask 0. The learning rate (2e-4) is much higher than
# for full fine-tuning, which is normal for LoRA: only the small adapter matrices move.

# %%
def collate(batch):
    width = max(len(ids) for ids, _ in batch)
    input_ids = torch.full((len(batch), width), tokenizer.pad_token_id)
    labels = torch.full((len(batch), width), -100)
    attention = torch.zeros((len(batch), width), dtype=torch.long)
    for i, (ids, lab) in enumerate(batch):
        input_ids[i, :len(ids)] = torch.tensor(ids)
        labels[i, :len(lab)] = torch.tensor(lab)
        attention[i, :len(ids)] = 1
    return {"input_ids": input_ids.to(device), "labels": labels.to(device), "attention_mask": attention.to(device)}


EPOCHS, BATCH, LR = 1, 16, 2e-4
optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR, weight_decay=0.0)
steps = EPOCHS * math.ceil(len(train_examples) / BATCH)
scheduler = torch.optim.lr_scheduler.OneCycleLR(optimizer, max_lr=LR, total_steps=steps, pct_start=0.1)
rng = np.random.default_rng(0)
model.train()
start, step = time.perf_counter(), 0
for epoch in range(EPOCHS):
    order = rng.permutation(len(train_examples))
    for i in range(0, len(order), BATCH):
        batch = collate([train_examples[j] for j in order[i:i + BATCH]])
        loss = model(**batch).loss                    # transformers shifts the labels and ignores -100
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        scheduler.step()
        if step % 20 == 0:
            print(f"step {step:4d}/{steps}: loss {loss.item():.3f} ({time.perf_counter() - start:.0f}s)")
        step += 1

# %% [markdown]
# ## Evaluate against the base model
#
# Same November tickets, same scoring. A fine-tuned model must beat the base model on the task *and* not
# break anything you rely on: here, valid JSON for every message.

# %%
tuned_scores, tuned_raw = evaluate(model, test_df)
print(pd.DataFrame({"base, prompted": base_scores, "LoRA fine-tuned": tuned_scores}).round(3))

# %% [markdown]
# Look at what the tuned model still gets wrong. Some "errors" will be tickets the agents mislabelled, or
# vague one-liners ("any update?") that no model could place. That tells you where better labels would help
# more than more training.

# %%
tuned_parsed = [parse_triage(r) for r in tuned_raw]
wrong = [(t, c, p) for t, c, p in zip(test_df["text"], test_df["category"], tuned_parsed)
         if p is None or p["category"] != c]
print(f"{len(wrong)} wrong of {len(test_df)}")
for text, label, pred in wrong[:8]:
    print(f"- {text[:70]!r}\n    label {label}, predicted {pred and pred['category']}")

# %% [markdown]
# ## Save the adapter, then merge it
#
# The adapter is tiny compared with the model, so you can keep one base model and swap adapters per task or
# per customer. For the simplest serving, **merge** it: add $\frac{\alpha}{r} BA$ into each $W$ once, and the
# result is an ordinary model with no extra work per token. The outputs should not change: in float32 the
# difference is rounding error (around a millionth). In bf16, each merged weight is rounded to bf16 once, so
# expect differences of the size of bf16's precision, with the same top token almost everywhere.

# %%
model.save_pretrained("ticket-triage-lora")
size = sum(os.path.getsize(os.path.join("ticket-triage-lora", f)) for f in os.listdir("ticket-triage-lora"))
print(f"adapter on disk: {size / 1e6:.1f} MB (the full model in float32 is about "
      f"{sum(p.numel() for p in base.parameters()) * 4 / 1e9:.1f} GB)")

check_batch = collate(train_examples[:4])
model.eval()
with torch.no_grad():
    before = model(input_ids=check_batch["input_ids"], attention_mask=check_batch["attention_mask"]).logits
merged = model.merge_and_unload()
with torch.no_grad():
    after = merged(input_ids=check_batch["input_ids"], attention_mask=check_batch["attention_mask"]).logits
difference = (before - after).abs().max().item()
same_top = (before.argmax(-1) == after.argmax(-1)).float().mean().item()
print(f"largest logit difference after merging: {difference:.2g}; same top token at {same_top:.1%} of positions")

# %% [markdown]
# To use the saved adapter later: load the base model, then `PeftModel.from_pretrained(base, "ticket-triage-lora")`.
#
# ## Optional: QLoRA
#
# QLoRA loads the frozen base model in 4-bit NF4 and trains LoRA adapters on top, cutting the base weights'
# memory by about four times compared with 16-bit. It needs the `bitsandbytes` library and a CUDA GPU. For a
# 360M model there's no need; for a 7B model on a free T4 it's the difference between fitting and not.
# Set `RUN_QLORA = True` to try it.

# %%
RUN_QLORA = False
if RUN_QLORA:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "bitsandbytes"], check=True)
    from peft import prepare_model_for_kbit_training
    from transformers import BitsAndBytesConfig

    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                               bnb_4bit_compute_dtype=torch.float16)
    q_base = AutoModelForCausalLM.from_pretrained(MODEL_ID, quantization_config=quant, device_map={"": 0})
    print(f"4-bit base model in memory: {q_base.get_memory_footprint() / 1e6:.0f} MB")
    q_model = get_peft_model(prepare_model_for_kbit_training(q_base), lora_config)
    q_model.print_trainable_parameters()
    # Train q_model with the same loop as above. To merge, reload the base model in 16-bit and merge the
    # saved adapter into that: merging into 4-bit weights loses precision.

# %% [markdown]
# ## Solutions

# %%
def build_example(prompt_ids, full_ids, max_len):
    n_answer = len(full_ids) - len(prompt_ids)
    if n_answer > max_len:
        raise ValueError("the answer alone is longer than max_len")
    labels = [-100] * len(prompt_ids) + list(full_ids[len(prompt_ids):])
    input_ids = list(full_ids)
    cut = max(0, len(input_ids) - max_len)
    return input_ids[cut:], labels[cut:]


def parse_triage(text):
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or data.get("category") not in CATEGORIES or not isinstance(data.get("urgent"), bool):
        return None
    return {"category": data["category"], "urgent": data["urgent"]}


check("Exercise 1", lambda: build_example([1, 2, 3], [1, 2, 3, 7, 8], 10) == ([1, 2, 3, 7, 8], [-100, -100, -100, 7, 8])
      and build_example([1, 2, 3], [1, 2, 3, 7, 8], 4) == ([2, 3, 7, 8], [-100, -100, 7, 8])
      and _raises(lambda: build_example([1, 2, 3], [1, 2, 3, 7, 8, 9], 2)))
check("Exercise 2", lambda: parse_triage('{"category": "wrong_item", "urgent": false}') == {"category": "wrong_item", "urgent": False}
      and parse_triage('Sure! {"category": "refund_status", "urgent": true} Hope that helps')["urgent"] is True
      and parse_triage('{"category": "refunds", "urgent": true}') is None
      and parse_triage('{"category": "wrong_item", "urgent": "no"}') is None
      and parse_triage("I think it's about a refund") is None)
