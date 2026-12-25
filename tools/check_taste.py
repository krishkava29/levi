"""How often would levi/taste.py see a pattern in decisions made at random, and how often does it find a real one? Run: python tools/check_taste.py"""
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from levi import taste as T  # noqa: E402


def one(arg):
    seed, n, real = arg
    r, items = random.Random(seed), []
    for i in range(n):
        f = {"trade": r.choice("abcdef"), "state": r.choice("stuvwxyz"), "size": r.choice("12345"), "ownership": r.choice("fb")}
        if r.random() < .6:
            f |= {"family": r.choice("yn"), "sites": r.choice("yn"), "age": r.choice("yn")}
        p = .4 if not real else .8 if f["size"] in "34" and f["trade"] in "abc" else .2
        items.append((r.random() < p, f, i))
    yes = sum(x[0] for x in items)
    return None if min(yes, n - yes) < T.LEAST_EACH else T.check(items) >= T.bar(yes, n - yes)


if __name__ == "__main__":
    with ProcessPoolExecutor() as pool:
        for n in (30, 40, 60, 100, 200):
            for real in (False, True):
                got = [x for x in pool.map(one, [(s, n, real) for s in range(1500)], chunksize=50) if x is not None]
                print(f"{n:>4} decisions, {'a real pattern' if real else 'random        '}: switched on {sum(got) / len(got):.1%}")
