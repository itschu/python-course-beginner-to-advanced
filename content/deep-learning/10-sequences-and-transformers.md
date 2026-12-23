---
title: Sequences and attention
summary: Recurrent networks and LSTMs for sequences, an honest LSTM forecast of currency volatility, attention and multi-head attention built from scratch, and how to choose a sequence model for a real problem.
minutes: 60
kind: lesson
colab: notebooks/07-09-sequences-and-transformers.ipynb
---

Prices, sensor readings, sentences and match histories are **sequences**: the order carries meaning. This lesson covers **recurrent networks**, which read a sequence one step at a time, and **attention**, which lets every position look at every other position at once. Attention is the core of the transformer, the architecture behind today's large language models, which [Transformers from scratch](/learn/deep-learning/transformers-from-scratch) builds piece by piece.

## Recurrent networks

A recurrent neural network (RNN) keeps a **hidden state** $h$, a vector summarising everything seen so far. At each step it combines the new input with the previous state, using the **same weights** at every step:

$$
h_t = \tanh(x_t W_x + h_{t-1} W_h + b)
$$

```python
import matplotlib.pyplot as plt
import numpy as np

rng = np.random.default_rng(0)
seq_len, n_in, n_hidden = 30, 1, 8
x = np.sin(np.linspace(0, 3 * np.pi, seq_len)).reshape(seq_len, n_in)   # one input series

W_x = rng.normal(0, 0.5, size=(n_in, n_hidden))
W_h = rng.normal(0, 0.3, size=(n_hidden, n_hidden))
b = np.zeros(n_hidden)

h = np.zeros(n_hidden)
states = []
for t in range(seq_len):
    h = np.tanh(x[t] @ W_x + h @ W_h + b)     # same weights at every step
    states.append(h)
states = np.array(states)

fig, axes = plt.subplots(2, 1, figsize=(7, 4), sharex=True)
axes[0].plot(x, "k")
axes[0].set_title("input sequence")
axes[1].imshow(states.T, aspect="auto", cmap="RdBu", vmin=-1, vmax=1)
axes[1].set_title("hidden state (8 units) over time")
axes[1].set_xlabel("time step")
fig.tight_layout()
plt.show()
print("final hidden state:", states[-1].round(3))
```

Training an RNN means backpropagating through every time step ("backpropagation through time"). Over long sequences the gradient passes through the same weights again and again, so it vanishes or explodes, the problem you saw in [Training deep networks well](/learn/deep-learning/training-deep-networks), and plain RNNs struggle to remember anything for long.

**LSTMs** (long short-term memory networks) fix this with a separate **cell state** and **gates**: small sigmoid layers that decide what to forget, what to add and what to output at each step. The cell state can carry information across many steps with little change. In PyTorch it's one line: `nn.LSTM(input_size, hidden_size, batch_first=True)`.

## An LSTM forecast, judged honestly

The notebook's first part trains an LSTM to forecast the volatility of the course's EUR/USD series over the next 20 days, from the last 60 days of absolute returns. (Phase 6 showed the direction of this random walk is unpredictable, but its volatility clusters.) It trains on 2015–2019, uses 2020 for early stopping, and tests on 2021–2024, against three baselines:

```python static
class VolLSTM(nn.Module):
    def __init__(self, hidden=32):
        super().__init__()
        self.lstm = nn.LSTM(input_size=1, hidden_size=hidden, batch_first=True)
        self.head = nn.Linear(hidden, 1)

    def forward(self, x):                        # x: (batch, 60 days, 1 feature)
        out, _ = self.lstm(x)                    # out: (batch, 60, hidden)
        return self.head(out[:, -1]).squeeze(1)  # forecast from the last day's hidden state
```

Test-period error (RMSE, in percentage points of annual volatility; lower is better), from our run:

| Forecast | Test RMSE |
| --- | --- |
| Constant: the training-period average | 2.66 |
| Linear regression on log 5-, 20- and 60-day volatility | 2.43 |
| Persistence: next 20 days = last 20 days | 2.35 |
| LSTM on the last 60 days | 2.24 |

Recent volatility clearly carries information: every model beats the constant. The LSTM came out best, about 5% below persistence. Is that a real edge? The test period contains only about 50 non-overlapping 20-day windows, so a gap of that size could come from luck, or from the random seed. Before believing it, you'd rerun with several seeds and test on more series. Deep sequence models really pay off with lots of data and rich inputs: many related series, text, sensor channels.

Two details from the notebook worth copying: the time-based split **drops the last 20 training rows** before each boundary, because their targets overlap the next period (Phase 6's leakage lesson), and the LSTM predicts **standardised log-volatility**, which keeps the target well scaled.

## Attention

Instead of squeezing a whole sequence through one hidden state, **attention** lets every position look directly at every other position. Each position produces three vectors from its input:

- a **query**: "what am I looking for?"
- a **key**: "what do I contain?"
- a **value**: "what do I pass on if selected?"

A position's output is a weighted average of all the values, weighted by how well its query matches each key:

$$
\text{Attention}(Q, K, V) = \text{softmax}\!\left(\frac{QK^\top}{\sqrt{d}}\right) V
$$

Dividing by $\sqrt{d}$ (the vector length) keeps the scores from growing with dimension, which would make the softmax too peaked.

```python
import matplotlib.pyplot as plt
import numpy as np

def softmax(z):
    e = np.exp(z - z.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)

def attention(Q, K, V, mask=None):
    scores = Q @ K.T / np.sqrt(Q.shape[-1])
    if mask is not None:
        scores = np.where(mask, scores, -np.inf)    # masked positions get zero weight
    weights = softmax(scores)
    return weights @ V, weights

tokens = ["the", "striker", "scored", "because", "she", "was", "unmarked"]
rng = np.random.default_rng(0)
d = 16
X = rng.normal(size=(len(tokens), d))                       # stand-in token embeddings
W_q, W_k, W_v = (rng.normal(0, d ** -0.5, size=(d, d)) for _ in range(3))
Q, K, V = X @ W_q, X @ W_k, X @ W_v                         # learned projections in a real model

out, weights = attention(Q, K, V)
causal = np.tril(np.ones((len(tokens), len(tokens)), dtype=bool))   # position i sees 0..i
_, causal_weights = attention(Q, K, V, mask=causal)

fig, axes = plt.subplots(1, 2, figsize=(10, 4))
for ax, w, title in [(axes[0], weights, "full attention"), (axes[1], causal_weights, "causal (GPT-style)")]:
    ax.imshow(w, cmap="Blues", vmin=0)
    ax.set_xticks(range(len(tokens)), tokens, rotation=45)
    ax.set_yticks(range(len(tokens)), tokens)
    ax.set_title(title)
fig.tight_layout()
plt.show()
print("output shape:", out.shape, "| each row of weights sums to 1:", np.allclose(weights.sum(axis=1), 1))
```

The weights here come from random projections, so they're meaningless. In a trained model, the row for "she" would put high weight on "striker": attention is how a model links a pronoun to its noun, or a verb to its subject, however far apart they are. The **causal mask** stops each position seeing later ones, which is what a model generating text one token at a time needs.

## Multi-head attention

One attention operation produces one set of weights per position, so it can track one kind of relationship at a time. **Multi-head attention** runs several in parallel. The projected queries, keys and values (each of width $d$) are split into $h$ heads of width $d / h$; each head attends separately, with its own scaling by $\sqrt{d / h}$; and the heads' outputs are concatenated and mixed by one more matrix $W_o$. In a trained model, one head might link pronouns to nouns while another tracks the previous word. Splitting costs nothing extra: $h$ heads of width $d/h$ do the same arithmetic as one head of width $d$. You'll write it in the checkpoint at the end of this phase, and the notebook checks a PyTorch version against `nn.MultiheadAttention`.

Attention alone ignores order: shuffle the inputs and each output stays the same. Add position information, an MLP after the attention, residual connections and layer normalisation, and you have a **transformer block**. Stack blocks with a causal mask and train them to predict the next token, and you have a GPT. That's the subject of [Transformers from scratch](/learn/deep-learning/transformers-from-scratch).

## Choosing a sequence model at work

Recurrent networks have largely given way to transformers for text, but "use a transformer" isn't the answer to every sequence problem:

| Problem | Usual first choice | Why |
| --- | --- | --- |
| Daily sales for 500 products | Lag and calendar features with gradient boosting (Phase 6's [Demand forecasting](/learn/applied-ml/demand-forecasting)) | Short, noisy series; boosting with good features is hard to beat and easy to explain |
| A card's last 50 transactions, to score fraud | Hand-made window features (counts, amounts, time since last) with boosting; a GRU or transformer over the raw sequence once you have millions of labelled cards | Features are cheap and fast to serve; sequence models pay off at scale |
| Vibration readings from a pump, at 1,000 per second | 1-D convolutions or spectral features, then a small classifier | Local patterns in long, regular signals |
| Customer messages, contracts, support chats | A pretrained transformer | Language needs context and world knowledge that only pretraining gives |
| A low-power device with a tight memory budget | A small GRU or 1-D CNN | Constant memory per step, no growing attention cache |

Whatever you choose, the volatility example's discipline applies: time-ordered splits, a gap where targets overlap, simple baselines, and several seeds before you believe a small win.

## Practice

:::exercise seq-attention Scaled dot-product attention
Write `attention(Q, K, V, mask=None)` in NumPy for 2-D arrays: `Q` is `(n_queries, d)`, `K` is `(n_keys, d)` and `V` is `(n_keys, d_v)`. Compute the scores $QK^\top / \sqrt{d}$; where `mask` (a boolean array of shape `(n_queries, n_keys)`) is `False`, set the score to `-inf`; apply a row-wise softmax; and return the tuple `(weights @ V, weights)`.

@@starter
import numpy as np

def attention(Q, K, V, mask=None):
    return V, None

@@solution
import numpy as np

def attention(Q, K, V, mask=None):
    scores = Q @ K.T / np.sqrt(Q.shape[-1])
    if mask is not None:
        scores = np.where(mask, scores, -np.inf)
    scores = scores - scores.max(axis=1, keepdims=True)
    weights = np.exp(scores)
    weights = weights / weights.sum(axis=1, keepdims=True)
    return weights @ V, weights

@@tests
import numpy as np

def test_uniform_when_keys_equal():
    """Identical keys get equal weight, so the output is the mean value"""
    Q = np.array([[1.0, 2.0]])
    K = np.ones((3, 2))
    V = np.array([[0.0, 3.0], [3.0, 0.0], [6.0, 6.0]])
    out, w = attention(Q, K, V)
    assert np.allclose(w, 1 / 3) and np.allclose(out, [[3.0, 3.0]])

def test_matching_key_dominates():
    """A key that matches the query strongly gets almost all the weight"""
    Q = np.array([[10.0, 0.0]])
    K = np.array([[10.0, 0.0], [0.0, 10.0]])
    V = np.array([[1.0], [-1.0]])
    out, w = attention(Q, K, V)
    assert w[0, 0] > 0.999 and np.isclose(out[0, 0], 1.0, atol=1e-3)

def test_scaling_and_mask():
    """Scores are divided by sqrt(d), and masked keys get zero weight"""
    rng = np.random.default_rng(0)
    Q, K, V = rng.normal(size=(4, 8)), rng.normal(size=(4, 8)), rng.normal(size=(4, 3))
    mask = np.tril(np.ones((4, 4), dtype=bool))
    out, w = attention(Q, K, V, mask)
    scores = Q @ K.T / np.sqrt(8)
    expected = np.exp(scores[1, :2]) / np.exp(scores[1, :2]).sum()
    assert np.allclose(w[1, :2], expected) and np.allclose(w[1, 2:], 0)
    assert np.allclose(w[0], [1, 0, 0, 0]) and np.allclose(out[0], V[0])
:::

:::exercise seq-rnn An RNN forward pass
Write `rnn_forward(X, W_x, W_h, b)`. `X` has shape `(seq_len, n_in)`. Starting from a zero hidden state, apply $h_t = \tanh(x_t W_x + h_{t-1} W_h + b)$ at each step, and return all hidden states as an array of shape `(seq_len, n_hidden)`.

@@starter
import numpy as np

def rnn_forward(X, W_x, W_h, b):
    return np.zeros((len(X), W_h.shape[0]))

@@solution
import numpy as np

def rnn_forward(X, W_x, W_h, b):
    h = np.zeros(W_h.shape[0])
    states = []
    for x_t in X:
        h = np.tanh(x_t @ W_x + h @ W_h + b)
        states.append(h)
    return np.array(states)

@@tests
import numpy as np

def test_hand_example():
    """One hidden unit, values checkable by hand"""
    X = np.array([[1.0], [0.0], [2.0]])
    out = rnn_forward(X, np.array([[0.5]]), np.array([[1.0]]), np.array([0.0]))
    h1 = np.tanh(0.5)
    h2 = np.tanh(h1)
    h3 = np.tanh(1.0 + h2)
    assert out.shape == (3, 1) and np.allclose(out.ravel(), [h1, h2, h3])

def test_memory():
    """The final state depends on early inputs"""
    rng = np.random.default_rng(0)
    W_x, W_h, b = rng.normal(size=(2, 4)), rng.normal(0, 0.5, size=(4, 4)), np.zeros(4)
    X = rng.normal(size=(6, 2))
    changed = X.copy(); changed[0] += 1.0
    assert not np.allclose(rnn_forward(X, W_x, W_h, b)[-1], rnn_forward(changed, W_x, W_h, b)[-1])
:::

:::quiz seq-quiz Quick check
? Why do plain RNNs struggle with long sequences?
- [x] Gradients pass through the same weights at every step, so they vanish or explode
- [ ] They can only read sequences of 10 steps
- [ ] They don't share weights across time
> LSTMs add a cell state and gates to carry information further.

? In attention, why divide the scores by $\sqrt{d}$?
- [x] To stop the scores growing with vector length, which would make the softmax too sharp
- [ ] To make the weights sum to 1
- [ ] To save memory
> Dot products of long random vectors have large variance.

? A layer has model width 512 and 8 attention heads. Compared with a single head of width 512, the 8 heads:
- [x] Do about the same amount of arithmetic, but can learn 8 different attention patterns
- [ ] Do 8 times as much arithmetic
- [ ] See only an eighth of the sequence each
> Each head works on a 64-wide slice of the projections, and every head attends over the whole sequence.

? What does a causal mask do?
- [x] Stops each position attending to later positions
- [ ] Removes padding tokens
- [ ] Makes attention faster
> Needed for models that generate text one token at a time.

? Your LSTM's test error is slightly worse than a linear regression on three hand-made features. What should you conclude?
- [x] Keep the simpler model: the LSTM adds complexity without improving out-of-sample results
- [ ] The LSTM is better because it's a deep learning model
- [ ] Train the LSTM on the test set
> Only out-of-sample comparisons with baselines count.
:::
