---
title: Recursion and data structures
summary: Write recursive functions for nested data, then choose the right structure for the job, from stacks, queues and trees to graphs, heaps and sorted lists with bisect.
minutes: 70
kind: lesson
---

An online shop's catalogue isn't a flat list. "Kitchen" contains "Cookware", which contains "Pans", which contains "Frying pans", and nobody can tell you in advance how deep it goes. A parcel company's depots form a network, and the question "what's the fastest route from Leeds to Truro?" has nothing to do with lists at all. A support desk needs the most urgent ticket next, not the oldest.

Lists and dicts carried you through Phase 1. This lesson adds the tools for data with **shape**: recursion for nested things, and the structures (stacks, queues, trees, graphs, heaps and sorted lists) that professional code reaches for when a plain list is the wrong fit. [Algorithms and complexity](/learn/professional-python/algorithms-and-complexity) then measures how much the choice matters.

## Recursion: a function that calls itself

A **recursive** function solves a problem by solving smaller versions of the same problem. It needs two parts:

- a **base case** small enough to answer directly, and
- a **recursive case** that reduces the problem and calls the function again.

Counting all the products in a nested catalogue is a natural fit. Each category has some products of its own plus subcategories, which are themselves categories:

```python
catalogue = {
    "name": "Kitchen",
    "products": 4,
    "children": [
        {"name": "Cookware", "products": 2, "children": [
            {"name": "Pans", "products": 11, "children": []},
            {"name": "Pots", "products": 7, "children": []},
        ]},
        {"name": "Knives", "products": 9, "children": []},
    ],
}

def count_products(category):
    total = category["products"]                    # this category's own products
    for child in category["children"]:              # base case: no children, loop does nothing
        total += count_products(child)              # recursive case: same problem, smaller tree
    return total

print(count_products(catalogue))
```

You don't need to imagine the whole tree. Trust that `count_products(child)` returns the right answer for the child (that's the recursive "leap of faith"), and only check that the current level combines the answers correctly and that the recursion eventually reaches the base case.

### The call stack

Each call gets its own **frame** on the **call stack**, holding its local variables, and waits for the calls it makes to return. Printing with indentation by depth shows the stack growing and shrinking:

```python
def count_products(category, depth=0):
    print("  " * depth + f"enter {category['name']}")
    total = category["products"]
    for child in category["children"]:
        total += count_products(child, depth + 1)
    print("  " * depth + f"leave {category['name']} -> {total}")
    return total

tree = {"name": "Kitchen", "products": 4, "children": [
    {"name": "Cookware", "products": 2, "children": [{"name": "Pans", "products": 11, "children": []}]},
    {"name": "Knives", "products": 9, "children": []},
]}
count_products(tree)
```

The stack is finite. Python limits its depth (the limit is 1,000 frames by default in CPython) and raises `RecursionError` rather than crashing:

```python expect-error
import sys
print("limit:", sys.getrecursionlimit())

def depth(n):
    return 0 if n == 0 else 1 + depth(n - 1)

print(depth(500))       # fine
print(depth(100_000))   # far deeper than the limit
```

So recursion is right for data that is *wide but not very deep*: a catalogue, a file system, a JSON document, an org chart. For data that can be thousands of levels deep (a linked chain of 50,000 records, a long comment thread), use a loop. Python doesn't optimise tail calls, so even "tail-recursive" functions use one frame per call.

### Turning recursion into a loop

Any recursion can be rewritten with an explicit **stack**, a list you push to and pop from. The function call stack is replaced by one you control, with no depth limit:

```python
def count_products_iterative(root):
    total = 0
    stack = [root]
    while stack:
        category = stack.pop()              # take the most recently added
        total += category["products"]
        stack.extend(category["children"])  # remember the children for later
    return total

tree = {"name": "Kitchen", "products": 4, "children": [
    {"name": "Cookware", "products": 2, "children": [{"name": "Pans", "products": 11, "children": []}]},
    {"name": "Knives", "products": 9, "children": []},
]}
print(count_products_iterative(tree))
```

The recursive version is usually clearer; the iterative one is safer for unknown depth. Both visit every node once.

### Passing state down: paths

Often each level needs something from above, like the path so far. Pass it as an argument (and build new lists rather than mutating a shared one):

```python
def leaf_paths(category, prefix=()):
    path = prefix + (category["name"],)
    if not category["children"]:
        return [" > ".join(path)]
    paths = []
    for child in category["children"]:
        paths.extend(leaf_paths(child, path))
    return paths

tree = {"name": "Kitchen", "products": 4, "children": [
    {"name": "Cookware", "products": 2, "children": [
        {"name": "Pans", "products": 11, "children": []},
        {"name": "Pots", "products": 7, "children": []}]},
    {"name": "Knives", "products": 9, "children": []},
]}
for p in leaf_paths(tree):
    print(p)
```

Using a tuple for `prefix` matters. A default of `prefix=[]` that you `append` to would be the shared-default trap from Phase 1, and siblings would see each other's names.

## Stacks and queues

A **stack** is last-in, first-out: like a pile of plates. A Python list is a perfect stack: `append` and `pop()` both work at the end, instantly. Undo histories, the call stack and "matching brackets" checks are stacks.

A **queue** is first-in, first-out: the order people arrive is the order they're served. Don't use `list.pop(0)` for a queue: removing the first item makes Python shift every other item along, which gets slow as the list grows. Use `collections.deque` ("deck"), which adds and removes at both ends instantly:

```python
from collections import deque

support = deque()
support.append("ticket-101: can't log in")       # join the back
support.append("ticket-102: refund request")
support.append("ticket-103: wrong address")

print(support.popleft())                          # serve the front
print(len(support), "waiting")
support.appendleft("ticket-099: escalated")       # push to the front
print(list(support))

recent = deque(maxlen=3)                           # keeps only the last 3
for page in ["home", "pans", "knives", "basket", "checkout"]:
    recent.append(page)
print(list(recent))
```

## Trees

A **tree** is nested data with one root, where every node except the root has exactly one parent. You've already used one: the catalogue. Others are everywhere: folders, HTML documents, JSON, organisation charts, decision trees in Phase 5.

Nested dicts are fine for data you've loaded. For data your program builds and manipulates, a small class is clearer:

```python
from dataclasses import dataclass, field

@dataclass
class Node:
    name: str
    size_kb: int = 0
    children: list["Node"] = field(default_factory=list)

    def total_size(self):
        return self.size_kb + sum(c.total_size() for c in self.children)

    def find(self, name):
        """Depth-first search: return the first node called name, or None."""
        if self.name == name:
            return self
        for child in self.children:
            found = child.find(name)
            if found is not None:
                return found
        return None

root = Node("site", 2, [
    Node("images", 0, [Node("logo.png", 40), Node("hero.jpg", 380)]),
    Node("index.html", 12),
    Node("css", 0, [Node("main.css", 25)]),
])
print(root.total_size())
print(root.find("hero.jpg"))
print(root.find("missing.txt"))
```

## Graphs

A **graph** is a set of **nodes** joined by **edges**, with no rule about parents: depots joined by delivery routes, web pages joined by links, packages joined by dependencies, people joined by friendships. A tree is a special graph. The standard Python representation is an **adjacency dict**: each node maps to its neighbours.

```python
routes = {
    "Leeds":      ["Manchester", "Sheffield"],
    "Manchester": ["Leeds", "Birmingham"],
    "Sheffield":  ["Leeds", "Birmingham", "Nottingham"],
    "Nottingham": ["Sheffield"],
    "Birmingham": ["Manchester", "Sheffield", "Bristol"],
    "Bristol":    ["Birmingham", "Exeter"],
    "Exeter":     ["Bristol", "Truro"],
    "Truro":      ["Exeter"],
}
print(routes["Birmingham"])
```

### Breadth-first search: fewest hops

**Breadth-first search** (BFS) explores the graph in rings: all nodes one hop away, then two hops, and so on. Because it explores in order of distance, the first time it reaches a node is by the route with the **fewest edges**. It uses a queue, and a `seen` set so it never visits a node twice (graphs, unlike trees, have cycles: Leeds to Manchester and back again forever).

```python
from collections import deque

routes = {
    "Leeds": ["Manchester", "Sheffield"], "Manchester": ["Leeds", "Birmingham"],
    "Sheffield": ["Leeds", "Birmingham", "Nottingham"], "Nottingham": ["Sheffield"],
    "Birmingham": ["Manchester", "Sheffield", "Bristol"], "Bristol": ["Birmingham", "Exeter"],
    "Exeter": ["Bristol", "Truro"], "Truro": ["Exeter"],
}

def fewest_hops(graph, start, goal):
    previous = {start: None}                 # also acts as the "seen" set
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            path = []
            while node is not None:          # walk back to the start
                path.append(node)
                node = previous[node]
            return path[::-1]
        for neighbour in graph[node]:
            if neighbour not in previous:
                previous[neighbour] = node
                queue.append(neighbour)
    return None                              # unreachable

print(fewest_hops(routes, "Leeds", "Truro"))
print(fewest_hops(routes, "Nottingham", "Manchester"))
```

**Depth-first search** (DFS) uses a stack (or recursion) instead, and goes as deep as possible before backing up. It doesn't find shortest paths, but it's the natural tool for "can I reach X at all?", for exploring every node, and for detecting cycles.

### Ordering dependencies

A build system must compile a library before the code that uses it; a deployment must start the database before the web server. Edges mean "must come before", and the goal is an order that respects every edge: a **topological sort**. If there's a cycle (A needs B, B needs A), no valid order exists, and the program must say so instead of looping forever.

The standard library has one built in, in `graphlib`:

```python
from graphlib import TopologicalSorter, CycleError

# service -> the services it needs to be running first
needs = {"web": {"db", "cache"}, "worker": {"db", "queue"}, "db": {"network"},
         "cache": {"network"}, "queue": {"network"}, "network": set()}
print(list(TopologicalSorter(needs).static_order()))

try:
    list(TopologicalSorter({"auth": {"users"}, "users": {"auth"}}).static_order())
except CycleError as e:
    print("CycleError:", e.args[1])
```

Use `graphlib` at work. The third exercise has you write the algorithm yourself, because the idea (repeatedly take something with no remaining prerequisites) appears in many disguises: task schedulers, spreadsheet recalculation, database migrations.

## Heaps: always the smallest next

A support desk wants the **most urgent** ticket next. Sorting the whole list each time a ticket arrives is wasteful. A **heap** keeps a list arranged so the smallest item is always at index 0, and adding or removing an item only takes a few steps, even with millions of items. Python's `heapq` module works on an ordinary list:

```python
import heapq

tickets = []
heapq.heappush(tickets, (2, 1, "refund request"))       # (priority, arrival order, description)
heapq.heappush(tickets, (1, 2, "site down for a customer"))
heapq.heappush(tickets, (3, 3, "typo on help page"))
heapq.heappush(tickets, (1, 4, "payment failures"))

while tickets:
    priority, arrival, text = heapq.heappop(tickets)
    print(priority, text)
```

Lower numbers come out first. Two things to copy from this example:

- Tuples compare item by item, so `(priority, ...)` sorts by priority first. For "largest first", push negative numbers.
- The **arrival counter** breaks ties. Without it, two tickets with the same priority would be compared by their next field; if that's a dict or an object that can't be compared, `heappop` raises `TypeError`. With the counter, equal priorities also come out in arrival order.

`heapq.nlargest(k, items, key=...)` and `nsmallest` find the top k without sorting everything, which is the right tool for "the 10 biggest orders out of 5 million":

```python
import heapq

orders = [("A-17", 4_200), ("A-18", 199), ("A-19", 15_000), ("A-20", 820), ("A-21", 15_000)]
print(heapq.nlargest(3, orders, key=lambda o: o[1]))
```

## Sorted lists and bisect

A courier prices parcels by weight band: up to 250 g costs £2.70, up to 1 kg £3.99, and so on. With bands in a sorted list, **binary search** finds the right band by repeatedly halving the range, like finding a name in a printed phone book. The `bisect` module does it:

```python
import bisect

limits_g = [250, 1000, 2000, 5000, 10000]      # upper limit of each band, inclusive
prices_p = [270, 399, 549, 799, 1299]          # price of each band, in pence

def parcel_price(weight_g):
    band = bisect.bisect_left(limits_g, weight_g)
    if band == len(limits_g):
        raise ValueError(f"{weight_g} g is over the 10 kg limit")
    return prices_p[band]

for w in [100, 250, 251, 1000, 4999, 10000]:
    print(w, "g ->", parcel_price(w), "p")
```

`bisect_left(a, x)` returns the first position where `x` could be inserted keeping `a` sorted, *before* any equal items; `bisect_right` returns the position *after* them. That difference is exactly the difference between "up to and including 250 g" and "under 250 g", so read your band rules carefully and test the boundaries, as above.

`bisect.insort(a, x)` inserts into a sorted list, keeping it sorted. Binary search only works on **sorted** data: on an unsorted list it returns a confident, wrong answer with no error.

## Choosing a structure

| You need to... | Use | Why |
| --- | --- | --- |
| Keep items in order, add at the end | `list` | Fast append, index and iterate |
| Check "have I seen this?" | `set` | Membership is instant regardless of size |
| Look up by key | `dict` | Instant lookup by key |
| Undo, backtrack, depth-first | `list` as a stack | `append`/`pop` at the end |
| First come, first served; breadth-first | `collections.deque` | Fast at both ends |
| Always take the smallest/most urgent | `heapq` | Push and pop in a few steps |
| Find a value's position in sorted data, ranges, bands | sorted `list` + `bisect` | Halving search |
| Nested, one parent each | tree (nested dicts or a `Node` class) | Mirrors the data |
| Arbitrary connections | adjacency `dict` (or NetworkX) | Neighbours per node |

At work, reach for the library first: `graphlib` for dependency order, `heapq` for priorities, [NetworkX](https://networkx.org/) for serious graph analysis (it ships in the browser's Python too), and a database for anything that must survive a restart.

## Worked case: the fastest delivery route

BFS finds the route with the fewest hops, but drivers care about **time**, and edges have different lengths. Leeds to Manchester is quicker than Leeds to Sheffield to Birmingham. **Dijkstra's algorithm** is BFS with a heap instead of a queue: always expand the unvisited depot with the smallest total time so far. Since every edge takes a non-negative time, the first time a depot comes off the heap, its time is final.

```python
import heapq

# minutes between depots (both directions)
legs = [("Leeds", "Manchester", 70), ("Leeds", "Sheffield", 55), ("Sheffield", "Birmingham", 95),
        ("Manchester", "Birmingham", 100), ("Sheffield", "Nottingham", 50), ("Nottingham", "Birmingham", 60),
        ("Birmingham", "Bristol", 95), ("Bristol", "Exeter", 80), ("Exeter", "Truro", 100)]

graph = {}
for a, b, minutes in legs:
    graph.setdefault(a, []).append((b, minutes))
    graph.setdefault(b, []).append((a, minutes))

def fastest_route(graph, start, goal):
    best = {start: 0}
    previous = {}
    heap = [(0, start)]
    while heap:
        time, depot = heapq.heappop(heap)
        if depot == goal:
            path = [goal]
            while path[-1] != start:
                path.append(previous[path[-1]])
            return time, path[::-1]
        if time > best[depot]:
            continue                                    # a stale entry: we already found a quicker way
        for neighbour, minutes in graph[depot]:
            new_time = time + minutes
            if new_time < best.get(neighbour, float("inf")):
                best[neighbour] = new_time
                previous[neighbour] = depot
                heapq.heappush(heap, (new_time, neighbour))
    return None

print(fastest_route(graph, "Leeds", "Truro"))
print(fastest_route(graph, "Leeds", "Birmingham"))
```

Leeds to Birmingham via Sheffield takes 150 minutes, against 170 via Manchester, and the algorithm picks it without trying every possible route. Two details from real routing code are visible here. The `if time > best[depot]: continue` line skips **stale** heap entries: when a quicker route to a depot is found, the old entry isn't removed from the heap (that would be slow); it's ignored when it surfaces. And the algorithm requires non-negative times: with negative edges (refunds in a cost graph, say), you need a different algorithm (Bellman-Ford).

Real route planners add more (traffic by time of day, driver hours, vehicle capacity), but most start from exactly this loop.

## Common mistakes

- **No base case, or one that's never reached**, giving `RecursionError`. Check that every recursive call works on something strictly smaller.
- **Recursing over data of unknown depth.** Fine for a catalogue; not for a 100,000-step chain. Use an explicit stack.
- **A mutable default accumulator** (`def walk(node, seen=[])`), shared between calls to the function.
- **Forgetting `seen` in a graph search**, so a cycle makes it loop forever.
- **`list.pop(0)` as a queue.** Use `deque.popleft()`.
- **Heap entries that can't be compared** when priorities tie. Add a counter as the second element.
- **`bisect` on unsorted data, or the wrong side** (`bisect_left` versus `bisect_right`) at a boundary. Test the exact boundary values.

## Practice

:::exercise ds-category-paths Flatten a category tree
Write `category_paths(node)` for an online shop's category tree. Each node is a dict with `"name"` and `"children"` (a list of nodes). Return a list of strings, one for **every** category (not just the leaves), giving its full path joined with `" > "`, in depth-first order: a category comes before its children, and children keep their order.

For the tree in the tests, the first three results are `"Home"`, `"Home > Kitchen"`, `"Home > Kitchen > Cookware"`.

@@starter
def category_paths(node, prefix=()):
    return []

@@solution
def category_paths(node, prefix=()):
    path = prefix + (node["name"],)
    result = [" > ".join(path)]
    for child in node["children"]:
        result.extend(category_paths(child, path))
    return result

@@tests
TREE = {"name": "Home", "children": [
    {"name": "Kitchen", "children": [
        {"name": "Cookware", "children": [
            {"name": "Pans", "children": []},
            {"name": "Pots", "children": []}]},
        {"name": "Knives", "children": []}]},
    {"name": "Garden", "children": [{"name": "Tools", "children": []}]},
]}

def test_full_tree():
    """Every category appears once, parents before children"""
    assert category_paths(TREE) == [
        "Home", "Home > Kitchen", "Home > Kitchen > Cookware",
        "Home > Kitchen > Cookware > Pans", "Home > Kitchen > Cookware > Pots",
        "Home > Kitchen > Knives", "Home > Garden", "Home > Garden > Tools",
    ]

def test_single_node():
    """A tree with one node gives one path"""
    assert category_paths({"name": "Sale", "children": []}) == ["Sale"]

def test_calls_are_independent():
    """Calling twice gives the same answer (no shared state between calls)"""
    first = category_paths(TREE)
    assert category_paths(TREE) == first
    assert category_paths({"name": "X", "children": []}) == ["X"]

def test_deep_tree():
    """Works for a chain 200 levels deep"""
    node = {"name": "c199", "children": []}
    for i in range(198, -1, -1):
        node = {"name": f"c{i}", "children": [node]}
    paths = category_paths(node)
    assert len(paths) == 200 and paths[-1].count(" > ") == 199

@@hint
Build this node's path from the prefix, add it to the result, then extend the result with each child's paths, passing the new path down.

@@hint
Keep `prefix` a tuple: `path = prefix + (node["name"],)` makes a new tuple, so sibling calls can't affect each other.
:::

:::exercise ds-tariff-bisect Price a parcel with bisect
A courier's price list has weight bands, each with an **inclusive** upper limit in grams:

| Up to (g) | Price (p) |
| --- | --- |
| 100 | 155 |
| 750 | 270 |
| 2000 | 399 |
| 10000 | 649 |
| 20000 | 1049 |

Write `parcel_price(weight_g)` using `bisect` on the `LIMITS` list. Weights must be greater than 0; raise `ValueError` for 0 or less, and for anything over 20,000 g.

@@starter
import bisect

LIMITS = [100, 750, 2000, 10000, 20000]
PRICES = [155, 270, 399, 649, 1049]

def parcel_price(weight_g):
    pass

@@solution
import bisect

LIMITS = [100, 750, 2000, 10000, 20000]
PRICES = [155, 270, 399, 649, 1049]

def parcel_price(weight_g):
    if weight_g <= 0:
        raise ValueError("weight must be positive")
    band = bisect.bisect_left(LIMITS, weight_g)
    if band == len(LIMITS):
        raise ValueError(f"{weight_g} g is over the {LIMITS[-1]} g limit")
    return PRICES[band]

@@tests
def raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False

def test_typical():
    """Weights inside bands"""
    assert [parcel_price(w) for w in (50, 500, 1500, 7000, 15000)] == [155, 270, 399, 649, 1049]

def test_boundaries_inclusive():
    """A weight exactly on a limit belongs to that band"""
    assert [parcel_price(w) for w in (100, 750, 2000, 10000, 20000)] == [155, 270, 399, 649, 1049]

def test_just_over():
    """One gram over a limit moves to the next band"""
    assert [parcel_price(w) for w in (101, 751, 2001, 10001)] == [270, 399, 649, 1049]

def test_fractional_weights():
    """Fractional grams work too"""
    assert parcel_price(100.5) == 270 and parcel_price(0.4) == 155

def test_invalid():
    """Zero, negative and overweight parcels raise ValueError"""
    assert raises(lambda: parcel_price(0))
    assert raises(lambda: parcel_price(-5))
    assert raises(lambda: parcel_price(20001))

def test_uses_bisect():
    """Uses the bisect module"""
    assert "bisect" in source.split("def parcel_price", 1)[1], "use bisect inside parcel_price"

@@hint
`bisect.bisect_left(LIMITS, weight_g)` gives the index of the first limit that is greater than or equal to the weight, which is exactly the band for an inclusive upper limit.

@@hint
If that index equals `len(LIMITS)`, the weight is above every limit.
:::

:::exercise ds-install-order Install order with cycle detection
A deployment tool must start services in an order where every service starts after everything it needs. Write `start_order(needs)`, where `needs` maps each service to a list of services it needs. Services that appear only as requirements also need starting.

Return a list of all services such that each comes after everything it needs. When several services are ready at the same time, take them in **alphabetical** order, so the answer is unique. If there's a cycle, raise `ValueError` whose message names the services involved in the cycle (or still blocked by it), in alphabetical order, e.g. `"cycle among: auth, users"`.

Don't use `graphlib`: write the algorithm.

@@starter
def start_order(needs):
    return []

@@solution
import heapq

def start_order(needs):
    services = set(needs)
    for reqs in needs.values():
        services.update(reqs)
    waiting_on = {s: set(needs.get(s, ())) for s in services}
    needed_by = {s: [] for s in services}
    for service, reqs in waiting_on.items():
        for r in reqs:
            needed_by[r].append(service)
    ready = [s for s in services if not waiting_on[s]]
    heapq.heapify(ready)
    order = []
    while ready:
        s = heapq.heappop(ready)
        order.append(s)
        for dependant in needed_by[s]:
            waiting_on[dependant].discard(s)
            if not waiting_on[dependant]:
                heapq.heappush(ready, dependant)
    if len(order) != len(services):
        stuck = sorted(s for s in services if waiting_on[s])
        raise ValueError("cycle among: " + ", ".join(stuck))
    return order

@@tests
def respects(order, needs):
    pos = {s: i for i, s in enumerate(order)}
    return all(pos[r] < pos[s] for s, reqs in needs.items() for r in reqs)

NEEDS = {"web": ["db", "cache"], "worker": ["db", "queue"], "db": ["network"],
         "cache": ["network"], "queue": ["network"]}

def test_valid_order():
    """Every service starts after what it needs"""
    order = start_order(NEEDS)
    assert sorted(order) == ["cache", "db", "network", "queue", "web", "worker"], order
    assert respects(order, NEEDS), order

def test_alphabetical_ties():
    """Ready services are taken alphabetically"""
    assert start_order(NEEDS) == ["network", "cache", "db", "queue", "web", "worker"]

def test_independent_services():
    """Services with no requirements are all included"""
    assert start_order({"b": [], "a": [], "c": ["a"]}) == ["a", "b", "c"]
    assert start_order({}) == []

def test_cycle():
    """A cycle raises ValueError naming the services involved"""
    try:
        start_order({"auth": ["users"], "users": ["auth"], "web": []})
    except ValueError as e:
        assert str(e) == "cycle among: auth, users", str(e)
        return
    raise AssertionError("expected ValueError for a cycle")

def test_blocked_by_cycle():
    """Services that depend on a cycle are reported too"""
    try:
        start_order({"a": ["b"], "b": ["c"], "c": ["b"], "d": []})
    except ValueError as e:
        assert str(e) == "cycle among: a, b, c", str(e)
        return
    raise AssertionError("expected ValueError")

def test_self_dependency():
    """A service that needs itself is a cycle"""
    try:
        start_order({"x": ["x"]})
    except ValueError:
        return
    raise AssertionError("expected ValueError")

def test_no_graphlib():
    """Doesn't use graphlib"""
    assert "graphlib" not in source

@@hint
Count, for each service, which requirements it's still waiting on. Services waiting on nothing are ready. Repeatedly take the alphabetically first ready service, add it to the order, and remove it from everything that was waiting on it.

@@hint
Keep the ready services in a heap (or sort the list each time) so the alphabetically first comes out next. If the loop ends before every service is in the order, the ones still waiting are in, or behind, a cycle.
:::

:::exercise ds-fastest-route Fastest delivery route
Write `fastest_route(legs, start, goal)` for a parcel network. `legs` is a list of `(depot_a, depot_b, minutes)` tuples; each leg can be driven in both directions. Return `(total_minutes, path)` for the quickest route, where `path` is the list of depots from `start` to `goal`. Return `None` if the goal can't be reached. If `start == goal`, return `(0, [start])`.

If two different routes take exactly the same time, either is accepted. Your function must handle networks of a few thousand legs quickly, so use a heap (Dijkstra's algorithm), not "try every route".

@@starter
import heapq

def fastest_route(legs, start, goal):
    return None

@@solution
import heapq

def fastest_route(legs, start, goal):
    graph = {}
    for a, b, minutes in legs:
        graph.setdefault(a, []).append((b, minutes))
        graph.setdefault(b, []).append((a, minutes))
    best = {start: 0}
    previous = {}
    heap = [(0, start)]
    while heap:
        time, depot = heapq.heappop(heap)
        if depot == goal:
            path = [goal]
            while path[-1] != start:
                path.append(previous[path[-1]])
            return time, path[::-1]
        if time > best[depot]:
            continue
        for neighbour, minutes in graph.get(depot, []):
            new_time = time + minutes
            if new_time < best.get(neighbour, float("inf")):
                best[neighbour] = new_time
                previous[neighbour] = depot
                heapq.heappush(heap, (new_time, neighbour))
    return None

@@tests
LEGS = [("Leeds", "Manchester", 70), ("Leeds", "Sheffield", 55), ("Sheffield", "Birmingham", 95),
        ("Manchester", "Birmingham", 100), ("Sheffield", "Nottingham", 50), ("Nottingham", "Birmingham", 60),
        ("Birmingham", "Bristol", 95), ("Bristol", "Exeter", 80), ("Exeter", "Truro", 100)]

def valid(route, legs, start, goal):
    minutes, path = route
    times = {}
    for a, b, m in legs:
        times[(a, b)] = min(m, times.get((a, b), m))
        times[(b, a)] = min(m, times.get((b, a), m))
    assert path[0] == start and path[-1] == goal, path
    total = sum(times[(x, y)] for x, y in zip(path, path[1:]))
    assert total == minutes, f"the path takes {total} minutes but you returned {minutes}"
    return minutes

def test_example():
    """Leeds to Truro"""
    route = fastest_route(LEGS, "Leeds", "Truro")
    assert route == (425, ["Leeds", "Sheffield", "Birmingham", "Bristol", "Exeter", "Truro"]), route

def test_fewer_hops_is_not_always_faster():
    """A route with more stops can be quicker"""
    legs = [("A", "D", 100), ("A", "B", 20), ("B", "C", 20), ("C", "D", 20)]
    assert fastest_route(legs, "A", "D") == (60, ["A", "B", "C", "D"])

def test_both_directions():
    """Legs work in both directions"""
    assert valid(fastest_route(LEGS, "Truro", "Leeds"), LEGS, "Truro", "Leeds") == 425

def test_unreachable_and_same():
    """Unreachable gives None; start == goal gives (0, [start])"""
    legs = LEGS + [("Belfast", "Derry", 90)]
    assert fastest_route(legs, "Leeds", "Derry") is None
    assert fastest_route(legs, "Leeds", "Atlantis") is None
    assert fastest_route(LEGS, "Bristol", "Bristol") == (0, ["Bristol"])

def test_parallel_legs():
    """When two legs join the same depots, the quicker one is used"""
    legs = [("X", "Y", 50), ("X", "Y", 30), ("Y", "Z", 10)]
    assert fastest_route(legs, "X", "Z") == (40, ["X", "Y", "Z"])

def test_large_grid():
    """A 60 x 60 grid of depots is solved quickly and correctly"""
    import random
    rng = random.Random(7)
    n = 60
    legs = []
    for r in range(n):
        for c in range(n):
            if c + 1 < n:
                legs.append(((r, c), (r, c + 1), rng.randint(5, 30)))
            if r + 1 < n:
                legs.append(((r, c), (r + 1, c), rng.randint(5, 30)))
    route = fastest_route(legs, (0, 0), (n - 1, n - 1))
    assert route is not None
    assert valid(route, legs, (0, 0), (n - 1, n - 1)) == route[0]
    # compare with a slow but simple reference (Bellman-Ford style relaxation)
    dist = {(0, 0): 0}
    changed = True
    while changed:
        changed = False
        for a, b, m in legs:
            for x, y in ((a, b), (b, a)):
                if x in dist and dist[x] + m < dist.get(y, float("inf")):
                    dist[y] = dist[x] + m
                    changed = True
    assert route[0] == dist[(n - 1, n - 1)], f"{route[0]} is not the fastest; {dist[(n - 1, n - 1)]} is possible"

@@hint
First build an adjacency dict from `legs`, adding each leg in both directions. Then keep a heap of `(time_so_far, depot)`, starting with `(0, start)`, a dict of the best known time to each depot, and a dict of the previous depot on that best route.

@@hint
Pop the smallest time. If it's the goal, rebuild the path by following `previous` back to the start. Otherwise, for each neighbour, if `time + minutes` beats its best known time, record it and push it onto the heap. Skip popped entries whose time is worse than the best already known.
:::

:::quiz recursion-ds-quiz Quick check
? A function walks a JSON document recursively. It works in tests but crashes with `RecursionError` on one customer's file. What's the most likely cause?
- [ ] The base case is wrong for every input
- [x] That file is nested more deeply than Python's recursion limit
- [ ] JSON can't be processed recursively
> Recursion is fine for typical depth, but unknown or hostile input can be arbitrarily deep. An explicit stack has no such limit.

? You need the next job with the earliest deadline, many times a second, while new jobs keep arriving. Which structure?
- [ ] A list, sorted after each insertion
- [x] A heap (`heapq`)
- [ ] A deque
> A heap gives the smallest item cheaply and absorbs new items cheaply; re-sorting does far more work.

? BFS on a road network returns a route with 3 legs; another route has 5 legs. Which is faster to drive?
- [ ] The 3-leg route, always
- [x] It can't be told from the number of legs: BFS minimises hops, not time
- [ ] The 5-leg route, always
> For weighted edges, use Dijkstra's algorithm.

? Bands are "up to and including" each limit in a sorted list. Which call finds the band for a weight?
- [x] `bisect.bisect_left(limits, weight)`
- [ ] `bisect.bisect_right(limits, weight)`
- [ ] `limits.index(weight)`
> `bisect_left` puts a weight equal to a limit *at* that limit's position, which is that band. `bisect_right` would push it into the next band.

? Your heap of `(priority, task_dict)` pairs raises `TypeError` occasionally. Why?
- [x] When two priorities tie, Python compares the dicts, which can't be ordered
- [ ] `heapq` only accepts numbers
- [ ] Dicts are mutable
> Add a tie-breaking counter: `(priority, next(counter), task_dict)`.
:::

## What's next

You've used phrases like "instantly" and "gets slow as the list grows". [Algorithms and complexity](/learn/professional-python/algorithms-and-complexity) makes them precise, so you can predict which code will survive real data volumes before you run it.
