# %% [markdown]
# # Transformers from scratch: a small GPT
#
# Companion notebook for the **Transformers from scratch** lesson in Phase 7 of the PyPath course.
#
# 1. Train a small GPT, character by character, on 3,000 customer-support messages to an online shop.
# 2. Measure it with loss and perplexity against simple counting baselines, and generate text with
#    temperature, top-k and top-p sampling.
# 3. Use pretrained transformers from Hugging Face: a ready-made sentiment model, then fine-tuning one.
#
# Choose *Runtime → Change runtime type → T4 GPU* first. Part 1 trains in a few minutes on a GPU; on a
# CPU, lower `STEPS` to 500 to keep it under ten minutes.
#
# Exercises are marked **Exercise**, each with a check cell that prints ✓ when you're right. Solutions
# are at the bottom.

# %%
import math
import time
from collections import Counter, defaultdict

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from torch import nn

DATA_URL = "https://raw.githubusercontent.com/itschu/python-course-beginner-to-advanced/main/public/data/"
device = "cuda" if torch.cuda.is_available() else "cpu"
torch.manual_seed(0)
print("PyTorch", torch.__version__, "| device:", device)


def check(name, condition):
    try:
        ok = bool(condition())
    except Exception as error:
        ok, name = False, f"{name} ({type(error).__name__})"
    print(("✓ " if ok else "✗ ") + name)

# %% [markdown]
# ## Part 1: the data and a tokenizer
#
# The course's `tickets.csv` holds 4,000 synthetic messages from customers. We train on the first
# 3,000 and keep the last 1,000 to measure the model on text it never saw. Each ticket ends with a
# newline, which the model learns as "end of message".
#
# The tokenizer is the simplest possible: one token per character. The lesson builds a BPE tokenizer,
# which would make sequences about three times shorter; characters keep this notebook short and make
# every mistake the model makes easy to read.

# %%
texts = pd.read_csv(DATA_URL + "tickets.csv")["text"].str.lower().tolist()
train_text = "\n".join(texts[:3000]) + "\n"
test_text = "\n".join(texts[3000:]) + "\n"

chars = sorted(set(train_text))
stoi = {ch: i for i, ch in enumerate(chars)}
UNKNOWN = stoi[" "]                         # a character never seen in training becomes a space


def encode(text):
    return [stoi.get(ch, UNKNOWN) for ch in text]


def decode(ids):
    return "".join(chars[i] for i in ids)


train_ids = torch.tensor(encode(train_text))
test_ids = torch.tensor(encode(test_text))
VOCAB = len(chars)
print(f"vocabulary: {VOCAB} characters | training tokens: {len(train_ids):,} | held-out tokens: {len(test_ids):,}")
print(decode(train_ids[:120].tolist()))

# %% [markdown]
# ### Baselines first
#
# Before training anything, count. A model that predicts each character from the previous few, by
# counting how often each continuation followed in training, gives a perplexity to beat. (Perplexity
# is `exp(average loss)`: roughly, how many characters the model is choosing between.)

# %%
def ngram_loss(train, test, n, k=0.1):
    counts = defaultdict(Counter)
    for i in range(n - 1, len(train)):
        counts[train[i - n + 1:i]][train[i]] += 1
    total = 0.0
    for i in range(n - 1, len(test)):
        c = counts[test[i - n + 1:i]]
        total -= math.log((c[test[i]] + k) / (sum(c.values()) + k * VOCAB))
    return total / (len(test) - n + 1)


baselines = {f"{n - 1}-character context": ngram_loss(train_text, test_text, n) for n in (2, 4, 6)}
for name, loss in baselines.items():
    print(f"{name:>22}: loss {loss:.3f}, perplexity {math.exp(loss):.2f}")

# %% [markdown]
# ## The model
#
# A GPT is a stack of identical **pre-norm** blocks: each normalises its input, applies causal
# self-attention or an MLP, and adds the result back (the residual connection). PyTorch's
# `F.scaled_dot_product_attention` computes softmax(QKᵀ/√d)V with the causal mask, using a fast fused
# kernel where one exists.
#
# Two details from real GPTs: positions are learned embeddings added to the token embeddings, and the
# output layer **shares its weights** with the token embedding ("weight tying"), which saves
# parameters and usually helps small models.

# %%
class CausalSelfAttention(nn.Module):
    def __init__(self, d_model, n_heads, dropout):
        super().__init__()
        self.n_heads = n_heads
        self.qkv = nn.Linear(d_model, 3 * d_model, bias=False)
        self.proj = nn.Linear(d_model, d_model, bias=False)
        self.dropout = dropout

    def forward(self, x):
        B, T, C = x.shape
        q, k, v = self.qkv(x).split(C, dim=2)
        q, k, v = (t.view(B, T, self.n_heads, C // self.n_heads).transpose(1, 2) for t in (q, k, v))   # (B, heads, T, hd)
        out = F.scaled_dot_product_attention(q, k, v, is_causal=True,
                                             dropout_p=self.dropout if self.training else 0.0)
        return self.proj(out.transpose(1, 2).reshape(B, T, C))


class Block(nn.Module):
    def __init__(self, d_model, n_heads, dropout):
        super().__init__()
        self.ln1, self.ln2 = nn.LayerNorm(d_model), nn.LayerNorm(d_model)
        self.attn = CausalSelfAttention(d_model, n_heads, dropout)
        self.mlp = nn.Sequential(nn.Linear(d_model, 4 * d_model), nn.GELU(), nn.Linear(4 * d_model, d_model),
                                 nn.Dropout(dropout))

    def forward(self, x):
        x = x + self.attn(self.ln1(x))          # pre-norm: normalise, transform, add back
        x = x + self.mlp(self.ln2(x))
        return x


class GPT(nn.Module):
    def __init__(self, vocab, context, d_model=128, n_heads=4, n_layers=4, dropout=0.1):
        super().__init__()
        self.context = context
        self.tok = nn.Embedding(vocab, d_model)
        self.pos = nn.Embedding(context, d_model)
        self.drop = nn.Dropout(dropout)
        self.blocks = nn.Sequential(*[Block(d_model, n_heads, dropout) for _ in range(n_layers)])
        self.ln_f = nn.LayerNorm(d_model)
        self.head = nn.Linear(d_model, vocab, bias=False)
        self.head.weight = self.tok.weight         # weight tying
        self.apply(self._init)

    @staticmethod
    def _init(module):
        if isinstance(module, (nn.Linear, nn.Embedding)):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)
        if isinstance(module, nn.Linear) and module.bias is not None:
            nn.init.zeros_(module.bias)

    def forward(self, idx, targets=None):
        T = idx.shape[1]
        x = self.drop(self.tok(idx) + self.pos(torch.arange(T, device=idx.device)))
        logits = self.head(self.ln_f(self.blocks(x)))
        if targets is None:
            return logits, None
        loss = F.cross_entropy(logits.view(-1, logits.shape[-1]), targets.view(-1))
        return logits, loss


CONTEXT, BATCH, STEPS, LR, WARMUP = 128, 64, 3000, 1e-3, 200
model = GPT(VOCAB, CONTEXT).to(device)
print(f"parameters: {sum(p.numel() for p in model.parameters()):,}")

# %% [markdown]
# ### Training
#
# Each batch is 64 random windows of 128 characters; the target is the same window shifted one
# character left, so every position learns to predict the next character. The loop uses AdamW
# (weight decay on the weight matrices only), a warm-up then cosine decay of the learning rate, and
# gradient clipping, all standard for transformers.

# %%
def get_batch(ids, batch_size):
    starts = torch.randint(len(ids) - CONTEXT - 1, (batch_size,))
    x = torch.stack([ids[s:s + CONTEXT] for s in starts])
    y = torch.stack([ids[s + 1:s + CONTEXT + 1] for s in starts])
    return x.to(device), y.to(device)


@torch.no_grad()
def held_out_loss(model, ids, n_windows=200):
    """Average loss over fixed, non-overlapping windows of the held-out text."""
    model.eval()
    starts = torch.arange(0, len(ids) - CONTEXT - 1, CONTEXT)[:n_windows]
    x = torch.stack([ids[s:s + CONTEXT] for s in starts]).to(device)
    y = torch.stack([ids[s + 1:s + CONTEXT + 1] for s in starts]).to(device)
    losses = [model(x[i:i + 50], y[i:i + 50])[1].item() for i in range(0, len(x), 50)]
    model.train()
    return float(np.mean(losses))


decay = [p for n, p in model.named_parameters() if p.dim() >= 2]
no_decay = [p for n, p in model.named_parameters() if p.dim() < 2]
optimizer = torch.optim.AdamW([{"params": decay, "weight_decay": 0.1}, {"params": no_decay, "weight_decay": 0.0}],
                              lr=LR, betas=(0.9, 0.95))


def lr_at(step):
    if step < WARMUP:
        return (step + 1) / WARMUP
    progress = (step - WARMUP) / max(1, STEPS - WARMUP)
    return 0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * progress))      # cosine down to 10% of the peak


scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_at)
start = time.perf_counter()
model.train()
for step in range(STEPS):
    x, y = get_batch(train_ids, BATCH)
    _, loss = model(x, y)
    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    optimizer.step()
    scheduler.step()
    if step % 500 == 0 or step == STEPS - 1:
        held_out = held_out_loss(model, test_ids)
        print(f"step {step:5d}: training loss {loss.item():.3f}, held-out loss {held_out:.3f}, "
              f"perplexity {math.exp(held_out):.2f} ({time.perf_counter() - start:.0f}s)")

final = held_out_loss(model, test_ids)
print(f"\nGPT held-out perplexity: {math.exp(final):.2f}")
for name, loss in baselines.items():
    print(f"{name:>22} counting model: {math.exp(loss):.2f}")

# %% [markdown]
# Compare the perplexities. The counting models only see a few characters back; the GPT sees 128.
# These tickets were generated from templates, so they're far more predictable than real customer
# messages: don't expect numbers like these on real text.
#
# **Exercise 1.** Write `perplexity(mean_loss)`, the perplexity for a mean next-token loss in nats,
# and `uniform_loss(vocab_size)`, the loss of a model that gives every token the same probability.

# %%
def perplexity(mean_loss):
    ...  # YOUR CODE HERE


def uniform_loss(vocab_size):
    ...  # YOUR CODE HERE

# %%
check("Exercise 1", lambda: abs(perplexity(uniform_loss(VOCAB)) - VOCAB) < 1e-9
      and abs(perplexity(0.0) - 1.0) < 1e-12 and abs(uniform_loss(2) - math.log(2)) < 1e-12)

# %% [markdown]
# ## Generating text
#
# Generation is a loop: run the model, take the scores (logits) for the last position, turn them into
# a choice, append it, repeat. **Temperature** divides the logits (below 1 sharpens the
# distribution, above 1 flattens it); **top-k** keeps only the k most likely tokens; **top-p** keeps
# the smallest set whose probabilities add up to at least p.
#
# This loop reruns the model on the whole context for every new character. Real inference servers
# keep a **KV cache** instead, as the lesson shows, so each step only processes the newest token.

# %%
def filter_logits(logits, temperature=1.0, top_k=None, top_p=None):
    logits = logits / temperature
    if top_k is not None:
        kth = torch.topk(logits, top_k).values[..., -1, None]
        logits = logits.masked_fill(logits < kth, float("-inf"))
    if top_p is not None:
        logits = top_p_filter(logits, top_p)
    return logits


@torch.no_grad()
def generate(model, prompt, max_new=200, temperature=1.0, top_k=None, top_p=None, greedy=False):
    model.eval()
    idx = torch.tensor([encode(prompt)], device=device)
    for _ in range(max_new):
        logits = model(idx[:, -CONTEXT:])[0][:, -1, :]
        if greedy:
            nxt = logits.argmax(dim=-1, keepdim=True)
        else:
            probs = torch.softmax(filter_logits(logits, temperature, top_k, top_p), dim=-1)
            nxt = torch.multinomial(probs, 1)
        if chars[nxt.item()] == "\n":
            break
        idx = torch.cat([idx, nxt], dim=1)
    return decode(idx[0].tolist())

# %% [markdown]
# **Exercise 2.** Write `top_p_filter(logits, p)` for a tensor of logits of shape `(batch, vocab)`.
# Keep the smallest set of the most likely tokens whose probabilities add up to at least `p`, and set
# every other logit to `-inf`. The most likely token must always survive.
#
# Hint: sort the probabilities in descending order, take the cumulative sum, and keep a token if the
# probability mass *before* it is still below `p`.

# %%
def top_p_filter(logits, p):
    ...  # YOUR CODE HERE

# %%
_logits = torch.log(torch.tensor([[0.5, 0.3, 0.15, 0.05]]))
check("Exercise 2", lambda: torch.isinf(top_p_filter(_logits.clone(), 0.75)).tolist() == [[False, False, True, True]]
      and torch.isinf(top_p_filter(_logits.clone(), 0.79)).tolist() == [[False, False, True, True]]
      and torch.isinf(top_p_filter(_logits.clone(), 0.81)).tolist() == [[False, False, False, True]]
      and torch.isinf(top_p_filter(_logits.clone(), 0.01)).tolist() == [[False, True, True, True]])

# %%
torch.manual_seed(1)
prompt = "hi, my parcel "
print("greedy:           ", generate(model, prompt, greedy=True))
for t in (0.7, 1.0, 1.5):
    print(f"temperature {t}:   ", generate(model, prompt, temperature=t))
print("T 1.5 with top-p 0.9:", generate(model, prompt, temperature=1.5, top_p=0.9))   # needs Exercise 2

# %% [markdown]
# Read the samples. Greedy decoding tends to repeat itself; high temperatures drift into nonsense once
# one unlikely character is chosen; top-p cuts off the long tail of unlikely characters, which keeps
# high-temperature samples readable. These are the same three settings every LLM API exposes.
#
# **Try it:** set `CONTEXT = 32` and retrain. How much worse is the held-out perplexity? Then try
# `n_layers=2` or `d_model=64`. Change one thing at a time.

# %% [markdown]
# ## Part 2: pretrained transformers with Hugging Face
#
# Nobody trains a large transformer for a small project. You start from a **pretrained** model on the
# [Hugging Face Hub](https://huggingface.co/models). The `transformers` library is preinstalled in
# Colab. This part uses the course's 400 product reviews.
#
# ### Use a model someone else fine-tuned
#
# This DistilBERT model (an encoder, like BERT) was fine-tuned on movie-review sentiment. Try it,
# untouched, on product reviews.

# %%
from transformers import pipeline

reviews = pd.read_csv(DATA_URL + "reviews.csv")
classifier = pipeline("sentiment-analysis", model="distilbert/distilbert-base-uncased-finetuned-sst-2-english",
                      device=0 if device == "cuda" else -1)
print(classifier(["This keyboard is fantastic.", "It broke after two days."]))

predictions = classifier(reviews["review"].tolist(), batch_size=32)
predicted = ["positive" if p["label"] == "POSITIVE" else "negative" for p in predictions]
print(f"accuracy on 400 product reviews, no training: {np.mean(np.array(predicted) == reviews['sentiment']):.3f}")

# %% [markdown]
# ### Fine-tuning on your own labels
#
# When no ready-made model fits, fine-tune a general pretrained model on your own labelled data. The
# `Trainer` class runs the training loop for you.

# %%
# Colab includes transformers; this makes sure the training extras are installed too.
import importlib.util
import subprocess
import sys

if importlib.util.find_spec("accelerate") is None or importlib.util.find_spec("datasets") is None:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "accelerate", "datasets"], check=True)

# %%
from datasets import Dataset as HFDataset
from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding,
                          Trainer, TrainingArguments)

checkpoint = "distilbert/distilbert-base-uncased"
tokenizer = AutoTokenizer.from_pretrained(checkpoint)
print(tokenizer("Overall this keyboard is great")["input_ids"])     # text -> token ids (WordPiece)

data = HFDataset.from_pandas(reviews.assign(label=(reviews["sentiment"] == "positive").astype(int))[["review", "label"]])
data = data.train_test_split(test_size=0.25, seed=0)
data = data.map(lambda batch: tokenizer(batch["review"], truncation=True), batched=True)

classifier_model = AutoModelForSequenceClassification.from_pretrained(checkpoint, num_labels=2)


def compute_metrics(eval_pred):
    logits, labels = eval_pred
    return {"accuracy": float((logits.argmax(axis=-1) == labels).mean())}


args = TrainingArguments(
    output_dir="reviews-model",
    num_train_epochs=3,
    per_device_train_batch_size=16,
    learning_rate=2e-5,
    eval_strategy="epoch",
    save_strategy="no",
    logging_steps=10,
    report_to="none",
)
trainer = Trainer(model=classifier_model, args=args, train_dataset=data["train"], eval_dataset=data["test"],
                  processing_class=tokenizer, data_collator=DataCollatorWithPadding(tokenizer),
                  compute_metrics=compute_metrics)
trainer.train()
print(trainer.evaluate())

# %% [markdown]
# These synthetic reviews are easy (in Phase 5, TF-IDF with logistic regression already scored above
# 95%), so every approach does well. On real, messy text, fine-tuned transformers usually beat
# bag-of-words models clearly. To fine-tune a *generative* model on your own data, see the
# **Fine-tuning with LoRA** lesson and its notebook.
#
# ## Solutions

# %%
def perplexity(mean_loss):
    return math.exp(mean_loss)


def uniform_loss(vocab_size):
    return math.log(vocab_size)


def top_p_filter(logits, p):
    probs = torch.softmax(logits, dim=-1)
    sorted_probs, order = torch.sort(probs, dim=-1, descending=True)
    mass_before = torch.cumsum(sorted_probs, dim=-1) - sorted_probs
    remove_sorted = mass_before >= p                  # the first token always has 0 mass before it
    remove = torch.zeros_like(remove_sorted).scatter(-1, order, remove_sorted)
    return logits.masked_fill(remove, float("-inf"))


check("Exercise 1", lambda: abs(perplexity(uniform_loss(VOCAB)) - VOCAB) < 1e-9
      and abs(perplexity(0.0) - 1.0) < 1e-12 and abs(uniform_loss(2) - math.log(2)) < 1e-12)
check("Exercise 2", lambda: torch.isinf(top_p_filter(_logits.clone(), 0.75)).tolist() == [[False, False, True, True]]
      and torch.isinf(top_p_filter(_logits.clone(), 0.79)).tolist() == [[False, False, True, True]]
      and torch.isinf(top_p_filter(_logits.clone(), 0.81)).tolist() == [[False, False, False, True]]
      and torch.isinf(top_p_filter(_logits.clone(), 0.01)).tolist() == [[False, True, True, True]])
