---
title: Training faster and bigger
summary: Make training fit and make it fast. Profiling a step, data-loading bottlenecks, mixed precision with bf16 or fp16 and loss scaling, gradient accumulation, gradient checkpointing, torch.compile, multi-GPU training with DDP and FSDP, the memory arithmetic of parameters, gradients, optimiser state and activations, and estimating what a training run will cost.
minutes: 80
kind: lesson
colab: notebooks/07-14-training-faster-and-bigger.ipynb
---

A logistics company wants to retrain its parcel-damage image model every week on the latest 200,000 photos. On the GPU it rents, one run takes 19 hours and costs more than the team's monthly budget. Someone suggests a bigger GPU. Someone else suggests a smaller model. Both may be wrong: in many slow training jobs the GPU is idle most of the time, waiting for images to be decoded, and the run could be several times faster on the same hardware.

This lesson is about finding where the time and memory go, and the standard tools for each: mixed precision, gradient accumulation, gradient checkpointing, `torch.compile`, and training across several GPUs. The arithmetic runs here in NumPy; the PyTorch code runs in the notebook, where you'll measure each technique on a real GPU.

## Measure first: profiling a training step

A training step has four stages: load and prepare a batch, move it to the GPU, run forward and backward, update the weights. Before changing anything, find out which one dominates. Two quick tests answer most questions:

- **Is the GPU busy?** Run `nvidia-smi` in a terminal while training (in Colab, `!nvidia-smi` in a cell). If utilisation sits well below 90%, the GPU is waiting for something, usually data.
- **Time the stages.** GPU work is *asynchronous*: PyTorch queues it and returns immediately, so a plain timer around `loss.backward()` measures almost nothing. Call `torch.cuda.synchronize()` before reading the clock, or use the profiler.

```python static
from torch.profiler import ProfilerActivity, profile, schedule

with profile(activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA],
             schedule=schedule(wait=1, warmup=1, active=3)) as prof:
    for step, (X, y) in enumerate(train_loader):
        X, y = X.to(device, non_blocking=True), y.to(device, non_blocking=True)
        loss = loss_fn(model(X), y)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        prof.step()                                  # tells the profiler a step has ended
        if step == 5:
            break
print(prof.key_averages().table(sort_by="cuda_time_total", row_limit=10))
```

The table lists the operations that took the most GPU time. Skip the first steps (the `wait` and `warmup` above): the first iterations include one-off costs such as allocating memory and choosing algorithms.

### The data pipeline is often the bottleneck

Python code that prepares samples one at a time is slow, and the GPU waits for it. Here is the same augmentation (a random shift and flip of 28×28 images) written per image in Python, and vectorised over the batch:

```python
import time

import numpy as np

rng = np.random.default_rng(0)
images = rng.random((512, 28, 28)).astype(np.float32)

def augment_loop(batch, rng):
    out = np.empty_like(batch)
    for i, img in enumerate(batch):                       # one image at a time, in Python
        dx, dy = rng.integers(-2, 3, size=2)
        shifted = np.roll(np.roll(img, dx, axis=1), dy, axis=0)
        out[i] = shifted[:, ::-1] if rng.random() < 0.5 else shifted
        for r in range(28):                               # a per-pixel brightness tweak, the slow way
            for c in range(28):
                out[i, r, c] = min(1.0, out[i, r, c] * 1.1)
    return out

def augment_vectorised(batch, rng):
    dx, dy = rng.integers(-2, 3, size=2)                  # one shift for the whole batch, for simplicity
    out = np.roll(np.roll(batch, dx, axis=2), dy, axis=1)
    flip = rng.random(len(batch)) < 0.5
    out[flip] = out[flip][:, :, ::-1]
    return np.minimum(1.0, out * 1.1)

for name, fn in [("per-image Python loop", augment_loop), ("vectorised NumPy", augment_vectorised)]:
    start = time.perf_counter()
    fn(images, rng)
    print(f"{name:<22} {1000 * (time.perf_counter() - start):8.1f} ms for 512 images")
```

The loop is far slower. A GPU can run a small CNN's forward and backward pass on 512 images in a few milliseconds, so a data step like the first would leave it idle almost all the time. The fixes, in order:

1. **Do less per sample**: decode images once and cache them at the training size; vectorise; move augmentation to the GPU (torchvision's `v2` transforms work on batched GPU tensors).
2. **Load in parallel**: `DataLoader(..., num_workers=4)` prepares batches in background processes while the GPU trains on the current one. Start with the number of CPU cores (Colab gives you two) and measure.
3. **Copy efficiently**: `pin_memory=True` puts batches in page-locked memory so `.to(device, non_blocking=True)` can overlap the copy with computation; `persistent_workers=True` stops workers restarting every epoch.

```python static
train_loader = DataLoader(train_set, batch_size=256, shuffle=True, num_workers=4,
                          pin_memory=True, persistent_workers=True, prefetch_factor=2)
```

With enough workers, a step takes as long as the *slower* of loading and computing, not their sum. That's often the whole speed-up the logistics team needed.

## Where the memory goes

When a model doesn't fit, the error is `CUDA out of memory`. To fix it you need to know what's taking the space. Training a model with $N$ parameters with AdamW in mixed precision stores, per parameter:

| What | Bytes per parameter |
| --- | --- |
| Weights in bf16 or fp16, used for the forward and backward pass | 2 |
| Gradients in 16-bit | 2 |
| A float32 "master" copy of the weights, which the optimiser updates | 4 |
| Adam's running mean and running squared mean, in float32 | 4 + 4 |
| **Total** | **16** |

Then there are the **activations**: every intermediate result of the forward pass that the backward pass needs. They grow with batch size and sequence length, not with the parameter count, and for transformers they're often the biggest item. For a transformer layer in 16-bit, Korthikanti and others (*Reducing Activation Recomputation in Large Transformer Models*, 2022) give about $sbh(34 + 5as/h)$ bytes, for sequence length $s$, batch size $b$, width $h$ and $a$ attention heads.

```python
def states_gb(n_params, bytes_per_param=16):
    """Weights, gradients, master weights and AdamW's two averages, in mixed precision."""
    return n_params * bytes_per_param / 1e9

def activations_gb(layers, seq, batch, hidden, heads, checkpointing=False):
    """Korthikanti et al. (2022), 16-bit. With full checkpointing only each layer's input (2*s*b*h bytes) is kept."""
    per_layer = 2 * seq * batch * hidden if checkpointing else seq * batch * hidden * (34 + 5 * heads * seq / hidden)
    return layers * per_layer / 1e9

models = [("125M", 125e6, 12, 768, 12), ("1.3B", 1.3e9, 24, 2048, 16), ("6.7B", 6.7e9, 32, 4096, 32)]
print("model | weights, grads, Adam | activations (seq 2048, batch 8) | with checkpointing")
for name, n, layers, hidden, heads in models:
    print(f"{name:>5} | {states_gb(n):17.1f} GB | {activations_gb(layers, 2048, 8, hidden, heads):24.1f} GB"
          f" | {activations_gb(layers, 2048, 8, hidden, heads, checkpointing=True):14.1f} GB")
```

Three lessons from that table. A 6.7B-parameter model needs over 100 GB for its training state alone, more than any single GPU in common use, before a single activation. The activations at a realistic batch can be bigger still. And **gradient checkpointing** cuts activations by more than 50 times here, at the cost of extra computation. Inference is far cheaper: just the 16-bit weights (2 bytes per parameter) and, for language models, the KV cache from [Transformers from scratch](/learn/deep-learning/transformers-from-scratch).

## Mixed precision

GPUs do 16-bit arithmetic several times faster than 32-bit, on dedicated "tensor cores", and 16-bit tensors use half the memory and memory bandwidth. **Mixed precision** runs most of the forward and backward pass in 16-bit while keeping the numerically delicate parts (the master weights, the optimiser update, softmax and reductions) in float32. There are two 16-bit formats, and the difference matters:

- **fp16** (IEEE half precision): 5 exponent bits and 10 mantissa bits. Precise, but with a tiny range: the largest value is 65,504, and gradients smaller than about $6 \times 10^{-8}$ round to zero.
- **bf16** ("brain float"): 8 exponent bits, like float32, and only 7 mantissa bits. The same range as float32, so nothing overflows or underflows, but coarse: only about 2 to 3 significant digits.

```python
import numpy as np

for name, dt in [("float32", np.float32), ("float16", np.float16)]:
    fi = np.finfo(dt)
    print(f"{name}: largest {fi.max:.4g}, smallest normal {fi.tiny:.3g}, gap after 1.0 {fi.eps:.3g}")

def to_bf16(x):
    """Round float32 values to bfloat16 (keep the top 16 bits), rounding to nearest, ties to even."""
    bits = np.asarray(x, dtype=np.float32).view(np.uint32)
    rounded = (bits + 0x7FFF + ((bits >> 16) & 1)) & 0xFFFF0000
    return rounded.view(np.float32)

grads = np.array([3e-2, 1e-5, 1e-7, 1e-8], dtype=np.float32)
print("\ngradients:              ", grads)
print("stored as fp16:         ", grads.astype(np.float16))
scaled = (grads * 2.0 ** 16).astype(np.float16)              # loss scaling: multiply, store, divide
print("fp16 with loss scale 2^16:", scaled.astype(np.float32) / 2.0 ** 16)
print("stored as bf16:         ", to_bf16(grads))
with np.errstate(over="ignore"):
    print("\n70,000 as fp16:", np.float16(70000.0), "| as bf16:", to_bf16(70000.0))
print("1 + 1/256 as bf16:", to_bf16(1 + 1 / 256), "| 1 + 1/128 as bf16:", to_bf16(1 + 1 / 128))

for name, rounding in [("float32", np.float32), ("bf16", to_bf16)]:
    w = np.float32(1.0)
    for _ in range(1000):
        w = rounding(np.float32(w) + np.float32(1e-4))        # 1,000 small updates to one weight
    print(f"1.0 plus 1e-4 a thousand times, kept in {name}: {float(w):.4f}")
```

Read the output line by line:

- In fp16 the gradient $10^{-8}$ becomes 0: it **underflows**, and that weight stops learning. **Loss scaling** fixes it: multiply the loss by a large factor (here $2^{16}$) before `backward()`, so every gradient is that much larger and stays representable, then divide the gradients by the same factor before the optimiser step. PyTorch's `GradScaler` does this and adjusts the factor automatically: it halves the scale and skips the step whenever a gradient overflows to `inf`, and slowly raises it again after a run of good steps.
- bf16 keeps every gradient (and 70,000, which overflows fp16 to `inf`), so it needs no loss scaling. But it can't tell $1 + 1/256$ from 1.
- That's why the **master weights stay in float32**. A weight held in bf16 never moves under a thousand updates of $10^{-4}$: each is rounded away. In float32 it reaches 1.1.

In PyTorch, `torch.autocast` chooses the precision operation by operation:

```python static
use_bf16 = torch.cuda.is_available() and torch.cuda.get_device_capability()[0] >= 8   # Ampere (A100, RTX 30xx) or newer
dtype = torch.bfloat16 if use_bf16 else torch.float16
scaler = torch.amp.GradScaler("cuda", enabled=(dtype == torch.float16))              # only fp16 needs loss scaling

for X, y in train_loader:
    X, y = X.to(device, non_blocking=True), y.to(device, non_blocking=True)
    with torch.autocast(device_type="cuda", dtype=dtype):
        loss = loss_fn(model(X), y)                # matrix multiplies and convolutions in 16-bit
    optimizer.zero_grad(set_to_none=True)
    scaler.scale(loss).backward()                  # a no-op when the scaler is disabled
    scaler.unscale_(optimizer)                     # so clipping sees the true gradients
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    scaler.step(optimizer)                         # skips the step if any gradient is inf or nan
    scaler.update()
```

The model's parameters stay float32 (they *are* the master weights); autocast casts them to 16-bit on the fly for each operation. Prefer bf16 where the hardware supports it. Colab's free T4 is older (compute capability 7.5), so on it you use fp16 with a `GradScaler`. The notebook measures the speed-up.

## Gradient accumulation: a big batch in small pieces

If the batch size you want doesn't fit in memory, split it. Run several **micro-batches** forward and backward, letting the gradients add up in `.grad` (remember from [PyTorch fundamentals](/learn/deep-learning/pytorch-fundamentals) that `backward()` accumulates), and step the optimiser once. Divide each micro-batch's loss by the number of micro-batches, so the sum equals the mean over the whole batch:

```python
import numpy as np

rng = np.random.default_rng(0)
X, y = rng.normal(size=(64, 5)), rng.normal(size=64)
w = np.zeros(5)

def grad(Xb, yb, w):
    return 2 * Xb.T @ (Xb @ w - yb) / len(yb)            # gradient of the mean squared error

full = grad(X, y, w)
accumulated = sum(grad(X[i:i + 16], y[i:i + 16], w) / 4 for i in range(0, 64, 16))
print("4 micro-batches of 16 equal one batch of 64:", np.allclose(accumulated, full))
print("forgetting to divide by 4 makes the gradient", round(np.linalg.norm(accumulated * 4) / np.linalg.norm(full), 3), "times too big")

# The last micro-batch is often smaller. Then each one must be weighted by its size.
X2, y2 = rng.normal(size=(74, 5)), rng.normal(size=74)
sizes, starts = [16, 16, 16, 16, 10], [0, 16, 32, 48, 64]
plain_mean = sum(grad(X2[s:s + n], y2[s:s + n], w) for s, n in zip(starts, sizes)) / len(sizes)
weighted = sum(n * grad(X2[s:s + n], y2[s:s + n], w) for s, n in zip(starts, sizes)) / sum(sizes)
print("uneven micro-batches, plain average correct?", np.allclose(plain_mean, grad(X2, y2, w)),
      "| weighted by size?", np.allclose(weighted, grad(X2, y2, w)))
```

```python static
ACCUM = 4
for i, (X, y) in enumerate(train_loader):
    with torch.autocast(device_type="cuda", dtype=dtype):
        loss = loss_fn(model(X.to(device)), y.to(device)) / ACCUM
    scaler.scale(loss).backward()                   # gradients add up across micro-batches
    if (i + 1) % ACCUM == 0:
        scaler.step(optimizer)
        scaler.update()
        optimizer.zero_grad(set_to_none=True)
        scheduler.step()                            # schedules count optimiser steps, not micro-batches
```

Accumulation saves memory, not time: four micro-batches take about as long as one big batch would. It's exact for most models, with one exception: **batch normalisation** computes its statistics per micro-batch, so 4 × 16 isn't quite the same as 64. Transformers use layer normalisation, which works per example, so for them it's exact.

## Gradient checkpointing: trade compute for memory

The backward pass needs every layer's activations. **Gradient checkpointing** (also called activation recomputation) keeps only some of them, typically each block's input, and recomputes the rest during the backward pass. You pay roughly one extra forward pass, about a third more compute, and save most of the activation memory, as the memory table showed.

```python static
from torch.utils.checkpoint import checkpoint

class CheckpointedGPT(GPT):
    def forward(self, idx):
        x = self.tok(idx) + self.pos(torch.arange(idx.shape[1], device=idx.device))
        for block in self.blocks:
            x = checkpoint(block, x, use_reentrant=False)    # don't store this block's internals
        return self.head(self.ln_f(x))

# Hugging Face models have it built in:
model.gradient_checkpointing_enable()
```

Use it when activations are what doesn't fit: long sequences, big images, large batches. Don't use it when memory is fine: it only makes training slower.

## `torch.compile`

PyTorch normally runs your model one operation at a time, each a separate GPU kernel that reads its inputs from memory and writes its outputs back. `torch.compile` traces the model and **fuses** chains of small operations (a bias add, a GELU, a dropout) into single kernels, cutting memory traffic and Python overhead.

```python static
model = GPT(VOCAB, CONTEXT).to(device)
compiled = torch.compile(model)       # same parameters, same results, faster after the first steps
```

The first steps are slow, sometimes a minute or more, while it compiles; it recompiles if input shapes change (pad to a few fixed lengths); and the speed-up varies a lot by model and GPU, from nothing to large. Like every other technique here, measure it on your model.

## More than one GPU

When one GPU is too slow, or the model doesn't fit, you spread training across several.

**Data parallelism (DDP)**: every GPU holds a full copy of the model and processes a different slice of each batch. After the backward pass, an **all-reduce** averages the gradients across GPUs, so every copy takes exactly the same step. Mathematically it's one big batch:

```python
import numpy as np

rng = np.random.default_rng(0)
X, y, w = rng.normal(size=(64, 5)), rng.normal(size=64), np.zeros(5)
grad = lambda Xb, yb: 2 * Xb.T @ (Xb @ w - yb) / len(yb)

shards = np.array_split(np.arange(64), 4)                # 4 GPUs, 16 examples each
local = [grad(X[s], y[s]) for s in shards]               # each GPU's own gradient
all_reduced = np.mean(local, axis=0)                     # what all-reduce gives every GPU
print("average of 4 workers' gradients equals the full-batch gradient:", np.allclose(all_reduced, grad(X, y)))
```

```python static
# train.py, launched with:  torchrun --nproc_per_node=4 train.py
import torch.distributed as dist
from torch.nn.parallel import DistributedDataParallel as DDP
from torch.utils.data.distributed import DistributedSampler

dist.init_process_group("nccl")
rank = dist.get_rank()
torch.cuda.set_device(rank)
model = DDP(GPT(VOCAB, CONTEXT).cuda(rank), device_ids=[rank])
sampler = DistributedSampler(train_set)               # each process gets a different shard
loader = DataLoader(train_set, batch_size=64, sampler=sampler, num_workers=4, pin_memory=True)
for epoch in range(EPOCHS):
    sampler.set_epoch(epoch)                          # a different shuffle each epoch
    for X, y in loader:
        ...                                           # the usual loop; DDP all-reduces during backward()
```

DDP speeds training up but doesn't reduce memory per GPU: each still holds the full 16 bytes per parameter. **Fully sharded data parallelism (FSDP)**, PyTorch's version of the ZeRO idea from DeepSpeed, shards the parameters, gradients and optimiser state across the GPUs instead. Each GPU stores only its $1/k$ share, and gathers a layer's full weights just before using them, then frees them. With 8 GPUs, a 6.7B model's training state drops from 107 GB to about 13 GB per GPU, at the cost of more communication. Beyond that, **tensor parallelism** splits individual matrix multiplications across GPUs and **pipeline parallelism** puts different layers on different GPUs; the largest models combine all of them. You'll rarely set those up yourself, but you'll read configs that use them.

Communication is the limit. GPUs in one server talk over fast links (NVLink); across servers, the network is slower, and scaling efficiency drops. Two GPUs rarely give exactly twice the speed.

## What will it cost?

A useful rule (from Kaplan and others, *Scaling Laws for Neural Language Models*, 2020): training a dense transformer takes about $6N$ floating-point operations per parameter $N$ per training token $D$, $2N$ forward and $4N$ backward. Divide by what the GPU really achieves, its peak throughput times the **model FLOPs utilisation** (MFU), which is usually 30% to 50% for well-tuned training:

```python
def gpu_hours(n_params, tokens, peak_flops, mfu):
    return 6 * n_params * tokens / (peak_flops * mfu) / 3600

A100_BF16 = 312e12        # peak dense bf16 throughput from NVIDIA's A100 datasheet
T4_FP16 = 65e12           # peak fp16 tensor-core throughput from NVIDIA's T4 datasheet

print(f"the ticket GPT from Transformers from scratch: {6 * 813_312 * 3000 * 64 * 128:.2e} FLOPs, seconds on any GPU")
hours = gpu_hours(1e9, 20e9, A100_BF16, 0.40)
print(f"a 1B-parameter model on 20B tokens, A100 at 40% MFU: {hours:,.0f} GPU-hours")
price_per_hour = 2.00     # an assumed rental price in pounds: check today's prices before you plan
print(f"at an assumed £{price_per_hour:.2f} per GPU-hour: about £{hours * price_per_hour:,.0f}, "
      f"or {hours / 8 / 24:.1f} days on 8 GPUs if scaling were perfect")
```

The ticket GPT needs about $10^{14}$ operations, trivial for any GPU. A 1-billion-parameter model trained on 20 billion tokens (about 20 tokens per parameter, the ratio the Chinchilla paper found compute-optimal) needs about 267 A100-hours. Add a margin for failed runs, evaluation and hyperparameter searches, which often cost more than the final run. And for fine-tuning with LoRA, the backward pass skips the frozen weights' gradients, so the cost per token is lower than $6N$, and the number of tokens is far smaller.

## Common mistakes

- **Optimising the wrong thing**: buying a bigger GPU when the data loader is the bottleneck. Profile first.
- **Timing GPU code without synchronising**, and believing the backward pass takes no time.
- **fp16 without a `GradScaler`**: small gradients silently become zero, and training stalls or diverges.
- **Gradient accumulation without dividing the loss**, or stepping the learning-rate schedule once per micro-batch.
- **Gradient checkpointing turned on by default** when memory was never the problem.
- **Comparing speed-ups on the first few steps**, which include compilation and warm-up.
- **Forgetting the activations** in a memory estimate.

## At work

Training engineers keep a short checklist, applied in roughly this order: profile and fix the data pipeline; turn on mixed precision (bf16 if available); pick the biggest batch that fits, with gradient accumulation beyond that; try `torch.compile`; add checkpointing only if memory forces it; then go to several GPUs, DDP first and FSDP when the model state doesn't fit. Libraries such as Hugging Face's `Trainer` and `accelerate`, and PyTorch Lightning, expose most of these as settings (`bf16=True`, `gradient_accumulation_steps=4`, `gradient_checkpointing=True`, `torch_compile=True`). Reviewers ask for a throughput number (examples or tokens per second), GPU utilisation, peak memory, and a cost estimate before a large run is approved, and they check that the faster run reaches the same validation loss as the slow one.

## Practice

:::exercise fast-memory Will it fit?
Write `training_memory_gb(n_params, bytes_per_param=16, activation_gb=0.0, n_gpus=1, sharded=False)`: the memory per GPU for training, in GB (1 GB = 10⁹ bytes). The model state is `n_params * bytes_per_param` bytes; with `sharded=True` (FSDP) it's divided equally between `n_gpus`, otherwise (DDP) every GPU holds all of it. Activations (`activation_gb` per GPU) are added in both cases. Then write `fits(n_params, gpu_gb, **kwargs)`, which is `True` when that total is at most 90% of `gpu_gb`, leaving room for the framework's own overheads.

@@starter
def training_memory_gb(n_params, bytes_per_param=16, activation_gb=0.0, n_gpus=1, sharded=False):
    return 0.0

def fits(n_params, gpu_gb, **kwargs):
    return True

@@solution
def training_memory_gb(n_params, bytes_per_param=16, activation_gb=0.0, n_gpus=1, sharded=False):
    state = n_params * bytes_per_param / 1e9
    if sharded:
        state /= n_gpus
    return state + activation_gb

def fits(n_params, gpu_gb, **kwargs):
    return training_memory_gb(n_params, **kwargs) <= 0.9 * gpu_gb

@@tests
import math

def test_single_gpu():
    """1B parameters with AdamW in mixed precision: 16 GB of state"""
    assert math.isclose(training_memory_gb(1e9), 16.0)
    assert math.isclose(training_memory_gb(1e9, activation_gb=5.0), 21.0)

def test_ddp_does_not_shard():
    """DDP keeps a full copy on every GPU"""
    assert math.isclose(training_memory_gb(1e9, n_gpus=8), 16.0)

def test_fsdp_shards_state_not_activations():
    """FSDP divides the state, but each GPU still has its own activations"""
    assert math.isclose(training_memory_gb(7e9, activation_gb=4.0, n_gpus=8, sharded=True), 18.0)

def test_fits():
    """A 7B model: no single 80 GB GPU, yes with FSDP over 8"""
    assert not fits(7e9, 80)
    assert fits(7e9, 80, activation_gb=4.0, n_gpus=8, sharded=True)
    assert fits(4e9, 72) and not fits(4e9, 70)     # 64 GB against 90% of 72 (64.8) and of 70 (63)
:::

:::exercise fast-accum Gradient accumulation with uneven micro-batches
A data loader's last micro-batch is often smaller than the others. Write `accumulate(grads, sizes)`: `grads` is a list of NumPy arrays, each the **mean** gradient over one micro-batch, and `sizes` the number of examples in each. Return the gradient for the whole batch, which is the mean over all examples. Raise `ValueError` if the lists have different lengths, if they're empty, or if any size isn't positive.

@@starter
import numpy as np

def accumulate(grads, sizes):
    return np.mean(grads, axis=0)

@@solution
import numpy as np

def accumulate(grads, sizes):
    if not grads or len(grads) != len(sizes) or any(n <= 0 for n in sizes):
        raise ValueError("need one positive size per micro-batch gradient")
    total = sum(n * np.asarray(g, dtype=float) for g, n in zip(grads, sizes))
    return total / sum(sizes)

@@tests
import numpy as np

def mse_grad(X, y, w):
    return 2 * X.T @ (X @ w - y) / len(y)

def test_equal_sizes_is_plain_mean():
    """Equal micro-batches: the plain average"""
    g = [np.array([1.0, 2.0]), np.array([3.0, 4.0])]
    assert np.allclose(accumulate(g, [8, 8]), [2.0, 3.0])

def test_uneven_matches_full_batch():
    """Micro-batches of 16, 16, 16, 16 and 10 give exactly the full-batch gradient"""
    rng = np.random.default_rng(0)
    X, y, w = rng.normal(size=(74, 4)), rng.normal(size=74), rng.normal(size=4)
    sizes = [16, 16, 16, 16, 10]
    edges = np.cumsum([0] + sizes)
    grads = [mse_grad(X[a:b], y[a:b], w) for a, b in zip(edges[:-1], edges[1:])]
    assert np.allclose(accumulate(grads, sizes), mse_grad(X, y, w))
    assert not np.allclose(np.mean(grads, axis=0), mse_grad(X, y, w))

def test_bad_input():
    """Empty, mismatched or non-positive sizes are rejected"""
    for grads, sizes in [([], []), ([np.zeros(2)], [4, 4]), ([np.zeros(2)], [0])]:
        try:
            accumulate(grads, sizes)
        except ValueError:
            continue
        assert False, f"expected ValueError for sizes {sizes}"
:::

:::exercise fast-scaler Dynamic loss scaling
Write a class `LossScaler(init_scale=65536.0, growth_interval=2000)` that mimics how `GradScaler` adapts its scale. It has a `scale` attribute and a method `update(found_inf)`, called once per step, which returns `True` if the optimiser step should be taken:

- If `found_inf` is `True` (some gradient overflowed): halve the scale, reset the count of good steps to 0, and return `False` (skip the step).
- Otherwise count a good step and return `True`; when the count reaches `growth_interval`, double the scale and reset the count to 0.

@@starter
class LossScaler:
    def __init__(self, init_scale=65536.0, growth_interval=2000):
        self.scale = init_scale

    def update(self, found_inf):
        return True

@@solution
class LossScaler:
    def __init__(self, init_scale=65536.0, growth_interval=2000):
        self.scale = init_scale
        self.growth_interval = growth_interval
        self.good_steps = 0

    def update(self, found_inf):
        if found_inf:
            self.scale /= 2
            self.good_steps = 0
            return False
        self.good_steps += 1
        if self.good_steps == self.growth_interval:
            self.scale *= 2
            self.good_steps = 0
        return True

@@tests
def test_overflow_halves_and_skips():
    """An overflow halves the scale and skips the step"""
    s = LossScaler(1024.0, growth_interval=3)
    assert s.update(True) is False and s.scale == 512.0

def test_growth_after_interval():
    """Three good steps in a row double the scale"""
    s = LossScaler(1024.0, growth_interval=3)
    assert [s.update(False) for _ in range(3)] == [True, True, True]
    assert s.scale == 2048.0

def test_overflow_resets_the_count():
    """Good steps before an overflow don't count towards growth"""
    s = LossScaler(1024.0, growth_interval=3)
    s.update(False); s.update(False); s.update(True)       # 512 after the overflow
    s.update(False); s.update(False)
    assert s.scale == 512.0
    s.update(False)
    assert s.scale == 1024.0

def test_defaults():
    """Starts at 65536 and doesn't grow before 2,000 good steps"""
    s = LossScaler()
    for _ in range(1999):
        s.update(False)
    assert s.scale == 65536.0
    s.update(False)
    assert s.scale == 131072.0
:::

:::exercise fast-budget Planning a training run
A team must pick a GPU for a training run. Write `plan(n_params, tokens, gpus, mfu=0.4, state_bytes_per_param=16, activation_gb=0.0)`. `gpus` is a list of dicts with `"name"`, `"memory_gb"`, `"peak_flops"` and `"price_per_hour"`. For each GPU that fits (training state plus activations at most 90% of its memory, as in the first exercise, one GPU, no sharding), compute the hours as $6 \cdot N \cdot D / (\text{peak} \times \text{mfu}) / 3600$ and the cost as hours times price. Return `(name, hours, cost)` for the **cheapest** GPU that fits, or `None` if none fits.

@@starter
def plan(n_params, tokens, gpus, mfu=0.4, state_bytes_per_param=16, activation_gb=0.0):
    return None

@@solution
def plan(n_params, tokens, gpus, mfu=0.4, state_bytes_per_param=16, activation_gb=0.0):
    need_gb = n_params * state_bytes_per_param / 1e9 + activation_gb
    best = None
    for gpu in gpus:
        if need_gb > 0.9 * gpu["memory_gb"]:
            continue
        hours = 6 * n_params * tokens / (gpu["peak_flops"] * mfu) / 3600
        cost = hours * gpu["price_per_hour"]
        if best is None or cost < best[2]:
            best = (gpu["name"], hours, cost)
    return best

@@tests
import math

GPUS = [
    {"name": "small", "memory_gb": 16, "peak_flops": 65e12, "price_per_hour": 0.5},
    {"name": "large", "memory_gb": 80, "peak_flops": 312e12, "price_per_hour": 2.0},
]

def test_small_model_uses_cheapest():
    """A 125M model fits both; the faster GPU's lower total cost wins"""
    name, hours, cost = plan(125e6, 2.5e9, GPUS)
    assert name == "large"
    assert math.isclose(hours, 6 * 125e6 * 2.5e9 / (312e12 * 0.4) / 3600)

def test_slow_but_cheap_can_win():
    """If the big GPU is expensive enough, the small one is cheaper overall"""
    pricey = [GPUS[0], dict(GPUS[1], price_per_hour=10.0)]
    assert plan(125e6, 2.5e9, pricey)[0] == "small"

def test_memory_rules_out():
    """A 1.3B model's 20.8 GB of state rules out the 16 GB GPU"""
    assert plan(1.3e9, 26e9, GPUS)[0] == "large"
    assert plan(1.3e9, 26e9, GPUS[:1]) is None

def test_activations_count():
    """Activations can push a model over the limit"""
    assert plan(125e6, 1e9, GPUS[:1], activation_gb=12.0)[0] == "small"    # 14 GB of 14.4 usable
    assert plan(125e6, 1e9, GPUS[:1], activation_gb=13.0) is None
:::

:::quiz fast-quiz Quick check
? GPU utilisation sits at 35% during training. What do you try first?
- [x] Profile the data pipeline: more `DataLoader` workers, pinned memory, cheaper or vectorised preprocessing
- [ ] Switch to a larger GPU
- [ ] Turn on gradient checkpointing
> An idle GPU is waiting for data; a bigger GPU would just wait faster.

? Your GPU supports bf16. Why is a `GradScaler` unnecessary with bf16 but needed with fp16?
- [x] bf16 has the same exponent range as float32, so small gradients don't underflow to zero
- [ ] bf16 is more precise than fp16
- [ ] GradScaler only works on old GPUs
> bf16 trades precision for range; fp16 has precision but a tiny range.

? A batch of 256 doesn't fit, so you accumulate 4 micro-batches of 64. Which is true?
- [x] Memory use is that of a batch of 64, training takes about as long as with 256, and you should divide each micro-batch's loss by 4
- [ ] Training is 4 times faster
- [ ] The result differs from a batch of 256 for a transformer
> Accumulation saves memory, not time. It's exact unless the model uses batch normalisation.

? A 6.7B model doesn't fit on one 80 GB GPU for training. Which change addresses the training *state* (weights, gradients, Adam)?
- [ ] Gradient checkpointing
- [ ] DDP across 8 GPUs
- [x] FSDP across 8 GPUs, or LoRA so that only a small adapter has gradients and optimiser state
> Checkpointing reduces activations; DDP keeps a full copy per GPU.

? `torch.compile` made your first 20 steps slower. What do you conclude?
- [ ] It doesn't help this model
- [x] Nothing yet: those steps include compilation; compare steady-state throughput after warm-up
- [ ] Compilation must be run before every step
> Measure many steps after warm-up, with synchronisation.
:::

## What's next

Training at any scale is pointless if the model is the wrong tool. [Deep learning or gradient boosting?](/learn/deep-learning/deep-learning-vs-boosting) compares neural networks with tree ensembles on tables, where the answer is often surprising.
