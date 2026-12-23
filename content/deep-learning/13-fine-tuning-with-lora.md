---
title: Fine-tuning with LoRA
summary: When to prompt, retrieve or fine-tune a language model; building a chat-formatted dataset with the prompt masked out of the loss; the LoRA maths with a NumPy LoRA layer; QLoRA; evaluating against the base model; merging adapters; and the licences that decide what you're allowed to ship. Then a real LoRA fine-tune of a small open model in Colab.
minutes: 90
kind: lesson
colab: notebooks/07-13-fine-tuning-with-lora.ipynb
---

The homeware shop from [Transformers from scratch](/learn/deep-learning/transformers-from-scratch) gets about 1,300 customer messages a month. Each one has to be routed to the right team (refunds, deliveries, damaged goods and five others) and flagged if it's urgent. A large model behind an API can do it from a prompt, but at the shop's volume the bill adds up, every message leaves the company, and the answers sometimes come back as "This looks like a refund question!" instead of the category name the routing system needs.

A small open model, fine-tuned on the 2,710 tickets the agents have already labelled, can run on the shop's own hardware and answer in the exact format every time. Fine-tuning *all* of a model's weights needs several times the model's size in GPU memory, though. **LoRA** trains a tiny add-on instead: about 2% of the parameters, on a single free GPU. This lesson builds it from the maths up, and the notebook fine-tunes [SmolLM2-360M-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct) on the shop's tickets.

## Prompt, retrieve, or fine-tune?

Fine-tuning is the most expensive of the three ways to make a model do what you want, so it should be the last you reach for:

| Approach | Changes | Good for | Not good for |
| --- | --- | --- | --- |
| **Prompting** (instructions and a few examples) | Nothing; you write text | Trying an idea today; tasks a capable model already does | High volume where every token costs; strict formats from small models |
| **Retrieval** ([Modern NLP: embeddings, search and RAG](/learn/deep-learning/embeddings-search-and-rag)) | What the model sees per request | Facts that change: policies, prices, stock, documents | Teaching a new behaviour or style |
| **Fine-tuning** | The model's weights | A consistent format or style, narrow tasks at volume, making a small cheap model do one job well | Adding facts (they go stale and the model mixes them up); anything you have under a few hundred good examples for |

The usual path at work: prototype with prompting on a strong model and build an evaluation set while you do; add retrieval if the model needs your documents; fine-tune only when evaluation shows prompting can't reach the quality, cost or latency you need. And a rule worth remembering: **fine-tuning teaches form, retrieval supplies facts**. A model fine-tuned on last year's refund policy will confidently quote last year's refund policy.

## The dataset: examples in the model's own chat format

A fine-tuning example for a chat model is a conversation: a system message with the instructions, the user's message, and the assistant reply you want. Here are the shop's tickets turned into that shape, split **by time**: train on September and October, test on November, because that's how the model will be used.

```python
import json

import pandas as pd

tickets = pd.read_csv("data/tickets.csv", parse_dates=["created_at"])
train = tickets[tickets["created_at"] < "2024-11-01"]
test = tickets[tickets["created_at"] >= "2024-11-01"]
categories = sorted(tickets["category"].unique())
system = ("You triage customer messages for an online homeware shop. Reply with JSON only: "
          '{"category": "<category>", "urgent": true or false}. Categories: ' + ", ".join(categories) + ".")

def to_example(row):
    answer = json.dumps({"category": row["category"], "urgent": bool(row["urgent"])})
    return {"messages": [{"role": "system", "content": system},
                         {"role": "user", "content": row["text"]},
                         {"role": "assistant", "content": answer}]}

records = [to_example(row) for _, row in train.iterrows()]
print(f"{len(records):,} training conversations, {len(test):,} test tickets")
print(json.dumps(records[0], indent=1)[:600])

normalise = lambda s: s.str.lower().str.strip()
overlap = test[normalise(test["text"]).isin(set(normalise(train["text"])))]
print(f"\n{len(overlap)} November tickets have exactly the same text as a training ticket, for example:")
print(overlap["text"].head(4).to_string())
print("\nshare of each category in training:")
print(train["category"].value_counts(normalize=True).round(3).to_string())
```

Things to check before training on any dataset like this:

- **Duplicates across the split.** 61 November messages are word-for-word copies of training messages: short, generic ones like "I want to cancel my order". A model gets them right by memory, which flatters its score. Report results with and without them, or remove them from the test set.
- **Label quality.** Agents mislabel about 4% of these tickets. The model will learn their mistakes too, and on the test set some of its "errors" will be correct answers. A few hundred carefully relabelled examples are often worth more than thousands of noisy ones.
- **Balance.** "Where is my order" is a third of the data. If the rare categories matter, check per-category accuracy, not just the overall figure.
- **Personal data.** Real tickets contain names, addresses and order numbers. Under UK GDPR you need a lawful basis to use them for training, and a model can repeat training text word for word. Remove what the task doesn't need before training.

Each model family writes conversations with its own special tokens. SmolLM2 uses a format called ChatML:

```python
def chatml(messages, add_generation_prompt=False):
    """A ChatML-style template, the format SmolLM2 and several other model families use."""
    text = "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages)
    return text + ("<|im_start|>assistant\n" if add_generation_prompt else "")

conversation = [{"role": "system", "content": "You triage tickets."},
                {"role": "user", "content": "Where is my order?"},
                {"role": "assistant", "content": '{"category": "where_is_my_order", "urgent": false}'}]
print(chatml(conversation))
print(repr(chatml(conversation[:2], add_generation_prompt=True)))
```

That's for understanding only. In real code, always use the tokenizer's `apply_chat_template`, which reads the exact template the model was trained with (the notebook prints SmolLM2's, which matches). Train with one format and serve with another, and quality drops in ways that are hard to diagnose.

## Loss masking: train on the answer only

The model already reads the system prompt and the ticket as context. What it should *learn* is the answer. So each training example gets a `labels` list equal to its token ids, except at the prompt positions, which are set to **-100**: PyTorch's `cross_entropy` ignores that value (its `ignore_index`), and Hugging Face models pass it straight through. The answer ends with the end-of-turn token, so the model also learns when to stop.

It matters more than it sounds. With SmolLM2's tokenizer, the training examples are 138 to 203 tokens long, and on average only 12% of those tokens are the answer: the system prompt alone is most of each example. Without masking, nearly all the gradient would go into predicting the same system prompt over and over.

```python
import numpy as np

rng = np.random.default_rng(0)
n_prompt, n_answer = 150, 20
token_losses = np.concatenate([rng.gamma(2.0, 0.05, n_prompt),    # a prompt the model has seen 2,700 times: easy
                               rng.gamma(2.0, 1.0, n_answer)])     # the part we care about: hard at first
labels_mask = np.r_[np.zeros(n_prompt, bool), np.ones(n_answer, bool)]

print(f"answer positions: {n_answer} of {n_prompt + n_answer} ({n_answer / (n_prompt + n_answer):.0%})")
print(f"loss averaged over every token:   {token_losses.mean():.3f}")
print(f"loss averaged over answer tokens: {token_losses[labels_mask].mean():.3f}")
```

The made-up per-token losses above show the effect on the number you'd watch: the unmasked loss is small and flat because it's dominated by easy prompt tokens, which hides whether the answer is improving. For multi-turn conversations, the same idea applies per turn: train on every assistant turn and mask everything else (the third exercise).

## LoRA: a low-rank update beside a frozen weight

Full fine-tuning updates every weight matrix $W$ in the model. LoRA (Hu and others, *LoRA: Low-Rank Adaptation of Large Language Models*, 2021) freezes $W$ and learns the **change** as a product of two thin matrices:

$$
h = xW + \frac{\alpha}{r}\, x A B, \qquad A \in \mathbb{R}^{d_{in} \times r}, \quad B \in \mathbb{R}^{r \times d_{out}}
$$

- $r$, the **rank**, is small: 8, 16 or 64, against $d_{in}$ and $d_{out}$ in the thousands. The update $AB$ has $r(d_{in} + d_{out})$ parameters instead of $d_{in} d_{out}$.
- $B$ starts at **zero**, so at step 0 the adapted model is exactly the base model, and training starts from what it already knows. $A$ starts random.
- $\alpha / r$ scales the update. Keeping $\alpha$ proportional to $r$ (commonly $\alpha = 2r$) means changing the rank doesn't change the effective learning rate much.

The LoRA authors found that the weight changes from fine-tuning have a low "intrinsic rank", so a small $r$ loses little. Here is a LoRA layer in NumPy, trained by gradient descent to match a task that needs a rank-2 change to a frozen 64×64 weight matrix:

```python
import numpy as np

class LoRALinear:
    """y = x W + (alpha / r) x A B, with W frozen and only A and B trained."""
    def __init__(self, W, r, alpha, rng):
        self.W = W                                                   # (d_in, d_out), never updated
        self.A = rng.normal(0, 1 / np.sqrt(W.shape[0]), (W.shape[0], r))
        self.B = np.zeros((r, W.shape[1]))                           # zero: starts as the base model
        self.scale = alpha / r

    def forward(self, x):
        self.x, self.h = x, x @ self.A
        return x @ self.W + self.scale * self.h @ self.B

    def backward(self, dy):
        """Gradients for A and B only. W gets none, so it needs no gradient memory or optimiser state."""
        dB = self.scale * self.h.T @ dy
        dA = self.scale * self.x.T @ (dy @ self.B.T)
        return dA, dB

    def merged(self):
        return self.W + self.scale * self.A @ self.B

rng = np.random.default_rng(0)
d_in, d_out, n = 64, 64, 512
W = rng.normal(0, 1 / np.sqrt(d_in), (d_in, d_out))                 # the "pretrained" weights
delta = rng.normal(size=(d_in, 2)) @ rng.normal(size=(2, d_out)) * 0.1   # the task needs a rank-2 change
X = rng.normal(size=(n, d_in))
Y = X @ (W + delta)

print("rank | trainable | full W | loss before -> after")
for r in [1, 2, 8]:
    layer = LoRALinear(W.copy(), r, alpha=2 * r, rng=np.random.default_rng(1))
    before = np.mean((layer.forward(X) - Y) ** 2)
    for step in range(2000):
        err = layer.forward(X) - Y
        dA, dB = layer.backward(2 * err / err.size)
        layer.A -= 0.5 * dA
        layer.B -= 0.5 * dB
    after = np.mean((layer.forward(X) - Y) ** 2)
    print(f"{r:4} | {layer.A.size + layer.B.size:9} | {W.size:6} | {before:.4f} -> {after:.2e}")
    print("     merged weights give the same outputs:", np.allclose(X @ layer.merged(), layer.forward(X)),
          "| W unchanged:", np.array_equal(layer.W, W))
```

Rank 1 can't represent a rank-2 change and gets stuck with a third of the original error; rank 2 fits it exactly with 256 trainable numbers instead of 4,096; rank 8 does no better, because there's nothing more to learn. Real tasks don't come with a known rank, which is why $r$ is a hyperparameter you choose on validation data. And the last line shows **merging**: $W + \frac{\alpha}{r}AB$ is an ordinary weight matrix that gives identical outputs, so a merged model costs nothing extra to run.

### Where the savings come from

In a transformer, LoRA is usually applied to the attention projections and often the MLP's too. For SmolLM2-360M (32 layers, width 960, 15 query heads and 5 key/value heads of size 64, MLP width 2,560):

```python
layers, d, kv, mlp = 32, 960, 5 * 64, 2560
shapes = {"q_proj": (d, d), "k_proj": (d, kv), "v_proj": (d, kv), "o_proj": (d, d),
          "gate_proj": (d, mlp), "up_proj": (d, mlp), "down_proj": (mlp, d)}
base_params = 361_821_120                          # counted from the model's configuration

for r, targets in [(16, list(shapes)), (8, ["q_proj", "v_proj"])]:
    lora = layers * sum(r * (shapes[m][0] + shapes[m][1]) for m in targets)
    print(f"r={r:2}, {len(targets)} matrices per layer: {lora:,} trainable "
          f"({lora / (base_params + lora):.2%} of all parameters)")

for name, bytes_per_param in [("full fine-tune, AdamW, mixed precision", 16), ("LoRA, frozen bf16 base", 2),
                              ("QLoRA, frozen 4-bit base", 0.5)]:
    print(f"{name:<40} 7B model: {7e9 * bytes_per_param / 1e9:6.1f} GB before activations")
```

Those counts match what `peft` reports in the notebook (8,683,520 trainable, 2.34%). The memory lines are the reason LoRA exists. Full fine-tuning with AdamW stores, for every parameter, the weight, its gradient, a full-precision master copy and Adam's two running averages: about 16 bytes, so 112 GB for a 7-billion-parameter model before any activations. With LoRA the base model needs only its weights (2 bytes each in bf16), and the gradients and optimiser state exist only for the adapter's few million parameters. [Training faster and bigger](/learn/deep-learning/training-faster-and-bigger) works through this arithmetic in detail.

### QLoRA

**QLoRA** (Dettmers and others, 2023) goes further: store the frozen base weights in **4 bits**, using a data type called NF4 designed for normally distributed weights, and dequantise them on the fly, layer by layer, to multiply in 16-bit. The LoRA adapters stay in 16-bit and are the only thing trained. A 7B model's weights shrink from about 14 GB to under 4 GB, so it fits a free 16 GB T4 with room for activations. The costs: training is slower (dequantising every step), and quality is usually close to 16-bit LoRA but should be checked, not assumed. In code it's a quantisation config passed when loading the model (the notebook has it as an optional cell; it needs the `bitsandbytes` library and an NVIDIA GPU):

```python static
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, BitsAndBytesConfig

quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                           bnb_4bit_compute_dtype=torch.bfloat16)
base = AutoModelForCausalLM.from_pretrained(model_id, quantization_config=quant, device_map={"": 0})
model = get_peft_model(prepare_model_for_kbit_training(base),
                       LoraConfig(r=16, lora_alpha=32, target_modules="all-linear", task_type="CAUSAL_LM"))
```

## Fine-tuning in practice with `peft`

Hugging Face's `peft` library wraps a `transformers` model and inserts the adapters for you. The notebook's core, checked against `peft` 0.22 and `transformers` 5.27:

```python static
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL_ID = "HuggingFaceTB/SmolLM2-360M-Instruct"           # Apache 2.0
tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
base = AutoModelForCausalLM.from_pretrained(MODEL_ID, dtype=DTYPE).to(device)

model = get_peft_model(base, LoraConfig(
    r=16, lora_alpha=32, lora_dropout=0.05,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    task_type="CAUSAL_LM",
))
model.print_trainable_parameters()      # trainable params: 8,683,520 || all params: 370,504,640 || trainable%: 2.3437

optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=2e-4)
for batch in batches:                    # input_ids, attention_mask, and labels with -100 on the prompt
    loss = model(**batch).loss           # the model shifts the labels by one and ignores -100
    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    optimizer.step()
    scheduler.step()

model.save_pretrained("ticket-triage-lora")   # writes only the adapter
merged = model.merge_and_unload()             # an ordinary model with the update added into W
```

Three settings differ from full fine-tuning. The learning rate is higher (around $10^{-4}$ to $3 \times 10^{-4}$, against $2 \times 10^{-5}$ for full fine-tuning in [Transformers from scratch](/learn/deep-learning/transformers-from-scratch)), because only the small, zero-initialised adapter moves. One to three epochs is typical; more usually means memorising the training set. And libraries such as Hugging Face's TRL (`SFTTrainer`) or Unsloth package this loop with masking and packing built in, which is what you'd use at work; the notebook writes the loop out so nothing is hidden.

## Evaluating against the base model

A fine-tuned model is only worth shipping if it beats the alternatives on the same held-out examples. The notebook scores the base model, prompted with instructions only, against the LoRA model, on November tickets, for:

- **Valid output rate**: does the reply parse as JSON with an allowed category? A downstream system can't use anything else.
- **Task accuracy**: category accuracy, and recall and precision for the urgent flag (a missed urgent message is the expensive error).
- **Cost and speed**: tokens and seconds per ticket.

The notebook prints both models' scores side by side, then lists the tuned model's remaining mistakes. We haven't quoted figures here because we checked the notebook's code locally only with a tiny, randomly initialised copy of the model; the real run happens on your Colab GPU. Read your results as a reviewer would. Is every reply valid JSON? Which categories are still confused, and are those tickets genuinely ambiguous ("any update?") or mislabelled? Did urgent recall go up or down? And how much of the improvement comes from the 61 duplicated tickets?

Also check what fine-tuning might have **broken**. A model tuned hard on one format can get worse at everything else ("catastrophic forgetting"). If the same model also has to answer general questions, keep a small set of those and compare before and after. With LoRA there's a cheap fix if it does break: serve the task through the adapter and everything else through the untouched base model.

Compare the two models ticket by ticket, not just by their totals: how many tickets did the tuned model fix, and how many did it break? With a few hundred test examples, a two-point gain can be noise; a paired bootstrap of the difference, from [Choosing the right metric](/learn/machine-learning/evaluation-metrics), tells you.

## Adapters in production: merge or keep separate?

- **Merge** (`merge_and_unload`) when you serve one task: the result is a normal model, with no extra latency, that any serving engine can load. Merge into a 16-bit copy of the base model, not into 4-bit weights, which would add rounding error to the update.
- **Keep adapters separate** when you serve many tasks or customers from one base model. Each adapter is a few tens of megabytes; serving engines such as vLLM can hold one base model in GPU memory and apply a different adapter per request.
- **Version everything together**: base model name and revision, tokenizer, chat template, adapter, training data snapshot and evaluation results. An adapter is meaningless on a different base model.

## Licences: what you're allowed to ship

Model weights come with licences, and they vary far more than software licences:

- **Permissive**: SmolLM2 (the notebook's model) is Apache 2.0, which allows commercial use and modification, with attribution and a copy of the licence.
- **Custom "community" licences**, such as Meta's for Llama models, allow commercial use but add conditions (attribution requirements, an acceptable-use policy, extra terms above a very large user count). Read them in full.
- **Non-commercial** licences forbid exactly the use most companies have in mind. Several research releases, and some popular models' weights, are research-only.

Three more things to check. A fine-tuned model is usually a **derivative** of the base model, so the base licence's conditions carry over to what you ship. Your **training data** needs its own permission: customer data under data-protection law, scraped text under copyright and terms of service. And some API providers' terms **forbid using their models' outputs** to train models that compete with them, which matters if you generate training data with a commercial model. When in doubt, ask your legal team before you train, not after.

## Common mistakes

- **Fine-tuning to add knowledge.** Facts belong in retrieval, where they can be updated and cited.
- **A chat template mismatch** between training and serving, or a hand-written template that's nearly right.
- **Training on the prompt tokens**, or on padding: a loss that looks fine while the answer barely improves.
- **Testing on a random split** of data that arrives over time, or with duplicates shared between training and test.
- **No baseline.** If a prompted base model, or a TF-IDF classifier from Phase 5, already gets 95%, fine-tuning a language model is the wrong tool.
- **Ignoring the licence** until launch week.

## At work

A typical project: a week collecting and cleaning a few thousand examples (most of the effort, and most of the quality), an evaluation set the team agrees on before anyone trains, a prompted baseline, then LoRA runs that each take minutes to hours on one GPU, compared on the same evaluation. Reviewers ask: what does the prompted baseline score; is the test set later in time and free of duplicates; what did it break; what's the licence of the base model and the data; and can we roll back to the base model with one setting? Phase 9 picks this up: [Evaluating LLM systems](/learn/llm-engineering/evaluating-llm-systems) builds the evaluation gates, and [Serving LLMs and models](/learn/llm-engineering/serving-llms-and-models) serves the result.

## Practice

:::exercise lora-forward A LoRA layer and its merge
Write `lora_forward(x, W, A, B, alpha)`, returning $xW + \frac{\alpha}{r} xAB$ where `r` is the number of columns of `A`, and `merge(W, A, B, alpha)`, returning the merged weight matrix $W + \frac{\alpha}{r}AB$. Neither function may change `W`.

@@starter
import numpy as np

def lora_forward(x, W, A, B, alpha):
    return x @ W

def merge(W, A, B, alpha):
    return W

@@solution
import numpy as np

def lora_forward(x, W, A, B, alpha):
    r = A.shape[1]
    return x @ W + (alpha / r) * (x @ A) @ B

def merge(W, A, B, alpha):
    r = A.shape[1]
    return W + (alpha / r) * A @ B

@@tests
import numpy as np

def test_zero_B_is_the_base_model():
    """With B at zero (as at initialisation), the output is the base model's"""
    rng = np.random.default_rng(0)
    x, W, A = rng.normal(size=(3, 5)), rng.normal(size=(5, 4)), rng.normal(size=(5, 2))
    assert np.allclose(lora_forward(x, W, A, np.zeros((2, 4)), alpha=4), x @ W)

def test_scaling_uses_rank():
    """The update is scaled by alpha / r, not alpha"""
    x, W = np.ones((1, 2)), np.zeros((2, 2))
    A, B = np.ones((2, 4)), np.ones((4, 2))
    assert np.allclose(lora_forward(x, W, A, B, alpha=8), [[16.0, 16.0]])

def test_merge_matches_forward_and_keeps_W():
    """Merged weights give the same outputs, and W is not modified"""
    rng = np.random.default_rng(1)
    x, W, A, B = rng.normal(size=(6, 8)), rng.normal(size=(8, 3)), rng.normal(size=(8, 4)), rng.normal(size=(4, 3))
    W_before = W.copy()
    assert np.allclose(x @ merge(W, A, B, 16), lora_forward(x, W, A, B, 16))
    assert np.array_equal(W, W_before)
:::

:::exercise lora-count Counting trainable parameters
Write `lora_trainable(shapes, targets, r, layers)`. `shapes` maps a module name to its `(d_in, d_out)`; `targets` lists the modules that get an adapter in every layer; `layers` is the number of layers. Return the number of LoRA parameters, $r(d_{in} + d_{out})$ per adapted matrix. Then write `trainable_share(lora_params, base_params)`, the fraction of **all** parameters (base plus LoRA) that are trainable. Raise `ValueError` if a target isn't in `shapes`: a typo in a module name is a classic way to train nothing.

@@starter
def lora_trainable(shapes, targets, r, layers):
    return 0

def trainable_share(lora_params, base_params):
    return 0.0

@@solution
def lora_trainable(shapes, targets, r, layers):
    total = 0
    for name in targets:
        if name not in shapes:
            raise ValueError(f"unknown module {name!r}")
        d_in, d_out = shapes[name]
        total += r * (d_in + d_out)
    return total * layers

def trainable_share(lora_params, base_params):
    return lora_params / (base_params + lora_params)

@@tests
import math

shapes = {"q_proj": (960, 960), "k_proj": (960, 320), "v_proj": (960, 320), "o_proj": (960, 960),
          "gate_proj": (960, 2560), "up_proj": (960, 2560), "down_proj": (2560, 960)}

def test_attention_only():
    """r=8 on q and v in 32 layers: 819,200, as peft reports"""
    assert lora_trainable(shapes, ["q_proj", "v_proj"], 8, 32) == 819_200

def test_all_linear():
    """r=16 on all seven matrices: 8,683,520"""
    n = lora_trainable(shapes, list(shapes), 16, 32)
    assert n == 8_683_520
    assert math.isclose(trainable_share(n, 361_821_120), 0.023437, abs_tol=1e-6)

def test_typo_is_an_error():
    """A misspelt module name raises instead of silently counting nothing"""
    try:
        lora_trainable(shapes, ["q_proj", "vproj"], 8, 32)
    except ValueError:
        return
    assert False, "expected ValueError"
:::

:::exercise lora-mask Training on assistant turns only
A support conversation can have several turns. Write `assistant_labels(segments)`, where `segments` is a list of `(role, token_ids)` pairs in order, and return `(input_ids, labels)`: `input_ids` joins all the token ids, and `labels` copies them for `"assistant"` segments and is -100 everywhere else (system, user, and any other role). Then write `masked_mean_loss(token_losses, labels)`, the mean of `token_losses` at positions whose label isn't -100, or `0.0` if there are none.

@@starter
def assistant_labels(segments):
    return [], []

def masked_mean_loss(token_losses, labels):
    return 0.0

@@solution
def assistant_labels(segments):
    input_ids, labels = [], []
    for role, ids in segments:
        input_ids += list(ids)
        labels += list(ids) if role == "assistant" else [-100] * len(ids)
    return input_ids, labels

def masked_mean_loss(token_losses, labels):
    kept = [loss for loss, label in zip(token_losses, labels) if label != -100]
    return sum(kept) / len(kept) if kept else 0.0

@@tests
def test_single_turn():
    """System and user masked, assistant kept"""
    ids, labels = assistant_labels([("system", [1, 2]), ("user", [3]), ("assistant", [4, 5])])
    assert ids == [1, 2, 3, 4, 5] and labels == [-100, -100, -100, 4, 5]

def test_multi_turn_and_other_roles():
    """Every assistant turn is trained on; tool results are masked like user turns"""
    segments = [("system", [1]), ("user", [2, 3]), ("assistant", [4]), ("tool", [5, 6]),
                ("user", [7]), ("assistant", [8, 9])]
    ids, labels = assistant_labels(segments)
    assert labels == [-100, -100, -100, 4, -100, -100, -100, 8, 9]
    assert len(ids) == len(labels) == 9

def test_masked_mean():
    """Only unmasked positions count; all-masked gives 0.0"""
    assert masked_mean_loss([9.0, 9.0, 1.0, 3.0], [-100, -100, 7, 8]) == 2.0
    assert masked_mean_loss([1.0, 2.0], [-100, -100]) == 0.0
:::

:::exercise lora-release Should the adapter ship?
The team scored the base model and the LoRA model on the same test tickets. Each list holds one dict per ticket, `{"valid": bool, "correct": bool}` (an invalid reply is never correct). Write `release_report(base, tuned, min_gain=0.02)` returning a dict with:

- `"gain"`: tuned accuracy minus base accuracy (accuracy = share of tickets correct);
- `"fixed"`: tickets the base model got wrong and the tuned model got right;
- `"broken"`: tickets the base model got right and the tuned model got wrong;
- `"ship"`: `True` only if the gain is at least `min_gain`, the tuned model's valid-output rate is at least the base model's, and `broken` is no more than half of `fixed`.

Raise `ValueError` if the lists have different lengths or are empty.

@@starter
def release_report(base, tuned, min_gain=0.02):
    return {"gain": 0.0, "fixed": 0, "broken": 0, "ship": False}

@@solution
def release_report(base, tuned, min_gain=0.02):
    if not base or len(base) != len(tuned):
        raise ValueError("score the same, non-empty set of tickets")
    n = len(base)
    accuracy = lambda rows: sum(r["correct"] for r in rows) / n
    valid = lambda rows: sum(r["valid"] for r in rows) / n
    fixed = sum(not b["correct"] and t["correct"] for b, t in zip(base, tuned))
    broken = sum(b["correct"] and not t["correct"] for b, t in zip(base, tuned))
    gain = accuracy(tuned) - accuracy(base)
    ship = gain >= min_gain and valid(tuned) >= valid(base) and broken <= fixed / 2
    return {"gain": gain, "fixed": fixed, "broken": broken, "ship": ship}

@@tests
import math

def rows(pairs):
    return [{"valid": v, "correct": c} for v, c in pairs]

def test_clear_win():
    """Fixes 3, breaks none: ship"""
    base = rows([(True, False)] * 3 + [(True, True)] * 7)
    tuned = rows([(True, True)] * 10)
    report = release_report(base, tuned)
    assert math.isclose(report["gain"], 0.3) and report["fixed"] == 3 and report["broken"] == 0 and report["ship"]

def test_same_total_but_churn():
    """Same accuracy, but it fixes 2 and breaks 2: no gain, don't ship"""
    base = rows([(True, True), (True, True), (True, False), (True, False), (True, True)])
    tuned = rows([(True, False), (True, False), (True, True), (True, True), (True, True)])
    report = release_report(base, tuned)
    assert report["fixed"] == 2 and report["broken"] == 2 and report["gain"] == 0 and not report["ship"]

def test_validity_must_not_drop():
    """More accurate, but more invalid replies: don't ship"""
    base = rows([(True, False)] * 4 + [(True, True)] * 4 + [(True, False)] * 2)
    tuned = rows([(True, True)] * 4 + [(True, True)] * 4 + [(False, False)] * 2)
    report = release_report(base, tuned)
    assert report["gain"] > 0.02 and not report["ship"]

def test_too_many_broken():
    """Gain of 0.1 but breaks 3 while fixing 4: don't ship"""
    base = rows([(True, False)] * 4 + [(True, True)] * 3 + [(True, True)] * 3)
    tuned = rows([(True, True)] * 4 + [(True, False)] * 3 + [(True, True)] * 3)
    report = release_report(base, tuned)
    assert math.isclose(report["gain"], 0.1) and report["broken"] == 3 and not report["ship"]

def test_bad_input():
    """Mismatched or empty lists are rejected"""
    for b, t in [([], []), (rows([(True, True)]), rows([(True, True)] * 2))]:
        try:
            release_report(b, t)
        except ValueError:
            continue
        assert False, "expected ValueError"
:::

:::quiz lora-quiz Quick check
? The shop's refund window changes from 30 to 14 days next month. How should the support assistant learn it?
- [ ] Fine-tune again on tickets that mention the new policy
- [x] Put the policy document in what the model retrieves, so the change is one document edit
- [ ] Raise the LoRA rank
> Fine-tuning teaches form; retrieval supplies facts that change.

? Why is LoRA's $B$ matrix initialised to zero?
- [x] So the adapted model starts out exactly equal to the base model
- [ ] To make the adapter smaller on disk
- [ ] Because $A$ and $B$ must be equal
> Training then moves away from what the model already does well, gradually.

? Your LoRA model's training loss is falling nicely, but its answers barely change. Which bug fits best?
- [ ] The rank is too high
- [x] The labels aren't masked, so the loss is dominated by predicting the long, repeated prompt
- [ ] The learning rate is too low for the prompt tokens
> Check the share of positions with labels other than -100.

? The tuned model scores 91% against the prompted base model's 89% on 300 test tickets. What should you do before shipping?
- [x] Count the tickets it fixed and broke, check valid-output rate and urgent recall, and test whether 2 points is more than noise
- [ ] Ship it: 91 is more than 89
- [ ] Train for more epochs until the gap is bigger
> Paired, per-ticket comparisons and the metrics that carry the cost.

? You want to fine-tune an open model to sell as part of a product. What must you check?
- [x] The base model's licence (commercial use, conditions, derivatives), the rights to your training data, and any terms on data generated with other providers' models
- [ ] Nothing: open weights can be used for anything
- [ ] Only that the model is on Hugging Face
> Licences range from Apache 2.0 to research-only, and conditions carry over to fine-tuned versions.
:::

## What's next

LoRA made training fit on one GPU by training less. [Training faster and bigger](/learn/deep-learning/training-faster-and-bigger) covers the other tools: mixed precision, gradient accumulation and checkpointing, `torch.compile`, and training across several GPUs, with the memory arithmetic behind all of them.
