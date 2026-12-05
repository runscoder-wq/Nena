# Nena

A small compiled programming language with syntax like Java and C++, and memory safety like Rust: no garbage collector, no reference counting, and no manual `free`.

The whole compiler is about 1,400 lines of Python, with no parser libraries. It produces LLVM IR, which `clang` turns into an `.exe`.

```cpp
struct Player {
    string name;
    int[] scores;
}

int best(const Player& p) {            // borrows p to read it
    int top = 0;
    for (int i = 0; i < len(p.scores); i++) {
        if (p.scores[i] > top) { top = p.scores[i]; }
    }
    return top;
}

void addScore(Player& p, int score) {  // borrows p to change it
    append(p.scores, score);
}

void main() {
    Player sam = Player("Sam", {});
    addScore(sam, 90);
    addScore(sam, 75);
    print(best(sam));

    Player backup = clone(sam);        // a full, separate copy
    Player other = sam;                // moves: "sam" can no longer be used
    print(other.name);
}                                      // "backup" and "other" are freed here
```

This prints `90` and `Sam`.

## Ownership

Every array and struct has exactly one owner, and its memory is freed when the owner's `}` is reached. The compiler checks this before the program runs:

```cpp
Player other = sam;
print(sam.name);    // error: 'sam' was moved on line 25
```

| Rule | Example |
|---|---|
| `=`, `return` and normal parameters move arrays and structs | `Player other = sam;` |
| `const T&` borrows to read | `int best(const Player& p)` |
| `T&` borrows to change | `void addScore(Player& p, int score)` |
| `clone()` makes a full copy | `Player backup = clone(sam);` |
| A call cannot change something that another argument is also using | `swap(a, a)` is rejected |
| `int`, `float`, `bool` and `string` are simply copied | `int y = x;` |

Borrowing is only allowed for function parameters, so a borrow can never outlive what it borrows. This avoids Rust's lifetimes and keeps the language simple.

## Speed

The same programs written in three languages:

| Program | C | Nena | Python |
|---|---|---|---|
| `fib(40)`, about 300 million function calls | 335 ms | **285 ms** | 49,600 ms |
| Count the primes below 10 million | 74 ms | **71 ms** | 2,058 ms |

Best of 5 runs on an Intel i7-13620H laptop with Windows 11, clang 22 and Python 3.14. The laptop was saving power, so every time is slower than it could be, and Python's slowed down the most. Run them yourself with `python benchmarks/run.py`.

Nena keeps up with C because ownership frees memory without any counting while the program runs, and arrays store items as compactly as C does.

## Language tour

- Types: `int`, `float`, `bool`, `string`, arrays like `int[]`, and `struct`
- Control flow: `if` / `else if` / `else`, `while`, `for (int i = 0; i < n; i++)`
- Operators: `+ - * / %`, `== != < <= > >=`, `&& || !`, `++ --`, `+= -= *= /= %=`
- Arrays: `{1, 2, 3}`, `a[i]`, `len(a)`, `append(a, x)`
- Conversions: `int(x)` and `float(x)`. Types never change automatically
- Comments: `// line` and `/* block */`
- Errors that show the exact place: `sort.nena:4:13: error: unknown variable 'x'`

## How it works

```mermaid
flowchart LR
    A[file.nena] --> B[Lexer<br>splits text into tokens]
    B --> C[Parser<br>builds a tree]
    C --> D[Checker<br>types and ownership]
    D --> E[Code generator<br>writes LLVM IR]
    E --> F[clang -O2<br>makes the .exe]
```

| File | What it does |
|---|---|
| [lexer.py](lexer.py) | Splits the source text into tokens |
| [parser.py](parser.py) | Builds the syntax tree. The full grammar is at the top |
| [checker.py](checker.py) | Works out every type, and tracks moves and borrows |
| [codegen.py](codegen.py) | Writes LLVM IR, including a drop and a clone function for each type |

## Try it

You need Windows, Python 3 and `clang` from [MSYS2](https://www.msys2.org):

```
pacman -S mingw-w64-ucrt-x86_64-clang
```

Add `C:\msys64\ucrt64\bin` to your PATH, then run an example:

```
python main.py run examples/sort.nena
```

## Tests

```
python -m unittest
```

The tests compile and run 54 programs that should work, and check that 83 faulty ones fail with the right message, including 16 ownership mistakes. A memory test replaces `malloc` and `free` to check that every array and struct is freed exactly once.

## Current limits

- Windows only
- Text cannot be joined or contain a `"`
- No `break`, `continue` or classes yet
