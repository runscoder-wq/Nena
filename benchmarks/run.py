"""Times the same programs in C, Nena and Python: python benchmarks/run.py"""
import subprocess
import sys
import time
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
RUNS = 5


def best_time(command):
    """Run a program several times and return its fastest time and its output."""
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        output = subprocess.run(command, capture_output=True, check=True, text=True).stdout
        times.append(time.perf_counter() - start)
    return min(times), output


for name in ("fib", "sieve"):
    source = FOLDER / name
    c_program = FOLDER / f"{name}_c.exe"
    subprocess.run([sys.executable, FOLDER.parent / "main.py", "build", source.with_suffix(".nena")], check=True)
    subprocess.run(["clang", "-O2", source.with_suffix(".c"), "-o", c_program], check=True)
    results = {
        "C": best_time([c_program]),
        "Nena": best_time([source.with_suffix(".exe")]),
        "Python": best_time([sys.executable, source.with_suffix(".py")]),
    }
    assert len({output for _, output in results.values()}) == 1, "the programs gave different answers"
    print(name, *[f"{language}: {seconds * 1000:.0f} ms" for language, (seconds, _) in results.items()], sep="   ")
