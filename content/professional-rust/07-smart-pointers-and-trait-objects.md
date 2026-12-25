---
title: Smart pointers and trait objects
summary: Box, Rc, RefCell, Weak and Cell for data that doesn't fit simple ownership, Deref, and dyn Trait for collections of different types.
minutes: 75
kind: lesson
language: rust
---

Plain ownership covers most programs: one owner, borrowed by others for a while. A few designs need more: a value on the heap with an unknown size, data shared by several owners, or a list of different types that share a trait. **Smart pointers** handle these cases.

## Box: a value on the heap

`Box<T>` puts a value on the heap and owns it. When the box is dropped, so is the value. You need it in two situations:

1. **Recursive types**, whose size would otherwise be infinite. A decision tree node contains other nodes:

```rust
#[derive(Debug)]
enum Tree {
    Leaf(f64),                                    // a predicted probability
    Split { feature: usize, threshold: f64, left: Box<Tree>, right: Box<Tree> },
}

impl Tree {
    fn predict(&self, x: &[f64]) -> f64 {
        match self {
            Tree::Leaf(p) => *p,
            Tree::Split { feature, threshold, left, right } => {
                if x[*feature] <= *threshold { left.predict(x) } else { right.predict(x) }
            }
        }
    }
}

fn main() {
    // elo_diff <= 50 ? (home_form <= 1.5 ? 0.35 : 0.45) : 0.62
    let tree = Tree::Split {
        feature: 0,
        threshold: 50.0,
        left: Box::new(Tree::Split {
            feature: 1,
            threshold: 1.5,
            left: Box::new(Tree::Leaf(0.35)),
            right: Box::new(Tree::Leaf(0.45)),
        }),
        right: Box::new(Tree::Leaf(0.62)),
    };
    println!("{}", tree.predict(&[120.0, 1.0]));
    println!("{}", tree.predict(&[10.0, 2.0]));
}
```

Without `Box`, a `Tree` would contain a `Tree` which contains a `Tree`... and the compiler couldn't compute its size. A `Box` is always one pointer wide.

2. **Trait objects**, coming up next.

## Trait objects: dyn Trait

Generics (`impl Model`) produce a separate copy of the code for each type. That's fast, but a `Vec<T>` can only hold **one** type `T`. What if you want a list of different models: a baseline, a logistic regression and a tree?

That's what `dyn Trait` is for. A `Box<dyn Model>` can hold any type that implements `Model`:

```rust
trait Model {
    fn name(&self) -> &str;
    fn predict(&self, elo_diff: f64) -> f64;
}

struct Baseline;
struct Logistic {
    scale: f64,
}

impl Model for Baseline {
    fn name(&self) -> &str {
        "baseline"
    }
    fn predict(&self, _elo_diff: f64) -> f64 {
        0.46
    }
}

impl Model for Logistic {
    fn name(&self) -> &str {
        "logistic"
    }
    fn predict(&self, elo_diff: f64) -> f64 {
        1.0 / (1.0 + (-elo_diff / self.scale).exp())
    }
}

fn main() {
    let models: Vec<Box<dyn Model>> = vec![Box::new(Baseline), Box::new(Logistic { scale: 200.0 })];
    for m in &models {
        println!("{:>8}: {:.3}", m.name(), m.predict(100.0));
    }
}
```

Behind the scenes, a `dyn Model` reference is two pointers: one to the data and one to a **vtable**, a table of the type's method addresses. Each call looks up the method at run time (**dynamic dispatch**), which is how every method call works in Python.

| | Generics `impl Trait` / `<T: Trait>` | Trait objects `dyn Trait` |
| --- | --- | --- |
| Dispatch | static (decided at compile time) | dynamic (vtable lookup) |
| Speed | fastest, can be inlined | a little slower, can't be inlined |
| Mixed types in one collection | no | yes |
| Code size | one copy per type | one copy |

Use generics by default; use `dyn` when you need a mix of types or want to keep binary size down.

## Rc: shared ownership

Sometimes a value genuinely has several owners. `Rc<T>` (reference counted) keeps a count of owners and frees the value when the last one goes away, which is how Python manages *every* object:

```rust
use std::rc::Rc;

#[derive(Debug)]
struct PriceList {
    currency: String,
    vat_percent: u64,
}

#[derive(Debug)]
struct Checkout {
    name: String,
    prices: Rc<PriceList>,
}

fn main() {
    let prices = Rc::new(PriceList { currency: "GBP".to_string(), vat_percent: 20 });
    let web = Checkout { name: "web".to_string(), prices: Rc::clone(&prices) };
    let app = Checkout { name: "app".to_string(), prices: Rc::clone(&prices) };
    println!("owners: {}", Rc::strong_count(&prices));     // 3: prices, web and app
    println!("{} and {} both charge {}% VAT in {}", web.name, app.name, web.prices.vat_percent, web.prices.currency);
    drop(web);
    println!("owners: {}", Rc::strong_count(&prices));
    println!("{}", app.prices.currency);
}
```

`Rc::clone` doesn't copy the price list; it just adds 1 to the count. `Rc` only gives shared (read-only) access, and it isn't thread-safe; its thread-safe twin, `Arc`, is in [Fearless concurrency](/learn/professional-rust/concurrency).

## RefCell: changing shared data

`Rc` gives read-only access. To change data behind shared pointers, use `RefCell<T>`, which moves the borrow checking from compile time to **run time**: it panics if you break the rules (two mutable borrows at once):

```rust
use std::cell::RefCell;
use std::rc::Rc;

fn main() {
    let log = Rc::new(RefCell::new(Vec::<String>::new()));
    let model_log = Rc::clone(&log);
    let api_log = Rc::clone(&log);

    model_log.borrow_mut().push("model: retrained".to_string());
    api_log.borrow_mut().push("api: 200 OK".to_string());

    println!("{:?}", log.borrow());
}
```

`Rc<RefCell<T>>` is a common pattern for things like GUI state or graphs. But reach for it last: designs where data has a clear single owner are simpler and catch more mistakes at compile time.

## Weak: pointers that don't own

Two `Rc`s pointing at each other never reach a count of zero, so they're never freed: a **memory leak**, even in safe Rust. Trees are the classic case: a parent owns its children, and each child wants to know its parent. If both directions were `Rc`, neither could ever be dropped.

The fix is `std::rc::Weak`: a pointer that doesn't count as an owner. You get one with `Rc::downgrade(&rc)`, and use it with `weak.upgrade()`, which returns `Some(Rc)` if the value still exists and `None` if it has been dropped. Ownership goes down the tree; `Weak` points back up:

```rust
use std::cell::RefCell;
use std::rc::{Rc, Weak};

#[derive(Debug)]
struct Location {
    name: String,
    parent: RefCell<Weak<Location>>,          // up: doesn't own
    children: RefCell<Vec<Rc<Location>>>,     // down: owns
}

fn new_location(name: &str) -> Rc<Location> {
    Rc::new(Location { name: name.to_string(), parent: RefCell::new(Weak::new()), children: RefCell::new(Vec::new()) })
}

fn main() {
    let warehouse = new_location("Leeds DC");
    let aisle = new_location("Aisle 4");
    *aisle.parent.borrow_mut() = Rc::downgrade(&warehouse);
    warehouse.children.borrow_mut().push(Rc::clone(&aisle));

    let parent_name = aisle.parent.borrow().upgrade().map(|p| p.name.clone());
    println!("{} is in {parent_name:?}", aisle.name);
    println!("warehouse: {} strong, {} weak", Rc::strong_count(&warehouse), Rc::weak_count(&warehouse));
    println!("aisle: {} strong", Rc::strong_count(&aisle));   // the warehouse's list and our variable

    drop(warehouse);                                           // nothing else owns it, so it's freed
    println!("parent after drop: {:?}", aisle.parent.borrow().upgrade().map(|p| p.name.clone()));
}
```

Because the child only holds a `Weak`, dropping `warehouse` really frees it, and the child finds out through `upgrade()` returning `None`. You'll build a full location tree in the last exercise. (Many tree-shaped programs avoid all of this by storing nodes in a `Vec` and referring to parents and children by index: simpler, faster, and no reference counting at all. Consider that first.)

## Cell, Deref and Drop

Three more pieces complete the picture:

- **`Cell<T>`** is `RefCell`'s simpler cousin for `Copy` values such as counters and flags. `get` and `set` copy the value in and out, so no borrow is ever held and nothing can panic. Use it for a hit counter inside a struct that's otherwise shared read-only.
- **`Deref`** is the trait that lets a smart pointer be used like what it points to: `Box<Tree>` calls `Tree` methods, `Rc<PriceList>` gives you `.vat_percent`, and `String` gives you every `&str` method. Implement it for your own smart pointers and wrappers, not to fake inheritance between ordinary structs.
- **`Drop`** runs when the last owner goes away. For an `Rc`, that's when the count reaches zero. [Resources and API patterns](/learn/professional-rust/resources-and-api-patterns) uses it for guards that release resources.

```rust
use std::cell::Cell;
use std::ops::Deref;

struct CachedPage {
    html: String,
    hits: Cell<u32>,                 // changed through &self
}

impl CachedPage {
    fn serve(&self) -> &str {
        self.hits.set(self.hits.get() + 1);
        &self.html
    }
}

/// A string that is always lower case, usable anywhere a &str is.
struct Lowercase(String);

impl Lowercase {
    fn new(text: &str) -> Self {
        Lowercase(text.to_lowercase())
    }
}

impl Deref for Lowercase {
    type Target = str;
    fn deref(&self) -> &str {
        &self.0
    }
}

fn main() {
    let page = CachedPage { html: "<h1>Opening hours</h1>".to_string(), hits: Cell::new(0) };
    page.serve();
    page.serve();
    println!("{} served {} times", page.serve(), page.hits.get());

    let email = Lowercase::new("Ana@Example.ORG");
    println!("{} {} {}", email.len(), email.ends_with(".org"), &*email);   // str methods through Deref
}
```

## Which traits can be trait objects?

Not every trait can be used as `dyn Trait`. A trait is **dyn compatible** (older documentation says "object safe") only if the compiler can build a vtable for it, which rules out:

- methods that return `Self` (the size of `Self` isn't known behind a `dyn` pointer), unless marked `where Self: Sized`;
- generic methods, like `fn process<T>(&self, x: T)` (a vtable can't hold infinitely many versions);
- associated functions with no `self`, like `fn new() -> Self`, again unless marked `where Self: Sized`.

`Clone` isn't dyn compatible (`clone` returns `Self`), so `Box<dyn Clone>` doesn't compile. When you design a trait you expect to use as `dyn`, keep its methods to `&self`/`&mut self` with concrete types, and put generic helpers in a separate extension trait or mark them `where Self: Sized`. The compiler's error, when you get this wrong, lists exactly which method is the problem.


## Summary

| You need | Use |
| --- | --- |
| A single owner (the normal case) | plain values, `String`, `Vec` |
| A recursive type, or a trait object | `Box<T>`, `Box<dyn Trait>` |
| Several owners, one thread | `Rc<T>` |
| A back-pointer that mustn't keep things alive | `Weak<T>` |
| A `Copy` value changed through `&self` | `Cell<T>` |
| Several owners that can change it, one thread | `Rc<RefCell<T>>` |
| Several owners across threads | `Arc<T>`, `Arc<Mutex<T>>` ([Fearless concurrency](/learn/professional-rust/concurrency)) |

## Practice

:::exercise prust-dyn-ensemble An ensemble of models
`Model` is a trait with `predict(&self, x: f64) -> f64`. Write a struct `Ensemble` holding a `Vec<Box<dyn Model>>` with:

- `Ensemble::new() -> Ensemble`
- `add(&mut self, model: Box<dyn Model>)`
- `predict(&self, x: f64) -> Option<f64>`: the average of all models' predictions, or `None` if there are no models

@@starter
trait Model {
    fn predict(&self, x: f64) -> f64;
}

struct Constant(f64);

impl Model for Constant {
    fn predict(&self, _x: f64) -> f64 {
        self.0
    }
}

struct Ensemble {
    // add a field
}

impl Ensemble {
    fn new() -> Ensemble {
        todo!()
    }

    fn add(&mut self, model: Box<dyn Model>) {
        todo!()
    }

    fn predict(&self, x: f64) -> Option<f64> {
        todo!()
    }
}

@@solution
trait Model {
    fn predict(&self, x: f64) -> f64;
}

struct Constant(f64);

impl Model for Constant {
    fn predict(&self, _x: f64) -> f64 {
        self.0
    }
}

struct Ensemble {
    models: Vec<Box<dyn Model>>,
}

impl Ensemble {
    fn new() -> Ensemble {
        Ensemble { models: Vec::new() }
    }

    fn add(&mut self, model: Box<dyn Model>) {
        self.models.push(model);
    }

    fn predict(&self, x: f64) -> Option<f64> {
        if self.models.is_empty() {
            return None;
        }
        let total: f64 = self.models.iter().map(|m| m.predict(x)).sum();
        Some(total / self.models.len() as f64)
    }
}

@@tests
struct Linear(f64);

impl Model for Linear {
    fn predict(&self, x: f64) -> f64 {
        self.0 * x
    }
}

/// No models, no prediction
#[test]
fn empty() {
    assert_eq!(Ensemble::new().predict(1.0), None);
}

/// Averages different model types
#[test]
fn averages() {
    let mut e = Ensemble::new();
    e.add(Box::new(Constant(0.25)));
    e.add(Box::new(Linear(0.5)));
    assert_eq!(e.predict(1.5), Some(0.5));
}

@@hint
The field is `models: Vec<Box<dyn Model>>`. In `predict`, `self.models.iter().map(|m| m.predict(x)).sum::<f64>()`.
:::

:::exercise prust-box-expr An expression tree
Evaluate a small arithmetic expression tree. `Expr` is either a number, a variable `x`, or an operation with two boxed sub-expressions. Write `eval(&self, x: f64) -> f64`.

`(x + 2) * 3` at `x = 1` is 9.

@@starter
enum Expr {
    Num(f64),
    X,
    Add(Box<Expr>, Box<Expr>),
    Mul(Box<Expr>, Box<Expr>),
}

impl Expr {
    fn eval(&self, x: f64) -> f64 {
        todo!()
    }
}

@@solution
enum Expr {
    Num(f64),
    X,
    Add(Box<Expr>, Box<Expr>),
    Mul(Box<Expr>, Box<Expr>),
}

impl Expr {
    fn eval(&self, x: f64) -> f64 {
        match self {
            Expr::Num(n) => *n,
            Expr::X => x,
            Expr::Add(a, b) => a.eval(x) + b.eval(x),
            Expr::Mul(a, b) => a.eval(x) * b.eval(x),
        }
    }
}

@@tests
use Expr::*;

/// A number is itself
#[test]
fn number() {
    assert_eq!(Num(4.0).eval(10.0), 4.0);
}

/// (x + 2) * 3
#[test]
fn nested() {
    let e = Mul(Box::new(Add(Box::new(X), Box::new(Num(2.0)))), Box::new(Num(3.0)));
    assert_eq!(e.eval(1.0), 9.0);
    assert_eq!(e.eval(-2.0), 0.0);
}

/// x * x + x
#[test]
fn polynomial() {
    let e = Add(Box::new(Mul(Box::new(X), Box::new(X))), Box::new(X));
    assert_eq!(e.eval(3.0), 12.0);
}

@@hint
`match self { Expr::Num(n) => *n, Expr::X => x, Expr::Add(a, b) => a.eval(x) + b.eval(x), ... }`. A `Box` can call its contents' methods directly.
:::

:::exercise prust-weak-tree A warehouse location tree
A warehouse system models locations as a tree: a distribution centre contains aisles, aisles contain shelves. Each `Location` owns its children (`Rc`) and points back to its parent with a `Weak`, so the tree has no ownership cycles.

- `add_child(parent: &Rc<Location>, name: &str) -> Rc<Location>`: create a location, set its parent link, add it to the parent's children, and return it.
- `path(location: &Rc<Location>) -> String`: the names from the root down to this location, joined with `/`, like `"Leeds DC/Aisle 4/Shelf B"`. Follow `parent` links upwards with `upgrade()`.
- `count(location: &Rc<Location>) -> usize`: how many locations are in this subtree, including itself.

@@starter
use std::cell::RefCell;
use std::rc::{Rc, Weak};

struct Location {
    name: String,
    parent: RefCell<Weak<Location>>,
    children: RefCell<Vec<Rc<Location>>>,
}

fn root(name: &str) -> Rc<Location> {
    Rc::new(Location { name: name.to_string(), parent: RefCell::new(Weak::new()), children: RefCell::new(Vec::new()) })
}

fn add_child(parent: &Rc<Location>, name: &str) -> Rc<Location> {
    todo!()
}

fn path(location: &Rc<Location>) -> String {
    todo!()
}

fn count(location: &Rc<Location>) -> usize {
    todo!()
}

@@solution
use std::cell::RefCell;
use std::rc::{Rc, Weak};

struct Location {
    name: String,
    parent: RefCell<Weak<Location>>,
    children: RefCell<Vec<Rc<Location>>>,
}

fn root(name: &str) -> Rc<Location> {
    Rc::new(Location { name: name.to_string(), parent: RefCell::new(Weak::new()), children: RefCell::new(Vec::new()) })
}

fn add_child(parent: &Rc<Location>, name: &str) -> Rc<Location> {
    let child = root(name);
    *child.parent.borrow_mut() = Rc::downgrade(parent);
    parent.children.borrow_mut().push(Rc::clone(&child));
    child
}

fn path(location: &Rc<Location>) -> String {
    let mut names = vec![location.name.clone()];
    let mut current = location.parent.borrow().upgrade();
    while let Some(node) = current {
        names.push(node.name.clone());
        current = node.parent.borrow().upgrade();
    }
    names.reverse();
    names.join("/")
}

fn count(location: &Rc<Location>) -> usize {
    1 + location.children.borrow().iter().map(count).sum::<usize>()
}

@@tests
/// Builds paths from the root down
#[test]
fn paths() {
    let dc = root("Leeds DC");
    let aisle = add_child(&dc, "Aisle 4");
    let shelf = add_child(&aisle, "Shelf B");
    assert_eq!(path(&shelf), "Leeds DC/Aisle 4/Shelf B");
    assert_eq!(path(&aisle), "Leeds DC/Aisle 4");
    assert_eq!(path(&dc), "Leeds DC");
}

/// Counts every location in a subtree
#[test]
fn counts() {
    let dc = root("DC");
    let a = add_child(&dc, "A");
    add_child(&a, "A1");
    add_child(&a, "A2");
    add_child(&dc, "B");
    assert_eq!(count(&dc), 5);
    assert_eq!(count(&a), 3);
}

/// Children don't keep their parent alive
#[test]
fn no_cycle() {
    let dc = root("DC");
    let aisle = add_child(&dc, "Aisle 1");
    assert_eq!(Rc::strong_count(&dc), 1, "the child must hold a Weak, not an Rc, to its parent");
    assert_eq!(Rc::strong_count(&aisle), 2);
    drop(dc);
    assert!(aisle.parent.borrow().upgrade().is_none());
    assert_eq!(path(&aisle), "Aisle 1");
}

@@hint
`add_child`: make a node with `root(name)`, set `*child.parent.borrow_mut() = Rc::downgrade(parent);`, push `Rc::clone(&child)` onto the parent's children, and return `child`.

@@hint
`path`: start with this node's name, then loop with `let mut current = location.parent.borrow().upgrade();` and `while let Some(node) = current { ... }`, collecting names. Reverse them and `join("/")`.

@@hint
`count` is recursive: `1 + location.children.borrow().iter().map(count).sum::<usize>()`.
:::

:::quiz prust-pointers-check Quick check
? Why does a recursive enum like a tree need Box?
- [ ] Recursion is only allowed on the heap
- [x] Otherwise the type would contain itself and have infinite size
- [ ] Box makes it faster
> A Box is a fixed-size pointer, so the enum's size becomes finite.

? You want a Vec holding a Baseline, a Logistic and a Tree, which all implement Model. What type?
- [ ] `Vec<impl Model>`
- [x] `Vec<Box<dyn Model>>`
- [ ] `Vec<Model>`
> Trait objects allow mixing types; generics need a single concrete type.

? What does `Rc::clone(&x)` do?
- [ ] Deep-copies the value
- [x] Adds one to the reference count and returns another pointer to the same value
- [ ] Moves the value
> Shared ownership without copying.

? What happens if a RefCell is mutably borrowed twice at the same time?
- [ ] A compile error
- [x] A panic at run time
- [ ] The second borrow waits
> RefCell checks the borrowing rules at run time instead of compile time.

? In a tree, children point to their parent with `Rc` and parents own children with `Rc`. What goes wrong?
- [ ] Nothing
- [x] Parent and child keep each other's count above zero, so the tree is never freed
- [ ] It doesn't compile
> Make the back-pointer a `Weak`, so only the downward links own.

? Why doesn't `Vec<Box<dyn Clone>>` compile?
- [ ] Box can't hold traits
- [x] `Clone::clone` returns `Self`, whose size isn't known behind a `dyn` pointer, so `Clone` isn't dyn compatible
- [ ] Clone is only for Copy types
> Methods returning `Self` and generic methods stop a trait from being used as `dyn Trait`.
:::
