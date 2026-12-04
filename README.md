# Nena

A small programming language that is simple like Python, but compiled to fast native programs.

The whole compiler is about 1,000 lines of Python, with no parser libraries. It produces LLVM IR, which `clang` turns into an `.exe`.

```nena
struct Student { name: str, marks: [int] }

fn average(marks: [int]) -> float {
    let total = 0
    let i = 0
    while i < len(marks) {
        total = total + marks[i]
        i = i + 1
    }
    return float(total) / float(len(marks))
}

fn main() {
    let student = Student("Sam", [72, 88, 95])
    append(student.marks, 81)
    print(student.name)
    print(average(student.marks))
}
```

This prints `Sam` and `84`.

## Speed

The same programs written in three languages:

| Program | C | Nena | Python |
|---|---|---|---|
| `fib(40)`, about 300 million function calls | 227 ms | **200 ms** | 9,592 ms |
| Count the primes below 10 million | 40 ms | **182 ms** | 1,452 ms |

Best of 5 runs on an Intel i7-13620H with Windows 11, clang 22 and Python 3.14. Run them yourself with `python benchmarks/run.py`.

Nena matches C on function calls. It is slower than C on large arrays, where every item takes 8 bytes and every index is checked.

## What it can do

- Functions, recursion, `if` / `else` and `while`
- `int`, `float`, `bool`, `str`, growing arrays and structs
- Static types that are checked before the program runs, and mostly worked out for you
- Automatic memory management with reference counting
- Errors that show the exact place: `sort.nena:4:13: error: unknown variable 'x'`

## How it works

```mermaid
flowchart LR
    A[file.nena] --> B[Lexer<br>splits text into tokens]
    B --> C[Parser<br>builds a tree]
    C --> D[Checker<br>finds types and mistakes]
    D --> E[Code generator<br>writes LLVM IR]
    E --> F[clang -O2<br>makes the .exe]
```

| File | What it does |
|---|---|
| [lexer.py](lexer.py) | Splits the source text into tokens |
| [parser.py](parser.py) | Builds the syntax tree. The full grammar is at the top |
| [checker.py](checker.py) | Works out every type and rejects programs that cannot work |
| [codegen.py](codegen.py) | Writes LLVM IR, including the reference counting |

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

The tests compile and run 39 programs that should work, and check that 55 faulty ones fail with the right message. A memory test replaces `malloc` and `free` to check that every array and struct is freed.

## Current limits

- Windows only
- Text cannot be joined or contain a `"`
- Structs that refer to each other in a loop are never freed
