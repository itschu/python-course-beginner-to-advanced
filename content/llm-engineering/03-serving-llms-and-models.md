---
title: Serving LLMs and models
summary: How language models are served in production, and what it costs. Hosted APIs against self-hosting with vLLM, llama.cpp or Ollama; time to first token versus throughput; why continuous batching wins; KV-cache memory and paging; quantisation for serving; cost per request and per user, with prompt caching and batch jobs; rate limits, fallbacks and circuit breakers; streaming to the browser; and privacy and data residency.
minutes: 80
kind: lesson
---

The support assistant from the last two lessons works and has passed its evaluation. Now three practical questions arrive at once. Finance wants to know what it will cost when all 6,000 customers can use it. The product manager wants the reply to start appearing in under a second. And the data protection officer wants to know where customers' messages go, and whether a model on the shop's own server would be safer.

Answering them needs the internals from [Transformers from scratch](/learn/deep-learning/transformers-from-scratch) (prefill, decode and the KV cache) and some arithmetic. This lesson is the arithmetic, plus the engineering around it: batching, caching, rate limits, fallbacks and streaming.

## Hosted API or your own model?

There are two ways to run a language model in production, and many teams use both.

| | Hosted API (Anthropic, OpenAI, Google, and others) | Self-hosted open model (vLLM, llama.cpp, Ollama) |
| --- | --- | --- |
| Quality | The most capable models are only available this way | Open models are good and improving, and a small one fine-tuned for a narrow task can be enough ([Fine-tuning with LoRA](/learn/deep-learning/fine-tuning-with-lora)) |
| Cost | Per token; nothing when idle | Per GPU-hour, busy or idle; cheap per token only at high, steady utilisation |
| Operations | None: the provider runs it | You run GPUs, drivers, upgrades, scaling, monitoring and on-call |
| Latency | Network round trip plus shared capacity; you can't tune the server | Can be very low on local hardware; you control batching and queueing |
| Data | Leaves your network under the provider's terms, retention and region options | Stays on your hardware |
| Limits | Rate limits per minute; model versions retired on the provider's schedule | Limited by your hardware; versions change when you choose |

The usual pattern: start on a hosted API (fastest to build, easiest to evaluate several models), measure, then self-host the parts where volume, latency, privacy or control justify the operational cost. Whichever you choose, the evaluation set from [Evaluating LLM systems](/learn/llm-engineering/evaluating-llm-systems) decides whether a cheaper or self-hosted model is good enough. Never swap models on price alone.

## Latency: time to first token and throughput

A request to a language model has two phases with very different costs:

- **Prefill** reads the whole prompt in one parallel pass and fills the KV cache. Its time grows with prompt length and sets the **time to first token (TTFT)**, plus any time spent queueing.
- **Decode** then produces one token per step. The time per output token (TPOT) is roughly constant for a given server load, so total time ≈ TTFT + output tokens × TPOT.

Users feel TTFT (is anything happening?) and reading speed (is it keeping up with me?). Operators care about **throughput**: total tokens per second across all users, which sets how many GPUs, or how much API rate limit, you need. They pull against each other: batching more users together raises throughput but makes each step slower.

Decode is limited by **memory bandwidth**, not arithmetic: each step reads every weight from GPU memory to produce one token per sequence. Reading the weights once for 32 sequences costs barely more than for one, so batching is close to free throughput. The question is how to batch. **Static batching** gathers a group of requests, runs them together, and starts the next group only when every request in the group has finished, so short replies wait for the longest one. **Continuous batching** (also called in-flight batching), used by vLLM, llama.cpp's server, and most modern servers, lets a request join the running batch at any decode step and leave as soon as it's done.

The simulation below sends the same 600 requests (arriving at random, about two a second, with replies of 20 to 400 tokens) to four servers. The step-time model is illustrative, not a benchmark of any real GPU: a decode step costs 20 ms plus 0.4 ms per sequence in the batch, and a prefill costs 50 ms.

```python
import numpy as np

def make_requests(n, rate_per_s, seed=1):
    rng = np.random.default_rng(seed)
    arrivals = np.cumsum(rng.exponential(1 / rate_per_s, n))
    return [(float(a), int(o)) for a, o in zip(arrivals, rng.integers(20, 400, n))]

def step_time(batch_size):
    return 0.020 + 0.0004 * batch_size      # illustrative: reading the weights dominates each step

PREFILL_S = 0.05

def simulate(requests, max_batch, continuous):
    t, i, waiting, active, done = 0.0, 0, [], [], []
    while i < len(requests) or waiting or active:
        while i < len(requests) and requests[i][0] <= t:      # requests that have arrived join the queue
            waiting.append(requests[i])
            i += 1
        if not active and not waiting:
            t = requests[i][0]
            continue
        if waiting and (continuous or not active):           # static batching only admits into an empty server
            joining, waiting = waiting[:max_batch - len(active)], waiting[max_batch - len(active):]
            if joining:
                t += PREFILL_S
                active += [{"arrived": a, "left": n, "first_token": t, "tokens": n} for a, n in joining]
        t += step_time(len(active))
        for seq in active:
            seq["left"] -= 1
        done += [(s["arrived"], s["first_token"], t, s["tokens"]) for s in active if s["left"] == 0]
        active = [s for s in active if s["left"] > 0]
    arrived, first, end, tokens = map(np.array, zip(*done))
    return {"tokens/s": tokens.sum() / (end.max() - arrived.min()),
            "TTFT p50": np.percentile(first - arrived, 50), "TTFT p95": np.percentile(first - arrived, 95),
            "total p95": np.percentile(end - arrived, 95)}

requests = make_requests(600, rate_per_s=2)
demand = sum(n for _, n in requests) / (requests[-1][0] - requests[0][0])
print(f"demand: about {demand:.0f} tokens/s\n")
print(f"{'server':<22}{'tokens/s':>9}{'TTFT p50':>10}{'TTFT p95':>10}{'total p95':>11}   (seconds)")
for name, max_batch, continuous in [("one at a time", 1, False), ("static batches of 16", 16, False),
                                    ("continuous, up to 16", 16, True), ("continuous, up to 64", 64, True)]:
    r = simulate(requests, max_batch, continuous)
    print(f"{name:<22}{r['tokens/s']:>9.0f}{r['TTFT p50']:>10.2f}{r['TTFT p95']:>10.2f}{r['total p95']:>11.2f}")
```

One request at a time can serve only about a tenth of the demand, so the queue grows without limit and people wait twenty minutes or more. Static batches of 16 serve about four-fifths of it, but each batch runs as long as its longest reply, so the server still can't keep up and the queue still grows. Continuous batching with the same 16 slots keeps up: the median request starts within a tenth of a second. Allowing 64 slots mostly helps the tail, because bursts no longer queue.

Two lessons carry over to any real system. **A server that can't keep up doesn't get a bit slower; its queue grows until something times out**, so capacity planning means comparing demand with throughput at peak, with headroom. And **the batch size you can actually run is limited by memory**, which is the next section.

## KV-cache memory decides how many users fit

Every sequence in the batch needs its KV cache in GPU memory for as long as it's running. From [Transformers from scratch](/learn/deep-learning/transformers-from-scratch):

$$
\text{KV bytes per token} = 2 \times \text{layers} \times \text{KV heads} \times \text{head size} \times \text{bytes per number}
$$

For a model shaped like Llama 3.1 8B in 16-bit numbers, that's 128 KiB per token. Older servers **reserved** the cache for a request's maximum possible length up front. If every request might run to 8,192 tokens, each reservation is 1 GiB, even though most conversations are a few hundred tokens long. vLLM's **PagedAttention** instead stores the cache in small fixed-size **blocks** (16 tokens by default), allocated as the sequence grows, like pages of virtual memory. The waste is at most one partly-filled block per sequence:

```python
import numpy as np

bytes_per_token = 2 * 32 * 8 * 128 * 2          # 32 layers, 8 KV heads of size 128, 2 bytes: 128 KiB
gpu, weights, reserve = 80e9, 16e9, 0.10        # an 80 GB GPU, 8B parameters in 16 bits, 10% for activations
free = gpu * (1 - reserve) - weights
max_len = 8_192

rng = np.random.default_rng(0)
lengths = np.clip(rng.lognormal(np.log(1_200), 0.6, 10_000).astype(int), 50, max_len)   # real conversation lengths
print(f"conversation length: median {np.median(lengths):.0f} tokens, 95th percentile {np.percentile(lengths, 95):.0f}")

reserved = int(free // (bytes_per_token * max_len))
block = 16
per_seq_paged = np.ceil(lengths / block) * block * bytes_per_token
paged = int(free // per_seq_paged.mean())
print(f"reserve {max_len:,} tokens each: {reserved} conversations at once")
print(f"paged in {block}-token blocks:   about {paged} conversations at once (on average)")
print(f"share of a full reservation actually used: {lengths.mean() / max_len:.0%}")
print(f"with the KV cache in 8-bit (fp8) numbers, paged: about {2 * paged}")
```

Paging lets several times as many conversations share the GPU, which is several times the batch size, and so several times the throughput, from the same hardware. Storing the cache in 8-bit numbers doubles it again, at some cost in quality that you measure on your evaluation set. When the cache does fill up, a paging server pauses or evicts sequences instead of crashing, and those requests' latency suffers, so monitor cache use alongside queue length.

## Quantisation for serving

Weights dominate memory and, because decode is memory-bound, they dominate speed too: halve the bytes per weight and each decode step reads half as much. **Quantisation** stores weights in fewer bits: 8-bit or 4-bit integers with a scale per row or per group of weights, instead of 16-bit floats. Here's 8-bit and 4-bit quantisation with a scale per output row, and the error it causes in a layer's output:

```python
import numpy as np

rng = np.random.default_rng(1)
W = rng.normal(0, 0.02, (1024, 1024)).astype(np.float32)       # one weight matrix
x = rng.normal(0, 1, (64, 1024)).astype(np.float32)            # a batch of activations

def quantise(W, bits):
    levels = 2 ** (bits - 1) - 1                                # 127 for 8 bits, 7 for 4 bits
    scale = np.abs(W).max(axis=1, keepdims=True) / levels       # one scale per output row
    q = np.clip(np.round(W / scale), -levels, levels).astype(np.int8)
    return q, scale

exact = x @ W.T
for bits in [8, 4]:
    q, scale = quantise(W, bits)
    approx = x @ (q * scale).T
    error = np.linalg.norm(approx - exact) / np.linalg.norm(exact)
    print(f"{bits}-bit: relative output error {error:.2%}")

for name, bytes_per_weight in [("16-bit", 2), ("8-bit", 1), ("4-bit", 0.5)]:
    print(f"8B-parameter model in {name}: {8e9 * bytes_per_weight / 1e9:.0f} GB of weights")
```

Per-row 4-bit rounding of a whole matrix is crude, and the error shows it. Production 4-bit formats (GPTQ, AWQ, and the GGUF formats llama.cpp uses) quantise small groups of weights with their own scales, and choose the rounding to minimise the error in each layer's output, which brings the quality loss down to a level you often can't detect on a task. "Often" is the key word: measure the quantised model on your own evaluation set before switching, especially for tasks with numbers or rare languages. You met 4-bit weights for training in QLoRA, in [Fine-tuning with LoRA](/learn/deep-learning/fine-tuning-with-lora); for serving, the same idea fits a bigger model, or more conversations, on each GPU.

## Running an open model yourself

The three common ways to serve an open model all expose an HTTP API compatible with OpenAI's Chat Completions format, so the client code is the same. These commands are static: they need a machine with the software installed, and vLLM needs a GPU. The flags shown are from each project's documentation in December 2026; check it for your version.

**vLLM**, for GPU servers and high throughput (continuous batching, PagedAttention, prefix caching):

```bash
uv pip install vllm --torch-backend=auto
vllm serve Qwen/Qwen2.5-1.5B-Instruct --max-model-len 8192 --gpu-memory-utilization 0.90 --enable-prefix-caching
# serves http://localhost:8000/v1/chat/completions
```

**llama.cpp's server**, for GGUF models (usually quantised) on CPUs, Apple silicon or GPUs:

```bash
llama-server -hf ggml-org/gemma-3-1b-it-GGUF --ctx-size 8192 --parallel 4 --port 8080
# -hf downloads the model from Hugging Face; --parallel sets the number of slots for continuous batching
```

**Ollama**, the simplest way to run a model on a laptop:

```bash
ollama pull gemma4:e2b
# the app (or `ollama serve` on Linux) serves http://localhost:11434, including /v1/chat/completions
```

Then any HTTP client can call it. With `httpx`, from [Calling APIs and web scraping](/learn/professional-python/calling-apis-and-web-scraping):

```python static
import httpx

response = httpx.post(
    "http://localhost:8000/v1/chat/completions",          # vLLM; Ollama is http://localhost:11434/v1/chat/completions
    json={"model": "Qwen/Qwen2.5-1.5B-Instruct",
          "messages": [{"role": "system", "content": "You sort customer messages..."},
                       {"role": "user", "content": "<ticket>my mug arrived chipped</ticket>"}],
          "max_tokens": 200},
    timeout=30.0,
)
response.raise_for_status()
print(response.json()["choices"][0]["message"]["content"])
```

The parameters that matter most when you serve: the maximum context length (shorter means more conversations fit), the share of GPU memory for weights and cache, the number of parallel sequences, the quantisation format, and prefix caching. Tune them with a load test that replays realistic traffic, watching TTFT and total latency at the 95th percentile, throughput, and KV-cache use.

## Cost per request and per user

Per-token prices make an API's cost easy to model, as long as you count the right tokens. A support conversation isn't one call: it's several, and each resends the system prompt, the tool definitions, the retrieved articles and the growing history. **Prompt caching** helps exactly here. Providers can cache the processed prefix of a prompt and reuse it when the next request starts with the same bytes. On Anthropic's API, cache reads are billed at a small fraction of the normal input price, while writing the cache costs a little more than normal input (1.25 times, for the default five-minute cache). The cached prefix must match exactly, byte for byte, so put the stable parts first (tools, system prompt, policy text) and the changing parts last.

```python static
response = client.messages.create(
    model="claude-sonnet-5-5",
    max_tokens=1024,
    system=[{"type": "text", "text": SYSTEM_PROMPT_AND_POLICIES,          # identical on every request
             "cache_control": {"type": "ephemeral"}}],                 # cache everything up to here (5 minutes)
    tools=TOOLS,
    messages=history + [{"role": "user", "content": question}],
)
u = response.usage
print(u.cache_creation_input_tokens, u.cache_read_input_tokens, u.input_tokens, u.output_tokens)
```

The cache lasts five minutes by default, renewed each time it's used, or an hour at a higher write price, and a prefix shorter than the model's minimum isn't cached at all (with no error). If `cache_read_input_tokens` stays at zero across requests, something in the prefix is changing: a timestamp in the system prompt is the classic culprit.

The cell below models one support conversation with three model calls, using the published December 2026 list prices for Claude Sonnet 5.5 (check the pricing page before relying on them):

```python
PRICE = {"input": 2.00, "cache_write": 2.50, "cache_read": 0.10, "output": 10.00}   # dollars per million tokens

def call_cost(prefix, rest, output, cached, first_call):
    """One request: `prefix` tokens that could be cached, `rest` that can't, and `output` tokens."""
    if not cached:
        return ((prefix + rest) * PRICE["input"] + output * PRICE["output"]) / 1e6
    prefix_price = PRICE["cache_write"] if first_call else PRICE["cache_read"]
    return (prefix * prefix_price + rest * PRICE["input"] + output * PRICE["output"]) / 1e6

def conversation_cost(cached, prefix=4_000, retrieved=1_200, turns=3, user=60, output=180):
    total, history = 0.0, 0
    for turn in range(turns):
        rest = retrieved + history + user
        total += call_cost(prefix, rest, output, cached, first_call=(turn == 0))
        history += user + output
    return total

for cached in [False, True]:
    c = conversation_cost(cached)
    print(f"{'with' if cached else 'without'} prompt caching: ${c:.4f} per conversation, ${c * 1000:.2f} per 1,000")

customers, conversations_per_month = 6_000, 0.4
monthly = conversation_cost(True) * customers * conversations_per_month
print(f"\n{customers:,} customers x {conversations_per_month} conversations a month: ${monthly:.2f} a month, "
      f"{monthly / customers * 100:.1f} cents per customer")
```

Here the cached prefix (4,000 tokens of instructions, policies and tool definitions) is reused within each conversation, cutting the cost by about a third; output tokens, at five times the input price, are most of what's left. In practice the cache is shared across conversations too, whenever requests arrive within its lifetime, so a busy assistant does better still. For work that doesn't need an answer straight away, like re-triaging last month's tickets or running the evaluation set, providers offer **batch APIs** at a discount: Anthropic's Message Batches API charges half price, and returns results within 24 hours (usually much sooner):

```python static
batch = client.messages.batches.create(requests=[
    {"custom_id": f"ticket-{t.ticket_id}",
     "params": {"model": "claude-haiku-5-5", "max_tokens": 200, "system": SYSTEM, "messages": build_messages(t)}}
    for t in tickets.itertuples()
])
# later: when client.messages.batches.retrieve(batch.id).processing_status == "ended",
# iterate client.messages.batches.results(batch.id) and match results to tickets by custom_id (they arrive in any order)
```

Self-hosting changes the shape of the cost: you pay for the GPU every hour whether it's busy or not. The cost per token is the hourly price divided by the tokens you actually serve in that hour, so it depends on **utilisation**. The price and throughput below are assumptions for illustration (check your cloud provider's prices, and measure throughput with a load test):

```python
gpu_per_hour = 2.50              # dollars per GPU-hour: an assumption
peak_tokens_per_s = 1_000        # output tokens per second when the server is busy: an assumption

for utilisation in [1.0, 0.5, 0.2]:
    tokens_per_hour = peak_tokens_per_s * 3600 * utilisation
    print(f"busy {utilisation:4.0%} of the time: ${gpu_per_hour / tokens_per_hour * 1e6:5.2f} per million output tokens")
```

A shop's traffic is busy in the evening and near zero at 4am, so average utilisation is low unless the GPU has other work. Add the engineers' time, and self-hosting usually pays off on cost only at large, steady volumes, or when privacy, latency or control require it.

## Rate limits and fallbacks

Hosted APIs limit how much you can send. Anthropic's, for example, are set per model class in requests per minute, input tokens per minute and output tokens per minute, enforced with a token bucket (the algorithm from [Caching and rate limiting](/learn/backend/caching-and-rate-limiting)), and a request over the limit gets a 429 response, usually with a `retry-after` header. By default, input tokens read from the cache don't count towards the input-token limit, which is one more reason to cache. Plan for limits in three layers:

1. **Smooth your own traffic**: a client-side token bucket and a queue in front of the model, so a burst of tickets is spread out rather than rejected; batch APIs for anything that can wait.
2. **Retry what's retryable**: 429s, 529 overloads and timeouts, with backoff and `retry-after` (the SDKs do a couple of retries by default).
3. **Fall back** when a provider stays unhealthy: to a smaller model, another region or provider, a self-hosted model, or a non-LLM path (a canned reply, or "we've passed this to the team"). Every fallback is a different system, so it needs its own evaluation, and its own rows in your dashboards.

A **circuit breaker** stops you hammering a provider that's failing: after several failures in a row it "opens" and skips that provider for a cool-down period, then lets one request through to test it.

```python
class Unavailable(Exception):
    pass

class Clock:
    def __init__(self):
        self.now = 0.0

class Provider:
    """A fake model provider that fails while `down` is true."""
    def __init__(self, name, clock):
        self.name, self.clock, self.down_until, self.calls, self.failed = name, clock, -1, 0, 0
    def complete(self, prompt):
        self.calls += 1
        if self.clock.now < self.down_until:
            self.failed += 1
            raise Unavailable(f"{self.name}: 529 overloaded")
        return f"[{self.name}] reply to {prompt!r}"

class Router:
    def __init__(self, providers, clock, threshold=3, cooldown_s=30.0):
        self.providers, self.clock, self.threshold, self.cooldown = providers, clock, threshold, cooldown_s
        self.failures = {p.name: 0 for p in providers}
        self.open_until = {p.name: -1.0 for p in providers}

    def complete(self, prompt):
        for p in self.providers:
            if self.clock.now < self.open_until[p.name]:
                continue                                            # circuit open: skip without calling
            try:
                reply = p.complete(prompt)
            except Unavailable:
                self.failures[p.name] += 1
                if self.failures[p.name] >= self.threshold:
                    self.open_until[p.name] = self.clock.now + self.cooldown
                continue
            self.failures[p.name] = 0
            return reply
        return "Sorry, the assistant is unavailable. We've passed your message to the team."

clock = Clock()
primary, backup = Provider("large-model", clock), Provider("small-model", clock)
router = Router([primary, backup], clock)
primary.down_until = 40                                            # the primary fails for the first 40 seconds

for second in range(0, 60, 5):
    clock.now = second
    print(f"t={second:>2}s  {router.complete('where is 210621?')}")
print(f"calls that reached the primary: {primary.calls}, of which failed: {primary.failed}")
```

The breaker opened after three failures (at 0, 5 and 10 seconds), so for the next 30 seconds requests went straight to the backup without first waiting on the failing primary. When the cool-down ended at t=40 the primary was healthy again and took over. Without the breaker, all eight requests during the outage would have waited for a failed call first; with it, three did. In a real outage the first test call after the cool-down may fail too, and the circuit simply opens again.

## Streaming to the browser

Streaming doesn't make a reply faster, but it shows the first words at the time to first token instead of after the whole reply, which is what makes an assistant feel responsive. [WebSockets and streaming](/learn/backend/websockets-and-streaming) built the relay: an endpoint that reads the model's stream and forwards tokens to the browser as server-sent events, and stops generating when the user leaves. With Claude's async SDK as the source:

```python static
import anthropic
from fastapi import FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent

client = anthropic.AsyncAnthropic()
app = FastAPI()

@app.post("/chat", response_class=EventSourceResponse)
async def chat(body: ChatIn):
    async with client.messages.stream(model="claude-sonnet-5-5", max_tokens=1024,
                                      system=SYSTEM, messages=body.messages) as stream:
        async for text in stream.text_stream:              # leaving this loop (the user closed the tab) stops the stream
            yield ServerSentEvent(data={"token": text}, event="token")
        final = await stream.get_final_message()
    yield ServerSentEvent(data={"stop_reason": final.stop_reason, "output_tokens": final.usage.output_tokens}, event="done")
```

Measure TTFT on the server (time from request to first token sent) and in the browser; log the final `usage` for costs; and send an `error` event the page can show if the stream fails part-way, because by then the HTTP status has already been sent.

## Privacy and data residency

Customer messages contain names, addresses, order details and sometimes things they shouldn't (card numbers pasted into chat). Before sending any of it to a model:

- **Know the terms.** Read the provider's data-use, retention and training policies, and sign the data processing agreement your organisation needs. Some providers offer zero-data-retention arrangements for eligible customers and features.
- **Choose where it runs.** Providers increasingly let you choose the region: Anthropic's API, for example, has an `inference_geo` setting to keep processing in the US, at a small price premium, and the major clouds offer models in specific regions. Self-hosting keeps everything on your own hardware, which is sometimes the only acceptable answer.
- **Send less.** Retrieve the two relevant articles, not the whole knowledge base; send the order lines the question needs, not the customer record.
- **Redact what the model doesn't need**, before it leaves your system, and log the redacted version:

```python
import re

PATTERNS = [
    ("CARD", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("PHONE", re.compile(r"(?:\+44\s?|\b0)\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,4}\b")),
    ("POSTCODE", re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b", re.I)),
]

def redact(text):
    for label, pattern in PATTERNS:
        text = pattern.sub(f"[{label}]", text)
    return text

message = ("Hi, order 210621 arrived smashed. Call me on 07700 900123 or jo.bloggs@example.com. "
           "I paid with 4929 1234 5678 9012, delivery to LS1 4AP.")
print(redact(message))
```

The order number survives, because the assistant needs it, and the card number, phone, email and postcode don't. Regular expressions miss things (a phone number written in words, a name), so treat redaction as one layer, and test it against real examples like any other component.

## Common mistakes

- **Averages for capacity.** Plan for the peak hour and the 95th-percentile request length, not the daily average.
- **Reserving maximum context for every request**, then wondering why only a few dozen users fit on a large GPU.
- **Quantising without evaluating.** 4-bit usually works; "usually" is measured on your task, not assumed.
- **A cache prefix that changes every request**: a timestamp or a user's name in the system prompt.
- **Counting one call per conversation** when the agent makes four, each resending the history.
- **Fallbacks nobody has evaluated.** The backup model will answer differently; put it through the same golden set.
- **Self-hosting for cost at low volume**: an idle GPU costs the same as a busy one.
- **Sending data you didn't need to.** Every field you send is a field you have to justify.

## How it's done at work

Teams track cost, tokens, latency percentiles and error rates per route, model and prompt version on a dashboard, with budgets and alerts. Load tests replay recorded traffic against a staging server before capacity changes. Model choice is revisited every few months, because prices fall and models improve, and the evaluation set makes switching a measured decision rather than a leap. Self-hosted serving is usually owned by a platform team that runs vLLM or a similar server behind the same internal API as the hosted providers, so applications can switch between them with a configuration change. Reviewers look for: prompt caching set up and verified in the usage numbers, limits and timeouts on every call, a fallback path with its own evaluation, and a data-flow diagram showing exactly what leaves the network.

## Practice

:::exercise serve-batching A continuous-batching scheduler
Simulate continuous batching in whole decode steps. Write `continuous_batching(requests, max_batch)`. `requests` is a list of `(arrival_step, output_tokens)` pairs in arrival order. At the start of each step `t` (from 0), every request with `arrival_step <= t` that hasn't started joins the batch, oldest first, while there are fewer than `max_batch` active requests. Then every active request produces one token. A request that has produced all its `output_tokens` finishes at the end of that step and frees its slot for the **next** step. Return a list of finish steps, one per request, in the input order: a request that runs in steps 3, 4 and 5 finishes at step 5.

@@starter
def continuous_batching(requests, max_batch):
    return [arrival + tokens - 1 for arrival, tokens in requests]

@@solution
def continuous_batching(requests, max_batch):
    finish = [None] * len(requests)
    left = [tokens for _, tokens in requests]
    next_up, active, t = 0, [], 0
    while any(f is None for f in finish):
        while next_up < len(requests) and requests[next_up][0] <= t and len(active) < max_batch:
            active.append(next_up)
            next_up += 1
        for i in active:
            left[i] -= 1
        for i in [i for i in active if left[i] == 0]:
            finish[i] = t
        active = [i for i in active if left[i] > 0]
        t += 1
    return finish

@@tests
def test_room_for_everyone():
    """With enough slots, each request runs from its arrival"""
    assert continuous_batching([(0, 3), (1, 2), (1, 1)], max_batch=4) == [2, 2, 1]

def test_waits_for_a_free_slot():
    """With one slot, requests run one after another, oldest first"""
    assert continuous_batching([(0, 3), (0, 2), (1, 1)], max_batch=1) == [2, 4, 5]

def test_joins_as_soon_as_a_slot_frees():
    """A short request leaving lets the next one in at the following step, without waiting for the long one"""
    out = continuous_batching([(0, 10), (0, 2), (0, 3)], max_batch=2)
    assert out == [9, 1, 4]

def test_idle_gaps():
    """A request arriving after the server went idle starts on arrival"""
    assert continuous_batching([(0, 1), (5, 2)], max_batch=2) == [0, 6]

def test_empty():
    """No requests, nothing to do"""
    assert continuous_batching([], max_batch=4) == []

@@hint
Keep `next_up` (the index of the first request not yet started), a list of active indices, and each request's tokens left. Each loop iteration is one step: admit, decrement, record finishes, remove, then `t += 1`.
:::

:::exercise serve-cost Cost per 1,000 requests with caching
Write `cost_per_1000(prefix_tokens, other_tokens, output_tokens, prices, hit_rate)`. Each request starts with `prefix_tokens` of cacheable prompt (system prompt, tools, policies), then `other_tokens` that are never cached, and produces `output_tokens`. A share `hit_rate` (0 to 1) of requests find the prefix in the cache and pay `prices["cache_read"]` for it; the rest write it to the cache and pay `prices["cache_write"]`. If `hit_rate` is `None`, caching is off and the prefix is ordinary input at `prices["input"]`. `other_tokens` are billed at `prices["input"]` and output at `prices["output"]`. Prices are in dollars per **million** tokens. Return the expected dollars per 1,000 requests, rounded to 4 decimal places. Raise `ValueError` if `hit_rate` is outside 0 to 1.

@@starter
def cost_per_1000(prefix_tokens, other_tokens, output_tokens, prices, hit_rate):
    return 0.0

@@solution
def cost_per_1000(prefix_tokens, other_tokens, output_tokens, prices, hit_rate):
    if hit_rate is None:
        prefix_cost = prefix_tokens * prices["input"]
    elif 0 <= hit_rate <= 1:
        prefix_cost = prefix_tokens * (hit_rate * prices["cache_read"] + (1 - hit_rate) * prices["cache_write"])
    else:
        raise ValueError("hit_rate must be between 0 and 1")
    per_request = (prefix_cost + other_tokens * prices["input"] + output_tokens * prices["output"]) / 1e6
    return round(per_request * 1000, 4)

@@tests
P = {"input": 2.00, "cache_write": 2.50, "cache_read": 0.10, "output": 10.00}

def test_no_caching():
    """5,000 input and 200 output tokens: $0.012 a request, $12 per 1,000"""
    assert cost_per_1000(4000, 1000, 200, P, None) == 12.0

def test_all_hits_and_all_misses():
    """Every hit: the prefix costs a twentieth. Every miss: it costs 25% more than input"""
    assert cost_per_1000(4000, 1000, 200, P, 1.0) == 4.4
    assert cost_per_1000(4000, 1000, 200, P, 0.0) == 14.0

def test_partial_hits():
    """A 90% hit rate"""
    expected = round((4000 * (0.9 * 0.10 + 0.1 * 2.50) + 1000 * 2.00 + 200 * 10.00) / 1e6 * 1000, 4)
    assert cost_per_1000(4000, 1000, 200, P, 0.9) == expected

def test_bad_rate():
    """Hit rates outside 0..1 are a mistake"""
    for bad in [-0.1, 1.5]:
        try:
            cost_per_1000(1, 1, 1, P, bad)
        except ValueError:
            continue
        assert False, "expected ValueError"

@@hint
Work out one request's cost in dollars (tokens times price, divided by a million), multiply by 1,000, then round.
:::

:::exercise serve-paged How many conversations fit?
Write two functions about KV-cache memory, where `bytes_per_token` is the cache size of one token and `free_bytes` is the GPU memory left for the cache.

- `reserved_capacity(free_bytes, bytes_per_token, max_len)`: how many conversations fit if each reserves `max_len` tokens up front.
- `paged_admitted(free_bytes, bytes_per_token, lengths, block=16)`: admit conversations from `lengths` (their actual token counts) in order, each taking whole blocks of `block` tokens (a 17-token conversation needs 2 blocks of 16). Stop at the first conversation that doesn't fit, and return how many were admitted.

Both return ints.

@@starter
def reserved_capacity(free_bytes, bytes_per_token, max_len):
    return 0

def paged_admitted(free_bytes, bytes_per_token, lengths, block=16):
    return 0

@@solution
import math

def reserved_capacity(free_bytes, bytes_per_token, max_len):
    return int(free_bytes // (bytes_per_token * max_len))

def paged_admitted(free_bytes, bytes_per_token, lengths, block=16):
    used, admitted = 0, 0
    for n in lengths:
        need = math.ceil(n / block) * block * bytes_per_token
        if used + need > free_bytes:
            break
        used += need
        admitted += 1
    return admitted

@@tests
KIB128 = 131_072

def test_reserved():
    """56 GB free, 1 GiB per 8K reservation: 52 conversations"""
    assert reserved_capacity(56e9, KIB128, 8192) == 52
    assert reserved_capacity(1e9, KIB128, 8192) == 0

def test_blocks_round_up():
    """17 tokens need two 16-token blocks"""
    assert paged_admitted(32 * 100, 100, [17]) == 1
    assert paged_admitted(32 * 100 - 1, 100, [17]) == 0

def test_stops_at_first_that_does_not_fit():
    """Admission is in order and stops, even if a later short one would fit"""
    assert paged_admitted(16 * 3 * 10, 10, [16, 16, 40, 1]) == 2

def test_many_short_conversations():
    """Short real conversations fit far more than reservations"""
    free = 56e9
    assert paged_admitted(free, KIB128, [1200] * 1000) == 356
    assert reserved_capacity(free, KIB128, 8192) == 52

@@hint
`math.ceil(n / block) * block` rounds a length up to whole blocks. Keep a running total of bytes used.
:::

:::exercise serve-breaker A fallback router with a circuit breaker
Write a class `FallbackRouter(providers, clock, threshold=3, cooldown_s=30.0)`. `providers` is a list of `(name, function)` pairs in order of preference; each function takes a prompt and returns a reply, or raises an exception when the provider fails. `clock` is a function returning the current time in seconds. The method `complete(prompt)` returns `(name, reply)` from the first provider that succeeds, skipping any provider whose circuit is open. If none succeeds, it returns `(None, "fallback")`.

Circuit rules, per provider: count **consecutive** failures; when the count reaches `threshold`, the circuit opens until `clock() + cooldown_s`, and the count resets to 0. While `clock()` is before that time, the provider is skipped without being called. After it, the provider is tried again. A success resets the count.

@@starter
class FallbackRouter:
    def __init__(self, providers, clock, threshold=3, cooldown_s=30.0):
        self.providers = providers

    def complete(self, prompt):
        name, fn = self.providers[0]
        return name, fn(prompt)

@@solution
class FallbackRouter:
    def __init__(self, providers, clock, threshold=3, cooldown_s=30.0):
        self.providers, self.clock = providers, clock
        self.threshold, self.cooldown = threshold, cooldown_s
        self.failures = {name: 0 for name, _ in providers}
        self.open_until = {name: float("-inf") for name, _ in providers}

    def complete(self, prompt):
        for name, fn in self.providers:
            if self.clock() < self.open_until[name]:
                continue
            try:
                reply = fn(prompt)
            except Exception:
                self.failures[name] += 1
                if self.failures[name] >= self.threshold:
                    self.open_until[name] = self.clock() + self.cooldown
                    self.failures[name] = 0
                continue
            self.failures[name] = 0
            return name, reply
        return None, "fallback"

@@tests
class Fake:
    def __init__(self, name, fail_until=-1):
        self.name, self.fail_until, self.calls = name, fail_until, 0
    def __call__(self, prompt):
        self.calls += 1
        if now[0] < self.fail_until:
            raise RuntimeError("529")
        return f"{self.name}:{prompt}"

now = [0.0]
def clock():
    return now[0]

def test_prefers_the_first():
    """A healthy primary answers"""
    now[0] = 0
    r = FallbackRouter([("big", Fake("big")), ("small", Fake("small"))], clock)
    assert r.complete("hi") == ("big", "big:hi")

def test_falls_back_and_opens():
    """After 3 consecutive failures the primary is skipped until the cool-down ends"""
    now[0] = 0
    big, small = Fake("big", fail_until=100), Fake("small")
    r = FallbackRouter([("big", big), ("small", small)], clock, threshold=3, cooldown_s=30)
    for t in [0, 1, 2]:
        now[0] = t
        assert r.complete("x") == ("small", "small:x")
    assert big.calls == 3
    now[0] = 31
    r.complete("x")
    assert big.calls == 3, "the circuit is open until t=32"
    now[0] = 32
    r.complete("x")
    assert big.calls == 4, "after the cool-down the primary is tried again"

def test_success_resets_the_count():
    """Failures must be consecutive"""
    now[0] = 0
    flaky = iter([RuntimeError, "ok", RuntimeError, RuntimeError, "ok"])
    def primary(prompt):
        item = next(flaky)
        if item is RuntimeError:
            raise RuntimeError("busy")
        return item
    r = FallbackRouter([("big", primary), ("small", Fake("small"))], clock, threshold=3)
    results = [r.complete("x")[0] for _ in range(5)]
    assert results == ["small", "big", "small", "small", "big"]

def test_everything_down():
    """No provider succeeds: a safe fallback, not an exception"""
    now[0] = 0
    r = FallbackRouter([("a", Fake("a", 10)), ("b", Fake("b", 10))], clock)
    assert r.complete("x") == (None, "fallback")

@@hint
Keep two dicts keyed by provider name: consecutive failures, and the time each circuit stays open until (start with minus infinity).
:::

:::quiz serving-quiz Check your judgement
? Users complain the assistant takes four seconds before any text appears, though replies stream at a good speed. What do you look at first?
- [ ] The number of output tokens
- [x] Time to first token: queueing, prompt length (prefill) and network, and whether prompt caching is working
- [ ] The model's maximum output length
> Streaming speed is decode; the wait before the first token is queueing plus prefill. Long uncached prompts are a common cause.

? An 80 GB GPU serving an 8B model handles only about 50 conversations at once, though most are under 1,500 tokens. The server reserves 8,192 tokens of KV cache per request. What helps most?
- [x] A paged KV cache that allocates blocks as conversations grow, and a maximum length that fits real traffic
- [ ] A faster CPU
- [ ] More output tokens per request
> Reserving the maximum for every request wastes most of the cache. Paging fits several times as many.

? Your prompt-caching dashboard shows `cache_read_input_tokens` is always zero. What's the likeliest cause?
- [ ] Caching only works on weekends
- [x] Something early in the prompt changes on every request, such as a timestamp or the user's name in the system prompt, or the prefix is below the minimum length
- [ ] The output is too long
> Caching is an exact prefix match. Put the stable parts first and keep them byte-for-byte identical.

? Self-hosting looks cheaper than the API on paper: $0.69 against $10 per million output tokens. What's missing from the comparison?
- [ ] Nothing
- [x] Utilisation (the GPU costs the same when idle), the engineers who run it, and whether the open model passes the same evaluation
- [ ] The cost of electricity only
> Per-token self-hosting cost assumes the GPU is busy all the time. Real traffic has peaks and quiet hours.

? The primary model provider is returning 529 errors for ten minutes. What should a well-built assistant do?
- [ ] Retry each request until it works
- [ ] Show the error to the customer
- [x] Open a circuit breaker for that provider, use an evaluated fallback (another model, or a "we'll get back to you" path), and alert someone
> Retrying a provider that's down adds load and latency. Fail over to something you've tested.
:::

## What's next

You've built every part of an LLM application: validated output, tools with limits, evaluation, and serving. [Project: a customer-support assistant](/learn/llm-engineering/project-support-assistant) puts them together into one system that answers from the shop's help centre, looks up orders, requests refunds with approval, knows when to hand over to a person, and has to pass an evaluation set before release.
