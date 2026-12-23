---
title: Transformers from scratch
summary: How a GPT turns text into tokens and tokens into text. A BPE tokenizer, a pre-norm transformer block, next-token loss and perplexity, temperature, top-k and top-p sampling, rotary position embeddings, the KV cache, and what context length costs, built in NumPy, then a small GPT trained in Colab and pretrained models from Hugging Face.
minutes: 90
kind: lesson
colab: notebooks/07-12-transformers-from-scratch.ipynb
---

An online homeware shop gets 4,000 customer messages a quarter, and the support lead wants a language model to draft the replies. Before anyone signs a contract or rents a GPU, somebody has to answer practical questions. How many tokens is a typical ticket, and so what will each reply cost? Why does the model sometimes give a different answer to the same question? Why does a 100,000-token context cost more than a 10,000-token one, and why does a long conversation need so much GPU memory? Every one of those answers comes from how a GPT works inside.

[Sequences and attention](/learn/deep-learning/sequences-and-transformers) built attention. This lesson builds the rest of a GPT around it, in NumPy, so you can see every piece. The running data is the course's `tickets.csv`: synthetic messages to that shop, typos included. The companion notebook then trains a small GPT on the same tickets with PyTorch.

## Tokens: what the model actually reads

A model can't read characters or words directly: it reads integers, each the index of a **token** in a fixed vocabulary. There are three obvious choices of token, and two of them are bad:

- **Characters.** A tiny vocabulary, and nothing is ever unknown, but sequences are long, and attention's cost grows with the square of the length.
- **Words.** Short sequences, but the vocabulary explodes, and every typo, name or new product code is a word the model has never seen.
- **Subwords.** Common words become one token; rare words split into a few familiar pieces. This is what every modern language model uses.

**Byte-pair encoding (BPE)** learns subwords from data with a greedy loop. Start with every word split into characters. Count every pair of neighbouring symbols across the corpus, merge the most frequent pair into a new symbol, and repeat. Each merge adds one token to the vocabulary. Here it is on the first 3,000 tickets, with `_` marking the end of a word:

```python
from collections import Counter

import pandas as pd

texts = pd.read_csv("data/tickets.csv")["text"].str.lower().tolist()
train_texts, test_texts = texts[:3000], texts[3000:]

def word_counts(texts):
    """Each word as a tuple of symbols, ending with '_', and how often it occurs."""
    counts = Counter()
    for text in texts:
        for word in text.split():
            counts[tuple(word) + ("_",)] += 1
    return counts

def pair_counts(words):
    pairs = Counter()
    for symbols, n in words.items():
        for pair in zip(symbols, symbols[1:]):
            pairs[pair] += n
    return pairs

def merge_symbols(symbols, pair):
    out, i = [], 0
    while i < len(symbols):
        if i + 1 < len(symbols) and (symbols[i], symbols[i + 1]) == pair:
            out.append(symbols[i] + symbols[i + 1])
            i += 2
        else:
            out.append(symbols[i])
            i += 1
    return out

words = word_counts(train_texts)
merges = []
for step in range(300):
    pairs = pair_counts(words)
    best = max(pairs, key=pairs.get)
    merged = Counter()
    for symbols, n in words.items():
        merged[tuple(merge_symbols(symbols, best))] += n
    words = merged
    merges.append(best)
    if step < 6:
        print(f"merge {step + 1}: {best[0]!r} + {best[1]!r} -> {best[0] + best[1]!r} ({pairs[best]:,} times)")
print("merges 295-300:", ["".join(p) for p in merges[-6:]])

def encode(text):
    tokens = []
    for word in text.lower().split():
        symbols = list(word) + ["_"]
        for pair in merges:                       # replay the merges in the order they were learned
            symbols = merge_symbols(symbols, pair)
        tokens += symbols
    return tokens

for text in ["Where is my order?", "my refnud hasnt arrived", "The kettle arrived smashed"]:
    print(f"{text!r:30} -> {encode(text)}")
chars = sum(len(t.replace(" ", "")) + len(t.split()) for t in test_texts)
tokens = sum(len(encode(t)) for t in test_texts)
print(f"held-out tickets: {chars:,} characters -> {tokens:,} tokens ({chars / tokens:.2f} characters per token)")
```

The first merges are the commonest endings and letter pairs (`e_`, `th`, `s_`); by merge 300 whole words such as `came_` have their own tokens. Common words encode as one token each, while the typo "refnud" falls back to `ref`, `n`, `u`, `d_`: the model can still read it, just in more pieces. On the held-out tickets, 300 merges already compress the text to 3.00 characters per token.

Production tokenizers work the same way with three differences. They run on **bytes** rather than characters, so any text in any language, emoji included, can be encoded with no unknown tokens. They learn tens or hundreds of thousands of merges from a huge corpus. And they split text on spaces and punctuation with a regular expression first. OpenAI's `tiktoken` library ships the tokenizers of the GPT models; its `o200k_base` vocabulary has 200,019 tokens. It needs to download the vocabulary file, which the browser can't do, so this cell is static:

```python static
import tiktoken

enc = tiktoken.get_encoding("o200k_base")
for text in ["Where is my order?", "my refnud hasnt arrived", "Order #A-10473 for £12.99"]:
    ids = enc.encode(text)
    print(len(ids), [enc.decode([i]) for i in ids])
# 5 ['Where', ' is', ' my', ' order', '?']
# 6 ['my', ' ref', 'nud', ' has', 'nt', ' arrived']
# 11 ['Order', ' #', 'A', '-', '104', '73', ' for', ' £', '12', '.', '99']
```

Notice what that means for a support system. Order numbers, prices and codes cost several tokens each and are split in arbitrary places (`104` + `73`), which is one reason language models are unreliable at arithmetic and at copying long identifiers exactly. Every model has its own tokenizer, so always count tokens with the tokenizer of the model you'll use: the same text can be a noticeably different number of tokens in another model, and you pay per token.

## A transformer block

A GPT is an embedding table, a stack of identical **blocks**, and an output layer. Each block has two parts, both wrapped in a residual connection:

1. **Causal multi-head self-attention**, where each position gathers information from earlier positions.
2. A two-layer **MLP** (usually four times wider than the model, with a GELU activation), applied to each position separately.

Where the layer normalisation goes matters. The original 2017 transformer normalised *after* adding the residual ("post-norm"). GPT-2 and almost every model since normalise *before* each part ("pre-norm"): `x = x + attention(norm(x))`. That leaves the residual path from the input to the output untouched, so gradients flow straight through even in very deep stacks, and training is more stable.

```python
import numpy as np

def layer_norm(x, gain, bias, eps=1e-5):
    mu, var = x.mean(axis=-1, keepdims=True), x.var(axis=-1, keepdims=True)
    return gain * (x - mu) / np.sqrt(var + eps) + bias

def gelu(x):
    return 0.5 * x * (1 + np.tanh(np.sqrt(2 / np.pi) * (x + 0.044715 * x ** 3)))

def softmax(z):
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)

def causal_self_attention(x, p, n_heads):
    T, d = x.shape
    hd = d // n_heads
    q, k, v = np.split(x @ p["W_qkv"], 3, axis=-1)                                 # each (T, d)
    q, k, v = (a.reshape(T, n_heads, hd).transpose(1, 0, 2) for a in (q, k, v))   # (heads, T, hd)
    scores = q @ k.transpose(0, 2, 1) / np.sqrt(hd)
    scores = np.where(np.tril(np.ones((T, T), dtype=bool)), scores, -np.inf)       # no peeking ahead
    out = softmax(scores) @ v
    return out.transpose(1, 0, 2).reshape(T, d) @ p["W_o"]

def block(x, p, n_heads):
    """A pre-norm transformer block: normalise, transform, add back."""
    x = x + causal_self_attention(layer_norm(x, *p["ln1"]), p, n_heads)
    x = x + gelu(layer_norm(x, *p["ln2"]) @ p["W_up"]) @ p["W_down"]
    return x

def init_block(d, rng, s=0.02):
    return {"ln1": (np.ones(d), np.zeros(d)), "ln2": (np.ones(d), np.zeros(d)),
            "W_qkv": rng.normal(0, s, (d, 3 * d)), "W_o": rng.normal(0, s, (d, d)),
            "W_up": rng.normal(0, s, (d, 4 * d)), "W_down": rng.normal(0, s, (4 * d, d))}

rng = np.random.default_rng(0)
d, n_heads, T = 64, 4, 10
p = init_block(d, rng)
x = rng.normal(size=(T, d))
y = block(x, p, n_heads)
n_params = sum(a.size for v in p.values() for a in (v if isinstance(v, tuple) else (v,)))
print("in:", x.shape, "out:", y.shape)
print("parameters in one block:", n_params, "| 12 d² =", 12 * d * d)

x2 = x.copy()
x2[-1] += 1.0                                   # change only the last token
print("earlier positions unchanged:", np.allclose(block(x2, p, n_heads)[:-1], y[:-1]))
```

Two things to take from it. A block's output has the same shape as its input, which is why you can stack as many as you like. And its parameters are almost exactly $12d^2$: $3d^2$ for the query, key and value projections, $d^2$ for the output projection, and $8d^2$ for the MLP. A model's size is roughly $12 \cdot \text{layers} \cdot d^2$ plus the embedding table, which is how people estimate sizes from a configuration file. The last line checks causality: changing the final token changes nothing before it.

Modern open models change some details: RMSNorm (layer norm without the mean subtraction) instead of LayerNorm, a gated MLP called SwiGLU, no bias terms, and rotary position embeddings (below). The structure is the same.

## Next-token loss and perplexity

Training data is just text. At every position the model outputs a score (a **logit**) for every token in the vocabulary, and the loss is the cross-entropy of the token that actually came next: the multi-class log loss from [Training deep networks well](/learn/deep-learning/training-deep-networks), averaged over every position in every sequence. One sequence of length $T$ gives $T - 1$ training examples at once, which is why language models learn so efficiently from raw text.

**Perplexity** is $e^{\text{loss}}$. It reads as "how many tokens the model is choosing between, on average". A model that knows nothing gives every token probability $1/V$, so its loss is $\ln V$ and its perplexity is the vocabulary size $V$. Here is an untrained two-block GPT on random token ids, whose output layer reuses the embedding table (**weight tying**, standard in small models):

```python
import numpy as np

def layer_norm(x, gain, bias, eps=1e-5):
    mu, var = x.mean(axis=-1, keepdims=True), x.var(axis=-1, keepdims=True)
    return gain * (x - mu) / np.sqrt(var + eps) + bias

def softmax(z):
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)

def block(x, p, n_heads=4):
    T, d = x.shape
    hd = d // n_heads
    h = layer_norm(x, *p["ln1"])
    q, k, v = (a.reshape(T, n_heads, hd).transpose(1, 0, 2) for a in np.split(h @ p["W_qkv"], 3, axis=-1))
    scores = np.where(np.tril(np.ones((T, T), dtype=bool)), q @ k.transpose(0, 2, 1) / np.sqrt(hd), -np.inf)
    x = x + (softmax(scores) @ v).transpose(1, 0, 2).reshape(T, d) @ p["W_o"]
    h = layer_norm(x, *p["ln2"]) @ p["W_up"]
    return x + 0.5 * h * (1 + np.tanh(np.sqrt(2 / np.pi) * (h + 0.044715 * h ** 3))) @ p["W_down"]   # GELU

rng = np.random.default_rng(0)
V, d, n_layers = 44, 64, 2
params = {"tok": rng.normal(0, 0.02, (V, d)), "pos": rng.normal(0, 0.02, (128, d)), "ln_f": (np.ones(d), np.zeros(d)),
          "blocks": [{"ln1": (np.ones(d), np.zeros(d)), "ln2": (np.ones(d), np.zeros(d)),
                      "W_qkv": rng.normal(0, 0.02, (d, 3 * d)), "W_o": rng.normal(0, 0.02, (d, d)),
                      "W_up": rng.normal(0, 0.02, (d, 4 * d)), "W_down": rng.normal(0, 0.02, (4 * d, d))}
                     for _ in range(n_layers)]}

def gpt_logits(ids, params):
    x = params["tok"][ids] + params["pos"][: len(ids)]
    for p in params["blocks"]:
        x = block(x, p)
    return layer_norm(x, *params["ln_f"]) @ params["tok"].T      # (T, V): a score for every possible next token

def next_token_loss(ids, params):
    logits = gpt_logits(ids[:-1], params)                        # positions 0..T-2 predict tokens 1..T-1
    log_probs = np.log(softmax(logits))
    return -log_probs[np.arange(len(ids) - 1), ids[1:]].mean()

ids = rng.integers(0, V, size=65)
loss = next_token_loss(ids, params)
print(f"untrained: loss {loss:.3f}, ln V = {np.log(V):.3f}, perplexity {np.exp(loss):.1f} (V = {V})")
```

That's the first thing to check when you train any language model: the loss at step 0 should be about $\ln V$. If it's far above, the initialisation is wrong.

What's a *good* perplexity? Only a comparison can say. The simplest language model counts: after these $n$ characters, how often did each character come next? On the tickets, with characters as tokens:

```python
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

texts = pd.read_csv("data/tickets.csv")["text"].str.lower().tolist()
train, test = "\n".join(texts[:3000]) + "\n", "\n".join(texts[3000:]) + "\n"
V = len(set(train))

def fit(text, n):
    """How often each character follows each context of n - 1 characters."""
    counts = defaultdict(Counter)
    for i in range(n - 1, len(text)):
        counts[text[i - n + 1:i]][text[i]] += 1
    return counts

def mean_loss(counts, text, n, k=0.1):
    """Average next-character cross-entropy in nats, with add-k smoothing for unseen continuations."""
    total = 0.0
    for i in range(n - 1, len(text)):
        c = counts[text[i - n + 1:i]]
        total -= np.log((c[text[i]] + k) / (sum(c.values()) + k * V))
    return total / (len(text) - n + 1)

print(f"{V} distinct characters, so a uniform guess has perplexity {V}")
for n in [1, 2, 3, 4, 5]:
    loss = mean_loss(fit(train, n), test, n)
    print(f"context of {n - 1} characters: held-out loss {loss:.3f}, perplexity {np.exp(loss):5.2f}")
```

Each extra character of context helps a lot, from 21.01 with no context to 2.02 with four characters. But counting can't go much further: with longer contexts, most of them never occurred in training, so there's nothing to count. A transformer *generalises* across contexts instead of memorising them, and can use hundreds of thousands of tokens of context.

Two warnings about perplexity. These tickets were generated from templates, so they're far more predictable than real messages. And perplexities are only comparable with the **same tokenizer**: a character model and a BPE model divide the text into different numbers of pieces, so compare bits per character, or loss on a downstream task, instead.

## Generating text: temperature, top-k and top-p

Generation is a loop: compute the logits for the last position, choose a token, append it, repeat. *How* you choose matters:

- **Greedy**: always take the most likely token. Deterministic, but prone to dull, repetitive text.
- **Temperature** $\tau$: divide the logits by $\tau$ before the softmax. Below 1 sharpens the distribution towards the top choices; above 1 flattens it; as $\tau \to 0$ it becomes greedy.
- **Top-k**: keep only the $k$ highest-scoring tokens.
- **Top-p** (nucleus sampling): keep the smallest set of top tokens whose probabilities add up to at least $p$. When the model is confident that's one or two tokens; when it's unsure, many.

The cell uses a counting model with four characters of context as a stand-in for a trained network. The sampling code is exactly what you'd use with a real model's logits:

```python
from collections import defaultdict

import numpy as np
import pandas as pd

texts = pd.read_csv("data/tickets.csv")["text"].str.lower().tolist()
train = "\n".join(texts[:3000]) + "\n"
vocab = sorted(set(train))
index = {ch: i for i, ch in enumerate(vocab)}
N = 5                                                         # predict from the last 4 characters
counts = defaultdict(lambda: np.zeros(len(vocab)))
for i in range(N - 1, len(train)):
    counts[train[i - N + 1:i]][index[train[i]]] += 1

def next_logits(context):
    c = counts[context[-(N - 1):]] + 1e-3
    return np.log(c / c.sum())                                # one score per token, like a model's output

def filter_logits(logits, temperature=1.0, top_k=None, top_p=None):
    logits = logits / temperature
    if top_k is not None:
        cutoff = np.sort(logits)[-top_k]
        logits = np.where(logits < cutoff, -np.inf, logits)
    if top_p is not None:
        p = np.exp(logits - logits.max())
        p /= p.sum()
        order = np.argsort(-p)
        keep = np.cumsum(p[order]) - p[order] < top_p         # the mass before this token is still below top_p
        mask = np.full(len(p), -np.inf)
        mask[order[keep]] = 0.0
        logits = logits + mask
    return logits

def generate(prompt, rng, n_chars=80, greedy=False, **settings):
    text = prompt
    for _ in range(n_chars):
        logits = next_logits(text)
        if greedy:
            i = int(np.argmax(logits))
        else:
            z = filter_logits(logits, **settings)
            p = np.exp(z - z.max())
            i = rng.choice(len(vocab), p=p / p.sum())
        if vocab[i] == "\n":                                  # end of the message
            break
        text += vocab[i]
    return text

rng = np.random.default_rng(1)
print("greedy:          ", generate("hi, my parcel ", rng, greedy=True))
for t in [0.5, 1.0, 1.5]:
    print(f"temperature {t}:  ", generate("hi, my parcel ", rng, temperature=t))
print("T 1.0, top-p 0.9:", generate("hi, my parcel ", rng, temperature=1.0, top_p=0.9))
print("T 1.5, top-k 3:  ", generate("hi, my parcel ", rng, temperature=1.5, top_k=3))
```

Temperature 1.5 starts sensibly and then falls apart: once one unlikely character is chosen, the model is in a context it has never seen, and every choice after that is near random. Top-p and top-k cut off that long tail of unlikely tokens, which is why they're standard. This is also why a model can answer the same question differently on two runs: unless the temperature is 0, every token is a random draw. For a support assistant that extracts order numbers or classifies tickets, use temperature 0 (or close to it); for drafting varied marketing copy, a higher one. And even at temperature 0, providers don't promise bit-identical outputs, because floating-point sums on GPUs depend on how requests are batched together.

## Where is each token? Positional encodings and RoPE

Attention compares every query with every key, and nothing in that comparison knows which token came first. Shuffle the input and each token's output is the same. Position must be added somehow:

- The original transformer **added** a fixed pattern of sines and cosines to each embedding; GPT-2 added a **learned** vector per position. Both work, but the model only knows absolute positions, and a learned table can't go beyond the longest position it was trained on.
- **Rotary position embeddings (RoPE)**, used by Llama, Mistral, Qwen and most open models today, instead **rotate** each query and key. Split the vector into pairs of numbers and rotate pair $i$ by the angle $m \theta_i$, where $m$ is the token's position and $\theta_i$ gets smaller for later pairs (fast rotations for fine detail, slow ones for long distances).

Because rotating both vectors and then taking a dot product only depends on the *difference* of the angles, the attention score between positions $m$ and $n$ depends only on how far apart they are, $m - n$:

```python
import numpy as np

def rope(x, positions, base=10000.0):
    """Rotate each pair of dimensions (0,1), (2,3), ... by position times that pair's frequency."""
    d = x.shape[-1]
    freqs = base ** (-np.arange(0, d, 2) / d)                    # one frequency per pair, fast to slow
    angles = np.asarray(positions)[:, None] * freqs[None, :]     # (T, d/2)
    cos, sin = np.cos(angles), np.sin(angles)
    x1, x2 = x[..., 0::2], x[..., 1::2]
    out = np.empty_like(x)
    out[..., 0::2] = x1 * cos - x2 * sin
    out[..., 1::2] = x1 * sin + x2 * cos
    return out

rng = np.random.default_rng(0)
q, k = rng.normal(size=(1, 16)), rng.normal(size=(1, 16))
for m, n in [(5, 2), (105, 102), (1005, 1002), (5, 4)]:
    score = (rope(q, [m]) @ rope(k, [n]).T).item()
    print(f"query at {m:4}, key at {n:4} (offset {m - n}): score {score:.4f}")
print("rotation keeps lengths:", np.isclose(np.linalg.norm(rope(q, [37])), np.linalg.norm(q)))
```

The same pair of vectors three tokens apart scores 2.7754 whether they sit at the start of the document or a thousand tokens in. Relative position is what language mostly needs ("the noun two words back"), and it's part of why RoPE models can be stretched to longer contexts than they were trained on, with techniques that rescale the frequencies.

## The KV cache: why generation is fast

Generating 200 tokens naively means running the model 200 times on a growing sequence, recomputing every earlier token's keys and values each time. But with a causal mask, earlier tokens never change: their keys and values are the same at every step. So inference servers keep them in a **KV cache** and, at each step, compute the query, key and value for the **new token only**, append its key and value to the cache, and attend over the cache:

```python
import numpy as np

def softmax(z):
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)

rng = np.random.default_rng(0)
d, n_new = 32, 200
W_q, W_k, W_v = (rng.normal(0, d ** -0.5, (d, d)) for _ in range(3))
tokens = rng.normal(size=(n_new, d))           # stand-ins for 200 generated tokens' embeddings

# Without a cache: every step recomputes keys and values for the whole sequence so far
macs = 0
for t in range(1, n_new + 1):
    x = tokens[:t]
    Q, K, V = x @ W_q, x @ W_k, x @ W_v
    macs += 3 * t * d * d
    out_full = softmax(Q[-1] @ K.T / np.sqrt(d)) @ V       # only the newest position's output is needed
    macs += 2 * t * d
print(f"no cache:   {macs:>12,} multiply-adds")

# With a cache: project only the new token, append its key and value, attend over the cache
K_cache, V_cache, macs = np.empty((0, d)), np.empty((0, d)), 0
for t in range(n_new):
    x = tokens[t]
    q = x @ W_q
    K_cache = np.vstack([K_cache, x @ W_k])
    V_cache = np.vstack([V_cache, x @ W_v])
    macs += 3 * d * d
    out_cached = softmax(q @ K_cache.T / np.sqrt(d)) @ V_cache
    macs += 2 * (t + 1) * d
print(f"with cache: {macs:>12,} multiply-adds")
print("same output for the last token:", np.allclose(out_full, out_cached))
```

Same answer, 33 times less arithmetic for 200 tokens, and the saving grows with length: the work per new token goes from growing with the whole sequence to a fixed amount plus one attention pass over the cache.

That's why LLM serving has two phases. **Prefill** processes the whole prompt in one parallel pass and fills the cache; it determines the *time to first token*. **Decode** then generates one token at a time from the cache. Decoding does little arithmetic per byte of weights it reads, so it's limited by memory bandwidth rather than compute, which is why servers batch many users' requests together.

The cost is memory. Every layer stores a key and a value vector for every token of every conversation:

$$
\text{KV bytes} = 2 \times \text{layers} \times \text{KV heads} \times \text{head size} \times \text{tokens} \times \text{bytes per number}
$$

Take a model shaped like Llama 3.1 8B: 32 layers, head size 128, and **grouped-query attention** with 8 key/value heads shared by its 32 query heads (a 4× memory saving, now standard).

```python
layers, kv_heads, head_dim, bytes_per = 32, 8, 128, 2            # bf16 = 2 bytes per number
per_token = 2 * layers * kv_heads * head_dim * bytes_per
print(f"KV cache per token: {per_token:,} bytes = {per_token / 1024:.0f} KiB")
for tokens in [1_000, 8_192, 131_072]:
    print(f"{tokens:>7,} tokens: {per_token * tokens / 2**30:6.2f} GiB per conversation")
weights = 8.0e9 * bytes_per
print(f"the weights themselves: {weights / 2**30:.1f} GiB")
print(f"without grouped-query attention (32 KV heads): {4 * per_token / 1024:.0f} KiB per token")
```

One conversation at the full 128K context needs 16 GiB of cache, more than the weights' 14.9 GiB. On an 80 GB GPU, that's what limits how many users you can serve at once, and why long contexts cost more per token from API providers.

## What context length costs

The arithmetic per generated token is about $2N$ multiply-adds for a model with $N$ parameters (each weight is used once), plus the attention over the context, about $2 \times \text{layers} \times \text{context} \times d$:

```python
N, layers, d = 8.0e9, 32, 4096
for context in [1_000, 8_000, 32_000, 128_000]:
    attention = 2 * layers * context * d
    print(f"context {context:>7,}: attention is {attention / (2 * N + attention):5.1%} of the work per token")
```

At a few thousand tokens the weights dominate and context is nearly free in compute; at 128,000 tokens attention is two-thirds of the work, on top of the memory. So in practice: put only what the model needs into the prompt (retrieve the three relevant policy pages, not the whole manual, as [Modern NLP: embeddings, search and RAG](/learn/deep-learning/embeddings-search-and-rag) does), keep the fixed part of long prompts identical between calls so providers' prompt caching can reuse it, and count tokens before you estimate a bill. API providers price input and output tokens separately, with output usually dearer, because each output token is a sequential decode step.

## Training a small GPT

The notebook puts these pieces into PyTorch: token and position embeddings, four pre-norm blocks of width 128 with four heads, a tied output layer, about 813,000 parameters. It trains on random 128-character windows of the training tickets, with AdamW, a warm-up then cosine learning-rate schedule, and gradient clipping ([Training faster and bigger](/learn/deep-learning/training-faster-and-bigger) explains the speed tricks you'd add for a bigger model).

```python static
class Block(nn.Module):
    def __init__(self, d_model, n_heads, dropout):
        super().__init__()
        self.ln1, self.ln2 = nn.LayerNorm(d_model), nn.LayerNorm(d_model)
        self.attn = CausalSelfAttention(d_model, n_heads, dropout)   # uses F.scaled_dot_product_attention(..., is_causal=True)
        self.mlp = nn.Sequential(nn.Linear(d_model, 4 * d_model), nn.GELU(), nn.Linear(4 * d_model, d_model),
                                 nn.Dropout(dropout))

    def forward(self, x):
        x = x + self.attn(self.ln1(x))
        x = x + self.mlp(self.ln2(x))
        return x
```

We ran the notebook's training on a laptop CPU (the full 3,000 steps took 14 minutes; a Colab GPU is much faster). The held-out loss at step 0 was 3.784, exactly $\ln 44$, as the untrained model above predicts. By step 1,000 the held-out perplexity was 1.48, and it finished at 1.43, against 1.97 for the best counting model with five characters of context. After step 1,500 the held-out loss stopped improving while the training loss kept falling: on 206,000 characters of templated text, the model has learned most of what there is to learn. Its samples, all from the prompt "hi, my parcel ":

| Setting | Sample |
| --- | --- |
| greedy | hi, my parcel still hasn't arrived thanks |
| temperature 0.7 | hi, my parcel still hasn't arrived need an answer now thank you |
| temperature 1.5, top-p 0.9 | hi, my parcel still hasn't arrived cheers |

Fluent and on topic, because the training data is narrow and repetitive. Your numbers will differ slightly on a GPU. Try the notebook's suggestions: a shorter context, fewer layers, a narrower model, one change at a time.

## Using pretrained transformers

Nobody trains a large transformer for a small project. Two families of pretrained model matter:

- **Encoders** (BERT and its descendants): full attention in both directions, pretrained by filling in masked words. They turn text into vectors, so they're used for classification, search and extraction, and they're small and cheap to run.
- **Decoders** (GPT-style): causal attention, pretrained on next-token prediction, then tuned to follow instructions. They generate text, and the large ones can do many tasks from a prompt alone.

The notebook's second part uses the [Hugging Face](https://huggingface.co/models) `transformers` library for an encoder: first a DistilBERT model someone else fine-tuned for sentiment, used as is on the course's product reviews, then a general DistilBERT fine-tuned on those reviews' own labels:

```python static
from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding,
                          Trainer, TrainingArguments)

checkpoint = "distilbert/distilbert-base-uncased"
tokenizer = AutoTokenizer.from_pretrained(checkpoint)
data = data.map(lambda batch: tokenizer(batch["review"], truncation=True), batched=True)
model = AutoModelForSequenceClassification.from_pretrained(checkpoint, num_labels=2)

args = TrainingArguments(output_dir="reviews-model", num_train_epochs=3, per_device_train_batch_size=16,
                         learning_rate=2e-5, eval_strategy="epoch", save_strategy="no", report_to="none")
trainer = Trainer(model=model, args=args, train_dataset=data["train"], eval_dataset=data["test"],
                  processing_class=tokenizer, data_collator=DataCollatorWithPadding(tokenizer),
                  compute_metrics=compute_metrics)
trainer.train()
```

Fine-tuning uses a small learning rate ($2 \times 10^{-5}$) for the same reason as in [Convolutional networks and transfer learning](/learn/deep-learning/convolutional-networks): adjust the pretrained knowledge, don't overwrite it. To adapt a *decoder* to your own task, read [Fine-tuning with LoRA](/learn/deep-learning/fine-tuning-with-lora); to build applications on top of one through an API, Phase 9 starts with [LLM apps: structured output and tools](/learn/llm-engineering/llm-apps-structured-output-and-tools).

## Common mistakes

- **Estimating cost in words.** Bills, context limits and rate limits are in tokens of *that model's* tokenizer. Count them.
- **Comparing perplexities across tokenizers**, or quoting a perplexity without a baseline.
- **An off-by-one in the targets.** The target for position $t$ is token $t + 1$. If inputs and targets are the same sequence, the loss drops to nearly zero and the model learns nothing useful.
- **Forgetting the causal mask** in training. The model "predicts" the next token by looking at it, training loss collapses, and generation is garbage.
- **Expecting identical outputs at temperature 1**, or using a high temperature for extraction tasks that need one right answer.
- **Sizing a GPU by the weights alone.** The KV cache for long conversations and big batches can need as much memory again.

## At work

You'll rarely write a transformer from scratch, but you'll constantly use what's in this lesson. Teams estimate tokens per request and requests per day before choosing a model; they set temperature per task; they choose a context budget and retrieve to fit it; and when they self-host, they size GPUs from the weights *and* the KV cache, using serving engines that manage the cache for many users at once (Phase 9's [Serving LLMs and models](/learn/llm-engineering/serving-llms-and-models)). Reviewers ask: which tokenizer did you count with, what's the baseline, what temperature and why, and what happens to latency and memory at the longest context you allow?

## Practice

:::exercise tf-bpe-merge One BPE merge
Write two functions for the BPE training loop. `words` is a dict mapping a tuple of symbols (strings) to a count.

- `most_frequent_pair(words)`: count every pair of neighbouring symbols, weighted by the word's count, and return the most frequent pair as a tuple. Break ties by choosing the pair that sorts first (`min` of the tied pairs). Return `None` if no word has two symbols.
- `merge_pair(words, pair)`: return a new dict in which every occurrence of `pair` (scanning left to right, without overlapping) is replaced by the joined symbol. If two words become identical after merging, add their counts.

@@starter
def most_frequent_pair(words):
    return None

def merge_pair(words, pair):
    return dict(words)

@@solution
from collections import Counter

def most_frequent_pair(words):
    counts = Counter()
    for symbols, n in words.items():
        for pair in zip(symbols, symbols[1:]):
            counts[pair] += n
    if not counts:
        return None
    best = max(counts.values())
    return min(pair for pair, c in counts.items() if c == best)

def merge_pair(words, pair):
    merged = {}
    for symbols, n in words.items():
        out, i = [], 0
        while i < len(symbols):
            if i + 1 < len(symbols) and (symbols[i], symbols[i + 1]) == pair:
                out.append(symbols[i] + symbols[i + 1])
                i += 2
            else:
                out.append(symbols[i])
                i += 1
        key = tuple(out)
        merged[key] = merged.get(key, 0) + n
    return merged

@@tests
def test_pair_counts_are_weighted():
    """A pair in a frequent word beats a pair that appears in more distinct words"""
    words = {("l", "o", "w", "_"): 5, ("l", "a", "_"): 1, ("l", "e", "_"): 1}
    assert most_frequent_pair(words) in {("l", "o"), ("o", "w"), ("w", "_")}
    assert most_frequent_pair(words) == ("l", "o")

def test_ties_and_empty():
    """Ties go to the pair that sorts first; single symbols have no pairs"""
    assert most_frequent_pair({("b", "c"): 2, ("a", "b"): 2}) == ("a", "b")
    assert most_frequent_pair({("a",): 3}) is None

def test_merge_no_overlap():
    """'a a a' with the pair (a, a) becomes 'aa a', scanning left to right"""
    assert merge_pair({("a", "a", "a"): 2}, ("a", "a")) == {("aa", "a"): 2}

def test_merge_combines_counts():
    """Two words that become the same add their counts, and other words are untouched"""
    words = {("a", "b", "c"): 3, ("ab", "c"): 2, ("x", "y"): 1}
    assert merge_pair(words, ("a", "b")) == {("ab", "c"): 5, ("x", "y"): 1}

def test_does_not_change_input():
    """The original dict is left as it was"""
    words = {("t", "h", "e"): 4}
    merge_pair(words, ("t", "h"))
    assert words == {("t", "h", "e"): 4}

@@hint
For `merge_pair`, walk through each word's symbols with an index `i`. If `symbols[i]` and `symbols[i + 1]` form the pair, append the joined symbol and jump `i` by 2; otherwise append `symbols[i]` and move on by 1.
:::

:::exercise tf-top-p Top-p filtering
Write `top_p_filter(logits, p)` for a 1-D NumPy array of logits. Sort the tokens by probability (softmax of the logits), largest first, and keep the smallest set of top tokens whose probabilities add up to **at least** `p`; set every other logit to `-np.inf`. Return a new array (don't change the input). The most likely token is always kept, and `p >= 1` keeps everything.

@@starter
import numpy as np

def top_p_filter(logits, p):
    return logits

@@solution
import numpy as np

def top_p_filter(logits, p):
    logits = np.asarray(logits, dtype=float)
    probs = np.exp(logits - logits.max())
    probs /= probs.sum()
    order = np.argsort(-probs, kind="stable")
    mass_before = np.cumsum(probs[order]) - probs[order]
    keep = order[mass_before < p]
    out = np.full_like(logits, -np.inf)
    out[keep] = logits[keep]
    return out

@@tests
import numpy as np

logits = np.log(np.array([0.05, 0.5, 0.15, 0.3]))

def test_keeps_smallest_nucleus():
    """p = 0.7: 0.5 + 0.3 reaches it, so two tokens survive"""
    out = top_p_filter(logits, 0.7)
    assert np.isinf(out).tolist() == [True, False, True, False]
    assert np.allclose(out[[1, 3]], logits[[1, 3]])

def test_just_over_the_boundary():
    """p = 0.81 needs a third token"""
    assert np.isinf(top_p_filter(logits, 0.81)).tolist() == [True, False, False, False]

def test_extremes():
    """A tiny p keeps only the top token; p = 1 keeps everything"""
    assert np.isinf(top_p_filter(logits, 0.01)).tolist() == [True, False, True, True]
    assert not np.isinf(top_p_filter(logits, 1.0)).any()

def test_input_unchanged_and_scale_free():
    """The input is not modified, and shifting all logits changes nothing"""
    copy = logits.copy()
    a = top_p_filter(logits, 0.7)
    assert np.array_equal(logits, copy)
    assert np.isinf(top_p_filter(logits + 100, 0.7)).tolist() == np.isinf(a).tolist()

@@hint
After sorting, `np.cumsum(sorted_probs) - sorted_probs` is the probability mass *before* each token. Keep a token while that is still below `p`.
:::

:::exercise tf-kv-step Cached attention equals full attention
Write `attend_step(q, k_new, v_new, K_cache, V_cache)` for one decoding step of single-head attention. `q`, `k_new` and `v_new` are 1-D arrays of length `d` for the new token; `K_cache` and `V_cache` have shape `(t, d)` (possibly `t = 0`). Append the new key and value to the caches, compute `softmax(K @ q / sqrt(d)) @ V` over the updated caches, and return `(output, K_cache, V_cache)`. The tests check that running it token by token gives exactly the rows of full causal attention.

@@starter
import numpy as np

def attend_step(q, k_new, v_new, K_cache, V_cache):
    return v_new, K_cache, V_cache

@@solution
import numpy as np

def attend_step(q, k_new, v_new, K_cache, V_cache):
    K = np.vstack([K_cache, k_new[None, :]])
    V = np.vstack([V_cache, v_new[None, :]])
    scores = K @ q / np.sqrt(len(q))
    w = np.exp(scores - scores.max())
    return (w / w.sum()) @ V, K, V

@@tests
import numpy as np

def causal_attention(Q, K, V):
    T, d = Q.shape
    s = Q @ K.T / np.sqrt(d)
    s = np.where(np.tril(np.ones((T, T), dtype=bool)), s, -np.inf)
    w = np.exp(s - s.max(axis=1, keepdims=True))
    return (w / w.sum(axis=1, keepdims=True)) @ V

def test_first_token_returns_its_value():
    """With an empty cache, the only key gets all the weight"""
    d = 4
    out, K, V = attend_step(np.ones(d), np.arange(4.0), np.array([1.0, 2, 3, 4]), np.empty((0, d)), np.empty((0, d)))
    assert np.allclose(out, [1, 2, 3, 4]) and K.shape == (1, 4) and V.shape == (1, 4)

def test_matches_full_causal_attention():
    """Step by step equals full causal attention, row by row"""
    rng = np.random.default_rng(0)
    T, d = 7, 8
    Q, K_all, V_all = rng.normal(size=(T, d)), rng.normal(size=(T, d)), rng.normal(size=(T, d))
    full = causal_attention(Q, K_all, V_all)
    K, V = np.empty((0, d)), np.empty((0, d))
    for t in range(T):
        out, K, V = attend_step(Q[t], K_all[t], V_all[t], K, V)
        assert np.allclose(out, full[t]), f"step {t} differs"
    assert K.shape == (T, d)

def test_scaling():
    """Scores are divided by sqrt(d)"""
    q, k = np.array([2.0, 0.0, 0.0, 0.0]), np.array([1.0, 0.0, 0.0, 0.0])
    K0, V0 = np.zeros((1, 4)), np.array([[0.0, 0, 0, 0]])
    out, _, _ = attend_step(q, k, np.array([1.0, 0, 0, 0]), K0, V0)
    w = np.exp(1.0) / (np.exp(1.0) + 1)          # scores 2/2 = 1 and 0
    assert np.isclose(out[0], w)
:::

:::exercise tf-kv-memory Sizing a GPU for a chat service
A company wants to self-host an open model for its customer chat. Write:

- `kv_cache_bytes(layers, kv_heads, head_dim, tokens, bytes_per_value=2)`: the KV cache for one conversation of `tokens` tokens, using the formula in the lesson.
- `max_conversations(gpu_bytes, weight_bytes, layers, kv_heads, head_dim, tokens, bytes_per_value=2, reserve=0.1)`: how many conversations of `tokens` tokens fit at once. First set aside `reserve` (a fraction) of the GPU's memory for activations and overheads, then the weights; return how many whole caches fit in what's left, or 0 if nothing is left.

@@starter
def kv_cache_bytes(layers, kv_heads, head_dim, tokens, bytes_per_value=2):
    return 0

def max_conversations(gpu_bytes, weight_bytes, layers, kv_heads, head_dim, tokens, bytes_per_value=2, reserve=0.1):
    return 0

@@solution
def kv_cache_bytes(layers, kv_heads, head_dim, tokens, bytes_per_value=2):
    return 2 * layers * kv_heads * head_dim * tokens * bytes_per_value

def max_conversations(gpu_bytes, weight_bytes, layers, kv_heads, head_dim, tokens, bytes_per_value=2, reserve=0.1):
    free = gpu_bytes * (1 - reserve) - weight_bytes
    per = kv_cache_bytes(layers, kv_heads, head_dim, tokens, bytes_per_value)
    if free <= 0 or per <= 0:
        return 0
    return int(free // per)

@@tests
def test_llama_like():
    """32 layers, 8 KV heads of size 128, bf16: 128 KiB per token, 1 GiB at 8,192 tokens"""
    assert kv_cache_bytes(32, 8, 128, 1) == 131_072
    assert kv_cache_bytes(32, 8, 128, 8192) == 2 ** 30
    assert kv_cache_bytes(32, 8, 128, 8192, bytes_per_value=1) == 2 ** 29

def test_conversations_on_80gb():
    """80 GB GPU, 16 GB of weights, 8K-token chats: 52 fit after a 10% reserve, 44 after 20%"""
    gpu, weights = 80e9, 16e9
    assert max_conversations(gpu, weights, 32, 8, 128, 8192) == 52
    assert max_conversations(gpu, weights, 32, 8, 128, 8192, reserve=0.2) == 44

def test_full_attention_heads_cost_four_times():
    """Without grouped-query attention (32 KV heads), far fewer chats fit"""
    assert max_conversations(80e9, 16e9, 32, 32, 128, 8192) == 13

def test_does_not_fit():
    """Weights larger than the usable memory leave room for nothing"""
    assert max_conversations(24e9, 23e9, 32, 8, 128, 8192) == 0
:::

:::quiz tf-quiz Quick check
? A colleague estimates an LLM bill from the word count of last month's tickets. What's wrong with that?
- [x] Billing is per token of that model's tokenizer, and codes, numbers, typos and other languages take more tokens per word
- [ ] Nothing: one word is always one token
- [ ] Bills depend only on the number of requests
> Count with the model's own tokenizer on a sample of real traffic.

? Your new character-level model reports a perplexity of 3.1, and a published BPE model reports 18 on similar text. Which is better?
- [ ] The character model, because 3.1 is lower
- [ ] The BPE model, because larger vocabularies are always better
- [x] You can't tell: perplexities are only comparable with the same tokenizer
> Compare per character (or bits per byte), or on a downstream task.

? A ticket-routing step asks a model to output one of eight category names. Which sampling setting suits it?
- [x] Temperature 0 (or near it), because there's one right answer and variety is a bug
- [ ] Temperature 1.5 with top-p 0.9, to explore options
- [ ] Top-k 50, which is always best
> High temperature is for tasks where variety is useful, such as drafting alternatives.

? Why does a KV cache make generation faster?
- [ ] It stores the final answers to common prompts
- [x] Earlier tokens' keys and values never change under a causal mask, so each step only computes them for the new token
- [ ] It compresses the model's weights
> Prefill fills the cache once; each decode step reuses it.

? You serve a model on one GPU. At 4K-token conversations you handle 40 users at once; product wants 32K-token conversations. Roughly what happens?
- [x] Each conversation's KV cache is about 8 times bigger, so you can serve far fewer at once (about 5) unless you add memory or shrink the cache
- [ ] Nothing changes: the weights are the same size
- [ ] Throughput doubles because longer prompts batch better
> KV memory grows linearly with context; attention compute grows too.
:::

## What's next

You now know what's inside a GPT. [Fine-tuning with LoRA](/learn/deep-learning/fine-tuning-with-lora) adapts a pretrained one to your own task on a single GPU, by training a tiny fraction of its weights.
