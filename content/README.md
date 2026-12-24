# Course content

Lessons are Markdown files in `content/<phase-slug>/NN-lesson-slug.md`. The number sets the order;
the slug is the URL. Phase titles, outcomes and resources live in `curriculum.ts`.

Electives (optional mini-courses, listed in `electives` in `curriculum.ts`) work the same way, in
`content/<elective-slug>/`. Each elective has one `language`: every lesson must set it in the frontmatter, and
code blocks in any other language are rejected by both the site and the validator. They're served at
`/electives/<slug>`, and only signed-in learners who choose to take an elective can open its lessons.

The mobile course lives in `content/mobile/`: its phases are listed in `content/mobile/curriculum.ts`, and its
lessons in `content/mobile/<phase-slug>/`. Every course is registered in `content/courses.ts`. Phase slugs must be
unique across courses, because they're the first half of every lesson's progress key. See
[React Native lessons](#react-native-lessons-the-mobile-course) below.

After editing, run `npm run validate` to execute every example and exercise. See
[Checking lessons](#checking-lessons) for the faster ways to check one phase or lesson.

## Frontmatter

```yaml
---
title: Variables and types
summary: One sentence shown under the title and in lesson lists.
minutes: 40
kind: lesson        # lesson | project | checkpoint
colab: notebooks/07-02-pytorch-tensors.ipynb   # optional "Open in Colab" button
language: rust      # optional: the language of this lesson's exercises: python (default), rust or tsx
crates: true        # optional, Rust only: the lesson's Rust exercises and cells may use crates (see Rust cells)
---
```

## Blocks

Ordinary Markdown works, including tables, `$inline$` and `$$display$$` maths.

### Code cells

````markdown
```python
print("Every python block is an editable, runnable cell")
```

```python static
# Shown with highlighting but not runnable (e.g. code that needs a GPU or a terminal)
```

```python expect-error
print(undefined)   # runnable; the validator expects it to raise
```

```python expect-warning
# runnable; the validator allows it to print a warning (all other warnings fail validation)
```
````

Each cell runs in a fresh namespace, so examples must be self-contained. Files in
`public/data/` can be opened as `"data/<name>"`. `input()` is not available in the browser.
Write FastAPI endpoints as `async def` (the browser has no threads).

### Rust cells

````markdown
```rust
fn main() {
    println!("Every rust block is an editable cell that runs on the Rust Playground");
}
```

```rust crates
// Runnable, and may use the crates listed below (the Playground has them)
use serde::Serialize;
```

```rust static
// Highlighted only: code that needs other crates, several files, or a microcontroller
```
````

`expect-error` and `expect-warning` work as for Python. Runnable Rust needs a `fn main()` and must compile without
warnings (the validator compiles it with the local `rustc`, edition 2024). A lesson can mix Python and Rust cells.

Runnable Rust may only use the standard library unless it's marked `crates`: a cell with ```` ```rust crates ````, or
every cell and exercise of a lesson with `crates: true` in its frontmatter (the only way to mark exercises). The
validator fails unmarked code that uses a crate, and says how to fix it. Marked code may use these crates, at the
versions and features the Rust Playground offers (December 2026), pinned in `scripts/rust-crates/Cargo.toml` and
`Cargo.lock`:

`anyhow`, `bytes`, `clap` (with `derive`), `csv`, `futures`, `itertools`, `rand`, `rayon`, `regex`, `serde` (with
`derive`), `serde_json`, `thiserror`, `tokio` (`full`, including `#[tokio::main]` and `#[tokio::test]`), `toml`,
`tracing` and `tracing-subscriber`.

The Playground has hundreds more (https://play.rust-lang.org/meta/crates). To use one, add it to
`scripts/rust-crates/Cargo.toml` with the Playground's exact version and features, run
`cargo update --manifest-path scripts/rust-crates/Cargo.toml`, and validate the Rust lessons. The Playground does
**not** have `axum`, `sqlx`, `criterion` or `proptest`, so code using them must be `static`; say in the text how to
run it locally with Cargo.

What we checked on the Playground (Rust 1.100.1, December 2026), with the same request `lib/rust-runner.ts` sends:
a `#[tokio::main]` program with spawned tasks, a channel and `tokio::time::timeout`, a `serde` derive round trip
through `serde_json`, and TCP over loopback all behave exactly as they do locally. **Loopback sockets work**:
`std::net::TcpListener::bind("127.0.0.1:0")` (port 0 picks a free port), `accept`, and `TcpStream::connect` to that
address from another thread, and the same with `tokio::net::TcpListener` and `TcpStream`, so a lesson or project can
run a server and its client in one program. Two differences to keep in mind: the Playground has 4 CPU cores (Tokio
starts 4 worker threads), so never print core or thread counts; and it uses a newer `rustc` than you may have
locally, so code relying on a feature stabilised after your `rustc` will pass there but fail validation (update with
`rustup update`). The Playground stops a run after about 45 seconds (`lib/rust-runner.ts`); the validator after 20.

### The MicroPython simulator

Python cells can `import machine`, `micropython` and `pico_sim`, and use `time.sleep_ms`, `time.ticks_ms` and
`time.ticks_diff`, to run MicroPython-style code on a simulated Raspberry Pi Pico (see `public/micropython-sim.py`).
Time is virtual: `sleep_ms(1000)` returns instantly and advances the simulated clock, firing timers and pin
interrupts on the way. The board is reset before every run. Useful `pico_sim` calls in lessons and tests:

| Call | Does |
| --- | --- |
| `press(pin, at_ms, hold_ms=100, bounce=False)` | schedule a button press (active low) |
| `set_adc(pin, volts_or_fn, noise=0)` | voltage on GP26-28 (a function receives the time in seconds) |
| `set_temperature(c)`, `set_acceleration(x, y, z)` | the TMP102 (I2C 0x48) and MPU-6050 (0x68) |
| `uart_feed(id, text)`, `uart_output(id)` | data arriving on / written to a UART |
| `history(pin)`, `level(pin)`, `waveform(pin, step_ms)` | what a pin did |
| `pwm_duty(pin)`, `now_ms()`, `i2c_device(addr)` | inspect PWM, the clock and simulated devices |
| `bus_trace(address=None, clear=False)` | every I2C event as `BusEvent(t_us, kind, byte, ack)`; kind is `start`, `restart`, `stop`, `byte`, `timeout` or `arb_lost` |
| `bus_trace_text(events=None)` | a trace as text, one event per line, with address bytes decoded |
| `i2c_fault(addr, mode, at_ms=0, until_ms=None, rate=1.0, clocks=3)` | inject a fault: `nack` (ENODEV), `timeout` (SCL held; ETIMEDOUT after the `timeout=` µs), `stuck` (SDA held low: every transfer raises EIO and `scan()` is empty until SCL is clocked `clocks` times by hand) or `corrupt` (a bit flips in bytes read). `rate` is the chance per transfer (per byte for `corrupt`); `clear_i2c_faults()` removes them |
| `set_i2c_wiring(pullup_ohms=4700, capacitance_pf=50)` | pull-ups (`None`: only the RP2040's internal ~60 kΩ) and bus capacitance. Rise time 0.8473·R·C over the limit for the speed (1000 ns at 100 kHz, 300 ns at 400 kHz) loses bits; over 3× the limit, EIO |
| `set_plant(adc_pin, pwm_pin, update, output, state, dt_ms=10, noise=0)` | a physical system: every `dt_ms`, `state = update(state, duty, dt_s, t_s)` with duty 0.0-1.0 from the PWM pin; the ADC reads `output(state)` volts. `plant_state(adc_pin)` and `plant_history(adc_pin)` inspect it |
| `machine.disable_irq()`, `machine.enable_irq(state)` | (MicroPython, simulated faithfully) hold pin and timer callbacks back; on enable, each one that came due runs once, as latched hardware requests do |

### Exercises

```markdown
:::exercise implied-probability Implied probability
Prompt in Markdown. Explain exactly what to write.

@@starter
def implied_probability(odds):
    pass

@@solution
def implied_probability(odds):
    return 1 / odds

@@tests
def test_even_money():
    """Odds of 2.0 mean a 50% chance"""
    assert implied_probability(2.0) == 0.5

@@hint
Probability is the reciprocal of decimal odds.

@@hint
`1 / odds`
:::
```

Tests are `test_*` functions (sync or async) that run after the learner's code, in the same
namespace. The docstring's first line is shown to the learner. `output` holds everything the
learner's code printed, and `source` holds the learner's code as a string. The validator checks that the solution passes and the starter fails.

#### Rust exercises

In a lesson with `language: rust`, exercises use the same sections, but the starter and solution are Rust, and the
tests are `#[test]` functions. The checker appends the tests to the learner's code inside
`#[cfg(test)] mod tests { use super::*; ... }` and runs `cargo test`. The `///` comment above each test is shown to
the learner. Use `todo!()` in starters so they compile and fail the tests; a starter that doesn't compile also
counts as failing (useful for "fix the compiler error" exercises).

```markdown
:::exercise rust-hello Your first Rust function
Write `greeting(name: &str) -> String`.

@@starter
fn greeting(name: &str) -> String {
    todo!()
}

@@solution
fn greeting(name: &str) -> String {
    format!("Hello, {name}!")
}

@@tests
/// Greets Ada
#[test]
fn greets_ada() {
    assert_eq!(greeting("Ada"), "Hello, Ada!");
}
:::
```

### Quizzes

```markdown
:::quiz basics-check Quick check
? What does `len("hello")` return?
- [ ] 4
- [x] 5
- [ ] "5"
> `len` counts characters, and returns an int.

? Which of these are mutable? (several correct answers make it a "choose all" question)
- [x] list
- [ ] tuple
- [x] dict
> Lists and dicts can change after creation; tuples can't.
:::
```

### Callouts

```markdown
:::tip Optional title
Markdown content.
:::
```

Variants: `note`, `info`, `tip`, `warning`, `colab`.

Display maths must have the `$$` delimiters on their own lines:

```markdown
$$
\text{EV} = p \times (o - 1) - (1 - p)
$$
```

## Links between lessons

Lessons are renumbered as the course grows, so never write "lesson 7" or "lessons 7 and 8", in prose or in code
comments: the validator rejects it. Link to a lesson by its title and URL instead, which is its folder and file name
without the number:

```markdown
See [Hypothesis testing](/learn/math-for-ml/hypothesis-testing), and the [meme coin elective](/electives/meme-coin-trading).
```

In code comments, name the lesson: `# see the Strings lesson`. "Phase 5" is fine, as long as it's the right phase.
The validator checks that every `/learn/<phase>/<lesson>` and `/electives/<elective>/<lesson>` link points to a
lesson that exists. While a phase is being written, `--allow-missing-links` lists links to lessons that don't exist
yet instead of failing.

## Python packages

Python cells can import the standard library and the packages Pyodide 314.0.7 ships (the version in
`public/pyodide-worker.js`, listed in its [lock file](https://cdn.jsdelivr.net/pyodide/v314.0.7/full/pyodide-lock.json)).
The browser downloads a package the first time a cell imports it, so the import must be in the cell's own code.
`scripts/requirements.txt` pins the same versions for the validator. The ones lessons use:

- numpy, pandas, scipy, scikit-learn, statsmodels, matplotlib, pydantic, fastapi, starlette, httpx, sqlalchemy,
  pytest, bcrypt, and the standard library's sqlite3 and asyncio.
- duckdb 1.5.1, polars 1.33.1, pyarrow 22.0.0, beautifulsoup4 4.14.3 with lxml 6.1.3, mypy 1.19.1, tiktoken 0.12.0,
  xgboost 2.1.4 and lightgbm 4.6.0.

What we found running these in Pyodide 314.0.7 (under Node.js, through `public/pyodide-harness.py`) and in the
validator, December 2026:

- **Download size.** The first import fetches the package: polars 18.3 MB, pyarrow 10.0 MB, duckdb 8.7 MB, mypy
  6.6 MB, lxml 2.1 MB, lightgbm 0.8 MB, xgboost 0.7 MB, tiktoken 0.6 MB (pandas is 4.2 MB, scikit-learn 4.4 MB).
  polars, duckdb and pyarrow each took 9 to 16 seconds to download and load in our test. Warn learners before the
  first cell that uses one, and don't make a short exercise depend on polars or pyarrow just for convenience.
- **One thread.** polars works, eager and lazy, with `pl.thread_pool_size()` equal to 1; duckdb reports 1 thread and
  can query a pandas DataFrame by its variable name. Don't quote timings from these: locally they use every core.
- **xgboost**: its scikit-learn interface (`XGBClassifier`) fails with "sklearn needs to be installed" unless the
  cell also has `import sklearn`, because the browser only loads packages a cell imports.
- **lightgbm**: fitting on a NumPy array and then predicting prints a scikit-learn "X does not have valid feature
  names" warning, which fails validation. Fit and predict with DataFrames that have column names.
- **mypy** in Pyodide is missing three of its dependencies, so `from mypy import api` fails unless the cell first
  runs `import micropip; await micropip.install(["mypy-extensions", "typing-extensions", "pathspec"])`, which
  downloads them from PyPI. The validator has no micropip and no network, so mypy cells must be `static` for now:
  show the output in the text.
- **tiktoken** imports, but `tiktoken.get_encoding(...)` downloads the encoding (1.7 MB for `cl100k_base`) from
  openaipublic.blob.core.windows.net, which sends no CORS header, so browsers block it; the validator has no
  network either. Make cells that load an encoding `static`.
- **beautifulsoup4 with lxml** and **pyarrow** (including Parquet in memory) worked without caveats.

On macOS, xgboost and lightgbm need the OpenMP runtime for the validator: `brew install libomp`.

## Asyncio, threads, processes and time limits

The browser runs Python on one thread, inside an event loop that is already running, and the validator mimics that.
What works, checked in Pyodide 314.0.7 and in the validator:

- **Top-level `await`** in cells and exercise code, and `async def test_...` functions in exercise tests.
- **`asyncio.TaskGroup`**, **`asyncio.timeout()`**, **`asyncio.Queue`** (with `maxsize`, `join` and `task_done`),
  `gather`, `create_task`, `except*` and `asyncio.sleep`. Sleeps take real time, in the browser too, so keep them
  short (tens of milliseconds).
- **`httpx.AsyncClient(transport=httpx.MockTransport(handler))`**, and FastAPI apps through
  `httpx.ASGITransport`. Real network requests fail in the validator, so don't use them in runnable cells.

What doesn't, and how to write around it:

- **Don't call `asyncio.run()`**: use top-level `await`. The validator rejects it ("cannot be called from a running
  event loop"). It did work in Pyodide under Node.js, which supports WebAssembly stack switching, but don't rely on
  that in every browser.
- **Await every task.** A task still running when a cell ends keeps running in the browser and prints into the
  *next* run's output; the validator cancels it instead. A `TaskGroup` makes this impossible to forget.
- **No threads.** `threading.Thread.start()` raises "can't start new thread". `asyncio.to_thread()` and
  `loop.run_in_executor()` run the function straight away on the only thread, blocking the loop until it returns
  (in the validator too), so they can't demonstrate offloading blocking work. Make such examples `static`, or say
  plainly that the browser runs them one after another.
- **No processes.** `subprocess` and `asyncio.create_subprocess_exec()` fail in the browser ("emscripten does not
  support processes") and in the validator. Make them `static`.
- **No servers.** Nothing can listen on a socket: `socket.bind()`/`listen()` and `asyncio.start_server()` fail in
  the validator, and `asyncio.start_server()` crashed Pyodide outright in our test. Test servers in memory instead
  (`ASGITransport`, `MockTransport`, or a fake reader and writer), and make real servers `static`. Rust lessons
  *can* use loopback sockets (see Rust cells).
- **Time limits.** The browser stops a run after 60 seconds (`lib/python-runner.ts`); the validator stops a cell after
  180 seconds and fails a starter that takes more than 5 seconds to fail its tests. `asyncio.timeout()` uses the
  event loop's real clock in both.

## Checking lessons

```bash
export MPLCONFIGDIR=$PWD/.venv/mplconfig
.venv/bin/python scripts/validate_content.py                          # everything
.venv/bin/python scripts/validate_content.py --phase backend          # one phase
.venv/bin/python scripts/validate_content.py --phase backend -k cach  # lessons whose path contains "cach"
.venv/bin/python scripts/validate_content.py --no-run                 # syntax and links only (instant)
.venv/bin/python scripts/validate_content.py --allow-missing-links    # while linked lessons are being written
```

Lessons are checked by several worker processes at once (`--jobs N`; by default a third of the CPU cores, at most
4), longest first, with big phases split between workers. Each worker prints one line when it finishes, and every
problem is listed at the end in course order. If a worker crashes, the lesson it was running is reported, and the
lessons after it are checked by a new worker. `--jobs 1` checks everything in one process, as before; `--verbose`
adds per-lesson timings. Lesson timings are saved in `scripts/.validate-timings.json` (not committed) to plan the
next run.

The first Rust check that needs crates builds them into `scripts/rust-crates/target/` (about 20 seconds and 200 MB,
once); after that a `crates` cell compiles in about a second.

## React Native lessons (the mobile course)

Lessons in `content/mobile/` use `tsx` code: TypeScript with JSX, run by the React Native simulator in
`lib/mobile/rn-runtime.mjs`. Set `language: tsx` in the frontmatter of any lesson with exercises.

### Cells

````markdown
```tsx
import { Text, View } from "react-native";

// A cell with `export default` (or a component called App) runs on the phone preview,
// and gets a Snack button that opens it in Expo Snack.
export default function App() {
  return (
    <View style={{ padding: 24 }}>
      <Text>Hello!</Text>
    </View>
  );
}
```

```tsx
console.log("A cell without a default export just runs, and prints to the output.");
```

```tsx static
// Highlighted only: code that needs a real phone, other packages or several files.
```
````

`expect-error` and `expect-warning` work as for Python. Cells may import `react`, `react-native`, `expo-status-bar` and
`@testing-library/react-native`; anything else must be `static`. Types are stripped, not checked. The validator fails
any cell that prints a warning (like a missing `key`) unless it's marked `expect-warning`.

### Exercises

Exercises use the same sections. The tests are appended to the learner's code and use Jest and React Native Testing
Library, which are already in scope: `test`, `describe`, `expect`, `jest` (`jest.fn`, `jest.spyOn`, fake timers),
`render`, `screen`, `fireEvent`, `waitFor`, `act` and `within`. `source` holds the learner's code as a string. Each
`test`'s name is shown to the learner. Export the components the tests use, and include a default `App` that uses them
so **Run only** shows something on the phone.

```markdown
:::exercise greeting Greet by name
Write a `Greeting` component that shows `Hello, Ada!` for `name="Ada"`.

@@starter
import { Text } from "react-native";

export function Greeting({ name }: { name: string }) {
  return <Text>Hello!</Text>;
}

export default function App() {
  return <Greeting name="Ada" />;
}

@@solution
import { Text } from "react-native";

export function Greeting({ name }: { name: string }) {
  return <Text>Hello, {name}!</Text>;
}

export default function App() {
  return <Greeting name="Ada" />;
}

@@tests
test("Greets by name", () => {
  render(<Greeting name="Grace" />);
  expect(screen.getByText("Hello, Grace!")).toBeOnTheScreen();
});
:::
```

Queries: `getBy`/`getAllBy`/`queryBy`/`queryAllBy`/`findBy`/`findAllBy` + `Text`, `TestId`, `PlaceholderText`,
`DisplayValue`, `LabelText` (accessibilityLabel) and `Role`. Events: `fireEvent.press`, `fireEvent.changeText`,
`fireEvent(element, "valueChange", true)` and so on; presses on disabled elements are ignored. Matchers include Jest's
common ones plus `toBeOnTheScreen`, `toHaveTextContent`, `toHaveDisplayValue`, `toHaveStyle`, `toHaveProp`,
`toBeDisabled`, `toBeEnabled` and `toBeVisible`.
