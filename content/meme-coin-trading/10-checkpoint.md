---
title: "Checkpoint: Meme Coin Trading Bots"
summary: Pool maths, costs, scam signals, honest evaluation and safe operation, tested together.
minutes: 60
kind: checkpoint
language: rust
---

:::quiz meme-cp-quiz Concepts
? A pool holds 40 SOL and 2,000,000 tokens with no fee. You buy with 10 SOL. How many tokens do you get?
- [ ] 500,000
- [x] 400,000
- [ ] 250,000
> Δy = y·Δx / (x + Δx) = 2,000,000 × 10 / 50.

? Your 0.05 SOL trades pay 0.002 SOL per transaction. Roughly what does a round trip cost in fees alone, before pool fees and impact?
- [ ] 0.4%
- [x] 8%
- [ ] 0.2%
> Two transactions at 0.002 SOL is 0.004 SOL, which is 8% of 0.05 SOL.

? A sandwich bot attacks your buy with a 20% slippage tolerance. About how much of your expected tokens can it take?
- [ ] Nothing, slippage only protects sellers
- [ ] All of them
- [x] Up to about 20%
> It front-runs until your trade would barely pass your minimum output.

? Which features could a bot use to decide whether to buy at launch? (choose all that apply)
- [x] Whether the mint authority is revoked
- [x] The top-10 holders' share of supply at launch
- [ ] The token's lowest price in its first day
- [x] How many earlier tokens from the same creator were rugged
> The lowest price in the first day is only known a day later.

? A rug-pull model scores much better on a random train/test split than on a walk-forward split. What's the most likely explanation?
- [x] Scam tactics drift over time, and the random split mixes future launches into training
- [ ] The walk-forward split has a bug
- [ ] Random splits are always more accurate
> In an adversarial market, evaluate on data from after the training period.

? A backtest of buying every launch, using a dataset of tokens that are still trading, shows a big profit. What should you conclude?
- [ ] The strategy works
- [x] Nothing yet: the dataset excludes the tokens that died, which the strategy would also have bought
- [ ] The strategy works, but only on survivors
> Survivorship bias selects tokens by their future.

? Your bot finds an edge in your simulator. What does that prove about the real market?
- [ ] That the edge is real
- [x] Nothing on its own: it may be an assumption built into the simulator
- [ ] That the edge will be larger live
> A simulator tests your code and your evaluation. Only live paper trading tests the market.

? Which practices keep a bot's private key safe? (choose all that apply)
- [x] A dedicated hot wallet holding only what the bot may lose
- [x] Loading the keypair from a file path in an environment variable, with the file kept out of the repository
- [ ] Sending the key to the swap aggregator so it can sign quickly
- [x] Never running someone else's trading bot with a funded wallet's key
> Sign locally, keep keys out of code and out of other people's software.
:::

:::exercise meme-cp-pool A pool that can't be drained
Write a constant-product `Pool` in integers with a fee in basis points:

- `Pool::new(sol: u64, tokens: u64, fee_bps: u64) -> Pool`
- `buy(&mut self, sol_in: u64) -> u64`: swaps SOL for tokens, rounding the output down, and updates both reserves (the whole `sol_in`, fee included, stays in the pool)
- `sell(&mut self, tokens_in: u64) -> u64`: the reverse
- `k(&self) -> u128`: the product of the reserves

Do all multiplication in `u128`. Because outputs round down and fees stay in the pool, `k` must never decrease after a trade, which the tests check across many random trades.

@@starter
struct Pool {
    sol: u64,
    tokens: u64,
    fee_bps: u64,
}

impl Pool {
    fn new(sol: u64, tokens: u64, fee_bps: u64) -> Pool {
        todo!()
    }

    fn buy(&mut self, sol_in: u64) -> u64 {
        todo!()
    }

    fn sell(&mut self, tokens_in: u64) -> u64 {
        todo!()
    }

    fn k(&self) -> u128 {
        todo!()
    }
}

@@solution
struct Pool {
    sol: u64,
    tokens: u64,
    fee_bps: u64,
}

fn swap_out(reserve_in: u64, reserve_out: u64, amount_in: u64, fee_bps: u64) -> u64 {
    let effective = amount_in as u128 * (10_000 - fee_bps as u128);
    let out = effective * reserve_out as u128 / (reserve_in as u128 * 10_000 + effective);
    out as u64
}

impl Pool {
    fn new(sol: u64, tokens: u64, fee_bps: u64) -> Pool {
        Pool { sol, tokens, fee_bps }
    }

    fn buy(&mut self, sol_in: u64) -> u64 {
        let out = swap_out(self.sol, self.tokens, sol_in, self.fee_bps);
        self.sol += sol_in;
        self.tokens -= out;
        out
    }

    fn sell(&mut self, tokens_in: u64) -> u64 {
        let out = swap_out(self.tokens, self.sol, tokens_in, self.fee_bps);
        self.tokens += tokens_in;
        self.sol -= out;
        out
    }

    fn k(&self) -> u128 {
        self.sol as u128 * self.tokens as u128
    }
}

@@tests
/// A known buy
#[test]
fn known_buy() {
    let mut p = Pool::new(1_000, 1_000, 0);
    assert_eq!(p.buy(100), 90);
    assert_eq!((p.sol, p.tokens), (1_100, 910));
}

/// Buying then selling everything back returns less than you paid
#[test]
fn round_trip_loses() {
    let mut p = Pool::new(100_000_000_000, 1_000_000_000_000_000, 25);
    let tokens = p.buy(1_000_000_000);
    let back = p.sell(tokens);
    assert!(back < 1_000_000_000 && back > 990_000_000, "got {back}");
}

/// k never decreases, over many random trades
#[test]
fn k_never_decreases() {
    let mut p = Pool::new(50_000_000_000, 800_000_000_000_000, 30);
    let mut seed = 12345u64;
    let mut held = 0u64;
    for _ in 0..2000 {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        let before = p.k();
        if seed % 2 == 0 || held == 0 {
            held += p.buy(seed % 5_000_000_000 + 1);
        } else {
            let amount = seed % held + 1;
            p.sell(amount);
            held -= amount;
        }
        assert!(p.k() >= before, "k fell from {before} to {}", p.k());
    }
}

@@hint
Write one `swap_out` helper (from [How meme coins trade](/electives/meme-coin-trading/how-meme-coins-trade)) and use it for both directions, swapping which reserve is "in" and which is "out".
:::

:::exercise meme-cp-filter Scoring a launch
Combine the checks from [Reading on-chain risk signals](/electives/meme-coin-trading/on-chain-risk-signals) with a probability, as a bot's pre-trade filter. The starter has the types, including the `Extension` enum a parser of Token-2022 mints would produce. Write `decide(facts: &Facts, rug_risk: f64, max_risk: f64) -> Decision`, checking in this order:

1. If the mint authority isn't revoked, return `Decision::Skip("mint authority")`; else if the freeze authority isn't revoked, `Decision::Skip("freeze authority")`.
2. Then go through `facts.extensions` **in order** and skip on the first dealbreaker, with this reason:
   - `PermanentDelegate`: `"permanent delegate"`; `TransferHook`: `"transfer hook"`; `Pausable`: `"pausable"`; `DefaultFrozen`: `"default frozen"`; `Unknown(_)`: `"unknown extension"`
   - `TransferFee` with `adjustable: true`: `"adjustable fee"`; a fixed fee above 100 basis points: `"transfer fee"`
   - `Metadata`, and a fixed fee of 100 basis points or less, are allowed: the fee is a cost the backtest pays, not a reason to skip.
3. Otherwise, if `rug_risk >= max_risk`, return `Decision::Skip("rug risk")`.
4. Otherwise return `Decision::Watch`: the token goes to the entry rule.

The authorities and extensions are dealbreakers whatever the model says: a token whose holders can be robbed is never worth a low rug score.

@@starter
#[derive(Debug, PartialEq)]
enum Decision {
    Skip(&'static str),
    Watch,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Extension {
    Metadata,
    PermanentDelegate,
    TransferFee { bps: u16, adjustable: bool },
    TransferHook,
    Pausable,
    DefaultFrozen,
    Unknown(u16),
}

struct Facts {
    mint_revoked: bool,
    freeze_revoked: bool,
    extensions: Vec<Extension>,
}

fn decide(facts: &Facts, rug_risk: f64, max_risk: f64) -> Decision {
    todo!()
}

@@solution
#[derive(Debug, PartialEq)]
enum Decision {
    Skip(&'static str),
    Watch,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Extension {
    Metadata,
    PermanentDelegate,
    TransferFee { bps: u16, adjustable: bool },
    TransferHook,
    Pausable,
    DefaultFrozen,
    Unknown(u16),
}

struct Facts {
    mint_revoked: bool,
    freeze_revoked: bool,
    extensions: Vec<Extension>,
}

/// Why an extension rules a token out, or None if the bot accepts it.
fn extension_dealbreaker(extension: Extension) -> Option<&'static str> {
    match extension {
        Extension::Metadata => None,
        Extension::PermanentDelegate => Some("permanent delegate"),
        Extension::TransferFee { adjustable: true, .. } => Some("adjustable fee"),
        Extension::TransferFee { bps, .. } if bps > 100 => Some("transfer fee"),
        Extension::TransferFee { .. } => None,
        Extension::TransferHook => Some("transfer hook"),
        Extension::Pausable => Some("pausable"),
        Extension::DefaultFrozen => Some("default frozen"),
        Extension::Unknown(_) => Some("unknown extension"),
    }
}

fn decide(facts: &Facts, rug_risk: f64, max_risk: f64) -> Decision {
    if !facts.mint_revoked {
        return Decision::Skip("mint authority");
    }
    if !facts.freeze_revoked {
        return Decision::Skip("freeze authority");
    }
    if let Some(reason) = facts.extensions.iter().find_map(|&e| extension_dealbreaker(e)) {
        return Decision::Skip(reason);
    }
    if rug_risk >= max_risk {
        Decision::Skip("rug risk")
    } else {
        Decision::Watch
    }
}

@@tests
/// Authorities revoked, with the given extensions
fn safe(extensions: &[Extension]) -> Facts {
    Facts { mint_revoked: true, freeze_revoked: true, extensions: extensions.to_vec() }
}

/// A clean, low-risk token is watched, with or without harmless extensions
#[test]
fn watch() {
    assert_eq!(decide(&safe(&[]), 0.1, 0.3), Decision::Watch);
    let fixed_fee = Extension::TransferFee { bps: 100, adjustable: false };
    assert_eq!(decide(&safe(&[Extension::Metadata, fixed_fee]), 0.1, 0.3), Decision::Watch);
}

/// The authorities come first, then the extensions, whatever the model says
#[test]
fn authorities_first() {
    let delegate = vec![Extension::PermanentDelegate];
    let no_mint = Facts { mint_revoked: false, freeze_revoked: false, extensions: delegate.clone() };
    assert_eq!(decide(&no_mint, 0.0, 0.3), Decision::Skip("mint authority"));
    let no_freeze = Facts { mint_revoked: true, freeze_revoked: false, extensions: delegate };
    assert_eq!(decide(&no_freeze, 0.0, 0.3), Decision::Skip("freeze authority"));
}

/// Each dangerous extension has its own reason, even at zero rug risk
#[test]
fn each_extension() {
    let cases = [
        (Extension::PermanentDelegate, "permanent delegate"),
        (Extension::TransferHook, "transfer hook"),
        (Extension::Pausable, "pausable"),
        (Extension::DefaultFrozen, "default frozen"),
        (Extension::Unknown(31), "unknown extension"),
        (Extension::TransferFee { bps: 0, adjustable: true }, "adjustable fee"),
        (Extension::TransferFee { bps: 101, adjustable: false }, "transfer fee"),
    ];
    for (extension, reason) in cases {
        assert_eq!(decide(&safe(&[extension]), 0.0, 0.3), Decision::Skip(reason), "{extension:?}");
    }
}

/// The first dealbreaker in the list gives the reason
#[test]
fn first_in_order() {
    let facts = safe(&[Extension::Metadata, Extension::Pausable, Extension::PermanentDelegate]);
    assert_eq!(decide(&facts, 0.0, 0.3), Decision::Skip("pausable"));
}

/// The model's risk, at and above the limit
#[test]
fn risk() {
    assert_eq!(decide(&safe(&[]), 0.3, 0.3), Decision::Skip("rug risk"));
    assert_eq!(decide(&safe(&[Extension::Metadata]), 0.9, 0.3), Decision::Skip("rug risk"));
}

@@hint
Check the two authorities first, then loop over `facts.extensions` and return as soon as one is a dealbreaker. A helper `fn extension_dealbreaker(e: Extension) -> Option<&'static str>` with one `match` keeps the loop short, and `iter().find_map(...)` finds the first `Some`.

@@hint
Match guards handle the fee: `Extension::TransferFee { adjustable: true, .. }` first, then `Extension::TransferFee { bps, .. } if bps > 100`, then any other fee is fine.
:::
