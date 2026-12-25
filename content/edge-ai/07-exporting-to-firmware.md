---
title: Exporting a model to firmware
summary: Generate Rust source code containing the quantized model and its check vectors, so the firmware compiles the model in, with no files, parsing or heap.
minutes: 45
kind: lesson
---

On a microcontroller there's no file system to load `model.onnx` from, and no room for a parser. The simplest and most robust approach is to **compile the model into the firmware**: generate source code where every weight is a constant.

```rust static
// model.rs (generated: do not edit by hand)
pub static CLASSES: [&str; 4] = ["circle", "idle", "shake", "wave"];
pub static MEAN: [i64; 5] = [227410, 93876, 43624, 9, 12];
pub static W1: [[i8; 5]; 8] = [[-39, -69, 29, 19, 60], /* ... */];
// ...
```

Immutable `static` tables live in **flash** (the `.rodata` section), not RAM: on the Pico, flash is 2 MB and RAM only 264 KB, so this matters. The compiler also checks every array's length against its type, so a model with the wrong shape doesn't even build.

Why `static` and not `const`? A `const` has no address of its own: it's substituted at every place it's used, like a macro, and each use is a fresh value. For a scalar (`SHIFT`, `H_MULT`) that's exactly right. For a large table it's a risk: depending on how it's used and the optimisation level, the copy can be built on the stack (a 20 KB weight table copied onto a 4 KB stack is a crash, not a compile error), or duplicated in flash for each use. A `static` is one object at one address, read in place. Generate tables as `static`, and keep `const` for scalars and small arrays.

TensorFlow Lite Micro does the same thing with C: `xxd -i model.tflite > model.h` turns the model file into a C byte array that the firmware compiles in.

## Generating the code

Code generation is just string formatting. The important parts:

- a header comment saying the file is generated, from which training run, and how to regenerate it,
- the exact types the firmware expects (`i8` weights, `i32` biases, `i64` for the input multipliers), with tables as `static` and scalars as `const`,
- **check vectors**: a few inputs with the outputs Python computed, which the firmware's tests (and even the firmware at boot) verify. If the Rust implementation drifts from Python, the build or the boot fails loudly.

```python
import numpy as np

def rust_array(name, values, ty):
    """A Rust `pub static` table for a 1-D or 2-D array of numbers."""
    arr = np.asarray(values)
    if arr.ndim == 1:
        body = ", ".join(str(int(v)) for v in arr)
        return f"pub static {name}: [{ty}; {len(arr)}] = [{body}];"
    rows = ",\n".join("    [" + ", ".join(str(int(v)) for v in row) + "]" for row in arr)
    return f"pub static {name}: [[{ty}; {arr.shape[1]}]; {arr.shape[0]}] = [\n{rows},\n];"

print(rust_array("B2", [1712, -653, 430, -17], "i32"))
print(rust_array("W2", [[-67, -91, 97], [-22, -116, -64]], "i8"))
```

## The full export

This cell repeats the training and quantization from [Quantization: from float32 to int8](/learn/edge-ai/quantization), then writes the complete `model.rs`:

```python
import math
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

N, SHIFT = 40, 24
ROUND = 1 << (SHIFT - 1)

def features(counts):
    out = []
    for axis in range(3):
        x = [int(v) for v in counts[:, axis]]
        s, sq = sum(x), sum(v * v for v in x)
        out.append(math.isqrt(N * sq - s * s))
    for axis in range(2):
        x = [int(v) for v in counts[:, axis]]
        s = sum(x)
        d = [N * v - s for v in x]
        out.append(sum(1 for a, b in zip(d, d[1:]) if a * b < 0))
    return out

df = pd.read_csv("data/gestures.csv")
windows = [w for _, w in df.groupby("window")]
X = np.array([features(np.round(w[["ax", "ay", "az"]].to_numpy() * 16384).astype(int)) for w in windows])
y = np.array([w.gesture.iloc[0] for w in windows])
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, random_state=0, stratify=y)
scaler = StandardScaler().fit(X_train)
mlp = MLPClassifier(hidden_layer_sizes=(8,), max_iter=4000, random_state=1).fit(scaler.transform(X_train), y_train)
W1, b1, W2, b2 = mlp.coefs_[0].T, mlp.intercepts_[0], mlp.coefs_[1].T, mlp.intercepts_[1]
Z = scaler.transform(X_train)
s_x, s_w1, s_w2 = np.abs(Z).max() / 127, np.abs(W1).max() / 127, np.abs(W2).max() / 127
s_h = np.maximum(0, Z @ W1.T + b1).max() / 127
model = {
    "MEAN": (np.round(scaler.mean_).astype(int), "i64"),
    "IN_MULT": (np.round((1 << SHIFT) / (scaler.scale_ * s_x)).astype(int), "i64"),
    "W1": (np.round(W1 / s_w1).astype(int), "i8"),
    "B1": (np.round(b1 / (s_x * s_w1)).astype(int), "i32"),
    "W2": (np.round(W2 / s_w2).astype(int), "i8"),
    "B2": (np.round(b2 / (s_h * s_w2)).astype(int), "i32"),
}
h_mult = int(round((1 << SHIFT) * s_x * s_w1 / s_h))

def rust_array(name, values, ty):
    arr = np.asarray(values)
    if arr.ndim == 1:
        return f"pub static {name}: [{ty}; {len(arr)}] = [{', '.join(str(int(v)) for v in arr)}];"
    rows = ",\n".join("    [" + ", ".join(str(int(v)) for v in row) + "]" for row in arr)
    return f"pub static {name}: [[{ty}; {arr.shape[1]}]; {arr.shape[0]}] = [\n{rows},\n];"

classes = ", ".join(f'"{c}"' for c in mlp.classes_)
lines = [
    "// Generated by the Phase 14 export cell. Do not edit: retrain and re-export instead.",
    f"// MLP 5-8-4: {sum(model[k][0].size for k in ('W1', 'B1', 'W2', 'B2'))} parameters (int8 weights, int32 biases),",
    f"// plus input standardisation folded into MEAN and IN_MULT. Fixed-point shift {SHIFT}.",
    f"pub static CLASSES: [&str; 4] = [{classes}];",
    f"pub const SHIFT: u32 = {SHIFT};",
    f"pub const H_MULT: i64 = {h_mult};",
]
lines += [rust_array(name, values, ty) for name, (values, ty) in model.items()]
checks = X_test[:3]
lines.append(rust_array("CHECK_FEATURES", checks, "i64"))
lines.append(f"// expected classes for CHECK_FEATURES: {[str(c) for c in mlp.predict(scaler.transform(checks))]}")
print("\n".join(lines))
```

In a real project this cell would be a script in your repository (`train.py`) that writes `firmware/src/model.rs` directly, run by CI whenever the training data changes, so the model in the firmware is always traceable to a commit.

:::warning Keep the feature code in sync
The model is only half of what you deploy: the **feature code** must match training exactly. Keep one written specification of every feature (window size, sample rate, units, the exact formulas), write the Python and Rust versions from it, and test them against each other with check vectors, raw window included (the project does this).
:::

## Practice

:::exercise tinyml-rust-export Generate Rust tables
Write `rust_array(name, values, ty)` producing exactly:

- 1-D: `pub static NAME: [ty; n] = [1, 2, 3];`
- 2-D: `pub static NAME: [[ty; cols]; rows] = [` then one line per row, indented by 4 spaces, each ending in a comma, like `    [1, 2],`, then `];` on its own line.

Values are integers (use `int(v)`). Then write `export(model)` where `model` is a dict `{name: (values, ty)}`; return all the arrays joined with newlines, in the dict's order.

@@starter
import numpy as np

def rust_array(name, values, ty):
    pass

def export(model):
    pass

@@solution
import numpy as np

def rust_array(name, values, ty):
    arr = np.asarray(values)
    if arr.ndim == 1:
        body = ", ".join(str(int(v)) for v in arr)
        return f"pub static {name}: [{ty}; {len(arr)}] = [{body}];"
    rows = "".join("    [" + ", ".join(str(int(v)) for v in row) + "],\n" for row in arr)
    return f"pub static {name}: [[{ty}; {arr.shape[1]}]; {arr.shape[0]}] = [\n{rows}];"

def export(model):
    return "\n".join(rust_array(name, values, ty) for name, (values, ty) in model.items())

@@tests
import numpy as np

def test_1d():
    """A 1-D array"""
    assert rust_array("B2", [1712, -653, 430], "i32") == "pub static B2: [i32; 3] = [1712, -653, 430];"

def test_2d():
    """A 2-D array, one row per line"""
    expected = "pub static W: [[i8; 2]; 3] = [\n    [1, -2],\n    [3, 4],\n    [-5, 6],\n];"
    assert rust_array("W", [[1, -2], [3, 4], [-5, 6]], "i8") == expected

def test_numpy_ints():
    """Works with numpy integer arrays"""
    assert rust_array("M", np.array([7, 8], dtype=np.int64), "i64") == "pub static M: [i64; 2] = [7, 8];"

def test_export():
    """Exports several arrays in order"""
    text = export({"A": ([1], "u8"), "B": ([[2]], "i8")})
    assert text == "pub static A: [u8; 1] = [1];\npub static B: [[i8; 1]; 1] = [\n    [2],\n];"

@@hint
`np.asarray(values).ndim` tells you whether it's 1-D or 2-D; `arr.shape` gives `(rows, cols)`.
:::

:::quiz tinyml-export-check Quick check
? Why generate the weight tables as `static` rather than `const`?
- [x] A `static` is one read-only object in flash, read in place; a `const` is copied at each use, and a large copy can end up on the stack
- [ ] `const` arrays are stored in RAM at boot
- [ ] `static` arrays can be changed at run time
> Immutable statics live once in flash. Keep `const` for scalars and small arrays.

? What's the purpose of check vectors in the exported file?
- [x] Tests (or the firmware itself) can verify the Rust implementation matches Python exactly
- [ ] They improve accuracy
- [ ] They calibrate the sensor
> Mismatched preprocessing is the most common deployment bug.

? What else must match exactly between training and firmware, besides the weights?
- [ ] The Python version
- [x] The feature computation: window size, sample rate, units and formulas
- [ ] The random seed
> The model only makes sense for inputs computed the same way as in training.
:::
