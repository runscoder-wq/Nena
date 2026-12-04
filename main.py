"""Runs the stages in order: python main.py run|build file.nena"""
import subprocess
import sys
from pathlib import Path

from checker import check
from codegen import generate
from lexer import CompileError, tokenize
from parser import parse

STACK_OVERFLOW = 0xC00000FD  # the exit code Windows gives a program that runs out of stack


def build(path):
    try:
        program = parse(tokenize(path.read_text(encoding="utf-8-sig")))
        check(program)
        ir = generate(program)
    except CompileError as error:
        sys.exit(f"{path}:{error.line}:{error.column}: error: {error}")
    except RecursionError:
        sys.exit(f"{path}: error: an expression is too long or too deeply nested")
    except (OSError, UnicodeDecodeError) as error:
        sys.exit(f"{path}: error: cannot read file: {error}")

    ir_path = path.with_suffix(".ll")
    exe_path = path.with_suffix(".exe").resolve()
    ir_path.write_text(ir, encoding="utf-8")
    try:
        # The IR names no target machine, so clang picks this one; the flag hides its warning about that.
        clang = subprocess.run(["clang", "-O2", "-Wno-override-module", ir_path, "-o", exe_path])
    except FileNotFoundError:
        sys.exit("error: clang is not installed or not on PATH")
    if clang.returncode != 0:
        sys.exit("error: clang could not create the .exe")
    return exe_path


def main():
    # Requiring .nena also stops the compiler from overwriting a source file named .ll or .exe.
    if len(sys.argv) != 3 or sys.argv[1] not in ("run", "build") or not sys.argv[2].endswith(".nena"):
        sys.exit("usage: python main.py run|build file.nena")
    exe_path = build(Path(sys.argv[2]))
    if sys.argv[1] == "run":
        code = subprocess.run([exe_path]).returncode
        if code == STACK_OVERFLOW:
            sys.exit("runtime error: too many function calls inside each other")
        sys.exit(code)


if __name__ == "__main__":
    main()
