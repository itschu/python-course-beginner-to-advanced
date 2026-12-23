---
title: Cleaning messy data
summary: Missing values and why they're missing, inconsistent text, numbers stored as text, mixed date formats, impossible values and duplicates, a repeatable cleaning function with checks, and imputing without leakage.
minutes: 70
kind: lesson
---

Data scientists joke that 80% of the job is cleaning data. It's not really a joke. Models trained on dirty data learn the dirt. This lesson uses `data/customers_messy.csv`, a deliberately awful file of the kind you'll meet in real life.

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
print(raw.head(10).to_string())
raw.info()
```

Problems already visible: names with odd spacing and capitals, cities spelled several ways, dates in different formats, spends with and without a `£`, and missing values. Let's fix them one at a time.

## Missing values

pandas represents missing data as `NaN` (or `NA`/`NaT` for some types). Find it first:

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
print(raw.isna().sum())               # missing values per column
print(raw.isna().mean().round(3))     # as a fraction
print(raw[raw["city"].isna()].head(3))
```

`read_csv` already turned empty cells and common markers like `"N/A"` into `NaN`. Your options for each column:

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
print(raw.dropna().shape)                        # drop rows with ANY missing value: often too aggressive
print(raw.dropna(subset=["city"]).shape)         # drop rows missing a specific column
print(raw["city"].fillna("Unknown").value_counts().tail(3))       # fill with a placeholder
print(raw["age"].fillna(raw["age"].median()).isna().sum())        # fill with a typical value
```

There's no universal answer. Ask *why* it's missing. A missing city might just mean "not collected"; a missing price might mean the item was free. Filling missing values with the mean can hide real patterns, and in time series, filling from the future leaks information. Always record what you did.

### Why is it missing?

Statisticians sort missing data into three kinds, and the kind decides what's safe:

- **Missing completely at random (MCAR)**: the chance a value is missing has nothing to do with anything. A form field that failed to save 5% of the time. Dropping those rows loses data but doesn't bias the rest.
- **Missing at random (MAR)**: the chance depends on something you *have*. Younger customers skip the "spend" question more often, and you know their ages. Dropping rows biases the result, but you can correct for it using the columns you have (for example, fill within age groups).
- **Missing not at random (MNAR)**: the chance depends on the missing value itself. Big spenders decline to say what they spend. Nothing in the data can fully fix this; you need to know how the data was collected, and to say so.

A simulation makes the difference concrete. The true average spend is known, and each kind of missingness hides 30% of the values:

```python
import numpy as np
import pandas as pd

rng = np.random.default_rng(0)
n = 10_000
age = rng.integers(18, 80, n)
spend = 5 + 0.4 * age + rng.normal(0, 5, n)              # older customers spend more
df = pd.DataFrame({"age": age, "spend": spend})
print(f"true mean spend: {df['spend'].mean():.2f}")

hide = {
    "MCAR": rng.random(n) < 0.3,                             # pure chance
    "MAR": rng.random(n) < np.where(age < 40, 0.55, 0.1),   # depends on age, which we have
    "MNAR": rng.random(n) < np.where(spend > 30, 0.55, 0.1),# depends on spend itself
}
for kind, mask in hide.items():
    seen = df["spend"].mask(mask)
    by_age = seen.fillna(seen.groupby(pd.cut(df["age"], [17, 30, 40, 50, 60, 80])).transform("mean"))
    print(f"{kind}: drop missing -> {seen.mean():.2f}, fill within age bands -> {by_age.mean():.2f}")
```

Dropping (`seen.mean()` skips the gaps) is fine under MCAR and biased under the other two: under MAR it reports 26.27 against a true 24.48, because the young, lower-spending customers are the ones missing. Filling within age bands repairs MAR, because age explains who is missing, but can't repair MNAR. In real data you can't run this check, because you don't know the true values. You can compare the rows with and without a value on the columns you do have, which tells you MCAR is unlikely if they differ.

## Inconsistent text

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
print(raw["city"].value_counts(dropna=False))
```

Twelve spellings of four cities. Strip spaces, standardise the case, then fix known typos with `replace`:

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
city = raw["city"].str.strip().str.title().replace({"Manchster": "Manchester"})
print(city.value_counts(dropna=False))

plan = raw["plan"].str.strip().str.lower()
print(plan.value_counts())

name = raw["name"].str.strip().str.title()
print(name.head().tolist())
```

`str.title()` is fine for this file's names, but it's not a general way to fix people's or companies' names:

```python
import pandas as pd

print(pd.Series(["mcdonald", "o'neil's", "anne-marie", "van der berg", "Fairhaven FC"]).str.title().tolist())
```

It produces `Mcdonald`, `O'Neil'S`, `Van Der Berg` and `Fairhaven Fc`, all wrong. Real names don't follow simple capitalisation rules. If you only need to *match* names, compare a normalised copy (`s.str.strip().str.casefold()`) and leave the original as the customer typed it. Only rewrite names when you must, and then check the result by eye.

## Numbers stored as text

`monthly_spend` contains values like `"£9.99"`, so pandas read it as text. Remove the symbol, then convert with `pd.to_numeric`. `errors="coerce"` turns anything unconvertible into `NaN` instead of crashing:

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
print(raw["monthly_spend"].head(8).tolist())
spend = pd.to_numeric(raw["monthly_spend"].str.replace("£", "", regex=False), errors="coerce")
print(spend.head(8).tolist())
print(spend.dtype, spend.isna().sum(), "missing")
```

## Regular expressions

For more complex text patterns, `str` methods accept **regular expressions** (regex), a mini-language for matching text. A few building blocks go a long way:

| Pattern | Matches |
| --- | --- |
| `\d` | a digit |
| `\s` | whitespace |
| `[A-Z]` | one capital letter |
| `+` | one or more of the previous thing |
| `?` | optional |
| `(...)` | a group to extract |

```python
import pandas as pd

s = pd.Series(["Order #1234 (£12.50)", "order #77 (£3)", "no order"])
print(s.str.extract(r"#(\d+)"))                       # pull out the order number
print(s.str.extract(r"£(\d+(?:\.\d+)?)").astype(float))   # pull out the amount
print(s.str.contains(r"#\d+", regex=True))
print(s.str.replace(r"\s+", " ", regex=True))         # collapse repeated spaces
```

Regex is powerful but hard to read. Use plain string methods when they're enough.

## Dates in several formats

The `signup_date` column mixes `2023-01-05`, `05/01/2023` and `Jan 05 2023`, plus the word `unknown`. The tempting shortcut is dangerous:

```python
import pandas as pd

dates = pd.Series(["2022-04-03", "18/04/2024", "Mar 06 2023"])
print(pd.to_datetime(dates, format="mixed", dayfirst=True))
```

Look closely: `dayfirst=True` made pandas read the ISO date `2022-04-03` as **4 March**, not 3 April. It didn't warn you; the data is just silently wrong. The robust approach is to parse each known format explicitly and combine the results:

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
d = raw["signup_date"]
iso = pd.to_datetime(d, format="%Y-%m-%d", errors="coerce")
uk = pd.to_datetime(d, format="%d/%m/%Y", errors="coerce")
text = pd.to_datetime(d, format="%b %d %Y", errors="coerce")
signup = iso.fillna(uk).fillna(text)

print(signup.head(6).tolist())
print("unparsed:", d[signup.isna()].unique())
```

Each `to_datetime` call only accepts its own format (`errors="coerce"` gives `NaT` for the rest), and `fillna` fills the gaps in order. The format codes: `%Y` four-digit year, `%m` month number, `%d` day, `%b` abbreviated month name.

:::warning UK vs US dates
`05/01/2023` is 5 January in the UK and May 1st in the US. Never guess. Find out which convention the source uses. Football-Data.co.uk files, for example, use day-first dates.
:::

## Impossible values

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
print(raw["age"].describe())
print(raw.loc[~raw["age"].between(16, 110) & raw["age"].notna(), ["customer_id", "age"]])
age = raw["age"].where(raw["age"].between(16, 110))    # keep plausible values, others become NaN
print(age.isna().sum(), "ages now missing")
```

`where(condition)` keeps values where the condition is true and replaces the rest with `NaN`. Turning impossible values into missing values is usually better than deleting the whole row.

## Duplicates

```python
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv")
print(raw.duplicated().sum(), "fully duplicated rows")
print(raw["customer_id"].duplicated().sum(), "repeated customer IDs")
deduped = raw.drop_duplicates()
print(raw.shape, "->", deduped.shape)
```

## Put it in a function

Clean data with a **function**, not a series of notebook cells. Then the same steps run every time new data arrives, and you can test them:

```python
import pandas as pd

def parse_dates(s: pd.Series) -> pd.Series:
    formats = ["%Y-%m-%d", "%d/%m/%Y", "%b %d %Y"]
    result = pd.to_datetime(s, format=formats[0], errors="coerce")
    for fmt in formats[1:]:
        result = result.fillna(pd.to_datetime(s, format=fmt, errors="coerce"))
    return result

def clean_customers(raw: pd.DataFrame) -> pd.DataFrame:
    return (
        raw.drop_duplicates()
        .assign(
            name=lambda d: d["name"].str.strip().str.title(),
            city=lambda d: d["city"].str.strip().str.title().replace({"Manchster": "Manchester"}),
            plan=lambda d: d["plan"].str.strip().str.lower(),
            signup_date=lambda d: parse_dates(d["signup_date"]),
            age=lambda d: d["age"].where(d["age"].between(16, 110)),
            monthly_spend=lambda d: pd.to_numeric(d["monthly_spend"].str.replace("£", "", regex=False), errors="coerce"),
        )
        .sort_values("customer_id")
        .reset_index(drop=True)
    )

clean = clean_customers(pd.read_csv("data/customers_messy.csv"))
print(clean.head().to_string())
clean.info()
print(clean.groupby("plan")["monthly_spend"].mean().round(2))
```

`assign(column=lambda d: ...)` calculates each new column from the DataFrame as it is at that point in the chain, which keeps the whole pipeline in one readable expression.

## Check the result

A cleaning function can run without errors and still produce nonsense: a new spelling of a city, a date format nobody anticipated, a column that came back as text. So finish with **checks** that state what clean data must look like, and fail loudly when it doesn't:

```python
import pandas as pd

def parse_dates(s):
    result = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    for fmt in ["%d/%m/%Y", "%b %d %Y"]:
        result = result.fillna(pd.to_datetime(s, format=fmt, errors="coerce"))
    return result

def check_customers(df: pd.DataFrame) -> None:
    """Raise an error describing the first rule the cleaned data breaks."""
    problems = []
    if not df["customer_id"].is_unique:
        problems.append("customer_id is not unique")
    unexpected = set(df["city"].dropna()) - {"London", "Manchester", "Leeds", "Bristol"}
    if unexpected:
        problems.append(f"unexpected cities: {sorted(unexpected)}")
    if not set(df["plan"]) <= {"basic", "premium", "pro"}:
        problems.append(f"unexpected plans: {sorted(set(df['plan']))}")
    if not df["age"].dropna().between(16, 110).all():
        problems.append("ages outside 16-110")
    if df["monthly_spend"].dtype.kind != "f" or (df["monthly_spend"] < 0).any():
        problems.append("monthly_spend must be a non-negative float")
    if df["signup_date"].isna().mean() > 0.1:
        problems.append(f"{df['signup_date'].isna().mean():.0%} of signup dates failed to parse")
    if problems:
        raise ValueError("; ".join(problems))

raw = pd.read_csv("data/customers_messy.csv")
half_clean = raw.drop_duplicates().assign(
    city=raw["city"].str.strip().str.title(),                 # forgot the typo fix
    plan=raw["plan"].str.strip().str.lower(),
    age=raw["age"].where(raw["age"].between(16, 110)),
    monthly_spend=pd.to_numeric(raw["monthly_spend"].str.replace("£", "", regex=False), errors="coerce"),
    signup_date=parse_dates(raw["signup_date"]),
)
try:
    check_customers(half_clean)
except ValueError as err:
    print("Rejected:", err)
```

The check caught the mistake: the typo `Manchster` survived because this version forgot the `replace`. Read the message, fix the function, run again. At work, libraries such as **pandera** and **Great Expectations** let you write these rules as a schema and run them on every new file; the idea is the same.

## Imputing for a model: learn from the training data only

When the cleaned data feeds a model, there's one more rule. Any value you compute from the data to fill gaps (a median, a mean, the most common category) must come from the **training** rows only, and then be applied unchanged to the test rows. Otherwise the test rows have influenced the training data, and your test score is a little too optimistic. It's the same leakage you'll meet with time series features.

```python
import numpy as np
import pandas as pd

raw = pd.read_csv("data/customers_messy.csv").drop_duplicates()
raw["signup_date"] = pd.to_datetime(raw["signup_date"], format="%Y-%m-%d", errors="coerce")
raw = raw.dropna(subset=["signup_date"]).sort_values("signup_date")
age = raw["age"].where(raw["age"].between(16, 110))

cut = int(len(raw) * 0.75)                        # earliest 75% of sign-ups train, the rest test
train_age, test_age = age.iloc[:cut], age.iloc[cut:]

fill = train_age.median()                         # learned from training rows only
print(f"training median {fill}, test median {test_age.median()}, all rows {age.median()}")
train_filled = train_age.fillna(fill)
test_filled = test_age.fillna(fill)               # the same value, not the test set's own median
print(test_age.isna().sum(), "missing test ages filled with", fill)
```

Here the newest customers are younger: the test median is 33.5 against 45.0 in training. Filling the test gaps with 33.5 would use information you won't have when the model meets new customers one at a time, so the honest choice is the training median, even though it fits the test rows worse. The gap is useful news in itself: recent customers differ from earlier ones, and a model trained on the earlier ones may do worse on them. In Phase 5 you'll do exactly this with scikit-learn's `SimpleImputer` inside a pipeline, which fits on training data and applies to test data for you. It's also often worth adding a column that records *which* values were filled (`age_missing`), because missingness itself can be informative: under MAR or MNAR it usually is.

## Practice

:::exercise clean-spend Parse prices
Complete `parse_prices(s)`. It receives a Series of price strings like `"£1,250.00"`, `"12.5"`, `" £3 "` or `"free"`. Return a float Series where:

- `£` signs, commas and surrounding spaces are removed,
- `"free"` (any capitalisation) becomes `0.0`,
- anything else that can't be converted becomes `NaN`.

@@starter
import pandas as pd

def parse_prices(s):
    return pd.to_numeric(s)

@@solution
import pandas as pd

def parse_prices(s):
    cleaned = s.str.strip().str.replace("£", "", regex=False).str.replace(",", "", regex=False)
    cleaned = cleaned.mask(cleaned.str.lower() == "free", "0")
    return pd.to_numeric(cleaned, errors="coerce")

@@tests
import pandas as pd
import numpy as np

def test_values():
    """Parses a mix of formats"""
    got = parse_prices(pd.Series(["£1,250.00", "12.5", " £3 ", "FREE", "call us", "free"]))
    assert np.allclose(got[[0, 1, 2, 3, 5]], [1250.0, 12.5, 3.0, 0.0, 0.0])
    assert np.isnan(got[4])

def test_dtype():
    """Returns numbers, not strings"""
    assert parse_prices(pd.Series(["1.5", "£2"])).dtype.kind in "fi"

@@hint
Chain `.str.strip()`, `.str.replace("£", "", regex=False)` and `.str.replace(",", "", regex=False)`. Replace "free" with "0" (e.g. using `.mask(condition, "0")` or `.where`), then `pd.to_numeric(..., errors="coerce")`.
:::

:::exercise clean-dates Parse UK and ISO dates safely
Complete `parse_dates(s)` so it correctly parses a Series containing ISO dates (`"2024-04-03"`), UK dates (`"03/04/2024"`, day first) and dates like `"Apr 03 2024"`. Anything else becomes `NaT`.

All three examples above are 3 April 2024. Don't use `format="mixed"` with `dayfirst=True`: as you saw, it misreads ISO dates.

@@starter
import pandas as pd

def parse_dates(s):
    return pd.to_datetime(s, format="mixed", dayfirst=True, errors="coerce")

@@solution
import pandas as pd

def parse_dates(s):
    result = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    for fmt in ["%d/%m/%Y", "%b %d %Y"]:
        result = result.fillna(pd.to_datetime(s, format=fmt, errors="coerce"))
    return result

@@tests
import pandas as pd

def test_three_formats():
    """All three formats give 3 April 2024"""
    got = parse_dates(pd.Series(["2024-04-03", "03/04/2024", "Apr 03 2024"]))
    assert (got == pd.Timestamp("2024-04-03")).all(), got.tolist()

def test_unknown():
    """Unparseable values become NaT"""
    got = parse_dates(pd.Series(["unknown", "2024-13-45"]))
    assert got.isna().all()

def test_real_file():
    """Parses all but the 'unknown' values in the customers file"""
    raw = pd.read_csv("data/customers_messy.csv")
    got = parse_dates(raw["signup_date"])
    assert got.isna().sum() == (raw["signup_date"] == "unknown").sum()
:::

:::exercise clean-pipeline A cleaning function
Complete `clean(raw)` for the customers data. It must:

1. drop exact duplicate rows,
2. strip and title-case `name` and `city`, and fix the typo `"Manchster"` → `"Manchester"`,
3. lowercase and strip `plan`,
4. convert `monthly_spend` to float (remove `£`; unparseable becomes `NaN`),
5. set ages outside 16–110 to `NaN`,
6. return the result sorted by `customer_id` with a fresh 0, 1, 2... index.

@@starter
import pandas as pd

def clean(raw):
    df = raw.copy()
    return df

@@solution
import pandas as pd

def clean(raw):
    df = raw.drop_duplicates().copy()
    df["name"] = df["name"].str.strip().str.title()
    df["city"] = df["city"].str.strip().str.title().replace({"Manchster": "Manchester"})
    df["plan"] = df["plan"].str.strip().str.lower()
    df["monthly_spend"] = pd.to_numeric(df["monthly_spend"].str.replace("£", "", regex=False), errors="coerce")
    df["age"] = df["age"].where(df["age"].between(16, 110))
    return df.sort_values("customer_id").reset_index(drop=True)

@@tests
import pandas as pd

def cleaned():
    return clean(pd.read_csv("data/customers_messy.csv"))

def test_no_duplicates():
    """Duplicates removed, one row per customer"""
    c = cleaned()
    assert len(c) == 120 and c["customer_id"].is_unique

def test_text():
    """Cities, plans and names are consistent"""
    c = cleaned()
    assert set(c["city"].dropna()) == {"London", "Manchester", "Leeds", "Bristol"}, set(c["city"].dropna())
    assert set(c["plan"]) == {"basic", "premium", "pro"}
    assert (c["name"] == c["name"].str.strip().str.title()).all()

def test_numbers():
    """Spend is numeric and ages are plausible"""
    c = cleaned()
    assert c["monthly_spend"].dtype.kind == "f"
    assert c["age"].dropna().between(16, 110).all()

def test_sorted_index():
    """Sorted by customer_id with a fresh index"""
    c = cleaned()
    assert c["customer_id"].is_monotonic_increasing and list(c.index) == list(range(len(c)))
:::

:::exercise clean-impute-train Impute from the training data only
Complete `impute_from_train(train, test, column)`. Both arguments are DataFrames with a numeric `column` that has missing values. Return a tuple `(train_out, test_out)` of **new** DataFrames in which:

- missing values of `column` are filled with the **median of the training data's** `column`, in both frames,
- a new boolean column named `column + "_missing"` is `True` where the value was originally missing.

Don't change the inputs.

@@starter
import pandas as pd

def impute_from_train(train, test, column):
    train_out = train.copy()
    test_out = test.copy()
    train_out[column] = train_out[column].fillna(train_out[column].median())
    test_out[column] = test_out[column].fillna(test_out[column].median())
    return train_out, test_out

@@solution
import pandas as pd

def impute_from_train(train, test, column):
    fill = train[column].median()
    outputs = []
    for frame in (train, test):
        out = frame.copy()
        out[column + "_missing"] = out[column].isna()
        out[column] = out[column].fillna(fill)
        outputs.append(out)
    return outputs[0], outputs[1]

@@tests
import numpy as np
import pandas as pd

TRAIN = pd.DataFrame({"age": [30.0, np.nan, 50.0, 70.0], "plan": ["a", "b", "a", "b"]})
TEST = pd.DataFrame({"age": [np.nan, 20.0, 22.0, np.nan], "plan": ["a", "a", "b", "b"]})

def test_uses_training_median():
    """Both frames are filled with the training median (50), not their own"""
    train_out, test_out = impute_from_train(TRAIN, TEST, "age")
    assert train_out["age"].tolist() == [30.0, 50.0, 50.0, 70.0]
    assert test_out["age"].tolist() == [50.0, 20.0, 22.0, 50.0], "fill the test rows with the training median"

def test_indicator():
    """Adds age_missing, True where the value was missing"""
    train_out, test_out = impute_from_train(TRAIN, TEST, "age")
    assert train_out["age_missing"].tolist() == [False, True, False, False]
    assert test_out["age_missing"].tolist() == [True, False, False, True]

def test_inputs_unchanged():
    """The inputs keep their missing values"""
    impute_from_train(TRAIN, TEST, "age")
    assert TRAIN["age"].isna().sum() == 1 and TEST["age"].isna().sum() == 2
    assert "age_missing" not in TRAIN.columns

def test_other_column():
    """Works for any column name"""
    tr = pd.DataFrame({"spend": [1.0, 2.0, 3.0]})
    te = pd.DataFrame({"spend": [np.nan]})
    _, out = impute_from_train(tr, te, "spend")
    assert out["spend"].tolist() == [2.0] and out["spend_missing"].tolist() == [True]

@@hint
Compute `fill = train[column].median()` once. For each frame, copy it, record `out[column].isna()` in the new column **before** filling, then `fillna(fill)`.
:::

:::quiz cleaning-quiz Quick check
? What does `pd.to_numeric(s, errors="coerce")` do with "N/A"?
- [ ] Raises an error
- [x] Turns it into NaN
- [ ] Turns it into 0
> Coercing is the safe way to convert messy columns; then decide what to do with the NaNs.

? Why is `format="mixed", dayfirst=True` risky?
- [x] It can silently misread ISO dates like 2022-04-03 as 4 March
- [ ] It's slow
- [ ] It doesn't support UK dates
> Silent errors are the worst kind. Parse known formats explicitly.

? Customers who spend the most are the likeliest to leave the "spend" question blank. What kind of missingness is this, and what does dropping the blanks do?
- [ ] Missing completely at random; dropping them is harmless
- [x] Missing not at random; dropping them makes average spend look too low, and no fill from other columns fully fixes it
- [ ] Missing at random; filling with the overall mean fixes it
> When missingness depends on the missing value itself, say so in your report and find out how the data was collected.

? You fill missing ages with the median of the **whole** dataset, then split into training and test sets. What's wrong?
- [x] The test rows helped compute the fill value, so they leak into the training data
- [ ] Nothing, a median is a median
- [ ] Medians can't be used for ages
> Learn fill values from the training rows only and apply them unchanged to the test rows.

? Why put cleaning steps in a function?
- [x] So exactly the same steps run on new data, and they can be tested
- [ ] Functions make pandas faster
> Notebooks cells run out of order are a classic source of irreproducible results.

? What does `s.where(s.between(16, 110))` do?
- [x] Keeps values in range and replaces the others with NaN
- [ ] Deletes rows outside the range
- [ ] Clips values to the range
> To clip instead, use `s.clip(16, 110)`.
:::
