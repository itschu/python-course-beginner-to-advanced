---
title: Text and images with classic ML
summary: Turn text into features with bag-of-words, TF-IDF and character n-grams; route messy support tickets with logistic regression, naive Bayes, k-nearest neighbours and SVMs; handle tickets with several labels; and classify handwritten digits from raw pixels, before deep learning takes over in Phase 7.
minutes: 70
kind: lesson
---

Models need numbers. Tables are easy; text and images need converting first. The classic techniques in this lesson are still widely used: they're fast, cheap, interpretable and strong baselines for the deep learning approaches in Phase 7.

## Text as numbers: bag of words

The simplest representation counts how often each word appears, ignoring order: a **bag of words**:

```python
from sklearn.feature_extraction.text import CountVectorizer

docs = ["great value, great quality", "terrible quality", "great service"]
vectorizer = CountVectorizer()
X = vectorizer.fit_transform(docs)

print(vectorizer.get_feature_names_out())
print(X.toarray())
```

Each column is a word from the **vocabulary** learned during `fit`; each row is a document. The result is a **sparse matrix**: most entries are zero, so only the non-zero ones are stored.

## TF-IDF

Common words like "the" appear everywhere and carry little information. **TF-IDF** (term frequency × inverse document frequency) down-weights words that appear in many documents and up-weights distinctive ones:

```python
from sklearn.feature_extraction.text import TfidfVectorizer

docs = ["the kettle is great", "the blender is terrible", "the kettle broke"]
tfidf = TfidfVectorizer()
X = tfidf.fit_transform(docs)
for word, weight in zip(tfidf.get_feature_names_out(), X.toarray()[0]):
    if weight > 0:
        print(f"{word:>8}: {weight:.2f}")
```

In the first document, "great" outweighs "the", which appears in every document.

## Classifying reviews

TF-IDF plus logistic regression is a classic, surprisingly strong text classifier:

```python
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline

reviews = pd.read_csv("data/reviews.csv")
X_train, X_test, y_train, y_test = train_test_split(reviews["review"], reviews["sentiment"], test_size=0.25,
                                                    random_state=0, stratify=reviews["sentiment"])

model = make_pipeline(TfidfVectorizer(), LogisticRegression(max_iter=1000))
model.fit(X_train, y_train)
print(f"test accuracy: {model.score(X_test, y_test):.3f}")

new = ["This blender is excellent quality", "Broke after a week, total waste", "bad", "not terrible at all"]
for text, label in zip(new, model.predict(new)):
    print(f"{label:>8}: {text}")
```

Look closely at the last two. The model calls the single word "bad" **positive**. Why? In this training data, "bad" only ever appears in the phrase "not bad at all", which is positive. Models learn the data, not the language, so they pick up every quirk of their training set.

And "not terrible at all" comes out negative, because a bag of words throws away order: it just sees "terrible". Adding **n-grams** (pairs of consecutive words) captures short phrases like "not terrible" and "at all":

```python
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

reviews = pd.read_csv("data/reviews.csv")
model = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LogisticRegression(max_iter=1000, C=10))
model.fit(reviews["review"], reviews["sentiment"])
print(model.predict(["not terrible at all", "terrible", "not great"]))

vectorizer, clf = model[0], model[-1]
words = vectorizer.get_feature_names_out()
order = np.argsort(clf.coef_[0])
print("most negative:", list(words[order[:8]]))
print("most positive:", list(words[order[-8:]]))
```

The model's weights tell you which words and phrases push towards each class, so you can explain its decisions. Modern language models (transformers, Phase 7) understand order and context far better, but for many business tasks TF-IDF with a linear model is a fast, strong baseline that's hard to beat by much.

One warning about `reviews.csv`: its 400 reviews were generated from a small set of templates, so a near-perfect test score says more about the data than the model. Perfect scores on text are a reason for suspicion. Real customer text is messier, so let's use some.

## A realistic case: routing support tickets

The online homeware shop receives a few hundred customer messages a week, and each must reach the right team: deliveries, returns and refunds, payments, accounts. `tickets.csv` holds 4,000 of them from autumn 2024, each labelled with a `category` (eight topics) by the agent who handled it. They're synthetic but deliberately messy: typos, shouting in capitals, vague one-liners ("any update?"), messages about two things at once, and about 4% labelled wrongly by a busy agent. Split by time, as you would in production, and see how well TF-IDF and logistic regression route them:

```python
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report
from sklearn.pipeline import make_pipeline

tickets = pd.read_csv("data/tickets.csv")
print(tickets.sample(5, random_state=3)[["text", "category"]].to_string(index=False))
train, test = tickets[tickets["created_at"] < "2024-11-16"], tickets[tickets["created_at"] >= "2024-11-16"]

router = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LogisticRegression(max_iter=2000, C=10))
router.fit(train["text"], train["category"])
print(classification_report(test["category"], router.predict(test["text"]), digits=3))
```

Look at the sample first: "Tracking hasn't updated in 9 days" is labelled `wrong_item`, one of the agents' mistakes. About nine tickets in ten go to the right team, and the per-class report shows where it struggles. With roughly 4% of labels simply wrong, no model can get much above 96% on this data, so the gap to perfect is smaller than it looks. In practice you'd route only confident predictions automatically and send the rest to a person: the probability from `predict_proba` makes that a one-line rule.

### Typos and character n-grams

Word features treat "refund" and "refnud" as unrelated words, and an unseen misspelling contributes nothing. **Character n-grams** split text into overlapping chunks of letters ("ref", "efu", "fun", "und", ...), so a misspelt word still shares most of its chunks with the correct spelling. `analyzer="char_wb"` builds them inside word boundaries:

```python
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

tickets = pd.read_csv("data/tickets.csv")
train, test = tickets[tickets["created_at"] < "2024-11-16"], tickets[tickets["created_at"] >= "2024-11-16"]
messy = ["wher is my refnud", "my parcle hasnt arived", "the teapot came crakced"]

for name, vectorizer in [("words", TfidfVectorizer(ngram_range=(1, 2))),
                         ("characters", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5)))]:
    model = make_pipeline(vectorizer, LogisticRegression(max_iter=2000, C=10)).fit(train["text"], train["category"])
    print(f"{name:>10}: test accuracy {model.score(test['text'], test['category']):.3f}, "
          f"{len(model[0].get_feature_names_out()):,} features, typo test: {list(model.predict(messy))}")
```

Overall accuracy is about the same, but look at the misspelt "refnud": the word model latches onto "where is my" and guesses a delivery query, while the character model recognises most of "refund". Character features cost more memory (many more columns) and help most where spelling is unreliable: customer messages, product names, addresses, social media. Combining both (with `make_union`) is common.

### Naive Bayes, k-nearest neighbours and support vector machines

Three other classic classifiers work well on text, and you should know how each one thinks:

- **Naive Bayes** applies Bayes' theorem (Phase 4) with a bold simplification: it assumes every word appears independently of the others, given the class. Then $P(\text{class} \mid \text{words}) \propto P(\text{class}) \prod_w P(w \mid \text{class})$, and each $P(w \mid \text{class})$ is just a smoothed word frequency in that class's training documents. Training is one pass of counting, so it's extremely fast and works with very little data. The independence assumption is false (words come in phrases), which is why its probabilities are overconfident, as you saw in the metrics lesson, but its *ranking* of classes is often good.
- **k-nearest neighbours** stores the training documents and labels a new one by a vote of the k most similar. For TF-IDF vectors, similarity means cosine similarity. No training, but every prediction compares against every stored document, and it does badly when similar wording appears across classes.
- **Linear support vector machines** find the boundary between classes with the widest **margin**: the biggest gap to the nearest training examples on either side. Only those nearest examples (the **support vectors**) decide where the boundary goes. They're excellent on high-dimensional sparse data like text, but give scores rather than probabilities (wrap them in `CalibratedClassifierCV` if you need probabilities).

```python
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import MultinomialNB
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.svm import LinearSVC

tickets = pd.read_csv("data/tickets.csv")
train, test = tickets[tickets["created_at"] < "2024-11-16"], tickets[tickets["created_at"] >= "2024-11-16"]
models = {
    "naive Bayes": make_pipeline(TfidfVectorizer(), MultinomialNB()),
    "k-nearest neighbours (k=10, cosine)": make_pipeline(TfidfVectorizer(), KNeighborsClassifier(n_neighbors=10, metric="cosine")),
    "linear SVM": make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LinearSVC()),
    "logistic regression": make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LogisticRegression(max_iter=2000, C=10)),
}
for name, model in models.items():
    model.fit(train["text"], train["category"])
    print(f"{name:>36}: test accuracy {model.score(test['text'], test['category']):.3f}")
```

The linear models (SVM and logistic regression) lead, naive Bayes is close behind for a fraction of the cost, and k-nearest neighbours trails. That ordering is typical for text classification with a few thousand examples.

### Tickets about two things: multi-label classification

About one ticket in eight raises two issues ("the mug arrived cracked, and can you change my address"), recorded as `second_category`. Forcing one label loses the second team's half of the job. In **multi-label** classification each ticket gets a *set* of labels. The simplest approach trains one yes/no classifier per label (**one-vs-rest**) and assigns every label whose probability clears a threshold:

```python
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, hamming_loss
from sklearn.multiclass import OneVsRestClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import MultiLabelBinarizer

tickets = pd.read_csv("data/tickets.csv")
tickets["labels"] = [{c} | ({s} if isinstance(s, str) else set()) for c, s in zip(tickets["category"], tickets["second_category"])]
train, test = tickets[tickets["created_at"] < "2024-11-16"], tickets[tickets["created_at"] >= "2024-11-16"]

binarizer = MultiLabelBinarizer()
Y_train = binarizer.fit_transform(train["labels"])           # one 0/1 column per category
Y_test = binarizer.transform(test["labels"])
model = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), OneVsRestClassifier(LogisticRegression(max_iter=2000, C=10)))
model.fit(train["text"], Y_train)
probs = model.predict_proba(test["text"])

for threshold in [0.5, 0.3]:
    pred = (probs >= threshold).astype(int)
    pred[np.arange(len(pred)), probs.argmax(axis=1)] = 1                  # every ticket gets at least one label
    exact = np.mean((pred == Y_test).all(axis=1))
    print(f"threshold {threshold}: exact label sets {exact:.3f}, micro F1 {f1_score(Y_test, pred, average='micro'):.3f}, "
          f"Hamming loss {hamming_loss(Y_test, pred):.4f}")
example = test["text"].iloc[np.flatnonzero(Y_test.sum(axis=1) == 2)[0]]
print(example, "->", binarizer.classes_[probs[test["text"].tolist().index(example)] >= 0.3].tolist())
```

Multi-label metrics come in several flavours: **exact match** (subset accuracy) demands the whole set be right; **micro F1** pools every label decision; **Hamming loss** is the share of individual label decisions that are wrong. A lower threshold finds more second topics at the cost of a few spurious ones; as always, choose it by what each mistake costs. If labels depend on each other strongly, scikit-learn's `ClassifierChain` feeds each label's prediction into the next.



## Images as numbers: pixels

A greyscale image is a grid of brightness values. The digits dataset contains 1,797 handwritten digits, each 8×8 pixels:

```python
import matplotlib.pyplot as plt
from sklearn.datasets import load_digits

digits = load_digits()
print(digits.images.shape, "->", digits.data.shape)    # each 8x8 image flattened to 64 features

fig, axes = plt.subplots(2, 8, figsize=(9, 2.6))
for ax, image, label in zip(axes.ravel(), digits.images, digits.target):
    ax.imshow(image, cmap="gray_r")
    ax.set_title(label)
    ax.axis("off")
fig.tight_layout()
plt.show()
```

Flatten each image into a vector of 64 pixel values, and any classifier can learn from it:

```python
from sklearn.datasets import load_digits
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC

X, y = load_digits(return_X_y=True)
X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.25, random_state=0, stratify=y)

for name, model in [("logistic regression", make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))),
                    ("k-nearest neighbours", KNeighborsClassifier(n_neighbors=3)),
                    ("support vector machine", SVC(gamma="scale"))]:
    model.fit(X_train, y_train)
    print(f"{name:>22}: test accuracy {model.score(X_test, y_test):.3f}")
```

The k-nearest neighbours and support vector machine from the ticket section work on pixels too. Here the SVM uses a **kernel** (`SVC`'s default RBF kernel), which lets it draw curved boundaries by implicitly comparing images through a similarity function instead of a straight line through pixel space. Both work well on small, clean images.

Which digits get confused?

```python
import matplotlib.pyplot as plt
import numpy as np
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split
from sklearn.svm import SVC

digits = load_digits()
X_train, X_test, y_train, y_test, img_train, img_test = train_test_split(
    digits.data, digits.target, digits.images, test_size=0.25, random_state=0, stratify=digits.target)
pred = SVC(gamma="scale").fit(X_train, y_train).predict(X_test)
wrong = np.flatnonzero(pred != y_test)
print(f"{len(wrong)} mistakes out of {len(y_test)}")

fig, axes = plt.subplots(1, min(6, len(wrong)), figsize=(8, 1.8))
for ax, i in zip(np.atleast_1d(axes), wrong[:6]):
    ax.imshow(img_test[i], cmap="gray_r")
    ax.set_title(f"true {y_test[i]}, pred {pred[i]}", fontsize=8)
    ax.axis("off")
fig.tight_layout()
plt.show()
```

Pixel features work for tiny, centred digits, but they break down for real photos: shift a cat ten pixels to the left and every feature changes. Convolutional neural networks (Phase 7) learn features that don't care where in the image something appears.

## Practice

:::exercise text-clf A ticket router
Write `train_router(texts, labels)` that returns a fitted pipeline of `TfidfVectorizer(ngram_range=(1, 2))` and `LogisticRegression(max_iter=2000, C=10)`.

Then write `route(model, texts, min_confidence)` returning a list with one entry per text: the predicted category if the model's highest probability is **at least** `min_confidence`, otherwise `"needs_human"`.

@@starter
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

def train_router(texts, labels):
    return None

def route(model, texts, min_confidence):
    return []

@@solution
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

def train_router(texts, labels):
    model = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LogisticRegression(max_iter=2000, C=10))
    return model.fit(texts, labels)

def route(model, texts, min_confidence):
    probs = model.predict_proba(texts)
    best = probs.argmax(axis=1)
    return [model.classes_[b] if probs[i, b] >= min_confidence else "needs_human" for i, b in enumerate(best)]

@@tests
import pandas as pd

def data():
    t = pd.read_csv("data/tickets.csv")
    return t[t["created_at"] < "2024-11-16"], t[t["created_at"] >= "2024-11-16"]

def test_accuracy():
    """Routes most held-out tickets correctly"""
    train, test = data()
    model = train_router(train["text"], train["category"])
    routed = route(model, test["text"], 0.0)
    accuracy = sum(r == c for r, c in zip(routed, test["category"])) / len(test)
    assert accuracy > 0.88, accuracy

def test_confident_tickets_are_more_accurate():
    """Tickets routed automatically at a high bar are more accurate than average"""
    train, test = data()
    model = train_router(train["text"], train["category"])
    routed = route(model, test["text"], 0.7)
    auto = [(r, c) for r, c in zip(routed, test["category"]) if r != "needs_human"]
    assert 0 < len(auto) < len(test)
    assert sum(r == c for r, c in auto) / len(auto) > 0.93

def test_bigrams():
    """Uses word pairs"""
    train, _ = data()
    model = train_router(train["text"].head(300), train["category"].head(300))
    assert any(" " in f for f in model[0].get_feature_names_out()), "use ngram_range=(1, 2)"
:::

:::exercise text-multilabel From probabilities to label sets
In multi-label routing, every ticket must go to at least one team, and to every team whose probability clears a threshold.

Write `label_sets(probs, classes, threshold)`: `probs` is a 2D array (one row per ticket, one column per class) and `classes` the matching class names. Return a list of sets: for each row, every class with probability **at least** `threshold`, plus the single most probable class even if it's below the threshold.

Then write `exact_match(true_sets, predicted_sets)`: the share of tickets whose predicted set equals the true set exactly.

@@starter
import numpy as np

def label_sets(probs, classes, threshold):
    return [set() for _ in probs]

def exact_match(true_sets, predicted_sets):
    return 0.0

@@solution
import numpy as np

def label_sets(probs, classes, threshold):
    probs = np.asarray(probs)
    out = []
    for row in probs:
        chosen = {classes[j] for j in np.flatnonzero(row >= threshold)}
        chosen.add(classes[int(row.argmax())])
        out.append(chosen)
    return out

def exact_match(true_sets, predicted_sets):
    return float(np.mean([t == p for t, p in zip(true_sets, predicted_sets)]))

@@tests
import numpy as np

CLASSES = ["delivery", "refund", "account"]

def test_threshold():
    """Every class above the threshold is included"""
    probs = [[0.6, 0.35, 0.05], [0.1, 0.2, 0.7]]
    assert label_sets(probs, CLASSES, 0.3) == [{"delivery", "refund"}, {"account"}]

def test_always_one_label():
    """A ticket with nothing above the threshold still gets its best class"""
    assert label_sets([[0.2, 0.25, 0.15]], CLASSES, 0.5) == [{"refund"}]

def test_exact_match():
    """Only identical sets count"""
    true = [{"delivery"}, {"delivery", "refund"}, {"account"}]
    pred = [{"delivery"}, {"delivery"}, {"account"}]
    assert np.isclose(exact_match(true, pred), 2 / 3)
:::

:::exercise img-knn Choose k for digits
Write `best_k(X_train, y_train, ks)` that evaluates `KNeighborsClassifier(n_neighbors=k)` for each `k` with 5-fold cross-validation (accuracy) and returns the `k` with the highest mean score (the smallest such `k` if there's a tie).

@@starter
from sklearn.model_selection import cross_val_score
from sklearn.neighbors import KNeighborsClassifier

def best_k(X_train, y_train, ks):
    return ks[0]

@@solution
from sklearn.model_selection import cross_val_score
from sklearn.neighbors import KNeighborsClassifier

def best_k(X_train, y_train, ks):
    scores = {k: cross_val_score(KNeighborsClassifier(n_neighbors=k), X_train, y_train, cv=5).mean() for k in ks}
    best = max(scores.values())
    return min(k for k, s in scores.items() if s == best)

@@tests
from sklearn.datasets import load_digits
from sklearn.model_selection import cross_val_score
from sklearn.neighbors import KNeighborsClassifier

def test_reference():
    """Picks the best k by cross-validation"""
    X, y = load_digits(return_X_y=True)
    ks = [1, 3, 5, 15, 51]
    s = {k: cross_val_score(KNeighborsClassifier(n_neighbors=k), X, y, cv=5).mean() for k in ks}
    m = max(s.values())
    assert best_k(X, y, ks) == min(k for k, v in s.items() if v == m)
:::

:::quiz text-quiz Quick check
? What does a bag-of-words representation ignore?
- [x] Word order
- [ ] Which words appear
- [ ] How often words appear
> "Not good" and "good, not" look identical without n-grams.

? Why does TF-IDF down-weight a word like "the"?
- [x] It appears in almost every document, so it doesn't distinguish them
- [ ] It's too short
- [ ] It's a stop word in every language
> Distinctive words get higher weights.

? How does k-nearest neighbours classify a new image?
- [x] By the majority label of the k most similar training images
- [ ] By learning weights for each pixel
- [ ] By building a decision tree
> It stores the training data and compares at prediction time.

? Why do raw pixel features struggle with real photographs?
- [x] Moving or resizing the object changes all the pixel values
- [ ] Photos have too few pixels
- [ ] Colour can't be represented as numbers
> CNNs learn features that tolerate shifts and changes of scale.
? Customers often misspell product names and key words. Which features help most?
- [x] Character n-grams, which still match most of a misspelt word
- [ ] Word bigrams
- [ ] Removing every word with a typo
> A misspelling shares most of its character chunks with the correct word.

? Why are naive Bayes probabilities usually overconfident?
- [x] It treats each word as independent evidence, so words that always appear together are counted several times
- [ ] It ignores word frequencies
- [ ] It's a deep learning model
> The independence assumption double-counts correlated evidence.

? A ticket says "the vase arrived smashed and I want to change my address". What does a single-label classifier lose?
- [x] The second issue: one team never hears about it, which is why multi-label classification assigns a set of labels
- [ ] Nothing
- [ ] The word order
> Multi-label routing sends each ticket to every team it concerns.
:::
