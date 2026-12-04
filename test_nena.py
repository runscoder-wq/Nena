"""Compiles and runs real programs: python -m unittest"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from checker import check
from codegen import generate
from lexer import tokenize
from parser import parse

MAIN = Path(__file__).with_name("main.py")

# program -> expected output
WORKS = {
    "fn main() { print(1 + 2 * 3) }": "7\n",
    "fn main() { print((1 + 2) * 3) }": "9\n",
    "fn main() { print(10 - 3 - 2) }": "5\n",
    "fn main() { print(-5 + 2) print(2 - -3) }": "-3\n5\n",
    "fn main() {\n  print(007)\n  print(9223372036854775807)\n}\n": "7\n9223372036854775807\n",
    "fn main() { }": "",
    "fn main() {\n  let x = 5\n  x = x + 1\n  print(x * 2)\n}": "12\n",
    "fn main() { let t1 = 2 let y = t1 * 3 t1 = 10 print(y) print(t1) }": "6\n10\n",
    "fn main() { let i = 3 while i > 0 { print(i) i = i - 1 } }": "3\n2\n1\n",
    "fn main() { if 7 / 2 == 3 { print(true) } else { print(false) } }": "true\n",
    "fn main() { let x = 2 if x == 1 { print(1) } else if x == 2 { print(2) } else { print(3) } }": "2\n",
    "fn main() { if true { let y = 1 print(y) } if true { let y = false print(y) } }": "1\nfalse\n",
    "fn main() { print(1 + 2 < 4 and not 2 == 3) print(not true or true) }": "true\ntrue\n",
    # The right side would divide by zero if it ran.
    "fn main() { let x = 0 print(x != 0 and 1 / x > 0) print(x == 0 or 1 / x > 0) }": "false\ntrue\n",
    "fn main() { print(-7 / 2) let m = -9223372036854775807 - 1 print(m / -1) }": "-3\n-9223372036854775808\n",
    "fn main() { print(fib(20)) } fn fib(n: int) -> int { if n < 2 { return n } return fib(n - 1) + fib(n - 2) }":
        "6765\n",
    "fn printf(t1: int, b: bool) { if b { print(t1) return } print(0) } fn main() { printf(5, true) printf(5, false) }":
        "5\n0\n",
    "fn f(n: int) -> bool { if n > 0 { return true } else { return false } } fn main() { f(1) print(f(0)) }":
        "false\n",
    "fn f() -> int { return 1 print(2) } fn main() { print(f()) }": "1\n",
    'fn main() { print("hello") print(0.1 + 0.2) }': "hello\n0.3\n",
    "fn main() { let x = 7.5 print(-x / 2.5) print(x >= 7.5) print(int(x) + 1) print(float(1) / 4.0) }":
        "-3\ntrue\n8\n0.25\n",
    "fn main() { print(int(99999999999999999999.0)) }": "9223372036854775807\n",
    'fn main() { print("a" == "a") print("a" != "a") print("héllo } 100% \\n") }': "true\nfalse\nhéllo } 100% \\n\n",
    'fn pick(first: bool, a: str, b: str) -> str { if first { return a } return b } '
    'fn main() { print(pick(false, "x", "y")) }': "y\n",
    "fn main() { let a = [10, 20, 30] a[1] = 25 print(a[1]) print(len(a)) }": "25\n3\n",
    "fn main() { let a = [1, 2] let b = a b[0] = 9 print(a[0]) a = a b = [3] print(a[0]) print(b[0]) }": "9\n9\n3\n",
    "fn main() { let g = [[1, 2], [3, 4]] let row = g[1] g[1] = [5, 6] g[0][0] = 7 "
    "print(row[0]) print(g[1][1]) print(g[0][0]) print(len(g[0])) }": "3\n6\n7\n2\n",
    "fn make(n: int) -> [int] { let a = [n, n * 2] if n > 5 { return a } return [0] } "
    "fn sum(a: [int]) -> int { let i = 0 let t = 0 while i < len(a) { t = t + a[i] i = i + 1 } return t } "
    "fn main() { print(sum(make(10))) print(make(10)[1]) make(1) print(len(make(7))) "
    "let i = 0 while i < 3 { let t = make(i) i = i + len(t) } }": "30\n20\n2\n",
    # The index calls a function that replaces the inner array being read.
    "fn swap(g: [[int]]) -> int { g[0] = [8, 9] return 1 } "
    "fn main() { let g = [[1, 2], [3, 4]] print(g[0][swap(g)]) }": "9\n",
    'fn main() { let b = [true, false] let s = ["x", "y"] let f = [1.5] print(b[1]) print(s[1]) print(f[0]) }':
        "false\ny\n1.5\n",
    "struct Point { x: int, y: int } fn main() { let p = Point(3, 4) p.x = 5 print(p.x + p.y) }": "9\n",
    # Mixed fields: the counted one is stored first, whatever order they are written in.
    'struct Team { name: str, scores: [int], size: int } '
    'fn main() { let t = Team("red", [1, 2], 7) let old = t.scores t.scores = [3] '
    'print(t.name) print(t.scores[0]) print(t.size) print(old[1]) }': "red\n3\n7\n2\n",
    "fn main() { let l = line(1) l.end.x = 9 move(l.start) print(l.start.x) print(l.end.x) print(line(4).end.x) line(0) } "
    "fn line(n: int) -> Line { return Line(Point(n), Point(n + 1)) } fn move(p: Point) { p.x = p.x + 10 } "
    "struct Line { start: Point, end: Point } struct Point { x: int }": "11\n9\n5\n",
    "struct P { x: float } fn main() { let a = [P(1.5), P(2.5)] a[0].x = 3.5 a[1] = a[0] print(a[1].x) }": "3.5\n",
    "fn main() { let a: [int] = [] let i = 0 while i < 100 { append(a, i * i) i = i + 1 } print(len(a)) print(a[99]) }":
        "100\n9801\n",
    # Both names must see the new items, even after the items have moved.
    "fn main() { let a = [1] let b = a append(a, 2) append(b, 3) a[0] = 7 print(len(b)) print(b[2]) print(b[0]) }":
        "3\n3\n7\n",
    "fn main() { let g: [[int]] = [] append(g, [1]) append(g, []) append(g[1], 5) append(g[1], 6) "
    "print(g[1][1]) print(len(g)) print(len([])) }": "6\n2\n0\n",
    "fn f(a: [int]) -> [int] { a = [] return [] } fn main() { let a = [1] print(len(f(a))) print(len(a)) }": "0\n1\n",
    "struct Node { value: int, children: [Node] } "
    "fn total(n: Node) -> int { let t = n.value let i = 0 "
    "while i < len(n.children) { t = t + total(n.children[i]) i = i + 1 } return t } "
    "fn main() { let root = Node(1, []) append(root.children, Node(2, [])) "
    "append(root.children[0].children, Node(3, [])) print(total(root)) }": "6\n",
}

# program -> expected place and message
REJECTED = {
    "fn main() {\n  print(1 + )\n}": "2:13: error: expected a value but found ')'",
    "fn main() { print(1 $ 2) }": "1:21: error: unexpected character '$'",
    "fn main() { print(1)": "1:21: error: expected a statement but found 'end of file'",
    "fn main() { print(x) }": "1:19: error: unknown variable 'x'",
    "fn main() { x = 5 }": "1:13: error: unknown variable 'x'",
    "fn main() { let x = x }": "1:21: error: unknown variable 'x'",
    "fn main() { let x = 1 let x = 2 }": "1:27: error: 'x' already exists",
    "fn main() { if 1 { } }": "1:16: error: a condition must be bool, not int",
    "fn main() { let x = 1 x = true }": "1:23: error: this holds int, so it cannot be set to bool",
    "fn main() {\n  let a = [1, 2]\n  print(a[2])\n}": "runtime error on line 3: index 2 is outside the array (length 2)",
    "fn main() { let a = [1] a[-1] = 5 }": "runtime error on line 1: index -1 is outside the array (length 1)",
    "fn main() { let a = [] }": "1:21: error: an empty array needs a type, like 'let a: [int] = []'",
    "fn main() { let x: int = true }": "1:17: error: this holds int, so it cannot be set to bool",
    "fn main() { let a = [1] append(a, true) }": "1:35: error: this array holds int, so it cannot take bool",
    "fn main() { append(5, 1) }": "1:20: error: 'append' needs an array but found int",
    "fn main() { print([][0]) }": "1:21: error: [ ] needs an array but found []",
    "fn main() { let a = [1, true] }": "1:25: error: array items must all be int, but found bool",
    "fn main() { let a = [1] a[0] = true }": "1:26: error: this holds int, so it cannot be set to bool",
    "fn main() { let x = 1 print(x[0]) }": "1:30: error: [ ] needs an array but found int",
    "fn main() { print([1]) }": "1:19: error: cannot print [int]",
    "fn main() { print(len(5)) }": "1:19: error: 'len' needs an array but found int",
    "fn main() { if true { let y = 1 } print(y) }": "1:41: error: unknown variable 'y'",
    "fn main() { print(1 + true) }": "1:21: error: '+' does not work with int and bool",
    "fn main() { print(1 == true) }": "1:21: error: '==' does not work with int and bool",
    "fn main() { print(-true) }": "1:19: error: '-' needs int or float but found bool",
    "fn main() { print(1 + 2.0) }": "1:21: error: '+' does not work with int and float",
    'fn main() { print("a" + "b") }': "1:23: error: '+' does not work with str and str",
    'fn main() { print("a) }': "1:19: error: text is missing its closing quote",
    "fn main() { print(int(true)) }": "1:19: error: 'int' needs int or float but found bool",
    "fn main() { print(" + "9" * 400 + ".0) }": "1:19: error: number is too big for float",
    "fn main() {\n  let x = 0\n  print(1 / x)\n}": "runtime error on line 3: cannot divide by zero",
    "fn main() { let print = 1 }": "1:17: error: expected a name but found 'print'",
    "fn main() { } 5": "1:15: error: expected 'fn' but found '5'",
    "fn f() { }": "1:1: error: the program needs a 'main' function",
    "fn main(x: int) { }": "1:4: error: 'main' cannot have parameters or return a value",
    "fn f() { } fn f() { } fn main() { }": "1:15: error: 'f' already exists",
    "fn f(x: Foo) { } fn main() { }": "1:9: error: unknown type 'Foo'",
    "struct P { x: int, x: int } fn main() { }": "1:20: error: 'x' already exists",
    "struct P { x: int } fn main() { let p = P(1) print(p.y) }": "1:54: error: P has no field 'y'",
    "struct P { x: int } fn main() { let p = P(1) p.x = true }": "1:48: error: this holds int, so it cannot be set to bool",
    "struct P { x: int } fn main() { print(P(1)) }": "1:39: error: cannot print P",
    "struct P { x: int } fn main() { P() }": "1:33: error: wrong number of arguments for 'P': needs 1 but found 0",
    "fn main() { let x = 1 print(x.y) }": "1:31: error: int has no field 'y'",
    "fn f(a: int, a: int) { } fn main() { }": "1:14: error: 'a' already exists",
    "fn f(a: int) { } fn main() { f(true) }": "1:32: error: argument 1 of 'f' must be int, not bool",
    "fn f(a: int) { } fn main() { f() }": "1:30: error: wrong number of arguments for 'f': needs 1 but found 0",
    "fn main() { g() }": "1:13: error: unknown function 'g'",
    "fn f() { } fn main() { let x = f() }": "1:32: error: 'f' does not return a value",
    "fn f() -> int { if true { return 1 } } fn main() { }": "1:4: error: function 'f' can end without returning int",
    "fn f() -> int { return true } fn main() { }": "1:17: error: 'f' must return int, not bool",
    "fn main() { return 5 }": "1:13: error: 'main' must return nothing, not int",
    "fn f(n: int) { f(n + 1) print(n) } fn main() { f(0) }": "runtime error: too many function calls",
    "fn main() { print(9223372036854775808) }": "1:19: error: number is too big for int",
    "fn main() { print(" + "9" * 5000 + ") }": "1:19: error: number is too big for int",
    "fn main() { print(" + "(" * 5000 + "1" + ")" * 5000 + ") }": "error: an expression is too long",
}


def run(source):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "program.nena")
        path.write_text(source, encoding="utf-8")
        return subprocess.run([sys.executable, MAIN, "run", path], capture_output=True, encoding="utf-8")


# Replaces malloc and free: counts the arrays still in memory at the end,
# and fills freed ones with junk so that using one by mistake gives a wrong answer.
MEMORY_CHECK = """
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int alive = 0;
static void report(void) { printf("alive: %d\\n", alive); }
void *checked_malloc(size_t size) {
    static int started = 0;
    if (!started) { started = 1; atexit(report); }
    alive++;
    return malloc(size);
}
void checked_free(void *array) { alive--; memset(array, 0xDD, _msize(array)); }
"""


def run_with_memory_check(source):
    program = parse(tokenize(source))
    check(program)
    ir = generate(program).replace("@malloc", "@checked_malloc").replace("@free", "@checked_free")
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "program.ll").write_text(ir, encoding="utf-8")
        Path(folder, "check.c").write_text(MEMORY_CHECK)
        command = ["clang", "-O2", "-Wno-override-module", "program.ll", "check.c", "-o", "program.exe"]
        subprocess.run(command, cwd=folder, check=True)
        return subprocess.run([Path(folder, "program.exe")], capture_output=True, encoding="utf-8").stdout


class Programs(unittest.TestCase):
    def test_memory_is_freed(self):
        for source, output in WORKS.items():
            if "[" in source or "struct" in source:
                with self.subTest(source):
                    self.assertEqual(run_with_memory_check(source), output + "alive: 0\n")

    def test_works(self):
        for source, output in WORKS.items():
            with self.subTest(source):
                result = run(source)
                self.assertEqual((result.stdout, result.stderr, result.returncode), (output, "", 0))

    def test_rejected(self):
        for source, message in REJECTED.items():
            with self.subTest(source[:60]):
                result = run(source)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
