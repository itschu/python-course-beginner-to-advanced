# %% [markdown]
# # Training faster and bigger
#
# Companion notebook for the **Training faster and bigger** lesson in Phase 7 of the PyPath course.
#
# You'll measure, on a real GPU:
#
# 1. A data loader that starves the GPU, and how worker processes fix it.
# 2. Mixed precision: float32 against bf16 or fp16 with loss scaling.
# 3. Gradient accumulation, checked to give the same gradients as one big batch.
# 4. Gradient checkpointing: the memory it saves and the time it costs.
# 5. `torch.compile`.
#
# Choose *Runtime → Change runtime type → T4 GPU* first. Everything runs on a CPU too, but the speed and memory
# numbers only mean something on a GPU. Timings vary from run to run and GPU to GPU: compare within one run.

# %%
import copy
import math
import time

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn
from torch.utils.checkpoint import checkpoint
from torch.utils.data import DataLoader, Dataset

device = "cuda" if torch.cuda.is_available() else "cpu"
torch.manual_seed(0)
print("PyTorch", torch.__version__, "| device:", device)
if device == "cuda":
    print("GPU:", torch.cuda.get_device_name(), "| compute capability:", torch.cuda.get_device_capability())


def check(name, condition):
    try:
        ok = bool(condition())
    except Exception as error:
        ok, name = False, f"{name} ({type(error).__name__})"
    print(("✓ " if ok else "✗ ") + name)


def sync():
    if device == "cuda":
        torch.cuda.synchronize()

# %% [markdown]
# **Exercise 1.** GPU work is asynchronous, so timing it needs care. Write `time_steps(step, n, warmup=3)`: call
# `step()` `warmup` times without timing (the first calls include one-off costs), call `sync()`, then time `n`
# more calls, call `sync()` again before reading the clock, and return the average seconds per call.
# The rest of the notebook times things with it, so do this one first.

# %%
def time_steps(step, n, warmup=3):
    ...  # YOUR CODE HERE

# %%
_calls = []
check("Exercise 1", lambda: 0.009 < time_steps(lambda: (_calls.append(1), time.sleep(0.01)), 5, warmup=2) < 0.05
      and len(_calls) == 7)

# %% [markdown]
# ## 1. The data pipeline
#
# `SlowImages` imitates a dataset that decodes and augments each image in Python: about a millisecond of CPU
# work per sample. The model is a small CNN that a GPU runs in a few milliseconds per batch. Watch what
# `num_workers` does.

# %%
class SlowImages(Dataset):
    def __init__(self, n=4096):
        g = torch.Generator().manual_seed(0)
        self.images = torch.rand(n, 3, 64, 64, generator=g)
        self.labels = torch.randint(0, 10, (n,), generator=g)

    def __len__(self):
        return len(self.labels)

    def __getitem__(self, i):
        img = self.images[i]
        total = 0.0
        for _ in range(20_000):             # stands in for JPEG decoding and per-pixel Python work
            total += 1.0
        if torch.rand(1).item() < 0.5:
            img = img.flip(-1)
        return img, self.labels[i]


def small_cnn():
    return nn.Sequential(
        nn.Conv2d(3, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(), nn.MaxPool2d(2),
        nn.Conv2d(32, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(), nn.MaxPool2d(2),
        nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Linear(64, 10),
    ).to(device)


def epoch_time(loader, model, optimizer, max_batches=16):
    model.train()
    sync()
    start = time.perf_counter()
    for i, (X, y) in enumerate(loader):
        X, y = X.to(device, non_blocking=True), y.to(device, non_blocking=True)
        loss = F.cross_entropy(model(X), y)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        if i + 1 == max_batches:
            break
    sync()
    return (time.perf_counter() - start) / max_batches


data = SlowImages()
model = small_cnn()
optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
X_gpu, y_gpu = data.images[:128].to(device), data.labels[:128].to(device)


def compute_only():
    loss = F.cross_entropy(model(X_gpu), y_gpu)
    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    optimizer.step()


print(f"compute alone:              {1000 * time_steps(compute_only, 10):7.1f} ms per batch of 128")
for workers in (0, 2):
    # Workers started by "fork" inherit this notebook's classes; Python 3.14's default on Linux ("forkserver")
    # would have to import them, which fails for classes defined in a notebook.
    loader = DataLoader(data, batch_size=128, shuffle=True, num_workers=workers, pin_memory=(device == "cuda"),
                        persistent_workers=workers > 0, multiprocessing_context="fork" if workers > 0 else None)
    print(f"with loading, {workers} workers:    {1000 * epoch_time(loader, model, optimizer):7.1f} ms per batch")

# %% [markdown]
# With no workers, every batch waits for 128 slow samples, and the GPU sits idle most of the time. Two workers
# (Colab's CPU count) roughly halve the loading time; on a machine with more cores you'd add more. If loading
# is still slower than computing, make each sample cheaper: cache decoded images, vectorise, or augment on
# the GPU.
#
# ## 2. Mixed precision
#
# A stack of transformer blocks on random data, trained for a few steps in float32 and then with `autocast`.
# bf16 needs compute capability 8 or more (A100, L4, RTX 30xx and newer); on a T4 we use fp16 with a
# `GradScaler`. On a CPU, autocast uses bf16.

# %%
def make_blocks(d=512, layers=6):
    layer = nn.TransformerEncoderLayer(d, nhead=8, dim_feedforward=4 * d, batch_first=True, norm_first=True,
                                       dropout=0.0)
    return nn.TransformerEncoder(layer, num_layers=layers, enable_nested_tensor=False).to(device)


if device == "cuda":
    amp_dtype = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
else:
    amp_dtype = torch.bfloat16
x = torch.randn(16, 256, 512, device=device)
target = torch.randn(16, 256, 512, device=device)


def make_step(model, dtype=None):
    opt = torch.optim.AdamW(model.parameters(), lr=1e-4)
    scaler = torch.amp.GradScaler(device, enabled=(dtype == torch.float16))

    def step():
        with torch.autocast(device_type=device, dtype=dtype or torch.float32, enabled=dtype is not None):
            loss = F.mse_loss(model(x), target)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.unscale_(opt)
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        scaler.step(opt)
        scaler.update()
    return step


torch.manual_seed(0)
base_model = make_blocks()
fp32_time = time_steps(make_step(copy.deepcopy(base_model)), 5)
print(f"float32:      {1000 * fp32_time:7.1f} ms per step")
if device == "cuda":
    amp_time = time_steps(make_step(copy.deepcopy(base_model), amp_dtype), 5)
    print(f"{str(amp_dtype).split('.')[-1]} autocast: {1000 * amp_time:7.1f} ms per step ({fp32_time / amp_time:.1f}x)")
else:
    # Most CPUs have no fast 16-bit units: in our test a bf16 step on a laptop CPU took about 90 times longer.
    print("skipping the 16-bit timing: it needs a GPU (switch the runtime to a T4)")

# %% [markdown]
# On a GPU with tensor cores (a T4 has them), 16-bit matrix multiplies run several times faster than float32.
# Most CPUs have no such hardware, which is why the cell skips the comparison there.
#
# ## 3. Gradient accumulation
#
# Four micro-batches of 4, each loss divided by 4, should give the same gradients as one batch of 16. This model
# uses layer normalisation, which works per example, so the match is exact up to rounding.

# %%
torch.manual_seed(0)
acc_model = make_blocks(d=64, layers=2)
xb, tb = torch.randn(16, 32, 64, device=device), torch.randn(16, 32, 64, device=device)

acc_model.zero_grad()
F.mse_loss(acc_model(xb), tb).backward()
big_batch = [p.grad.clone() for p in acc_model.parameters()]

acc_model.zero_grad()
for chunk_x, chunk_t in zip(xb.split(4), tb.split(4)):
    (F.mse_loss(acc_model(chunk_x), chunk_t) / 4).backward()     # gradients add up in .grad
accumulated = [p.grad.clone() for p in acc_model.parameters()]
print("accumulated gradients equal the big batch's:",
      all(torch.allclose(a, b, atol=1e-6) for a, b in zip(accumulated, big_batch)))

# %% [markdown]
# **Exercise 2.** Write `train_accumulated(model, batches, optimizer, scheduler, accum)`: loop over `batches`
# (a list of `(x, target)` pairs), compute `F.mse_loss(model(x), target) / accum`, call `backward()`, and every
# `accum` micro-batches call `optimizer.step()`, `scheduler.step()` and `optimizer.zero_grad()`. Return the
# number of optimiser steps taken. (Assume `len(batches)` is a multiple of `accum`.)

# %%
def train_accumulated(model, batches, optimizer, scheduler, accum):
    ...  # YOUR CODE HERE

# %%
def _exercise2():
    torch.manual_seed(0)
    m1 = make_blocks(d=32, layers=1)
    m2 = copy.deepcopy(m1)
    data2 = [(torch.randn(4, 8, 32, device=device), torch.randn(4, 8, 32, device=device)) for _ in range(8)]
    o1, o2 = torch.optim.SGD(m1.parameters(), lr=0.1), torch.optim.SGD(m2.parameters(), lr=0.1)
    s1 = torch.optim.lr_scheduler.StepLR(o1, step_size=1, gamma=0.5)
    s2 = torch.optim.lr_scheduler.StepLR(o2, step_size=1, gamma=0.5)
    steps = train_accumulated(m1, data2, o1, s1, accum=4)
    for i in range(0, 8, 4):                                   # the same thing with two big batches
        xs, ts = torch.cat([b[0] for b in data2[i:i + 4]]), torch.cat([b[1] for b in data2[i:i + 4]])
        o2.zero_grad()
        F.mse_loss(m2(xs), ts).backward()
        o2.step()
        s2.step()
    same = all(torch.allclose(a, b, atol=1e-5) for a, b in zip(m1.parameters(), m2.parameters()))
    return steps == 2 and same and math.isclose(o1.param_groups[0]["lr"], 0.025)


check("Exercise 2", _exercise2)

# %% [markdown]
# ## 4. Gradient checkpointing
#
# The same blocks, with and without checkpointing each block. On a GPU we measure the peak memory of one
# training step; everywhere we check the gradients are identical.

# %%
class Stack(nn.Module):
    def __init__(self, d=512, layers=6, use_checkpoint=False):
        super().__init__()
        self.blocks = nn.ModuleList([nn.TransformerEncoderLayer(d, 8, 4 * d, dropout=0.0, batch_first=True,
                                                                norm_first=True) for _ in range(layers)])
        self.use_checkpoint = use_checkpoint

    def forward(self, x):
        for block in self.blocks:
            x = checkpoint(block, x, use_reentrant=False) if self.use_checkpoint else block(x)
        return x


torch.manual_seed(0)
plain = Stack().to(device)
checkpointed = copy.deepcopy(plain)
checkpointed.use_checkpoint = True
xc = torch.randn(8, 512, 512, device=device)

results = {}
for name, net in [("no checkpointing", plain), ("checkpointing", checkpointed)]:
    net.zero_grad()
    if device == "cuda":
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
    before = torch.cuda.memory_allocated() if device == "cuda" else 0
    seconds = time_steps(lambda: net(xc).pow(2).mean().backward(), 3, warmup=1)
    peak = (torch.cuda.max_memory_allocated() - before) / 1e9 if device == "cuda" else float("nan")
    results[name] = [p.grad.clone() for p in net.parameters()]
    print(f"{name:<17} {1000 * seconds:7.1f} ms per step | peak extra memory {peak:.2f} GB")
print("same gradients:", all(torch.allclose(a, b, atol=1e-5) for a, b in zip(*results.values())))

# %% [markdown]
# Checkpointing should cut the peak memory sharply and make each step slower, by roughly one extra forward pass.
# Use it only when memory, not speed, is what you're short of.
#
# ## 5. `torch.compile`
#
# Compilation fuses small operations into fewer GPU kernels. The first call compiles, which can take a minute;
# compare steady-state speed after that. It needs a C compiler and, on a GPU, Triton, which Colab has.

# %%
torch.manual_seed(0)
eager = make_blocks()
try:
    compiled = torch.compile(copy.deepcopy(eager))
    start = time.perf_counter()
    make_step(compiled)()
    sync()
    print(f"first compiled step (includes compiling): {time.perf_counter() - start:.1f} s")
    eager_time = time_steps(make_step(eager), 5)
    compiled_time = time_steps(make_step(compiled), 5)
    print(f"eager {1000 * eager_time:.1f} ms, compiled {1000 * compiled_time:.1f} ms per step "
          f"({eager_time / compiled_time:.2f}x)")
except Exception as error:                     # some setups lack a compiler; that's fine for this notebook
    print("torch.compile isn't available here:", type(error).__name__, str(error)[:200])

# %% [markdown]
# The speed-up depends on the model and the GPU. Combine techniques one at a time, measure each, and check the
# faster run reaches the same validation loss as the slow one.
#
# ## Solutions

# %%
def time_steps(step, n, warmup=3):
    for _ in range(warmup):
        step()
    sync()
    start = time.perf_counter()
    for _ in range(n):
        step()
    sync()
    return (time.perf_counter() - start) / n


def train_accumulated(model, batches, optimizer, scheduler, accum):
    steps = 0
    optimizer.zero_grad()
    for i, (x, target) in enumerate(batches):
        (F.mse_loss(model(x), target) / accum).backward()
        if (i + 1) % accum == 0:
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            steps += 1
    return steps


_calls = []
check("Exercise 1", lambda: 0.009 < time_steps(lambda: (_calls.append(1), time.sleep(0.01)), 5, warmup=2) < 0.05
      and len(_calls) == 7)
check("Exercise 2", _exercise2)
