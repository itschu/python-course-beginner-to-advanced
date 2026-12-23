---
title: Git and working in a team
summary: Understand what git really stores, then branch, merge, resolve conflicts, push, review and undo mistakes safely, the way teams do every day.
minutes: 70
kind: lesson
---

Picture your first week on a team that builds an appointment-booking service for a chain of clinics. Five people change the same repository every day. On Tuesday a colleague's change and yours both touch `booking.py`. On Wednesday someone accidentally commits an API key. On Thursday a bug appears that wasn't there last month, and nobody knows which of 200 commits caused it.

Git handles all three, but only if you understand what it is doing. People who learn git as a list of magic commands panic the first time something unusual happens. People who know the model (snapshots, pointers, and a `HEAD`) can get out of almost anything.

:::note Where the commands run
Git can't run in this browser page, so the git commands here are shown, not run. Every one of them was checked against git 2.54. Try them in a scratch folder on your own machine: `mkdir git-practice && cd git-practice && git init`. The Python cells and exercises do run here.
:::

## The model: snapshots, pointers and HEAD

A **commit** is a snapshot of every tracked file at one moment, plus some metadata: the author, a message, and the id of its **parent** commit (two parents for a merge). It is not a list of changes. Git shows you diffs because that's what people want to read, but it stores whole files, de-duplicated by content.

Each file's content is stored once, under an id computed from the content itself with a hash function. Change one character and the id changes. You can reproduce git's id for a file in Python:

```python
import hashlib

content = b"def slot_length(minutes):\n    return minutes\n"
blob_id = hashlib.sha1(b"blob %d\x00" % len(content) + content).hexdigest()
print(blob_id)
```

Running `printf 'def slot_length(minutes):\n    return minutes\n' | git hash-object --stdin` prints the same `84e96c24...`. Commits get ids the same way, from their snapshot, parent and message. That's why a commit id is a fingerprint of the entire history behind it: change anything in the past and every id after it changes.

A **branch** is just a named pointer to one commit. `main` is a file containing a commit id. When you commit on a branch, git creates the new commit with the current one as its parent and moves the pointer forward. Creating a branch copies nothing; it writes about 41 bytes.

**HEAD** says where you are: normally it points at a branch name, and that branch points at a commit.

Here is the whole model as a toy in Python. Read it once; every command later in the lesson is one of these operations:

```python
import hashlib

commits = {}                    # id -> {"parent": [...], "files": {...}, "message": ...}
branches = {}                   # branch name -> commit id
head = "main"                   # HEAD names the current branch

def commit(files, message):
    parent = [branches[head]] if head in branches else []
    cid = hashlib.sha1(repr((parent, sorted(files.items()), message)).encode()).hexdigest()[:7]
    commits[cid] = {"parent": parent, "files": dict(files), "message": message}
    branches[head] = cid        # the branch pointer moves forward
    return cid

def switch(name, create=False):
    global head
    if create:
        branches[name] = branches[head]   # a new pointer to the same commit
    head = name

def log(name):
    cid = branches[name]
    while cid:
        print(cid, commits[cid]["message"])
        parents = commits[cid]["parent"]
        cid = parents[0] if parents else None

commit({"booking.py": "v1"}, "Add slot length")
switch("reminders", create=True)
commit({"booking.py": "v1", "reminders.py": "r1"}, "Add reminders")
switch("main")
commit({"booking.py": "v2"}, "Cap slots at two hours")

print(branches)
log("reminders")
print("--")
log("main")
```

Both branches share the first commit and then diverge. Nothing was copied when `reminders` was created.

## The everyday loop

Git has three places a file can be:

| Place | What it is | Move into it with |
| --- | --- | --- |
| Working tree | The files on disk you edit | (just edit) |
| Staging area (the index) | What the next commit will contain | `git add` |
| Repository | Commits, forever | `git commit` |

```bash
git config --global user.name "Ada Lovelace"       # once per machine
git config --global user.email "ada@example.com"

git status                     # what changed, what is staged
git diff                       # unstaged changes, line by line
git add booking.py             # stage one file (git add -p lets you pick hunks)
git diff --staged              # what you're about to commit
git commit -m "Cap appointment slots at two hours"
git log --oneline --graph --all   # history as a graph
```

The staging area exists so you can commit part of your work. You fixed a bug and also renamed some variables? Stage and commit them separately, and each commit stays small, explains one thing and can be reverted on its own.

### Writing commit messages

A commit message is written for the person who runs `git log` or `git blame` in a year's time, trying to understand why a line exists. Conventions most teams follow:

- A subject line of about 50 characters, at most 72, in the imperative mood: "Cap slots at two hours", not "Capped" or "capping".
- Capital letter, no full stop at the end.
- If more is needed, a blank line, then a body explaining *why*: the bug, the trade-off, the ticket number.

```text
Cap appointment slots at two hours

Clinics reported 8-hour slots blocking a room for a whole day.
The booking form already limits input to 120 minutes, but the API
did not, so imported bookings bypassed the limit.
```

"Fix stuff" and "WIP" tell a reviewer nothing. Many teams enforce a format such as [Conventional Commits](https://www.conventionalcommits.org/) (`fix: cap slot length`) with a hook, which is what the third exercise builds.

## Branches, switching and merging

Never work directly on `main` in a team. Make a branch for each piece of work:

```bash
git switch -c reminders        # create a branch and switch to it
# ...edit, add, commit...
git switch main                # back to main; your files change to main's snapshot
git branch                     # list branches; * marks the current one
```

`git switch` was added in git 2.23 to replace the overloaded `git checkout`. You'll still see `git checkout -b reminders` in older guides; it does the same thing.

When the work is done, **merge** it into `main`. There are two cases.

If `main` hasn't moved since you branched, git just slides the pointer forward. That's a **fast-forward**, and no new commit is created:

```text
$ git merge ff-demo
Updating 9d8d682..1c6702c
Fast-forward
 booking.py | 1 +
```

If both branches have new commits, git creates a **merge commit** with two parents, combining the snapshots. It works out what each side changed by comparing both with their **merge base**, the last commit they share. Changes to different files, or to different parts of one file, combine automatically.

After merging, delete the branch with `git branch -d reminders`. It only deletes the pointer: the commits are safe in `main`'s history. (`-d` refuses to delete a branch with unmerged work; `-D` forces it.)

## Resolving a conflict

If both sides changed the **same lines**, git can't know which you want. Here, `main` capped slots at 120 minutes while the `reminders` branch enforced a 15-minute minimum on the same line:

```text
$ git merge reminders
Auto-merging booking.py
CONFLICT (content): Merge conflict in booking.py
Automatic merge failed; fix conflicts and then commit the result.
```

Git writes both versions into the file between **conflict markers**:

```text
def slot_length(minutes):
<<<<<<< HEAD
    return min(minutes, 120)
=======
    return max(minutes, 15)
>>>>>>> reminders
```

Between `<<<<<<< HEAD` and `=======` is your side (the branch you're on); between `=======` and `>>>>>>> reminders` is the incoming side. To resolve it:

1. Edit the file into the version that should exist. Often that's neither side but a combination: here both rules matter, so the answer is `return min(max(minutes, 15), 120)`.
2. Delete every marker line.
3. Run the tests. A conflict resolved so that the code parses can still be wrong.
4. `git add booking.py`, then `git commit` (git pre-fills the message "Merge branch 'reminders'").

If it's going badly, `git merge --abort` puts everything back as it was before the merge.

:::tip Show the base too
Run `git config --global merge.conflictStyle zdiff3`. Conflicts then include the original lines from the merge base, between `|||||||` and `=======`:

```text
<<<<<<< HEAD
    return min(minutes, 120)
||||||| 5f21212
    return minutes
=======
    return max(minutes, 15)
>>>>>>> reminders
```

Now you can see what *each side changed* (one added a cap, the other a minimum) rather than just two different lines. That makes the right resolution much more obvious.
:::

Conflicts aren't a sign that someone did something wrong. They're a sign that two people worked on the same thing, and they get rarer when branches are small and short-lived. A branch that lives for three weeks will conflict; one that lives for a day rarely does.

## Remotes: push, fetch and pull

A **remote** is another copy of the repository, usually on GitHub, GitLab or Bitbucket. `origin` is the conventional name for the one you cloned from.

```bash
git clone https://github.com/clinic-co/booking.git    # copy a repository and its history
git remote -v                                          # list remotes
git remote add origin git@github.com:you/booking.git   # connect an existing local repo
git push -u origin main        # upload main; -u remembers origin/main as its upstream
git push                       # later pushes need no arguments
git fetch                      # download new commits; changes none of your branches
git pull                       # fetch, then integrate into your current branch
```

`git fetch` updates **remote-tracking branches** such as `origin/main`, your local record of where `main` was on the remote when you last looked. That's why `git status` can say "Your branch is behind 'origin/main' by 2 commits" without contacting the server: it's comparing with what you last fetched.

If a teammate pushed while you were working, your push is rejected rather than overwriting their work:

```text
 ! [rejected]        main -> main (fetch first)
error: failed to push some refs to '../remote.git'
hint: Updates were rejected because the remote contains work that you do not
hint: have locally.
```

Pull, deal with any conflicts, then push again. `git pull --ff-only` refuses to create a merge commit and stops if the histories have diverged, which is a safe default; `git pull --rebase` replays your commits on top of theirs (more on rebase below).

## Pull requests and code review

On a team, you rarely merge into `main` yourself. The normal flow:

1. `git switch -c fix-double-booking`, commit, `git push -u origin fix-double-booking`.
2. Open a **pull request** (GitHub, Bitbucket) or **merge request** (GitLab): a page proposing to merge your branch, showing the diff.
3. CI runs the tests and linters on it ([Project structure, logging and configuration](/learn/professional-python/project-structure-and-tooling) sets that up).
4. A colleague **reviews** it: reads the diff, asks questions, suggests changes. You push more commits to the same branch and the pull request updates.
5. Once approved and green, it's merged, usually by a button that merges, squashes or rebases.

What makes a pull request easy to review:

- **Small.** Under about 400 changed lines. A 3,000-line pull request gets a skim and an "LGTM"; a 200-line one gets read.
- **One purpose.** Don't mix a refactor with a behaviour change: the reviewer can't see which lines matter.
- **A description** that says what changed, why, and how you tested it. Link the ticket. Add a screenshot for anything visual.
- **Green CI** before you ask anyone to look.

What reviewers look for, roughly in order: is it correct (including edge cases and error handling)? Is it tested? Is it secure (input validation, secrets, permissions)? Will the next person understand it? Style comes last, and a formatter should have settled it already.

When you review, comment on the code, not the person, and say how strongly you feel: "Blocking: this double-books when two requests arrive together" is different from "Nit: I'd call this `slot_end`". When you're reviewed, don't take it personally; every comment is a bug or a confusion that didn't reach production.

**Protect `main`.** In the repository settings, require a pull request, at least one approval and passing CI before merging, and forbid force-pushes to `main`. Then nobody, including you on a bad day, can break it directly.

## Rebase versus merge

`git rebase main` (run on your feature branch) takes your branch's commits and replays them, one by one, on top of the latest `main`. The result is a straight line of history, as if you had started your work today:

```bash
git switch fix-double-booking
git fetch
git rebase origin/main         # replay my commits on top of the latest main
# on a conflict: fix the file, git add it, then
git rebase --continue          # or git rebase --abort to give up
```

Merge and rebase both integrate work; they differ in the history they leave.

| | Merge | Rebase |
| --- | --- | --- |
| History | True record, with merge commits and a branching graph | A tidy straight line |
| Commit ids | Unchanged | **New ids** for every replayed commit |
| Conflicts | Resolved once | Possibly once per replayed commit |
| Safe on shared branches | Yes | No, unless you are the only one using the branch |

Rebasing creates new commits; the old ones are abandoned. If someone else has the old ones (because you pushed and they pulled), your histories now disagree. Hence **the golden rule: don't rebase commits that other people have already based work on.** Rebasing your own feature branch before review is normal. After rebasing a branch you'd already pushed, a plain push is rejected and you have to force it. Always use:

```bash
git push --force-with-lease
```

`--force-with-lease` refuses if the remote branch has moved since you last fetched, so you can't silently wipe out a commit a teammate added. Plain `--force` wipes it.

`git rebase -i HEAD~3` (interactive) lets you reorder, squash and reword your last three commits before you open a pull request. It opens an editor, so try it on your own machine.

## Undoing things safely

Most git panic is about undoing. Choose the command by asking two questions: has this been committed, and has it been pushed?

| Situation | Command | What it does |
| --- | --- | --- |
| Edited a file, want the committed version back | `git restore booking.py` | Throws away unstaged changes to that file. **Not undoable.** |
| Staged something by mistake | `git restore --staged booking.py` | Unstages it; your edits stay |
| Typo in the last commit message, not pushed | `git commit --amend -m "Better message"` | Replaces the last commit (new id) |
| Last commit was wrong, not pushed | `git reset --soft HEAD~1` | Moves the branch back one commit; the changes stay staged |
| A pushed commit broke production | `git revert <commit-id>` | Adds a **new** commit that undoes it. History is not rewritten, so it's safe on shared branches |
| Want to throw away commits and changes completely | `git reset --hard <commit>` | Moves the branch and overwrites your working files. Uncommitted work is lost |
| Need to switch branches with unfinished work | `git stash push -m "half-done"`, later `git stash pop` | Shelves uncommitted changes and brings them back |

`HEAD~1` means "the parent of HEAD", `HEAD~2` the grandparent.

### reflog: the safety net

Git almost never deletes a commit immediately. Every time HEAD moves, git writes it in the **reflog**, a private, local diary of where you've been:

```text
$ git reset --hard HEAD~2          # oops: two commits gone from the branch
$ git reflog -3
1c6702c HEAD@{0}: reset: moving to HEAD~2
249333d HEAD@{1}: reset: moving to HEAD
249333d HEAD@{2}: reset: moving to HEAD~1
$ git branch rescue HEAD@{1}       # a new branch pointing at the "lost" commit
```

The commits were never gone: nothing pointed at them, that's all. Unreachable commits are cleaned up eventually (after about 30 days by default), so the reflog saves you from mistakes made today, not last year. It can't save **uncommitted** work destroyed by `git restore` or `git reset --hard`: git never had a copy. Commit early and often, even messily; you can tidy up with an interactive rebase before you push.

## .gitignore

A `.gitignore` file lists paths git should never track:

```text
# Python
__pycache__/
*.pyc
.venv/
.pytest_cache/
.mypy_cache/

# Secrets and local settings
.env
*.pem

# Data and outputs
data/raw/
*.parquet
```

A trailing `/` matches directories only, `*` matches anything except `/`, and a line starting with `!` re-includes something an earlier line excluded. GitHub's [gitignore templates](https://github.com/github/gitignore) are a good starting point.

`.gitignore` only affects untracked files. If `.env` was already committed, adding it to `.gitignore` does nothing; run `git rm --cached .env` to stop tracking it (it stays on disk) and commit that. It is, of course, still in history, which brings us to the next problem.

## A secret was committed

Bots scan public repositories for keys within minutes of a push. If you commit an API key, password or private key, in this order:

1. **Revoke or rotate the secret immediately**, at the provider. This is the only step that actually protects you. Assume it's already been copied, even if the repository is private or you pushed for only a minute.
2. Remove it from the code, load it from an environment variable instead, and add the file to `.gitignore`.
3. Check whether it was used: the provider's access logs, unexpected bills.
4. Only then think about history. Deleting the line in a new commit leaves it in every earlier commit; `git log -S "the-key"` finds every commit that added or removed it. Rewriting history (with a tool such as `git filter-repo`) breaks every clone and fork and doesn't remove copies people already have, which is why rotating comes first. Many teams simply rotate and leave the dead key in history.

Prevention is cheaper: keep secrets in `.env` (ignored) from day one, and run a secret scanner in a pre-commit hook and in CI. GitHub's push protection blocks pushes containing many known key formats. The last exercise builds a small scanner.

## Finding the commit that broke it: bisect

Something worked in last month's release and is broken now, with 200 commits in between. Checking each by hand is hopeless; **binary search** checks about 8 (log₂ 200 ≈ 7.6). `git bisect` does the search for you:

```bash
git bisect start
git bisect bad                 # the current commit is broken
git bisect good v2.3.0         # this tag or commit id was fine
# git checks out a commit halfway between. Test it, then say:
git bisect good                # or: git bisect bad
# ...repeat until git prints "<id> is the first bad commit"
git bisect reset               # go back to where you started
```

If a script can tell good from bad (exit code 0 for good, anything from 1 to 127 except 125 for bad), git can run the whole search alone:

```bash
git bisect run python3 check_fee.py
```

With a test file that asserted a booking fee, this found the faulty commit in three steps. One trap: the check script has to keep working at every old commit. A first attempt placed `check_fee.py` outside the repository, so `from fees import fee` couldn't find the module, every commit "failed" with an `ImportError`, and bisect confidently blamed the wrong commit. Keep the script inside the working tree (untracked, so checkouts don't touch it) and make sure it fails only for the bug you're hunting.

Bisect rewards small commits: if the guilty commit is a 2,000-line "various fixes", knowing which one it was doesn't help much.

## How teams work with git

- **Trunk-based development** is the norm for web services: short-lived branches (a day or two) merged into `main` through pull requests, with `main` always deployable. Long-lived branches are where painful merges come from.
- **Squash merging** turns a pull request into one commit on `main`, so `main`'s history reads as a list of features and fixes. You lose the individual commits, which matters less if pull requests are small.
- **Tags** mark releases: `git tag v1.4.0` then `git push origin v1.4.0`. [Project structure, logging and configuration](/learn/professional-python/project-structure-and-tooling) explains how to number versions.
- **Hooks**: `pre-commit` runs the formatter, linter and secret scanner before each commit; CI runs them again, because hooks can be skipped.
- **Never commit generated or large files**: virtual environments, datasets, model weights. Use `.gitignore`, and Git LFS or a data store for large files.

## Common mistakes

- **Working on `main`.** You can't open a pull request from it, and a bad commit goes straight to everyone. Create the branch first.
- **Force-pushing a shared branch.** Teammates' commits disappear. Use `--force-with-lease`, and only on your own branches.
- **`git add .` without looking.** It picks up `.env`, `data/`, and that 400 MB model file. Run `git status` first, and keep `.gitignore` up to date.
- **Resolving a conflict by picking a side without reading both.** The result parses, the tests may even pass, and one person's fix silently vanishes. Read both sides (and the base, with `zdiff3`), then run the tests.
- **Giant commits and giant pull requests.** They're hard to review, hard to revert and useless to bisect.
- **Thinking a deleted secret is safe.** Rotate it.

## Practice

:::exercise git-resolve-conflict Resolve a merge conflict
Below is `booking.py` in the middle of a merge. `main` capped slots at 120 minutes; the `reminders` branch enforced a minimum of 15 minutes. Both rules are wanted.

Set `resolved` to the file's final contents: no conflict markers, and a `slot_length` that applies **both** rules. Your text is run as Python and the function is tested.

@@starter
resolved = """def slot_length(minutes):
<<<<<<< HEAD
    return min(minutes, 120)
=======
    return max(minutes, 15)
>>>>>>> reminders
"""

@@solution
resolved = """def slot_length(minutes):
    return min(max(minutes, 15), 120)
"""

@@tests
def load():
    ns = {}
    exec(resolved, ns)
    return ns["slot_length"]

def test_no_markers():
    """No conflict markers are left"""
    for marker in ("<<<<<<<", "=======", ">>>>>>>", "|||||||"):
        assert marker not in resolved, f"remove the {marker} line"

def test_parses():
    """The resolved file is valid Python that defines slot_length"""
    import ast
    ast.parse(resolved)
    assert callable(load())

def test_cap_kept():
    """main's change survives: slots are capped at 120 minutes"""
    assert load()(500) == 120, "a 500-minute request should become 120"

def test_minimum_kept():
    """reminders' change survives: slots are at least 15 minutes"""
    assert load()(5) == 15, "a 5-minute request should become 15"

def test_normal_values_unchanged():
    """Values inside the range pass through"""
    f = load()
    assert [f(15), f(45), f(120)] == [15, 45, 120]

@@hint
Neither side alone is right. Clamp the value: first raise it to at least 15 with `max`, then lower it to at most 120 with `min`.

@@hint
`return min(max(minutes, 15), 120)`, with no marker lines left.
:::

:::exercise git-find-conflicts Find the conflicts in a file
A pre-commit hook should refuse to commit a file that still contains conflicts. Write `find_conflicts(text)` that returns a list of the conflicts in `text`, in order. Each conflict is a dict with keys `"ours"`, `"base"` and `"theirs"`, each holding the lines (as a list of strings, without newline characters) in that section.

- A conflict starts at a line beginning `<<<<<<<` and ends at a line beginning `>>>>>>>`.
- `=======` separates ours from theirs.
- With the `zdiff3` style there is also a base section, starting at a line beginning `|||||||` and running to `=======`. Without it, `"base"` is `None`.
- A file without conflicts gives `[]`.

@@starter
def find_conflicts(text):
    return []

@@solution
def find_conflicts(text):
    conflicts = []
    current = None
    section = None
    for line in text.splitlines():
        if line.startswith("<<<<<<<"):
            current = {"ours": [], "base": None, "theirs": []}
            section = "ours"
        elif current is not None and line.startswith("|||||||"):
            current["base"] = []
            section = "base"
        elif current is not None and line.startswith("======="):
            section = "theirs"
        elif current is not None and line.startswith(">>>>>>>"):
            conflicts.append(current)
            current = None
            section = None
        elif current is not None:
            current[section].append(line)
    return conflicts

@@tests
SIMPLE = """def slot_length(minutes):
<<<<<<< HEAD
    return min(minutes, 120)
=======
    return max(minutes, 15)
>>>>>>> reminders
"""

TWO = """a = 1
<<<<<<< HEAD
b = 2
=======
b = 3
>>>>>>> feature
c = 4
<<<<<<< HEAD
=======
d = 5
e = 6
>>>>>>> feature
"""

ZDIFF3 = """<<<<<<< HEAD
    return min(minutes, 120)
||||||| 5f21212
    return minutes
=======
    return max(minutes, 15)
>>>>>>> reminders
"""

def test_no_conflicts():
    """A clean file has no conflicts"""
    assert find_conflicts("x = 1\ny = 2\n") == []
    assert find_conflicts("") == []

def test_simple():
    """One conflict, split into ours and theirs"""
    assert find_conflicts(SIMPLE) == [
        {"ours": ["    return min(minutes, 120)"], "base": None, "theirs": ["    return max(minutes, 15)"]}
    ]

def test_two_conflicts_and_empty_side():
    """Several conflicts in order; a side can be empty (one branch deleted the lines)"""
    assert find_conflicts(TWO) == [
        {"ours": ["b = 2"], "base": None, "theirs": ["b = 3"]},
        {"ours": [], "base": None, "theirs": ["d = 5", "e = 6"]},
    ]

def test_base_section():
    """zdiff3 conflicts include the base lines"""
    assert find_conflicts(ZDIFF3) == [
        {"ours": ["    return min(minutes, 120)"], "base": ["    return minutes"], "theirs": ["    return max(minutes, 15)"]}
    ]

def test_markers_only_at_line_start():
    """A '=======' inside a line of ordinary text is not a marker"""
    text = 'banner = "======="\nprint(banner)\n'
    assert find_conflicts(text) == []

@@hint
Walk through `text.splitlines()` keeping track of which section you're in: none, ours, base or theirs. Each marker line switches section; other lines are appended to the current section's list.

@@hint
Start a new dict at `<<<<<<<` with `"base": None`, set `"base"` to `[]` at `|||||||`, and append the dict to the result at `>>>>>>>`. Ignore lines when you're not inside a conflict.
:::

:::exercise git-commit-lint Check a commit message
Write `check_commit_message(message)` returning a list of problems (strings) found in a commit message, or `[]` if it follows the team's rules. Check these rules, and report them using exactly these strings, in this order:

1. `"empty"`: the message is empty or only whitespace. If so, return `["empty"]` and check nothing else.
2. `"subject too long"`: the first line is longer than 72 characters.
3. `"subject not capitalised"`: the first character of the first line isn't an uppercase letter.
4. `"subject ends with a full stop"`: the first line ends with `.`
5. `"no blank line after subject"`: there is a second line and it isn't empty.
6. `"vague subject"`: the first line, lower-cased and stripped, is one of `"fix"`, `"fixes"`, `"wip"`, `"update"`, `"changes"`, `"stuff"`.

@@starter
def check_commit_message(message):
    return []

@@solution
VAGUE = {"fix", "fixes", "wip", "update", "changes", "stuff"}

def check_commit_message(message):
    if not message.strip():
        return ["empty"]
    lines = message.split("\n")
    subject = lines[0]
    problems = []
    if len(subject) > 72:
        problems.append("subject too long")
    if not subject[:1].isupper():
        problems.append("subject not capitalised")
    if subject.endswith("."):
        problems.append("subject ends with a full stop")
    if len(lines) > 1 and lines[1] != "":
        problems.append("no blank line after subject")
    if subject.strip().lower() in VAGUE:
        problems.append("vague subject")
    return problems

@@tests
def test_good_message():
    """A good subject and body pass"""
    msg = "Cap appointment slots at two hours\n\nClinics reported 8-hour slots."
    assert check_commit_message(msg) == []
    assert check_commit_message("Add reminders") == []

def test_empty():
    """Empty messages are reported once"""
    assert check_commit_message("") == ["empty"]
    assert check_commit_message("  \n ") == ["empty"]

def test_length_boundary():
    """72 characters is fine; 73 is too long"""
    assert check_commit_message("A" + "b" * 71) == []
    assert check_commit_message("A" + "b" * 72) == ["subject too long"]

def test_capital_and_full_stop():
    """Capital letter, no full stop"""
    assert check_commit_message("add reminders") == ["subject not capitalised"]
    assert check_commit_message("Add reminders.") == ["subject ends with a full stop"]
    assert check_commit_message("2fa for clinic staff") == ["subject not capitalised"]

def test_blank_line():
    """The body must be separated by a blank line"""
    assert check_commit_message("Add reminders\nSends an SMS a day before.") == ["no blank line after subject"]
    assert check_commit_message("Add reminders\n") == []

def test_vague_and_several_problems():
    """Vague subjects are caught, and several problems are reported in order"""
    assert check_commit_message("WIP") == ["vague subject"]
    assert check_commit_message("fix.") == ["subject not capitalised", "subject ends with a full stop"]
    assert check_commit_message("stuff\nmore") == ["subject not capitalised", "no blank line after subject", "vague subject"]

@@hint
Split on `"\n"` (not `splitlines()`, which drops a trailing empty line you don't need anyway). The subject is `lines[0]`; the line after it is `lines[1]` if there is one.

@@hint
`subject[:1].isupper()` is safe even for an empty subject, and is `False` for digits.
:::

:::exercise git-secret-scan Scan a diff for secrets
Before a push, your team's hook scans the diff for secrets. Write `find_secrets(diff)` that takes the text of a unified diff (what `git diff` prints) and returns a list of `(filename, line_number, kind)` tuples, one per added line that contains a secret, in order.

- A line starting `+++ b/` gives the filename for the lines that follow (the part after `b/`).
- A hunk header like `@@ -10,6 +12,8 @@` says the next new-file line is line **12** (the number after `+`).
- Lines starting `+` (but not `+++`) are added lines; lines starting a space are unchanged context. Both advance the new-file line number. Lines starting `-` are removed and don't advance it.
- Only check **added** lines. `kind` is the first of these that matches:
  - `"aws-key"`: `AKIA` followed by 16 uppercase letters or digits
  - `"private-key"`: `-----BEGIN` followed by anything then `PRIVATE KEY-----`
  - `"password"`: `password` (any case), optional spaces, `=` or `:`, optional spaces, then a quote character

@@starter
import re

def find_secrets(diff):
    return []

@@solution
import re

PATTERNS = [
    ("aws-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private-key", re.compile(r"-----BEGIN .*PRIVATE KEY-----")),
    ("password", re.compile(r"password\s*[=:]\s*['\"]", re.IGNORECASE)),
]

def find_secrets(diff):
    found = []
    filename = None
    line_no = 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            filename = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("--- "):
            continue
        elif line.startswith("@@"):
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            line_no = int(m.group(1))
        elif line.startswith("+"):
            for kind, pattern in PATTERNS:
                if pattern.search(line[1:]):
                    found.append((filename, line_no, kind))
                    break
            line_no += 1
        elif line.startswith(" "):
            line_no += 1
    return found

@@tests
DIFF = """diff --git a/settings.py b/settings.py
index 3b18e51..a1c2d3e 100644
--- a/settings.py
+++ b/settings.py
@@ -10,6 +10,8 @@ DEBUG = False
 TIMEZONE = "Europe/London"
-DB_PASSWORD = os.environ["DB_PASSWORD"]
+DB_PASSWORD = "hunter2-clinic"
+AWS_KEY = "AKIAABCDEFGHIJKLMNOP"
 SMS_PROVIDER = "twilio"
+# password: see the vault
diff --git a/keys/deploy.pem b/keys/deploy.pem
new file mode 100644
--- /dev/null
+++ b/keys/deploy.pem
@@ -0,0 +1,3 @@
+-----BEGIN OPENSSH PRIVATE KEY-----
+b3BlbnNzaC1rZXktdjEAAAAA
+-----END OPENSSH PRIVATE KEY-----
"""

def test_finds_all():
    """Finds the password, the AWS key and the private key with correct line numbers"""
    assert find_secrets(DIFF) == [
        ("settings.py", 11, "password"),
        ("settings.py", 12, "aws-key"),
        ("keys/deploy.pem", 1, "private-key"),
    ]

def test_removed_lines_ignored():
    """Removed lines are not reported, even if they contain a secret"""
    diff = "+++ b/a.py\n@@ -1,2 +1,1 @@\n-password = 'old'\n x = 1\n"
    assert find_secrets(diff) == []

def test_context_lines_ignored_but_counted():
    """Unchanged lines aren't reported but do advance the line number"""
    diff = "+++ b/a.py\n@@ -5,3 +5,4 @@\n password = 'already there'\n y = 2\n+token = 'AKIA1234567890ABCDEF'\n"
    assert find_secrets(diff) == [("a.py", 7, "aws-key")]

def test_no_false_positives():
    """Reading a password from the environment, or a short AKIA string, is fine"""
    diff = ("+++ b/b.py\n@@ -0,0 +1,3 @@\n+password = os.environ['DB_PASSWORD']\n"
            "+note = 'AKIA123'\n+# rotate the password regularly\n")
    assert find_secrets(diff) == []

def test_password_variants():
    """Any case, = or :, spaces optional"""
    diff = ("+++ b/c.yml\n@@ -0,0 +1,3 @@\n+Password: 'x'\n+DB_PASSWORD=\"y\"\n+password  =  'z'\n")
    assert find_secrets(diff) == [("c.yml", 1, "password"), ("c.yml", 2, "password"), ("c.yml", 3, "password")]

def test_one_finding_per_line():
    """A line matching two patterns is reported once, with the first kind"""
    diff = "+++ b/d.py\n@@ -0,0 +1 @@\n+password = 'AKIAABCDEFGHIJKLMNOP'\n"
    assert find_secrets(diff) == [("d.py", 1, "aws-key")]

@@hint
Keep two variables as you loop over `diff.splitlines()`: the current filename and the current new-file line number. Check `+++` before `+`, because a `+++` line also starts with `+`.

@@hint
`re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)` captures the new-file start line. After checking an added line, add 1 to the line number; do the same for context lines starting with a space.
:::

:::quiz git-quiz Quick check
? You ran `git reset --hard HEAD~3` on your local branch and lost three commits you needed. They were never pushed. What now?
- [x] Find them with `git reflog` and create a branch at the old position
- [ ] They're gone; rewrite the work
- [ ] `git revert HEAD~3`
> Reset only moved the branch pointer. The commits still exist, and the reflog records where HEAD was before the reset.

? A commit you pushed to `main` yesterday broke the booking page. Teammates have pulled since. What's the safest fix?
- [ ] `git reset --hard` to the commit before it, then force-push
- [x] `git revert` the commit and push the new commit
- [ ] Delete the repository and push a fresh copy
> Revert adds a new commit that undoes the change without rewriting history others already have.

? When is rebasing your branch a bad idea?
- [ ] Before opening a pull request, to catch up with main
- [x] When teammates have already built work on the commits you'd be rewriting
- [ ] When you want a linear history
> Rebase gives the commits new ids. Anyone who has the old ones now has a history that disagrees with yours.

? You notice your last commit, pushed to a public repository ten minutes ago, contains a live payment-provider key. What do you do first?
- [ ] Rewrite history to remove it, then force-push
- [ ] Add the file to `.gitignore`
- [x] Revoke or rotate the key at the provider
> Assume it's already been copied. Rotating is the only step that stops it being used; cleaning history comes later, if at all.

? A merge conflict shows `return min(minutes, 120)` on your side and `return max(minutes, 15)` on theirs. What's the right resolution?
- [ ] Keep yours, since you're on `main`
- [ ] Keep theirs, since it's newer
- [x] Work out what each side intended and write code that does both, then run the tests
> A conflict means two people changed the same thing for different reasons. Usually both reasons still apply.

? Why does `git bisect` need only about 8 test runs to search 200 commits?
- [x] It's a binary search: each test halves the range
- [ ] It tests 8 random commits
- [ ] It only checks merge commits
> log₂ 200 ≈ 7.6, so 8 halvings narrow 200 candidates down to one.
:::

## What's next

Git keeps your code safe. [Classes and objects](/learn/professional-python/classes-and-objects) starts the other half of this phase: structuring the code itself so that a team can understand it.
