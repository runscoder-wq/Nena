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
    "void main() { print(1 + 2 * 3); }": "7\n",
    "void main() { print((1 + 2) * 3); }": "9\n",
    "void main() { print(10 - 3 - 2); }": "5\n",
    "void main() { print(-5 + 2); print(2 - -3); }": "-3\n5\n",
    "void main() {\n  print(007);\n  print(9223372036854775807);\n}\n": "7\n9223372036854775807\n",
    "void main() { }": "",
    "void main() {\n  int x = 5;\n  x = x + 1;\n  print(x * 2);\n}": "12\n",
    "void main() { int t1 = 2; int y = t1 * 3; t1 = 10; print(y); print(t1); }": "6\n10\n",
    "void main() { int i = 3; while (i > 0) { print(i); i = i - 1; } }": "3\n2\n1\n",
    "void main() { if (7 / 2 == 3) { print(true); } else { print(false); } }": "true\n",
    "void main() { int x = 2; if (x == 1) { print(1); } else if (x == 2) { print(2); } else { print(3); } }": "2\n",
    "void main() { if (true) { int y = 1; print(y); } if (true) { bool y = false; print(y); } }": "1\nfalse\n",
    "void main() { print(1 + 2 < 4 && !(2 == 3)); print(!true || true); }": "true\ntrue\n",
    # The right side would divide by zero if it ran.
    "void main() { int x = 0; print(x != 0 && 1 / x > 0); print(x == 0 || 1 / x > 0); }": "false\ntrue\n",
    "void main() { print(-7 / 2); int m = -9223372036854775807 - 1; print(m / -1); print(-7 % 3); print(m % -1); }":
        "-3\n-9223372036854775808\n-1\n0\n",
    "void main() { print(fib(20)); } int fib(int n) { if (n < 2) { return n; } return fib(n - 1) + fib(n - 2); }":
        "6765\n",
    "void printf(int t1, bool b) { if (b) { print(t1); return; } print(0); } "
    "void main() { printf(5, true); printf(5, false); }": "5\n0\n",
    "bool f(int n) { if (n > 0) { return true; } else { return false; } } void main() { f(1); print(f(0)); }":
        "false\n",
    "int f() { return 1; print(2); } void main() { print(f()); }": "1\n",
    'void main() { print("hello"); print(0.1 + 0.2); }': "hello\n0.3\n",
    "void main() { float x = 7.5; print(-x / 2.5); print(x >= 7.5); print(int(x) + 1); print(float(1) / 4.0); "
    "print(x % 2.0); }": "-3\ntrue\n8\n0.25\n1.5\n",
    "void main() { print(int(99999999999999999999.0)); }": "9223372036854775807\n",
    'void main() { print("a" == "a"); print("a" != "a"); print("héllo } 100% \\n"); print("// not a comment"); }':
        "true\nfalse\nhéllo } 100% \\n\n// not a comment\n",
    'string pick(bool first, string a, string b) { if (first) { return a; } return b; } '
    'void main() { print(pick(false, "x", "y")); }': "y\n",
    "// before\nvoid main() {\n  /* several\n  lines */ int x = 1; // after\n  print(x);\n  print(2 /* inside */ + 3);\n}":
        "1\n5\n",
    "void main() { int x = 10; x += 5; x -= 3; x *= 2; x /= 4; x %= 4; print(x); x++; x++; x--; print(x); "
    "float f = 1.5; f *= 2.0; print(f); }": "2\n3\n3\n",
    "void main() { int i = 0; for (; i < 3;) { i++; } print(i); { int j = 5; print(j); } int j = 6; print(j); }":
        "3\n5\n6\n",
    "void main() { int total = 0; for (int i = 1; i <= 4; i++) { int square = i * i; total += square; } "
    "for (int i = 0; i < 2; i++) { print(i); } print(total); }": "0\n1\n30\n",
    "void main() { int[] a = {10, 20, 30}; a[1] = 25; print(a[1]); print(len(a)); }": "25\n3\n",
    # b takes over the array, and a can be given a new one.
    "void main() { int[] a = {1, 2}; int[] b = a; b[0] = 9; print(b[0]); a = {3}; a = a; print(a[0]); }": "9\n3\n",
    "void main() { int[][] g = {{1, 2}, {3, 4}}; g[1] = {5, 6}; g[0][0] = 7; "
    "print(g[1][1]); print(g[0][0]); print(len(g[0])); }": "6\n7\n2\n",
    "int[] make(int n) { int[] a = {n, n * 2}; if (n > 5) { return a; } return {0}; } "
    "int sum(int[] a) { int t = 0; for (int i = 0; i < len(a); i++) { t += a[i]; } return t; } "
    "void main() { print(sum(make(10))); print(make(10)[1]); make(1); print(len(make(7))); "
    "int i = 0; while (i < 3) { int[] t = make(i); i += len(t); } }": "30\n20\n2\n",
    # The index calls a function that replaces the inner array being read.
    "int swap(int[][]& g) { g[0] = {8, 9}; return 1; } "
    "void main() { int[][] g = {{1, 2}, {3, 4}}; print(g[0][swap(g)]); }": "9\n",
    # The index is worked out once, so the function runs once.
    "int next(int[]& calls) { calls[0]++; return 0; } "
    "void main() { int[] calls = {0}; int[] a = {5}; a[next(calls)] += 1; print(a[0]); print(calls[0]); }":
        "6\n1\n",
    'void main() { bool[] b = {true, false}; string[] s = {"x", "y"}; float[] f = {1.5}; '
    "print(b[1]); print(s[1]); print(f[0]); }": "false\ny\n1.5\n",
    "struct Point { int x; int y; } void main() { Point p = Point(3, 4); p.x = 5; print(p.x + p.y); }": "9\n",
    # Mixed fields: the counted one is stored first, whatever order they are written in.
    'struct Team { string name; int[] scores; int size; } '
    'void main() { Team t = Team("red", {1, 2}, 7); append(t.scores, 4); '
    "print(t.name); print(t.scores[2]); print(t.size); t.scores = {3}; print(t.scores[0]); }": "red\n4\n7\n3\n",
    "void main() { Line l = line(1); l.end.x = 9; move(l.start); print(l.start.x); print(l.end.x); "
    "print(line(4).end.x); line(0); } "
    "Line line(int n) { return Line(Point(n), Point(n + 1)); } void move(Point& p) { p.x = p.x + 10; } "
    "struct Line { Point start; Point end; } struct Point { int x; }": "11\n9\n5\n",
    "struct P { float x; } void main() { P[] a = {P(1.5), P(2.5)}; a[0].x = 3.5; a[1] = P(a[0].x); print(a[1].x); }":
        "3.5\n",
    "void main() { int[] a = {}; for (int i = 0; i < 100; i++) { append(a, i * i); } print(len(a)); print(a[99]); }":
        "100\n9801\n",
    # The caller must see the new items, even after a borrowing function has made the items move.
    "void add(int[]& a, int v) { append(a, v); } "
    "void main() { int[] a = {1}; add(a, 2); add(a, 3); a[0] = 7; print(len(a)); print(a[2]); print(a[0]); }":
        "3\n3\n7\n",
    "void main() { int[][] g = {}; append(g, {1}); append(g, {}); append(g[1], 5); append(g[1], 6); "
    "print(g[1][1]); print(len(g)); print(len({})); }": "6\n2\n0\n",
    "int[] f(int[] a) { a = {}; return {}; } void main() { int[] a = {1}; print(len(f(a))); a = {1, 2}; print(len(a)); }":
        "0\n2\n",
    "struct Node { int value; Node[] children; } "
    "int total(const Node& n) { int t = n.value; for (int i = 0; i < len(n.children); i++) { t += total(n.children[i]); } "
    "return t; } "
    "void main() { Node root = Node(1, {}); append(root.children, Node(2, {})); "
    "append(root.children[0].children, Node(3, {})); print(total(root)); }": "6\n",
    # Ownership: borrowing, moving, and giving a moved variable a new value.
    "void inc(int& x) { x++; } void main() { int a = 1; inc(a); inc(a); print(a); int[] b = {5}; inc(b[0]); print(b[0]); }":
        "3\n6\n",
    "int first(const int[]& a) { return a[0]; } "
    "void main() { print(first({7, 8})); int[] a = {1}; print(first(a)); print(first(a) + len(a)); }": "7\n1\n2\n",
    "struct Bag { int[] items; } Bag pack(int[] items) { return Bag(items); } "
    "void main() { int[] a = {4, 5}; Bag b = pack(a); print(b.items[1]); }": "5\n",
    "void main() { int[] a = {1}; for (int i = 0; i < 3; i++) { int[] b = a; append(b, i); a = b; } print(len(a)); }":
        "4\n",
    "int[] f(bool early, int[] a) { if (early) { return a; } append(a, 9); return a; } "
    "void main() { print(len(f(false, {1}))); }": "2\n",
    "void reset(int[]& a) { a = {0, 0, 0}; } void main() { int[] a = {1}; reset(a); print(len(a)); }": "3\n",
    "int both(const int[]& a, const int[]& b) { return len(a) + len(b); } "
    "void main() { int[] a = {1, 2}; print(both(a, a)); print(both(a, {len(a)})); }": "4\n3\n",
    # clone makes a separate copy, all the way down.
    'struct Player { string name; int[] scores; } void main() { Player sam = Player("Sam", {90}); '
    "Player backup = clone(sam); append(sam.scores, 75); Player other = sam; "
    "print(len(other.scores)); print(len(backup.scores)); print(backup.name); "
    "int[][] g = {{1}, {2, 3}}; int[][] h = clone(g); g[1][0] = 9; print(h[1][0]); print(clone(5)); "
    "bool[] flags = {true, false}; bool[] copy = clone(flags); flags[1] = true; print(copy[1]); }":
        "2\n1\nSam\n2\n5\nfalse\n",
    # Moved on some rounds only: the } must free exactly the arrays that were not moved.
    "void take(int[] a) { } void main() { for (int i = 0; i < 4; i++) { int[] a = {i}; "
    "if (i % 2 == 0) { take(a); } } print(1); }": "1\n",
    "void main() { bool[] b = {}; for (int i = 0; i < 20; i++) { append(b, i % 3 == 0); } int count = 0; "
    "for (int i = 0; i < len(b); i++) { if (b[i]) { count++; } } print(count); }": "7\n",
}

# program -> expected place and message
REJECTED = {
    "void main() {\n  print(1 + );\n}": "2:13: error: expected a value but found ')'",
    "void main() { print(1 $ 2); }": "1:23: error: unexpected character '$'",
    "void main() { print(1);": "1:24: error: expected a statement but found 'end of file'",
    "void main() { print(1) }": "1:24: error: expected ';' but found '}'",
    "void main() { int x = 1 }": "1:25: error: expected ';' but found '}'",
    "void main() { 5; }": "1:15: error: expected a statement but found '5'",
    "void main() { x; }": "1:16: error: expected '=' but found ';'",
    "void main() { if (true) print(1); }": "1:25: error: expected '{' but found 'print'",
    "void main() { } 5": "1:17: error: expected a type but found '5'",
    "void main() { /* never closed\n }": "1:15: error: a comment is missing its closing */",
    "/* two\nlines */ void main() { print(y); }": "2:30: error: unknown variable 'y'",
    "void main() { print(x); }": "1:21: error: unknown variable 'x'",
    "void main() { x = 5; }": "1:15: error: unknown variable 'x'",
    "void main() { int x = x; }": "1:23: error: unknown variable 'x'",
    "void main() { int x = 1; int x = 2; }": "1:30: error: 'x' already exists",
    "void main() { int print = 1; }": "1:19: error: expected a name but found 'print'",
    "void main() { for (int i = 0; i < 3; i++) { } print(i); }": "1:53: error: unknown variable 'i'",
    "void main() { if (true) { int y = 1; } print(y); }": "1:46: error: unknown variable 'y'",
    "void main() { if (1) { } }": "1:19: error: a condition must be bool, not int",
    "void main() { int x = 1; x = true; }": "1:26: error: this holds int, so it cannot be set to bool",
    "void main() { int x = true; }": "1:19: error: this holds int, so it cannot be set to bool",
    "void main() { int x = {}; }": "1:19: error: this holds int, so it cannot be set to []",
    "void main() { bool b = true; b++; }": "1:31: error: '++' does not work with bool and int",
    "void main() { int x = 1; x += 1.5; }": "1:28: error: '+=' does not work with int and float",
    "void main() { print(1 + true); }": "1:23: error: '+' does not work with int and bool",
    "void main() { print(1 == true); }": "1:23: error: '==' does not work with int and bool",
    "void main() { print(1 + 2.0); }": "1:23: error: '+' does not work with int and float",
    'void main() { print("a" + "b"); }': "1:25: error: '+' does not work with string and string",
    "void main() { print(-true); }": "1:21: error: '-' needs int or float but found bool",
    "void main() { print(!1); }": "1:21: error: '!' needs bool but found int",
    "void main() { print(int(true)); }": "1:21: error: 'int' needs int or float but found bool",
    'void main() { print("a); }': "1:21: error: text is missing its closing quote",
    "void main() { print(9223372036854775808); }": "1:21: error: number is too big for int",
    "void main() { print(" + "9" * 5000 + "); }": "1:21: error: number is too big for int",
    "void main() { print(" + "9" * 400 + ".0); }": "1:21: error: number is too big for float",
    "void main() { print(" + "(" * 5000 + "1" + ")" * 5000 + "); }": "error: an expression is too long",
    "void main() {\n  int x = 0;\n  print(1 / x);\n}": "runtime error on line 3: cannot divide by zero",
    "void main() { int x = 0; print(5 % x); }": "runtime error on line 1: cannot divide by zero",
    "void f() { }": "1:1: error: the program needs a 'main' function",
    "void main(int x) { }": "1:6: error: 'main' must be written 'void main()'",
    "int main() { return 0; }": "1:5: error: 'main' must be written 'void main()'",
    "void f() { } void f() { } void main() { }": "1:19: error: 'f' already exists",
    "void f(int a, int a) { } void main() { }": "1:19: error: 'a' already exists",
    "void f(int a) { } void main() { f(true); }": "1:35: error: argument 1 of 'f' must be int, not bool",
    "void f(int a) { } void main() { f(); }": "1:33: error: wrong number of arguments for 'f': needs 1 but found 0",
    "void main() { g(); }": "1:15: error: unknown function 'g'",
    "void f() { } void main() { int x = f(); }": "1:36: error: 'f' does not return a value",
    "int f() { if (true) { return 1; } } void main() { }": "1:5: error: function 'f' can end without returning int",
    "int f() { return true; } void main() { }": "1:11: error: 'f' must return int, not bool",
    "void main() { return 5; }": "1:15: error: 'main' must return nothing, not int",
    "void f(int n) { f(n + 1); print(n); } void main() { f(0); }": "runtime error: too many function calls",
    "void main() {\n  int[] a = {1, 2};\n  print(a[2]);\n}": "runtime error on line 3: index 2 is outside the array (length 2)",
    "void main() { int[] a = {1}; a[-1] = 5; }": "runtime error on line 1: index -1 is outside the array (length 1)",
    "void main() { int[] a = {1, true}; }": "1:29: error: array items must all be int, but found bool",
    "void main() { int[] a = {1}; a[0] = true; }": "1:31: error: this holds int, so it cannot be set to bool",
    "void main() { int x = 1; print(x[0]); }": "1:33: error: [ ] needs an array but found int",
    "void main() { print({1}); }": "1:21: error: cannot print int[]",
    "void main() { print(len(5)); }": "1:21: error: 'len' needs an array but found int",
    "void main() { int[] a = {1}; append(a, true); }": "1:40: error: this array holds int, so it cannot take bool",
    "void main() { append(5, 1); }": "1:22: error: 'append' needs an array but found int",
    "void main() { print({}[0]); }": "1:23: error: [ ] needs an array but found []",
    "void f(Foo x) { } void main() { }": "1:8: error: unknown type 'Foo'",
    "struct P { int x; int x; } void main() { }": "1:23: error: 'x' already exists",
    "struct P { int x; } void main() { P p = P(1); print(p.y); }": "1:55: error: P has no field 'y'",
    "struct P { int x; } void main() { P p = P(1); p.x = true; }": "1:49: error: this holds int, so it cannot be set to bool",
    "struct P { int x; } void main() { print(P(1)); }": "1:41: error: cannot print P",
    "struct P { int x; } void main() { P(); }": "1:35: error: wrong number of arguments for 'P': needs 1 but found 0",
    "void main() { int x = 1; print(x.y); }": "1:34: error: int has no field 'y'",
    # Ownership
    "void main() { int[] a = {1}; int[] b = a; print(a[0]); }": "1:49: error: 'a' was moved on line 1",
    "void take(int[] a) { } void main() { int[] a = {1}; take(a); take(a); }": "1:67: error: 'a' was moved on line 1",
    "void take(int[] a) { } void main() { int[] a = {1}; if (true) { take(a); } print(len(a)); }":
        "1:86: error: 'a' was moved on line 1",
    "void take(int[] a) { } void main() { int[] a = {1}; while (true) { take(a); } }":
        "1:73: error: 'a' was moved on line 1",
    "struct B { int[] items; } void main() { B b = B({1}); int[] x = b.items; }":
        "1:67: error: cannot move this out of its struct, use clone() to copy it",
    "void main() { int[][] g = {{1}}; int[] r = g[0]; }":
        "1:45: error: cannot move this out of its array, use clone() to copy it",
    "void take(int[] a) { } void f(const int[]& a) { take(a); } void main() { }":
        "1:54: error: 'a' is borrowed, so it cannot be given away; use clone() to copy it",
    "void f(const int[]& a) { a[0] = 1; } void main() { }": "1:26: error: 'a' is borrowed with const, so it cannot be changed",
    "void f(const int[]& a) { append(a, 1); } void main() { }":
        "1:33: error: 'a' is borrowed with const, so it cannot be changed",
    "void g(int[]& a) { } void f(const int[]& a) { g(a); } void main() { }":
        "1:49: error: 'a' is borrowed with const, so it cannot be changed",
    "void f(const int& x) { x++; } void main() { }": "1:24: error: 'x' is borrowed with const, so it cannot be changed",
    "void f(const int x) { } void main() { }": "1:18: error: expected '&' but found 'x'",
    "void g(int[]& a) { } void main() { g({1}); }":
        "1:38: error: argument 1 of 'g' must be a variable, field or array item, because 'g' changes it",
    "void g(int[]& a, int[]& b) { } void main() { int[] a = {1}; g(a, a); }":
        "1:66: error: 'a' is borrowed by argument 1, so argument 2 cannot use it",
    "void g(const int[]& a, int[] b) { } void main() { int[] a = {1}; g(a, a); }":
        "1:71: error: 'a' is borrowed by argument 1, so argument 2 cannot move or change it",
}


def run(source):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "program.nena")
        path.write_text(source, encoding="utf-8")
        return subprocess.run([sys.executable, MAIN, "run", path], capture_output=True, encoding="utf-8")


# Replaces malloc and free: counts the memory blocks still in use at the end,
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
void checked_free(void *memory) { alive--; memset(memory, 0xDD, _msize(memory)); }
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
