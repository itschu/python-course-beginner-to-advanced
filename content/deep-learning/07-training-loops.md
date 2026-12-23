---
title: Training loops, validation and early stopping
summary: Load data with Dataset and DataLoader, keep the GPU fed, write reusable train and evaluate functions, debug by overfitting one batch, use early stopping, warm-up and learning-rate schedules, and save checkpoints you can resume from, on 70,000 images of clothing.
minutes: 60
kind: lesson
colab: notebooks/07-07-training-loops.ipynb
---

Real training runs need more structure than the five-step loop: data that doesn't fit in one tensor, separate training and evaluation modes, a validation set, early stopping, and saving the best model. This lesson builds the training loop you'll reuse for the rest of the phase, on **Fashion-MNIST**: 70,000 greyscale 28×28 images of clothing in 10 classes (T-shirt, trouser, pullover, dress, coat, sandal, shirt, sneaker, bag, ankle boot).

:::colab Run the notebook
Open the companion notebook with the **Open in Colab** button at the top of the page, and switch to a GPU runtime. Training takes a minute or two on a GPU (a few minutes on a CPU).
:::

## Dataset and DataLoader

A **`Dataset`** knows how many examples there are and how to fetch example `i`. A **`DataLoader`** wraps it to produce shuffled mini-batches. `torchvision` ships Fashion-MNIST as a ready-made dataset:

```python static
from torch.utils.data import DataLoader, random_split
from torchvision import datasets
from torchvision.transforms import ToTensor

full_train = datasets.FashionMNIST(root="data", train=True, download=True, transform=ToTensor())
test_set = datasets.FashionMNIST(root="data", train=False, download=True, transform=ToTensor())
train_set, val_set = random_split(full_train, [50_000, 10_000], generator=torch.Generator().manual_seed(0))

train_loader = DataLoader(train_set, batch_size=128, shuffle=True)
val_loader = DataLoader(val_set, batch_size=512)
images, labels = next(iter(train_loader))
print(images.shape, labels.shape)      # torch.Size([128, 1, 28, 28]) torch.Size([128])
```

`ToTensor()` converts each image to a float tensor of shape (channels, height, width) with values from 0 to 1. Image tensors in PyTorch are always **channels first**.

For your own data, write a small class with `__len__` and `__getitem__`:

```python static
from torch.utils.data import Dataset

class HousesDataset(Dataset):
    COLUMNS = ["size_sqm", "bedrooms", "bathrooms", "age_years", "distance_km", "has_garden"]

    def __init__(self, df, mean=None, std=None):
        X = df[self.COLUMNS].to_numpy(dtype="float32")
        # Standardise with the TRAINING set's statistics: pass them in for validation and test data
        self.mean = X.mean(axis=0) if mean is None else mean
        self.std = X.std(axis=0) if std is None else std
        self.X = torch.tensor((X - self.mean) / self.std, dtype=torch.float32)
        self.y = torch.tensor(df["price"].to_numpy() / 1000, dtype=torch.float32)

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        return self.X[i], self.y[i]

train_houses = HousesDataset(train_df)
test_houses = HousesDataset(test_df, mean=train_houses.mean, std=train_houses.std)
```

Inputs are standardised for the reason given in [Gradient descent](/learn/deep-learning/gradient-descent): sizes in the hundreds next to garden flags of 0 or 1 would make one learning rate too big for some weights and too small for others. The statistics come from the training rows only, exactly like a scikit-learn `StandardScaler` fitted inside a pipeline, and they must be saved with the model so predictions use the same scaling.

### Keeping the GPU fed

A `DataLoader` with the default `num_workers=0` loads every batch in the main process, while the GPU waits. For anything slower than tensors already in memory (images decoded from files, text tokenised on the fly), load in background worker processes and use page-locked memory for faster copies:

```python static
train_loader = DataLoader(train_set, batch_size=128, shuffle=True,
                          num_workers=2,          # Colab has 2 CPU cores; more on a bigger machine
                          pin_memory=True,        # lets .to(device, non_blocking=True) overlap the copy
                          persistent_workers=True)
```

Fashion-MNIST already sits in memory, so it gains little here. [Training faster and bigger](/learn/deep-learning/training-faster-and-bigger) shows how to find out whether data loading is your bottleneck.

## Train and evaluate functions

Two modes matter:

- `model.train()` turns on training behaviour: dropout active, batch normalisation updating its statistics.
- `model.eval()` turns it off for evaluation. Forgetting this is a classic bug: dropout stays on at test time and scores look randomly worse.

```python static
def train_one_epoch(model, loader, loss_fn, optimizer):
    model.train()
    total = 0.0
    for X, y in loader:
        X, y = X.to(device), y.to(device)
        loss = loss_fn(model(X), y)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        total += loss.item() * len(y)
    return total / len(loader.dataset)

@torch.no_grad()
def evaluate(model, loader, loss_fn):
    model.eval()
    total_loss, correct = 0.0, 0
    for X, y in loader:
        X, y = X.to(device), y.to(device)
        logits = model(X)
        total_loss += loss_fn(logits, y).item() * len(y)
        correct += (logits.argmax(dim=1) == y).sum().item()
    return total_loss / len(loader.dataset), correct / len(loader.dataset)
```

`loss.item()` turns a one-element tensor into a Python number. Accumulating `loss` itself (the tensor) would keep the whole computation graph alive and eat memory.

## Debugging: overfit one batch first

Before a long training run, check that the model *can* learn: train on a single small batch, repeatedly, and the loss should fall to nearly zero within a few hundred steps. A model that can't memorise 32 examples has a bug, not a tuning problem: labels misaligned with inputs, a missing `optimizer.zero_grad()`, a softmax before `CrossEntropyLoss`, the wrong loss, frozen parameters, or a learning rate far off.

```python static
X, y = next(iter(train_loader))
X, y = X[:32].to(device), y[:32].to(device)
model = make_mlp().to(device)
optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
for step in range(300):
    loss = nn.functional.cross_entropy(model(X), y)
    optimizer.zero_grad()
    loss.backward()
    optimizer.step()
print(loss.item())        # should be close to 0; if it isn't, find the bug before training for real
```

It takes seconds and catches most wiring mistakes. Also check the loss at step 0: for 10 balanced classes an untrained model should score about $\ln 10 \approx 2.30$.

## Early stopping and learning-rate schedules

The model is a simple MLP: flatten the image into 784 numbers, one hidden layer of 256 units with dropout, and 10 outputs. The `fit` function evaluates on the validation set after each epoch, keeps a copy of the best weights, and stops after three epochs without improvement:

```python static
import copy

def make_mlp():
    return nn.Sequential(
        nn.Flatten(),
        nn.Linear(784, 256), nn.ReLU(), nn.Dropout(0.2),
        nn.Linear(256, 10),
    )

def fit(model, epochs=30, lr=1e-3, patience=3):
    loss_fn = nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=lr)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, factor=0.5, patience=1)
    best_loss, best_state, best_epoch = float("inf"), None, 0
    for epoch in range(epochs):
        train_loss = train_one_epoch(model, train_loader, loss_fn, optimizer)
        val_loss, val_acc = evaluate(model, val_loader, loss_fn)
        scheduler.step(val_loss)                  # halve the learning rate if progress stalls
        if val_loss < best_loss:
            best_loss, best_epoch, best_state = val_loss, epoch, copy.deepcopy(model.state_dict())
        elif epoch - best_epoch >= patience:
            break
    model.load_state_dict(best_state)             # restore the best epoch's weights
    return model
```

A **learning-rate scheduler** changes the learning rate during training. `ReduceLROnPlateau` halves it whenever the validation loss stops improving, letting the optimiser take finer steps once it's close to a good solution. Others decay it on a fixed schedule (`StepLR`, `CosineAnnealingLR`), or **warm it up** first: start tiny and rise linearly over the first few hundred steps, then decay. Warm-up matters with Adam and with transformers, because Adam's estimates of each weight's gradient size are unreliable in the first steps, and a full-size step from a random start can send training somewhere it never recovers from. A linear warm-up followed by a cosine decay is the most common schedule for transformers:

```python
import math

import matplotlib.pyplot as plt

def lr_at(step, total_steps, peak=1e-3, warmup=200, floor=0.1):
    """Linear warm-up to peak, then cosine decay to floor * peak at the last step."""
    if step < warmup:
        return peak * (step + 1) / warmup
    progress = (step - warmup) / max(1, total_steps - 1 - warmup)
    return peak * (floor + (1 - floor) * 0.5 * (1 + math.cos(math.pi * progress)))

total = 3000
rates = [lr_at(s, total) for s in range(total)]
plt.figure(figsize=(6, 3))
plt.plot(rates)
plt.xlabel("optimiser step")
plt.ylabel("learning rate")
plt.title("warm-up, then cosine decay")
plt.tight_layout()
plt.show()
print(f"step 0: {rates[0]:.2e}, step 199: {rates[199]:.2e}, step 1600: {rates[1600]:.2e}, last step: {rates[-1]:.2e}")
```

In PyTorch, wrap a function like this in `torch.optim.lr_scheduler.LambdaLR` (which multiplies the optimiser's base rate by what the function returns) and call `scheduler.step()` after every optimiser step, not every epoch.

When we ran it, training stopped after 23 epochs, with the best validation loss at epoch 19 and **about 89% test accuracy**. Your numbers will differ slightly: GPUs aren't perfectly deterministic, and the random seed only fixes so much. You'll see the validation loss improve sharply right after the scheduler halves the learning rate.

`copy.deepcopy(model.state_dict())` matters: a plain `model.state_dict()` returns references to the live weights, which keep changing as training continues.

## Saving and loading

Save the **state dict** (a dictionary of weight tensors), not the model object. To load, build the same architecture and load the weights into it:

```python static
torch.save(model.state_dict(), "fashion_mlp.pt")

restored = make_mlp().to(device)
restored.load_state_dict(torch.load("fashion_mlp.pt", map_location=device))
restored.eval()                                    # ready for predictions
```

`map_location` lets a model trained on a GPU load on a CPU-only machine, such as the API server you'll build in Phase 8.

### Checkpoints you can resume from

A Colab session can disconnect; a cloud GPU can be pre-empted; a long run will crash at some point. To **resume** training rather than restart it, a checkpoint needs more than the weights: the optimiser's state (Adam's running averages), the scheduler's position, the epoch, and the early-stopping bookkeeping. Without the optimiser state, Adam restarts from zero averages and the first steps after resuming are erratic.

```python static
def save_checkpoint(path, model, optimizer, scheduler, epoch, best_loss):
    torch.save({"model": model.state_dict(), "optimizer": optimizer.state_dict(),
                "scheduler": scheduler.state_dict(), "epoch": epoch, "best_loss": best_loss,
                "torch_rng": torch.get_rng_state()}, path)

def load_checkpoint(path, model, optimizer, scheduler):
    ckpt = torch.load(path, map_location=device)
    model.load_state_dict(ckpt["model"])
    optimizer.load_state_dict(ckpt["optimizer"])
    scheduler.load_state_dict(ckpt["scheduler"])
    torch.set_rng_state(ckpt["torch_rng"])
    return ckpt["epoch"] + 1, ckpt["best_loss"]        # the epoch to continue from

start_epoch, best_loss = load_checkpoint("last.pt", model, optimizer, scheduler)
for epoch in range(start_epoch, EPOCHS):
    ...
    save_checkpoint("last.pt", model, optimizer, scheduler, epoch, best_loss)
```

Save to Google Drive (or cloud storage), not the Colab machine's disk, which disappears with the session. Write to a temporary file and rename it, so a crash mid-save can't leave you with a corrupt checkpoint. `torch.load` uses `weights_only=True` by default, which refuses to unpickle arbitrary objects: only load checkpoints you trust, and keep them to tensors, numbers and dictionaries.

## Reproducibility

`torch.manual_seed(0)` fixes the initial weights and the shuffling order, so reruns on the same machine are close to identical. Pass a seeded `generator` to `random_split` so the train/validation split never changes between runs. That stops validation scores moving just because different images landed in the validation set.

## Practice in the notebook

1. Write `HousesDataset` for the course's house-price data, standardising the features with the training set's statistics.
2. Write `accuracy(logits, labels)`.
3. Experiment: add a second hidden layer, or change the learning rate, judging by validation accuracy.

:::exercise loops-schedule Warm-up and cosine decay
Write `lr_at(step, total_steps, peak, warmup, floor=0.0)` for steps numbered from 0. During the first `warmup` steps, the rate rises linearly: `peak * (step + 1) / warmup`. After that it follows a cosine from `peak` down to `floor * peak` at the last step (`total_steps - 1`): with `progress = (step - warmup) / (total_steps - 1 - warmup)`, the rate is `peak * (floor + (1 - floor) * 0.5 * (1 + cos(pi * progress)))`. With `warmup=0` there's no warm-up. Raise `ValueError` if `step` is negative or not below `total_steps`.

@@starter
import math

def lr_at(step, total_steps, peak, warmup, floor=0.0):
    return peak

@@solution
import math

def lr_at(step, total_steps, peak, warmup, floor=0.0):
    if step < 0 or step >= total_steps:
        raise ValueError("step must be in range(total_steps)")
    if step < warmup:
        return peak * (step + 1) / warmup
    progress = (step - warmup) / max(1, total_steps - 1 - warmup)
    return peak * (floor + (1 - floor) * 0.5 * (1 + math.cos(math.pi * progress)))

@@tests
import math

def test_warmup_is_linear():
    """Rises by equal steps to the peak"""
    assert math.isclose(lr_at(0, 100, 1e-3, 10), 1e-4)
    assert math.isclose(lr_at(4, 100, 1e-3, 10), 5e-4)
    assert math.isclose(lr_at(9, 100, 1e-3, 10), 1e-3)

def test_cosine_ends_at_floor():
    """Peak right after warm-up, halfway at the middle, floor at the last step"""
    assert math.isclose(lr_at(10, 101, 1.0, 10), 1.0)
    assert math.isclose(lr_at(55, 101, 1.0, 10), 0.5)
    assert math.isclose(lr_at(100, 101, 1.0, 10, floor=0.1), 0.1)

def test_no_warmup():
    """warmup=0 starts at the peak"""
    assert math.isclose(lr_at(0, 50, 2e-3, 0), 2e-3)

def test_bad_steps():
    """Steps outside the run are rejected"""
    for step in (-1, 100):
        try:
            lr_at(step, 100, 1e-3, 10)
        except ValueError:
            continue
        assert False, f"expected ValueError for step {step}"
:::

:::quiz loops-quiz Quick check
? You forget `model.eval()` before measuring test accuracy on a model with dropout. What happens?
- [x] Dropout stays active, so predictions are noisier and accuracy usually looks worse
- [ ] Nothing changes
- [ ] The model trains on the test set
> Always switch modes: `model.train()` for training, `model.eval()` for evaluation.

? Why accumulate `loss.item()` rather than `loss` in the training loop?
- [x] The tensor keeps its computation graph alive, wasting memory
- [ ] `.item()` is more accurate
- [ ] `loss` can't be added up
> `.item()` returns a plain Python float.

? What does `ReduceLROnPlateau` do?
- [x] Lowers the learning rate when the validation loss stops improving
- [ ] Stops training early
- [ ] Increases the batch size
> Smaller steps help the optimiser settle into a good solution.

? Your new model's loss won't go below 2.2 even when you train it on one batch of 32 images for 500 steps. What does that tell you?
- [x] There's a bug (labels, loss, zero_grad, frozen weights, learning rate): any working model can memorise 32 examples
- [ ] The model needs more data
- [ ] Train for more epochs on the full dataset
> Overfitting one batch is the quickest test that the training loop is wired correctly.

? Colab disconnected at epoch 14 of 30. What must your checkpoint have contained to resume properly?
- [x] The model, optimiser and scheduler state dicts, plus the epoch and early-stopping bookkeeping
- [ ] Just the model's state dict
- [ ] The whole Python session
> Adam's running averages and the schedule position are part of the training state.

? Why save `model.state_dict()` rather than the whole model with `torch.save(model)`?
- [x] The weights are portable; pickling the whole object ties the file to your exact code
- [ ] State dicts are encrypted
- [ ] `torch.save(model)` doesn't save the weights
> Rebuild the architecture in code, then load the weights into it.
:::
