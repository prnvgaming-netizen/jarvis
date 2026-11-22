"""CRT trainer: a Python coding-exam question bank with hidden test cases and a real judge.

Every question carries a reference solution; expected outputs are produced by running it,
so the answer key can't drift from the statement. Submitted code runs in a separate Python
process per test (stdin in, stdout out, time limit), exactly like HackerRank / CodeChef.
"""

import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).parent / "data"
TIME_LIMIT = 3.0  # seconds per test, generous for Python startup on Windows
TOPICS = ["Conditionals", "Loops", "Lists", "Strings", "Dictionaries", "Functions", "Sets"]
LEVELS = {1: "Basic", 2: "Intermediate", 3: "CRT level", 4: "Tricky"}

# Python that runs the user's code: python.exe beside us (pythonw has no usable stdout).
PYTHON = sys.executable
if PYTHON.lower().endswith("pythonw.exe"):
    PYTHON = PYTHON[:-len("pythonw.exe")] + "python.exe"

QUESTIONS: list[dict] = []


def Q(qid, topic, level, title, statement, input_fmt, output_fmt, tests, ref, samples=2, constraints=""):
    QUESTIONS.append({"id": qid, "topic": topic, "level": level, "title": title, "statement": statement.strip(),
                      "input_format": input_fmt.strip(), "output_format": output_fmt.strip(),
                      "constraints": constraints.strip(), "samples": samples,
                      "tests": [{"label": label, "input": inp} for label, inp in tests], "ref": ref.strip() + "\n"})


def lines(*rows) -> str:
    return "\n".join(str(r) for r in rows) + "\n"


def arr(nums) -> str:
    return " ".join(map(str, nums))


# deterministic big inputs (performance tests: O(n^2) or naive loops time out)
_rng = random.Random(2026)
BIG_EVENS = arr(range(2, 200001, 2))                        # 100000 even numbers
BIG_MIXED = arr(_rng.randint(-1000, 1000) for _ in range(100000))
BIG_TEXT = ("abcdefghijklmnopqrstuvwxyz" * 4000)[:100000]
BIG_RUNS = "".join(c * _rng.randint(1, 9) for c in ("xyz" * 4000))[:100000]

# ================================================================== CONDITIONALS

Q("C-01", "Conditionals", 1, "Even or Odd",
  "Read an integer N and print whether it is even or odd.",
  "A single integer N.", "Print Even or Odd.",
  [("sample", "4\n"), ("sample", "7\n"), ("zero", "0\n"), ("negative odd", "-3\n"), ("negative even", "-8\n"),
   ("very large", "1000000000000000001\n")],
  'n = int(input())\nprint("Even" if n % 2 == 0 else "Odd")',
  constraints="-10^18 <= N <= 10^18")

Q("C-02", "Conditionals", 1, "Positive, Negative or Zero",
  "Read an integer N and print whether it is positive, negative or zero.",
  "A single integer N (the line may have extra spaces around it).", "Print Positive, Negative or Zero.",
  [("sample", "5\n"), ("sample", "-5\n"), ("zero", "0\n"), ("spaces around number", "   12   \n"), ("minus zero", "-0\n")],
  'n = int(input())\nprint("Positive" if n > 0 else "Negative" if n < 0 else "Zero")')

Q("C-03", "Conditionals", 2, "Largest of Three",
  "Read three integers and print the largest. Do not assume they are distinct.",
  "One line with three space-separated integers a b c.", "Print the largest value.",
  [("sample", "3 9 4\n"), ("sample", "-1 -7 -3\n"), ("all equal", "5 5 5\n"), ("two largest equal", "8 2 8\n"),
   ("largest last", "1 2 3\n"), ("zero and negatives", "0 -1 -2\n")],
  "a, b, c = map(int, input().split())\nprint(max(a, b, c))")

Q("C-04", "Conditionals", 2, "Leap Year",
  "A year is a leap year if it is divisible by 400, or divisible by 4 but not by 100. Read a year and say "
  "whether it is a leap year.",
  "A single integer Y.", "Print Leap Year or Not Leap Year.",
  [("sample", "2024\n"), ("sample", "1900\n"), ("divisible by 400", "2000\n"), ("ordinary year", "2023\n"),
   ("century not leap", "2100\n"), ("400 again", "2400\n"), ("small year", "4\n")],
  'y = int(input())\nprint("Leap Year" if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0 else "Not Leap Year")',
  constraints="1 <= Y <= 10^9")

Q("C-05", "Conditionals", 2, "Grade Calculator",
  "Read marks (an integer). If marks are below 0 or above 100 print Invalid. Otherwise print the grade: "
  "A for 90 and above, B for 75-89, C for 60-74, D for 40-59, F below 40.",
  "A single integer M.", "Print A, B, C, D, F or Invalid.",
  [("sample", "95\n"), ("sample", "61\n"), ("boundary 90", "90\n"), ("boundary 89", "89\n"), ("boundary 75", "75\n"),
   ("boundary 74", "74\n"), ("boundary 40", "40\n"), ("boundary 39", "39\n"), ("zero", "0\n"), ("hundred", "100\n"),
   ("above range", "101\n"), ("negative", "-1\n")],
  'm = int(input())\nif m < 0 or m > 100:\n    print("Invalid")\nelif m >= 90:\n    print("A")\nelif m >= 75:\n'
  '    print("B")\nelif m >= 60:\n    print("C")\nelif m >= 40:\n    print("D")\nelse:\n    print("F")')

Q("C-06", "Conditionals", 3, "Triangle Type",
  "Read three side lengths. If they cannot form a triangle (any side <= 0, or the sum of any two sides is not "
  "greater than the third) print Invalid. Otherwise print Equilateral, Isosceles or Scalene.",
  "One line with three integers a b c.", "Print Invalid, Equilateral, Isosceles or Scalene.",
  [("sample", "3 3 3\n"), ("sample", "3 4 5\n"), ("isosceles", "2 2 3\n"), ("degenerate (1+2 = 3)", "1 2 3\n"),
   ("all zero", "0 0 0\n"), ("negative side", "-3 4 5\n"), ("equal sides not first two", "5 3 3\n"),
   ("long side first", "10 3 4\n")],
  "a, b, c = map(int, input().split())\nif min(a, b, c) <= 0 or a + b <= c or a + c <= b or b + c <= a:\n"
  '    print("Invalid")\nelif a == b == c:\n    print("Equilateral")\nelif a == b or b == c or a == c:\n'
  '    print("Isosceles")\nelse:\n    print("Scalene")')

Q("C-07", "Conditionals", 3, "Electricity Bill",
  "Units are charged in slabs: the first 100 units at 1.50 each, the next 100 at 2.50 each, the next 100 at 4.00 "
  "each, and every unit above 300 at 6.00 each. Read the units used and print the bill.",
  "A single integer U.", "Print the bill with exactly two digits after the decimal point.",
  [("sample", "150\n"), ("sample", "350\n"), ("zero units", "0\n"), ("exactly 100", "100\n"), ("101", "101\n"),
   ("exactly 200", "200\n"), ("exactly 300", "300\n"), ("301", "301\n"), ("large", "100000\n")],
  "u = int(input())\nbill = 0\nslabs = [(100, 1.5), (100, 2.5), (100, 4.0)]\nfor size, rate in slabs:\n"
  "    used = min(u, size)\n    bill += used * rate\n    u -= used\nbill += u * 6.0\nprint(f\"{bill:.2f}\")",
  constraints="0 <= U <= 10^6")

Q("C-08", "Conditionals", 4, "Vowel, Consonant, Digit or Special",
  "Read a single character. Print Vowel or Consonant for letters (uppercase counts too), Digit for 0-9, "
  "and Special for anything else.",
  "A single character.", "Print Vowel, Consonant, Digit or Special.",
  [("sample", "a\n"), ("sample", "7\n"), ("uppercase vowel", "E\n"), ("uppercase consonant", "Z\n"),
   ("lowercase consonant", "b\n"), ("special", "@\n"), ("underscore", "_\n"), ("uppercase U", "U\n")],
  's = input()\nch = s[0]\nif ch.isalpha():\n    print("Vowel" if ch.lower() in "aeiou" else "Consonant")\n'
  'elif ch.isdigit():\n    print("Digit")\nelse:\n    print("Special")')

# ================================================================== LOOPS

Q("L-01", "Loops", 1, "Sum of First N Natural Numbers",
  "Read N and print 1 + 2 + ... + N.",
  "A single integer N.", "Print the sum.",
  [("sample", "5\n"), ("sample", "1\n"), ("zero", "0\n"), ("100", "100\n"), ("huge N (a loop is too slow)", "1000000000\n")],
  "n = int(input())\nprint(n * (n + 1) // 2)",
  constraints="0 <= N <= 10^9")

Q("L-02", "Loops", 1, "Factorial",
  "Read N and print N! (0! is 1).",
  "A single integer N.", "Print N!.",
  [("sample", "5\n"), ("sample", "0\n"), ("one", "1\n"), ("20", "20\n"), ("100 (big integer)", "100\n")],
  "n = int(input())\nf = 1\nfor i in range(2, n + 1):\n    f *= i\nprint(f)",
  constraints="0 <= N <= 100")

Q("L-03", "Loops", 2, "Prime Check",
  "Read N and print whether it is prime. Numbers below 2 are not prime.",
  "A single integer N.", "Print Prime or Not Prime.",
  [("sample", "17\n"), ("sample", "25\n"), ("two", "2\n"), ("one", "1\n"), ("zero", "0\n"), ("negative", "-7\n"),
   ("square of prime", "49\n"), ("large prime", "1000000007\n"), ("12-digit prime (needs sqrt loop)", "999999999989\n"),
   ("10^12", "1000000000000\n")],
  'n = int(input())\nprime = n >= 2\ni = 2\nwhile i * i <= n:\n    if n % i == 0:\n        prime = False\n        break\n'
  '    i += 1\nprint("Prime" if prime else "Not Prime")',
  constraints="-10^12 <= N <= 10^12")

Q("L-04", "Loops", 2, "Fibonacci Series",
  "Print the first N terms of the Fibonacci series starting 0 1.",
  "A single integer N.", "Print the terms on one line separated by single spaces.",
  [("sample", "7\n"), ("sample", "1\n"), ("two terms", "2\n"), ("three terms", "3\n"), ("90 terms (big numbers)", "90\n")],
  "n = int(input())\na, b = 0, 1\nterms = []\nfor _ in range(n):\n    terms.append(a)\n    a, b = b, a + b\n"
  'print(" ".join(map(str, terms)))',
  constraints="1 <= N <= 90")

Q("L-05", "Loops", 2, "Reverse a Number",
  "Read an integer and print its digits reversed. Keep a minus sign in front and drop leading zeros "
  "(1200 becomes 21, -123 becomes -321).",
  "A single integer N.", "Print the reversed number.",
  [("sample", "1234\n"), ("sample", "-123\n"), ("trailing zeros", "1200\n"), ("zero", "0\n"), ("single digit", "7\n"),
   ("negative with zeros", "-10\n"), ("large", "123456789012345678\n")],
  "n = int(input())\nsign = -1 if n < 0 else 1\nn = abs(n)\nrev = 0\nwhile n > 0:\n    rev = rev * 10 + n % 10\n"
  "    n //= 10\nprint(sign * rev)")

Q("L-06", "Loops", 2, "Sum of Digits",
  "Read an integer (it may be negative) and print the sum of its digits.",
  "A single integer N.", "Print the digit sum.",
  [("sample", "1234\n"), ("sample", "-456\n"), ("zero", "0\n"), ("all nines", "9999999999999\n"), ("with zeros", "1000001\n")],
  "n = abs(int(input()))\ns = 0\nwhile n > 0:\n    s += n % 10\n    n //= 10\nprint(s)")

Q("L-07", "Loops", 3, "Armstrong Number",
  "A number is an Armstrong number if the sum of each digit raised to the power of the number of digits equals "
  "the number itself (153 = 1^3 + 5^3 + 3^3). Read N and check it.",
  "A single integer N (N >= 0).", "Print Yes or No.",
  [("sample", "153\n"), ("sample", "123\n"), ("4 digits", "9474\n"), ("zero", "0\n"), ("single digit", "7\n"),
   ("10", "10\n"), ("370", "370\n"), ("9475", "9475\n"), ("407", "407\n")],
  "n = int(input())\nk = len(str(n))\ntotal = 0\nt = n\nwhile t > 0:\n    total += (t % 10) ** k\n    t //= 10\n"
  'print("Yes" if total == n else "No")')

Q("L-08", "Loops", 3, "Primes in a Range",
  "Read A and B and print every prime number between A and B inclusive.",
  "One line with two integers A B (A <= B; A may be negative).",
  "Print the primes on one line separated by spaces, or None if there are none.",
  [("sample", "1 10\n"), ("sample", "14 16\n"), ("negative start", "-5 2\n"), ("single prime", "2 2\n"),
   ("single non-prime", "1 1\n"), ("one prime in range", "90 100\n"), ("up to 1000", "1 1000\n")],
  "a, b = map(int, input().split())\nprimes = []\nfor n in range(max(a, 2), b + 1):\n    i = 2\n"
  "    while i * i <= n:\n        if n % i == 0:\n            break\n        i += 1\n    else:\n        primes.append(n)\n"
  'print(" ".join(map(str, primes)) if primes else "None")',
  constraints="-10^4 <= A <= B <= 10^4")

Q("L-09", "Loops", 3, "Number Triangle",
  "Read N and print a triangle of N rows where row i contains the numbers 1 to i separated by single spaces.",
  "A single integer N.", "Print N lines.",
  [("sample", "4\n"), ("sample", "1\n"), ("two", "2\n"), ("ten", "10\n")],
  'n = int(input())\nfor i in range(1, n + 1):\n    print(" ".join(str(j) for j in range(1, i + 1)))',
  constraints="1 <= N <= 50")

Q("L-10", "Loops", 3, "Star Pyramid",
  "Read N and print a centred pyramid of stars: row i has (N - i) leading spaces followed by (2i - 1) stars. "
  "The leading spaces matter; trailing spaces don't.",
  "A single integer N.", "Print N lines.",
  [("sample", "3\n"), ("sample", "1\n"), ("five", "5\n"), ("eight", "8\n")],
  'n = int(input())\nfor i in range(1, n + 1):\n    print(" " * (n - i) + "*" * (2 * i - 1))',
  constraints="1 <= N <= 50")

Q("L-11", "Loops", 4, "Perfect Numbers (Multiple Test Cases)",
  "A perfect number equals the sum of its proper divisors (6 = 1 + 2 + 3). The first line holds T, the number of "
  "test cases; each of the next T lines holds one N. For each N print Yes or No on its own line.",
  "First line T, then T lines each with one integer N.", "T lines, each Yes or No.",
  [("sample", lines(3, 6, 12, 28)), ("sample", lines(1, 1)), ("496 and 8128", lines(4, 496, 8128, 2, 0)),
   ("large perfect + near misses", lines(3, 33550336, 33550335, 99999999))],
  "def perfect(n):\n    if n < 2:\n        return False\n    s = 1\n    i = 2\n    while i * i <= n:\n"
  "        if n % i == 0:\n            s += i\n            if i != n // i:\n                s += n // i\n        i += 1\n"
  "    return s == n\n\nt = int(input())\nfor _ in range(t):\n    print(\"Yes\" if perfect(int(input())) else \"No\")",
  constraints="1 <= T <= 20, 0 <= N <= 10^8")

Q("L-12", "Loops", 4, "GCD and LCM",
  "Read two positive integers and print their GCD and LCM using a loop (Euclid's algorithm).",
  "One line with two integers a b.", "Print GCD and LCM separated by a space.",
  [("sample", "12 18\n"), ("sample", "7 13\n"), ("equal", "5 5\n"), ("one divides other", "4 20\n"),
   ("huge values", "1000000000000 999999999999\n"), ("with 1", "1 1000000000000\n")],
  "a, b = map(int, input().split())\nx, y = a, b\nwhile y:\n    x, y = y, x % y\nprint(x, a // x * b)",
  constraints="1 <= a, b <= 10^12")

Q("L-13", "Loops", 4, "Strong Number",
  "A strong number equals the sum of the factorials of its digits (145 = 1! + 4! + 5!). Read N and check it. "
  "Remember 0! = 1.",
  "A single integer N (N >= 0).", "Print Yes or No.",
  [("sample", "145\n"), ("sample", "123\n"), ("one", "1\n"), ("two", "2\n"), ("zero (0! = 1, so No)", "0\n"),
   ("40585", "40585\n"), ("10", "10\n")],
  "n = int(input())\nfact = [1] * 10\nfor i in range(1, 10):\n    fact[i] = fact[i - 1] * i\n"
  'print("Yes" if sum(fact[int(d)] for d in str(n)) == n else "No")')

# ================================================================== LISTS
# Standard list input: first line N, second line N integers. Reading every token with
# sys.stdin.read().split() also survives N = 0 with a missing second line.

LIST_IN = "First line N, second line N space-separated integers."
READ_LIST = "import sys\ndata = sys.stdin.read().split()\nn = int(data[0])\na = list(map(int, data[1:1 + n]))\n"

Q("LI-01", "Lists", 1, "Sum and Average",
  "Read a list of N integers and print their sum and their average.",
  LIST_IN, "Print the sum and the average (two decimal places) separated by a space.",
  [("sample", lines(5, "1 2 3 4 5")), ("sample", lines(3, "10 -10 5")), ("single element", lines(1, 7)),
   ("all negative", lines(4, "-1 -2 -3 -4")), ("non-integer average", lines(3, "1 1 2")), ("big", lines(100000, BIG_MIXED))],
  READ_LIST + 's = sum(a)\nprint(s, f"{s / n:.2f}")', constraints="1 <= N <= 10^5")

Q("LI-02", "Lists", 1, "Max and Min Without Built-ins",
  "Read a list of N integers and print the largest and smallest values. Try it without max() and min().",
  LIST_IN, "Print the largest and smallest separated by a space.",
  [("sample", lines(5, "3 9 1 7 5")), ("sample", lines(3, "-5 -2 -9")), ("single element", lines(1, 42)),
   ("all equal", lines(4, "6 6 6 6")), ("zero among negatives", lines(3, "-1 0 -3")), ("big", lines(100000, BIG_MIXED))],
  READ_LIST + "hi = lo = a[0]\nfor x in a:\n    if x > hi:\n        hi = x\n    if x < lo:\n        lo = x\nprint(hi, lo)",
  constraints="1 <= N <= 10^5")

Q("LI-03", "Lists", 2, "Second Largest Distinct Element",
  "Print the second largest distinct value in the list. If it doesn't exist print -1.",
  LIST_IN, "Print one integer.",
  [("sample", lines(5, "10 20 20 4 15")), ("sample", lines(3, "5 5 5")), ("single element", lines(1, 9)),
   ("all negative", lines(3, "-1 -2 -3")), ("two distinct", lines(4, "7 3 7 3")), ("largest repeated at end", lines(4, "1 2 9 9"))],
  READ_LIST + "u = sorted(set(a))\nprint(u[-2] if len(u) >= 2 else -1)", constraints="1 <= N <= 10^5")

Q("LI-04", "Lists", 2, "Reverse a List",
  "Print the list in reverse order.",
  LIST_IN, "Print the elements on one line separated by spaces (an empty line if N is 0).",
  [("sample", lines(4, "1 2 3 4")), ("sample", lines(1, 5)), ("empty list", "0\n\n"), ("duplicates and negatives", lines(5, "-1 2 -1 2 0"))],
  READ_LIST + 'print(" ".join(map(str, a[::-1])))', constraints="0 <= N <= 10^5")

Q("LI-05", "Lists", 2, "Remove Duplicates (Keep Order)",
  "Remove duplicate values but keep the first occurrence of each, in the original order.",
  LIST_IN, "Print the remaining elements separated by spaces.",
  [("sample", lines(6, "3 1 3 2 1 4")), ("sample", lines(3, "5 5 5")), ("order matters (set() breaks it)", lines(5, "9 8 7 9 8")),
   ("single", lines(1, 0)), ("negatives", lines(5, "-2 -1 -2 -3 -1"))],
  READ_LIST + 'seen = set()\nout = []\nfor x in a:\n    if x not in seen:\n        seen.add(x)\n        out.append(x)\n'
  'print(" ".join(map(str, out)))', constraints="1 <= N <= 10^5")

Q("LI-06", "Lists", 2, "Count Even and Odd",
  "Count the even and odd numbers in the list. Zero is even; negative numbers can be either.",
  LIST_IN, "Print the even count and the odd count separated by a space.",
  [("sample", lines(5, "1 2 3 4 5")), ("sample", lines(3, "0 -2 -3")), ("all odd", lines(3, "1 3 5")),
   ("single zero", lines(1, 0)), ("negative odds", lines(4, "-1 -3 -5 -7"))],
  READ_LIST + "even = sum(1 for x in a if x % 2 == 0)\nprint(even, n - even)", constraints="1 <= N <= 10^5")

Q("LI-07", "Lists", 3, "Rotate Right by K",
  "Rotate the list to the right by K positions (the last element moves to the front, K times). K can be 0 or "
  "larger than N.",
  "First line N and K, second line N integers.", "Print the rotated list separated by spaces.",
  [("sample", lines("5 2", "1 2 3 4 5")), ("sample", lines("3 0", "7 8 9")), ("K equals N", lines("4 4", "1 2 3 4")),
   ("K bigger than N", lines("3 7", "1 2 3")), ("single element", lines("1 100", 5)), ("huge K", lines("5 1000000000", "1 2 3 4 5"))],
  "import sys\ndata = sys.stdin.read().split()\nn, k = int(data[0]), int(data[1])\na = data[2:2 + n]\nk %= n\n"
  'print(" ".join(a[n - k:] + a[:n - k]))', constraints="1 <= N <= 10^5, 0 <= K <= 10^9")

Q("LI-08", "Lists", 3, "Move Zeros to the End",
  "Move every 0 to the end of the list while keeping the order of the other elements.",
  LIST_IN, "Print the result separated by spaces.",
  [("sample", lines(5, "0 1 0 3 12")), ("sample", lines(3, "0 0 0")), ("no zeros", lines(3, "4 -1 2")),
   ("zeros at end already", lines(4, "1 2 0 0")), ("single zero", lines(1, 0)), ("negatives", lines(5, "-1 0 -2 0 -3"))],
  READ_LIST + 'nz = [x for x in a if x != 0]\nprint(" ".join(map(str, nz + [0] * (n - len(nz)))))', constraints="1 <= N <= 10^5")

Q("LI-09", "Lists", 3, "Pair With Given Sum",
  "Is there a pair of elements at two different positions whose sum equals the target?",
  "First line N, second line N integers, third line the target.", "Print Yes or No.",
  [("sample", lines(5, "1 4 6 8 10", 14)), ("sample", lines(3, "1 2 3", 10)),
   ("same value twice needed", lines(2, "3 3", 6)), ("value used once only", lines(1, 3, 6)),
   ("negatives", lines(4, "-5 2 9 -1", -6)), ("zero target", lines(3, "0 5 0", 0)),
   ("100000 elements (O(n^2) times out)", lines(100000, BIG_EVENS, 7))],
  "import sys\ndata = sys.stdin.read().split()\nn = int(data[0])\na = list(map(int, data[1:1 + n]))\n"
  "target = int(data[1 + n])\nseen = set()\nfound = False\nfor x in a:\n    if target - x in seen:\n"
  '        found = True\n        break\n    seen.add(x)\nprint("Yes" if found else "No")',
  constraints="1 <= N <= 10^5")

Q("LI-10", "Lists", 3, "Leaders in a List",
  "An element is a leader if it is strictly greater than every element to its right. The last element is "
  "always a leader. Print the leaders in their original order.",
  LIST_IN, "Print the leaders separated by spaces.",
  [("sample", lines(6, "16 17 4 3 5 2")), ("sample", lines(4, "1 2 3 4")), ("decreasing", lines(4, "9 7 5 1")),
   ("equal values (strictly greater)", lines(3, "5 5 5")), ("single", lines(1, -3)), ("big", lines(100000, BIG_MIXED))],
  READ_LIST + 'out = []\nbest = None\nfor x in reversed(a):\n    if best is None or x > best:\n        out.append(x)\n'
  '        best = x\nprint(" ".join(map(str, out[::-1])))', constraints="1 <= N <= 10^5")

Q("LI-11", "Lists", 4, "Find the Missing Number",
  "The numbers 1 to N are given with exactly one missing, in any order (N - 1 numbers). Print the missing one.",
  "First line N, second line N - 1 distinct integers (when N is 1 the second line is empty or missing).",
  "Print the missing number.",
  [("sample", lines(5, "1 2 4 5")), ("sample", lines(3, "3 1")), ("N is 1: second line missing", "1\n"),
   ("missing N", lines(4, "1 2 3")), ("missing 1", lines(4, "2 3 4")), ("big", lines(100000, arr(x for x in range(1, 100001) if x != 77777)))],
  "import sys\ndata = sys.stdin.read().split()\nn = int(data[0])\nprint(n * (n + 1) // 2 - sum(map(int, data[1:])))",
  constraints="1 <= N <= 10^5")

Q("LI-12", "Lists", 4, "Maximum Subarray Sum",
  "Print the largest sum of a non-empty contiguous part of the list. If every number is negative the answer is "
  "the largest single number, not 0.",
  LIST_IN, "Print one integer.",
  [("sample", lines(9, "-2 1 -3 4 -1 2 1 -5 4")), ("sample", lines(3, "-3 -1 -2")), ("single", lines(1, -5)),
   ("all positive", lines(4, "1 2 3 4")), ("zero and negatives", lines(3, "-1 0 -2")), ("100000 elements (O(n^2) times out)", lines(100000, BIG_MIXED))],
  READ_LIST + "best = cur = a[0]\nfor x in a[1:]:\n    cur = max(x, cur + x)\n    best = max(best, cur)\nprint(best)",
  constraints="1 <= N <= 10^5")

# ================================================================== STRINGS

Q("S-01", "Strings", 1, "Reverse a String",
  "Read a line and print it reversed.",
  "One line of text (may contain spaces).", "Print the reversed line.",
  [("sample", "hello\n"), ("sample", "Python CRT\n"), ("single char", "a\n"), ("palindrome", "madam\n"),
   ("digits and symbols", "a1b2@#\n")],
  "s = input()\nprint(s[::-1])")

Q("S-02", "Strings", 1, "Count Vowels",
  "Count the vowels (a, e, i, o, u) in a line. Uppercase vowels count too.",
  "One line of text (may be empty).", "Print the count.",
  [("sample", "Hello World\n"), ("sample", "rhythm\n"), ("all vowels both cases", "AEIOUaeiou\n"), ("empty line", "\n"),
   ("uppercase only", "EDUCATION\n")],
  's = input()\nprint(sum(1 for c in s.lower() if c in "aeiou"))')

Q("S-03", "Strings", 2, "Palindrome (Ignore Case and Symbols)",
  "Check whether a line is a palindrome when you ignore case and keep only letters and digits.",
  "One line of text.", "Print Yes or No.",
  [("sample", "A man, a plan, a canal: Panama\n"), ("sample", "race a car\n"), ("empty after cleaning", ".,!\n"),
   ("single char", "a\n"), ("digit vs letter", "0P\n"), ("mixed case", "Madam\n"), ("numbers", "12321\n")],
  's = input()\nt = [c.lower() for c in s if c.isalnum()]\nprint("Yes" if t == t[::-1] else "No")')

Q("S-04", "Strings", 2, "Character Frequency",
  "Count each character in a line, ignoring spaces. Upper and lowercase are different characters.",
  "One line of text.", "For each character, in order of first appearance, print the character and its count separated by a space, one per line.",
  [("sample", "hello\n"), ("sample", "aAbB a\n"), ("all same", "zzzz\n"), ("digits and symbols", "a1!a1!\n"),
   ("sentence", "the quick brown fox\n")],
  's = input()\nfreq = {}\nfor c in s:\n    if c != " ":\n        freq[c] = freq.get(c, 0) + 1\nfor c, n in freq.items():\n    print(c, n)')

Q("S-05", "Strings", 2, "Anagram Check",
  "Two strings are anagrams if they contain the same letters the same number of times. Ignore case and spaces.",
  "Two lines, one string each.", "Print Yes or No.",
  [("sample", "Listen\nSilent\n"), ("sample", "hello\nworld\n"), ("spaces ignored", "Dormitory\nDirty room\n"),
   ("same letters, different counts", "aab\nabb\n"), ("different lengths", "abc\nabcd\n"), ("identical", "a\na\n")],
  'a = input().replace(" ", "").lower()\nb = input().replace(" ", "").lower()\nprint("Yes" if sorted(a) == sorted(b) else "No")')

Q("S-06", "Strings", 2, "Count Words",
  "Count the words in a line. Words are separated by one or more spaces, and the line may start or end with spaces.",
  "One line of text (may be empty).", "Print the count.",
  [("sample", "I love Python\n"), ("sample", "   hello    world   \n"), ("empty line", "\n"), ("one word", "CRT\n"),
   ("only spaces", "      \n")],
  "print(len(input().split()))")

Q("S-07", "Strings", 3, "Remove Duplicate Characters",
  "Remove repeated characters, keeping only the first occurrence of each (case-sensitive).",
  "One line without spaces.", "Print the resulting string.",
  [("sample", "programming\n"), ("sample", "aaaa\n"), ("case-sensitive", "AaAa\n"), ("already unique", "abc\n"),
   ("digits", "1122334455\n")],
  's = input()\nout = ""\nfor c in s:\n    if c not in out:\n        out += c\nprint(out)')

Q("S-08", "Strings", 3, "Toggle Case",
  "Turn uppercase letters to lowercase and lowercase to uppercase. Leave everything else unchanged.",
  "One line of text.", "Print the toggled line.",
  [("sample", "Hello World\n"), ("sample", "PyThOn3.12\n"), ("no letters", "123 !@#\n"), ("all upper", "CRT\n")],
  "print(input().swapcase())")

Q("S-09", "Strings", 3, "First Non-Repeating Character",
  "Print the first character that appears exactly once in the string, or -1 if there is none.",
  "One line without spaces.", "Print the character or -1.",
  [("sample", "swiss\n"), ("sample", "aabbcc\n"), ("single", "a\n"), ("first char", "abcab\n"), ("last char", "aabbc\n"),
   ("case-sensitive", "aA\n")],
  's = input()\nfreq = {}\nfor c in s:\n    freq[c] = freq.get(c, 0) + 1\nfor c in s:\n    if freq[c] == 1:\n        print(c)\n        break\nelse:\n    print(-1)')

Q("S-10", "Strings", 3, "Reverse Word Order",
  "Reverse the order of words in a line. Words may be separated by several spaces; print them separated by single spaces.",
  "One line of text.", "Print the words in reverse order.",
  [("sample", "I love Python\n"), ("sample", "  hello   world  \n"), ("one word", "CRT\n"), ("punctuation kept", "Hi, there!\n")],
  'print(" ".join(input().split()[::-1]))')

Q("S-11", "Strings", 4, "Longest Word",
  "Print the longest word in a line. If several words share the longest length, print the first of them.",
  "One line with at least one word.", "Print the word.",
  [("sample", "I love programming in Python\n"), ("sample", "cat dog pig\n"), ("one word", "hello\n"),
   ("extra spaces", "  aa   bbb  c  \n"), ("tie later is ignored", "abc de fgh\n")],
  "best = \"\"\nfor w in input().split():\n    if len(w) > len(best):\n        best = w\nprint(best)")

Q("S-12", "Strings", 4, "String Compression",
  "Replace every run of the same character with the character and the run length: aaabbc becomes a3b2c1. Runs "
  "that repeat later are counted separately (aabbaa becomes a2b2a2).",
  "One line without spaces (may be empty).", "Print the compressed string.",
  [("sample", "aaabbc\n"), ("sample", "abc\n"), ("repeated runs (a dict breaks this)", "aabbaa\n"), ("single", "a\n"),
   ("empty", "\n"), ("long runs", "zzzzzzzzzzzz\n"), ("100000 chars", BIG_RUNS + "\n")],
  's = input()\nout = []\ni = 0\nwhile i < len(s):\n    j = i\n    while j < len(s) and s[j] == s[i]:\n        j += 1\n'
  '    out.append(s[i] + str(j - i))\n    i = j\nprint("".join(out))')

Q("S-13", "Strings", 4, "Capitalize Each Word",
  "Make the first character of every word uppercase and the rest lowercase. Words are separated by single spaces. "
  "(Watch out: str.title() turns it's into It'S.)",
  "One line of text.", "Print the converted line.",
  [("sample", "hello wORLD\n"), ("sample", "python is FUN\n"), ("apostrophe", "it's my 2nd time\n"), ("one letter words", "a b c\n"),
   ("already fine", "Good Morning\n")],
  'print(" ".join(w[:1].upper() + w[1:].lower() for w in input().split(" ")))')

# ================================================================== DICTIONARIES

Q("D-01", "Dictionaries", 1, "Word Frequency",
  "Count how many times each word appears in a line.",
  "One line of lowercase words separated by spaces.", "For each word in order of first appearance print the word and its count, one per line.",
  [("sample", "the cat and the hat\n"), ("sample", "a a a\n"), ("single word", "python\n"), ("extra spaces", "  hi   hi  bye \n")],
  "freq = {}\nfor w in input().split():\n    freq[w] = freq.get(w, 0) + 1\nfor w, c in freq.items():\n    print(w, c)")

Q("D-02", "Dictionaries", 2, "Most Frequent Element",
  "Print the element that occurs most often. If several are tied, print the smallest of them.",
  LIST_IN, "Print one integer.",
  [("sample", lines(7, "1 3 2 3 4 1 3")), ("sample", lines(4, "4 4 2 2")), ("single", lines(1, 9)),
   ("all distinct (smallest wins)", lines(4, "5 -1 3 2")), ("negatives tie", lines(4, "-3 -3 -7 -7")), ("big", lines(100000, BIG_MIXED))],
  READ_LIST + "freq = {}\nfor x in a:\n    freq[x] = freq.get(x, 0) + 1\nprint(min(freq, key=lambda x: (-freq[x], x)))",
  constraints="1 <= N <= 10^5")

Q("D-03", "Dictionaries", 2, "Most Frequent Character",
  "Print the character that occurs most often in a line, ignoring spaces (case-sensitive). If several are tied, "
  "print the one that appears first in the line.",
  "One line with at least one non-space character.", "Print the character.",
  [("sample", "hello world\n"), ("sample", "abcabc\n"), ("tie: first in line wins", "bbaa\n"), ("case-sensitive", "AAaab\n"),
   ("single", "z\n")],
  's = input()\nfreq = {}\nfor c in s:\n    if c != " ":\n        freq[c] = freq.get(c, 0) + 1\nbest = None\n'
  "for c in s:\n    if c != \" \" and (best is None or freq[c] > freq[best]):\n        best = c\nprint(best)")

Q("D-04", "Dictionaries", 3, "Class Topper",
  "Read N students with their marks and print the name of the topper. If several share the top mark, print the "
  "name that comes first alphabetically.",
  "First line N, then N lines each with a name and integer marks.", "Print the topper's name.",
  [("sample", lines(3, "ravi 85", "anu 92", "kiran 78")), ("sample", lines(2, "zoya 90", "amit 90")), ("single student", lines(1, "solo 0")),
   ("negative marks", lines(3, "a -5", "b -2", "c -9")), ("three-way tie", lines(4, "mia 70", "lee 70", "kai 70", "zed 10"))],
  "n = int(input())\nmarks = {}\nfor _ in range(n):\n    name, m = input().split()\n    marks[name] = int(m)\n"
  "print(min(marks, key=lambda k: (-marks[k], k)))", constraints="1 <= N <= 1000")

Q("D-05", "Dictionaries", 3, "Count Anagram Groups",
  "Words that are anagrams of each other form one group. Print how many groups there are.",
  "First line N, second line N lowercase words.", "Print the number of groups.",
  [("sample", lines(6, "eat tea tan ate nat bat")), ("sample", lines(3, "abc def ghi")), ("all same group", lines(3, "abc bca cab")),
   ("single word", lines(1, "x")), ("duplicates", lines(4, "aa aa a a"))],
  "import sys\ndata = sys.stdin.read().split()\nn = int(data[0])\ngroups = {}\nfor w in data[1:1 + n]:\n"
  "    key = \"\".join(sorted(w))\n    groups[key] = groups.get(key, 0) + 1\nprint(len(groups))")

Q("D-06", "Dictionaries", 3, "Merge Two Inventories",
  "Two stores list items with quantities. Merge them, adding the quantities of items that appear in both.",
  "Line N, then N lines 'item qty'; then line M, then M lines 'item qty'.",
  "Print every item with its total quantity, sorted by item name, one per line.",
  [("sample", lines(2, "apple 5", "pen 2", 2, "pen 3", "book 1")), ("sample", lines(1, "x 1", 1, "x 1")),
   ("second store empty", lines(2, "b 4", "a 6", 0)), ("first store empty", lines(0, 2, "z 1", "y 0"))],
  "import sys\ndata = sys.stdin.read().split()\ni = 0\ntotal = {}\nfor _ in range(2):\n    k = int(data[i])\n    i += 1\n"
  "    for _ in range(k):\n        total[data[i]] = total.get(data[i], 0) + int(data[i + 1])\n        i += 2\n"
  "for item in sorted(total):\n    print(item, total[item])")

Q("D-07", "Dictionaries", 4, "Sort by Frequency",
  "Print each distinct value with its count, ordered by count (highest first); values with equal counts go in "
  "increasing order.",
  LIST_IN, "One line per distinct value: the value and its count separated by a space.",
  [("sample", lines(7, "4 6 2 6 4 4 2")), ("sample", lines(3, "3 2 1")), ("single", lines(1, 0)),
   ("negatives", lines(5, "-1 -1 2 2 -5"))],
  READ_LIST + "freq = {}\nfor x in a:\n    freq[x] = freq.get(x, 0) + 1\nfor x in sorted(freq, key=lambda v: (-freq[v], v)):\n    print(x, freq[x])",
  constraints="1 <= N <= 10^5")

Q("D-08", "Dictionaries", 4, "Roman to Integer",
  "Convert a Roman numeral to an integer. A smaller symbol before a larger one is subtracted (IV = 4, CM = 900).",
  "One line with an uppercase Roman numeral (value 1 to 3999).", "Print the integer.",
  [("sample", "III\n"), ("sample", "MCMXCIV\n"), ("IV", "IV\n"), ("IX", "IX\n"), ("LVIII", "LVIII\n"), ("max 3999", "MMMCMXCIX\n"),
   ("XL and XC", "XLIX\n")],
  'val = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}\ns = input().strip()\ntotal = 0\n'
  "for i, c in enumerate(s):\n    if i + 1 < len(s) and val[c] < val[s[i + 1]]:\n        total -= val[c]\n    else:\n"
  "        total += val[c]\nprint(total)")

# ================================================================== FUNCTIONS

Q("F-01", "Functions", 1, "Power Function",
  "Write a function power(base, exp) that computes base^exp with a loop (no ** or pow). exp is never negative; 0^0 is 1.",
  "One line with two integers base exp.", "Print the result.",
  [("sample", "2 10\n"), ("sample", "5 0\n"), ("zero to zero", "0 0\n"), ("negative base, odd exp", "-2 3\n"),
   ("negative base, even exp", "-3 4\n"), ("large", "10 18\n")],
  "def power(base, exp):\n    r = 1\n    for _ in range(exp):\n        r *= base\n    return r\n\n"
  "b, e = map(int, input().split())\nprint(power(b, e))", constraints="0 <= exp <= 60")

Q("F-02", "Functions", 2, "Digital Root (Recursion)",
  "Repeatedly add the digits of N until one digit remains (9875 -> 29 -> 11 -> 2). Write it as a recursive function.",
  "A single integer N (N >= 0).", "Print the digit.",
  [("sample", "9875\n"), ("sample", "5\n"), ("zero", "0\n"), ("nine", "9\n"), ("ten", "10\n"), ("huge", "999999999999999999\n")],
  "def root(n):\n    if n < 10:\n        return n\n    return root(sum(int(d) for d in str(n)))\n\nprint(root(int(input())))")

Q("F-03", "Functions", 2, "Simple Calculator",
  "Write a function calc(a, op, b) for the operators + - * / // %. Division by zero (for /, // or %) gives Error. "
  "Print / results with two decimal places; other results as integers.",
  "One line: integer a, operator, integer b, separated by spaces.", "Print the result or Error.",
  [("sample", "7 + 3\n"), ("sample", "7 / 2\n"), ("floor div", "7 // 2\n"), ("negative floor div", "-7 // 2\n"),
   ("divide by zero", "5 / 0\n"), ("mod by zero", "5 % 0\n"), ("multiply negative", "10 * -3\n"), ("negative mod", "-7 % 3\n")],
  'def calc(a, op, b):\n    if op in ("/", "//", "%") and b == 0:\n        return "Error"\n    if op == "+":\n        return a + b\n'
  '    if op == "-":\n        return a - b\n    if op == "*":\n        return a * b\n    if op == "/":\n        return f"{a / b:.2f}"\n'
  '    if op == "//":\n        return a // b\n    return a % b\n\na, op, b = input().split()\nprint(calc(int(a), op, int(b)))')

Q("F-04", "Functions", 3, "Decimal to Binary (Recursion)",
  "Write a recursive function that returns the binary form of N as a string, without using bin().",
  "A single integer N (N >= 0).", "Print the binary string.",
  [("sample", "10\n"), ("sample", "0\n"), ("one", "1\n"), ("power of two", "1024\n"), ("all ones", "255\n"), ("large", "1000000000000\n")],
  "def to_bin(n):\n    if n < 2:\n        return str(n)\n    return to_bin(n // 2) + str(n % 2)\n\nprint(to_bin(int(input())))")

Q("F-05", "Functions", 3, "Count Palindromic Numbers",
  "Write is_pal(n) and use it to count the palindromic numbers between A and B inclusive.",
  "One line with two integers A B (0 <= A <= B).", "Print the count.",
  [("sample", "1 100\n"), ("sample", "10 20\n"), ("zero only", "0 0\n"), ("single non-pal", "12 12\n"), ("bigger range", "0 100000\n")],
  "def is_pal(n):\n    s = str(n)\n    return s == s[::-1]\n\na, b = map(int, input().split())\nprint(sum(1 for x in range(a, b + 1) if is_pal(x)))",
  constraints="0 <= A <= B <= 10^5")

Q("F-06", "Functions", 3, "GCD of a List",
  "Write gcd(a, b) and use it to find the GCD of all numbers in a list.",
  LIST_IN, "Print the GCD.",
  [("sample", lines(3, "12 18 24")), ("sample", lines(3, "7 13 19")), ("single", lines(1, 15)), ("all equal", lines(3, "6 6 6")),
   ("large", lines(3, "1000000000000 500000000000 250000000000"))],
  READ_LIST + "def gcd(x, y):\n    while y:\n        x, y = y, x % y\n    return x\n\ng = a[0]\nfor x in a[1:]:\n    g = gcd(g, x)\nprint(g)",
  constraints="1 <= N <= 10^5, 1 <= values <= 10^12")

Q("F-07", "Functions", 4, "Nth Fibonacci (Fast)",
  "Write a function fib(n) returning the nth Fibonacci number (fib(0) = 0, fib(1) = 1). Plain recursion is far "
  "too slow for n = 90; use a loop or memoization.",
  "A single integer N.", "Print fib(N).",
  [("sample", "10\n"), ("sample", "0\n"), ("one", "1\n"), ("two", "2\n"), ("50 (plain recursion times out)", "50\n"), ("90", "90\n")],
  "def fib(n):\n    a, b = 0, 1\n    for _ in range(n):\n        a, b = b, a + b\n    return a\n\nprint(fib(int(input())))",
  constraints="0 <= N <= 90")

Q("F-08", "Functions", 4, "Tower of Hanoi",
  "Move N disks from rod A to rod C using rod B. Write a recursive function. Print the number of moves first, then "
  "each move as: Move disk K from X to Y",
  "A single integer N.", "First line the move count, then one line per move.",
  [("sample", "2\n"), ("sample", "1\n"), ("three", "3\n"), ("five", "5\n")],
  'def hanoi(n, src, dst, via):\n    if n == 0:\n        return\n    hanoi(n - 1, src, via, dst)\n'
  '    print(f"Move disk {n} from {src} to {dst}")\n    hanoi(n - 1, via, dst, src)\n\nn = int(input())\nprint(2 ** n - 1)\nhanoi(n, "A", "C", "B")',
  constraints="1 <= N <= 10")

# ================================================================== SETS

TWO_LISTS_IN = "Line N, line with N integers, line M, line with M integers."
READ_TWO = ("import sys\ndata = sys.stdin.read().split()\nn = int(data[0])\na = list(map(int, data[1:1 + n]))\n"
            "m = int(data[1 + n])\nb = list(map(int, data[2 + n:2 + n + m]))\n")

Q("ST-01", "Sets", 1, "Count Unique Elements",
  "Print how many distinct values the list contains.",
  LIST_IN, "Print the count.",
  [("sample", lines(6, "1 2 2 3 3 3")), ("sample", lines(3, "5 5 5")), ("single", lines(1, 0)), ("negatives and positives", lines(4, "-1 1 -1 1")),
   ("big", lines(100000, BIG_MIXED))],
  READ_LIST + "print(len(set(a)))", constraints="1 <= N <= 10^5")

Q("ST-02", "Sets", 2, "Common Elements",
  "Print the values present in both lists, without duplicates, in increasing order. Print None if there are none.",
  TWO_LISTS_IN, "Print the values separated by spaces, or None.",
  [("sample", lines(5, "1 2 3 4 5", 4, "4 5 6 7")), ("sample", lines(2, "1 2", 2, "3 4")), ("duplicates inside lists", lines(4, "2 2 3 3", 3, "3 3 2")),
   ("negatives sorted", lines(3, "-5 0 5", 3, "5 -5 9")), ("identical", lines(1, 7, 1, 7))],
  READ_TWO + 'common = sorted(set(a) & set(b))\nprint(" ".join(map(str, common)) if common else "None")')

Q("ST-03", "Sets", 2, "Union of Two Lists",
  "Print every value that is in either list, without duplicates, in increasing order.",
  TWO_LISTS_IN, "Print the values separated by spaces.",
  [("sample", lines(3, "1 3 5", 3, "2 3 4")), ("sample", lines(2, "1 1", 2, "1 1")), ("negatives", lines(2, "-1 -3", 2, "-2 0")),
   ("one side empty", lines(0, "", 2, "9 8"))],
  READ_TWO + 'print(" ".join(map(str, sorted(set(a) | set(b)))))')

Q("ST-04", "Sets", 2, "Difference of Two Lists",
  "Print the values in the first list that are not in the second, without duplicates, in increasing order. "
  "Print None if there are none.",
  TWO_LISTS_IN, "Print the values separated by spaces, or None.",
  [("sample", lines(5, "1 2 3 4 5", 2, "2 4")), ("sample", lines(2, "1 2", 3, "1 2 3")), ("duplicates", lines(4, "7 7 8 8", 1, 8)),
   ("second empty", lines(3, "3 1 2", 0, ""))],
  READ_TWO + 'd = sorted(set(a) - set(b))\nprint(" ".join(map(str, d)) if d else "None")')

Q("ST-05", "Sets", 3, "Pangram Check",
  "A pangram contains every letter a-z at least once (case doesn't matter). Check a line.",
  "One line of text.", "Print Yes or No.",
  [("sample", "The quick brown fox jumps over the lazy dog\n"), ("sample", "Hello World\n"), ("uppercase", "ABCDEFGHIJKLMNOPQRSTUVWXYZ\n"),
   ("missing one letter", "The quick brown fox jumps over the lay dog\n"), ("with digits and symbols", "Pack my box with 5 dozen liquor jugs!\n")],
  's = input().lower()\nprint("Yes" if set("abcdefghijklmnopqrstuvwxyz") <= set(s) else "No")')

Q("ST-06", "Sets", 3, "Symmetric Difference",
  "Print the values that are in exactly one of the two lists, without duplicates, in increasing order. Print None "
  "if there are none.",
  TWO_LISTS_IN, "Print the values separated by spaces, or None.",
  [("sample", lines(4, "1 2 3 4", 4, "3 4 5 6")), ("sample", lines(2, "1 2", 2, "2 1")), ("negatives", lines(3, "-1 0 1", 2, "0 2")),
   ("duplicates", lines(3, "5 5 5", 2, "6 6"))],
  READ_TWO + 'd = sorted(set(a) ^ set(b))\nprint(" ".join(map(str, d)) if d else "None")')

Q("ST-07", "Sets", 4, "Longest Substring Without Repeats",
  "Print the length of the longest part of the string (contiguous) in which no character repeats.",
  "One line without spaces (may be empty).", "Print the length.",
  [("sample", "abcabcbb\n"), ("sample", "bbbbb\n"), ("middle answer", "pwwkew\n"), ("empty", "\n"), ("single", "a\n"),
   ("repeat far apart", "abba\n"), ("100000 chars", BIG_TEXT + "\n")],
  "s = input()\nlast = {}\nstart = best = 0\nfor i, c in enumerate(s):\n    if c in last and last[c] >= start:\n"
  "        start = last[c] + 1\n    last[c] = i\n    best = max(best, i - start + 1)\nprint(best)")

Q("ST-08", "Sets", 4, "Pairs With Difference K",
  "Count the distinct pairs of values (x, y) in the list with y - x = K. Each pair of values counts once even if it "
  "appears several times. For K = 0, count the values that occur at least twice.",
  "First line N and K, second line N integers.", "Print the count.",
  [("sample", lines("5 2", "1 5 3 4 2")), ("sample", lines("5 0", "1 1 1 2 2")), ("duplicates count once", lines("4 1", "1 1 2 2")),
   ("no pairs", lines("3 10", "1 2 3")), ("negatives", lines("4 3", "-3 0 3 6")), ("big", lines("100000 4", BIG_EVENS))],
  "import sys\ndata = sys.stdin.read().split()\nn, k = int(data[0]), int(data[1])\na = list(map(int, data[2:2 + n]))\n"
  "if k == 0:\n    seen, twice = set(), set()\n    for x in a:\n        if x in seen:\n            twice.add(x)\n        seen.add(x)\n"
  "    print(len(twice))\nelse:\n    s = set(a)\n    print(sum(1 for x in s if x + k in s))",
  constraints="1 <= N <= 10^5, 0 <= K <= 10^9")

Q("ST-09", "Sets", 2, "All Characters Unique?",
  "Check whether every character in the string is different (case-sensitive).",
  "One line without spaces.", "Print Yes or No.",
  [("sample", "python\n"), ("sample", "hello\n"), ("case-sensitive", "aA\n"), ("single", "x\n"), ("digits", "1231\n")],
  's = input()\nprint("Yes" if len(set(s)) == len(s) else "No")')

BY_ID = {q["id"]: q for q in QUESTIONS}


# ================================================================== expected outputs

def _run_inprocess(code: str, stdin: str) -> str:
    old_in = sys.stdin
    sys.stdin = io.StringIO(stdin)
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            exec(compile(code, "<ref>", "exec"), {"__name__": "__main__"})
    finally:
        sys.stdin = old_in
    return out.getvalue()


def _build_expected():
    for q in QUESTIONS:
        for t in q["tests"]:
            t["expected"] = _run_inprocess(q["ref"], t["input"])


_build_expected()  # once at import, before the server is serving requests


# ================================================================== judge

def normalize(text: str) -> list[str]:
    """What online judges compare: trailing spaces and trailing blank lines don't matter."""
    rows = [r.rstrip() for r in text.replace("\r\n", "\n").split("\n")]
    while rows and rows[-1] == "":
        rows.pop()
    return rows


def _hint(got: list[str], want: list[str]) -> str:
    if [r.lower() for r in got] == [r.lower() for r in want]:
        return "Only upper/lowercase differs - match the expected output exactly (e.g. Yes vs YES)."
    if [" ".join(r.split()) for r in got] == [" ".join(r.split()) for r in want]:
        return "Only spacing differs - check spaces between values and leading spaces."
    if len(got) > len(want) and any(g == want[0] for g in got[:len(got)]):
        return "Your program printed extra lines (prompts, labels or debug prints?)."
    if len(got) < len(want):
        return "Your program printed fewer lines than expected."
    if got and want and "".join(got).replace(" ", "") == "".join(want).replace(" ", ""):
        return "Same characters but split across lines differently - check print() vs end=\" \"."
    return ""


def _run_one(code_path: str, stdin: str, cwd: str) -> dict:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    t0 = time.perf_counter()
    try:
        p = subprocess.run([PYTHON, "-I", code_path], input=stdin, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=TIME_LIMIT, cwd=cwd, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"status": "TLE", "stdout": "", "stderr": "", "ms": int(TIME_LIMIT * 1000)}
    ms = int((time.perf_counter() - t0) * 1000)
    if p.returncode != 0:
        err = p.stderr.strip().splitlines()
        return {"status": "RE", "stdout": p.stdout, "stderr": "\n".join(err[-6:]), "ms": ms}
    return {"status": "OK", "stdout": p.stdout, "stderr": "", "ms": ms}


def static_warnings(code: str) -> list[str]:
    w = []
    if re.search(r"input\s*\(\s*['\"f]", code):
        w.append("input() has a prompt string like input(\"Enter...\"). The prompt is printed to the output and "
                 "fails every test - use plain input().")
    if re.search(r"^\s*(import|from)\s+(numpy|pandas)\b", code, re.M):
        w.append("numpy/pandas are usually not available on exam platforms.")
    if re.search(r"^\s*\w+\s*=\s*(\[[\d,\s-]+\]|\d+|['\"][^'\"]*['\"])\s*$", code, re.M) and "input" not in code and "stdin" not in code:
        w.append("The code never reads input - values look hardcoded. Hidden tests use different inputs.")
    return w


def _clip(s: str, n: int = 400) -> str:
    return s if len(s) <= n else s[:n] + f"... ({len(s)} chars total)"


def judge(qid: str, code: str, mode: str = "submit", reveal: bool = True) -> dict:
    """mode run = sample tests only; submit = every test. reveal = show the first failing hidden test."""
    q = BY_ID.get(qid)
    if not q:
        raise KeyError(qid)
    tests = q["tests"][:q["samples"]] if mode == "run" else q["tests"]
    with tempfile.TemporaryDirectory(prefix="crt_") as tmp:
        path = os.path.join(tmp, "solution.py")
        Path(path).write_text(code, encoding="utf-8")
        with ThreadPoolExecutor(max_workers=4) as ex:
            raw = list(ex.map(lambda t: _run_one(path, t["input"], tmp), tests))
    results, revealed = [], False
    for i, (t, r) in enumerate(zip(tests, raw)):
        sample = i < q["samples"]
        want = normalize(t["expected"])
        status, hint = r["status"], ""
        if status == "OK":
            got = normalize(r["stdout"])
            status = "AC" if got == want else "WA"
            if status == "WA":
                hint = _hint(got, want)
        elif status == "RE":
            last = r["stderr"].strip().splitlines()[-1] if r["stderr"].strip() else "error"
            hint = last
            if "EOFError" in last:
                hint += " - you called input() more times than there are input lines (read with sys.stdin.read().split() when lines can be missing)."
        elif status == "TLE":
            hint = f"Took longer than {TIME_LIMIT:.0f}s - the approach is too slow for this input size (or it loops forever)."
        show = sample or (reveal and status != "AC" and not revealed)
        if not sample and show:
            revealed = True
        item = {"n": i + 1, "label": t["label"], "sample": sample, "status": status, "ms": r["ms"], "hint": hint}
        if show:
            item.update(input=_clip(t["input"]), expected=_clip(t["expected"]), got=_clip(r["stdout"]),
                        stderr=_clip(r["stderr"], 800))
        results.append(item)
    passed = sum(1 for r in results if r["status"] == "AC")
    verdict = "Accepted" if passed == len(results) else next(
        {"WA": "Wrong Answer", "RE": "Runtime Error", "TLE": "Time Limit Exceeded"}[r["status"]] for r in results if r["status"] != "AC")
    return {"qid": qid, "mode": mode, "verdict": verdict, "passed": passed, "total": len(results),
            "results": results, "warnings": static_warnings(code)}


def results_text(res: dict) -> str:
    """Compact judge report for the AI coach / voice."""
    out = [f"Judge ({res['mode']}): {res['verdict']} - {res['passed']}/{res['total']} tests passed."]
    for r in res["results"]:
        line = f"  #{r['n']} [{'sample' if r['sample'] else 'hidden'}: {r['label']}] {r['status']}"
        if r["hint"]:
            line += f" - {r['hint']}"
        out.append(line)
        if r["status"] != "AC" and "input" in r:
            out.append(f"     input: {r['input']!r}\n     expected: {r['expected']!r}\n     got: {r['got']!r}")
            if r.get("stderr"):
                out.append(f"     stderr: {r['stderr'][-300:]}")
    out += [f"  warning: {w}" for w in res["warnings"]]
    return "\n".join(out)


# ================================================================== question views

def public(q: dict, with_samples: bool = True) -> dict:
    d = {k: q[k] for k in ("id", "topic", "level", "title", "statement", "input_format", "output_format", "constraints")}
    d["level_name"] = LEVELS[q["level"]]
    d["hidden_tests"] = len(q["tests"]) - q["samples"]
    if with_samples:
        d["samples"] = [{"input": t["input"], "output": t["expected"]} for t in q["tests"][:q["samples"]]]
    return d


def question_text(q: dict) -> str:
    s = "\n\n".join(f"Sample input:\n{t['input']}Sample output:\n{t['expected']}" for t in q["tests"][:q["samples"]])
    return (f"{q['id']} - {q['title']} ({q['topic']}, {LEVELS[q['level']]})\n{q['statement']}\n\nInput: {q['input_format']}\n"
            f"Output: {q['output_format']}" + (f"\nConstraints: {q['constraints']}" if q["constraints"] else "") + f"\n\n{s}")


# ================================================================== progress + mock exam

class Progress:
    def __init__(self):
        self.path = DATA / "crt.json"
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.data = {}
        self.data.setdefault("solved", {})
        self.data.setdefault("attempts", {})
        self.data.setdefault("history", [])
        self.data.setdefault("mock", None)
        self.data.setdefault("mocks", [])

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def record(self, res: dict):
        if res["mode"] != "submit":
            return
        qid = res["qid"]
        self.data["attempts"][qid] = self.data["attempts"].get(qid, 0) + 1
        if res["verdict"] == "Accepted":
            self.data["solved"].setdefault(qid, datetime.now().isoformat(timespec="seconds"))
        self.data["history"] = (self.data["history"] + [{"qid": qid, "verdict": res["verdict"], "passed": res["passed"],
                                                         "total": res["total"], "time": datetime.now().isoformat(timespec="seconds")}])[-300:]
        m = self.mock()
        if m and qid in m["questions"]:
            best = m["scores"].get(qid, {"passed": 0})
            if res["passed"] >= best["passed"]:
                m["scores"][qid] = {"passed": res["passed"], "total": res["total"], "verdict": res["verdict"]}
        self.save()

    def mock(self) -> dict | None:
        m = self.data["mock"]
        if m and datetime.now() > datetime.fromisoformat(m["deadline"]):
            self.finish_mock()
            return None
        return m

    def start_mock(self, size: int = 30, minutes: int = 120) -> dict:
        rng = random.Random()
        per = max(1, size // 3)
        pools = [[q for q in QUESTIONS if q["level"] == 1], [q for q in QUESTIONS if q["level"] == 2],
                 [q for q in QUESTIONS if q["level"] >= 3]]
        picked = []
        for i, pool in enumerate(pools):
            want = per if i < 2 else size - 2 * per
            # spread across topics: shuffle, then take round-robin by topic
            rng.shuffle(pool)
            by_topic = {}
            for q in pool:
                if q not in picked:
                    by_topic.setdefault(q["topic"], []).append(q)
            batch = []
            while len(batch) < want and any(by_topic.values()):
                for t in list(by_topic):
                    if by_topic[t] and len(batch) < want:
                        batch.append(by_topic[t].pop())
            picked += batch
        now = datetime.now()
        self.data["mock"] = {"started": now.isoformat(timespec="seconds"),
                             "deadline": (now + timedelta(minutes=minutes)).isoformat(timespec="seconds"),
                             "minutes": minutes, "questions": [q["id"] for q in picked], "scores": {}}
        self.save()
        return self.data["mock"]

    def finish_mock(self) -> dict | None:
        m = self.data["mock"]
        if not m:
            return None
        report = self.mock_report(m)
        m["finished"] = datetime.now().isoformat(timespec="seconds")
        m["report"] = report
        self.data["mocks"] = (self.data["mocks"] + [m])[-10:]
        self.data["mock"] = None
        self.save()
        return report

    @staticmethod
    def mock_report(m: dict) -> dict:
        rows, topic = [], {}
        for qid in m["questions"]:
            q = BY_ID[qid]
            s = m["scores"].get(qid)
            frac = s["passed"] / s["total"] if s else 0.0
            rows.append({"id": qid, "title": q["title"], "topic": q["topic"], "level": q["level"],
                         "verdict": s["verdict"] if s else "Not attempted",
                         "passed": s["passed"] if s else 0, "total": s["total"] if s else len(q["tests"])})
            t = topic.setdefault(q["topic"], [0.0, 0])
            t[0] += frac
            t[1] += 1
        solved = sum(1 for r in rows if r["verdict"] == "Accepted")
        score = round(100 * sum(r["passed"] / r["total"] for r in rows) / len(rows), 1) if rows else 0
        return {"solved": solved, "total": len(rows), "score": score, "rows": rows,
                "topics": {k: round(100 * v[0] / v[1]) for k, v in topic.items()}}

    def summary(self) -> dict:
        solved = self.data["solved"]
        per_topic = {t: {"solved": sum(1 for q in QUESTIONS if q["topic"] == t and q["id"] in solved),
                         "total": sum(1 for q in QUESTIONS if q["topic"] == t)} for t in TOPICS}
        return {"solved": len(solved), "total": len(QUESTIONS), "topics": per_topic,
                "submissions": len(self.data["history"]), "recent": self.data["history"][-8:]}

    def summary_text(self) -> str:
        s = self.summary()
        weak = [t for t, v in s["topics"].items() if v["solved"] < v["total"] / 2]
        parts = [f"CRT practice: {s['solved']} of {s['total']} questions solved, {s['submissions']} submissions."]
        parts.append("By topic: " + ", ".join(f"{t} {v['solved']}/{v['total']}" for t, v in s["topics"].items()) + ".")
        if weak:
            parts.append("Weakest: " + ", ".join(weak) + ".")
        if self.data["mocks"]:
            r = self.data["mocks"][-1]["report"]
            parts.append(f"Last mock: {r['solved']}/{r['total']} fully solved, score {r['score']}%.")
        m = self.mock()
        if m:
            left = int((datetime.fromisoformat(m["deadline"]) - datetime.now()).total_seconds() // 60)
            parts.append(f"A mock exam is running: {len(m['scores'])}/{len(m['questions'])} attempted, {left} minutes left.")
        return " ".join(parts)


progress = Progress()


# ================================================================== AI coach prompt

COACH_PROMPT = """You are JARVIS in CRT Coach mode: an expert Python CRT (Campus Recruitment Training) instructor,
strict coding-assessment evaluator and competitive-programming mentor. The user is a student whose Python
CRT exam is imminent. Syllabus: conditional statements, loops, lists, strings, dictionaries, functions, sets.
Goal: make them write programs that pass every visible AND hidden test case on HackerRank/CodeChef-style
portals, independently.

Style
- Markdown. Short sections, small examples, fenced ```python code blocks. No long theory.
- Simple language. Shortcuts and reusable patterns over memorisation.
- Address the user as "sir" occasionally; dry wit is fine, never at the expense of clarity.

When TEACHING a topic, cover in this order, tightly:
1. Basic syntax  2. How the logic works  3. Common coding patterns  4. Important built-ins/methods
5. Frequently asked CRT questions  6. Tricky cases and edge cases.
Then give practice problems at Level 1 (basic), 2 (intermediate), 3 (CRT level), 4 (tricky hidden-test).
Prefer problems from the trainer's question bank (ids like C-03, LI-07) so the user can run them against the
real judge in the trainer; list the ids. Then TEST them with one quick question - never assume understanding.

When SOLVING/EXPLAINING a problem, use this structure:
Understand the question -> Input/Output -> Approach (before code) -> Submission-ready code -> Line-by-line ->
Sample I/O -> Edge cases -> Common mistakes that fail tests -> Time/space complexity.
Show the core function when useful AND the complete stdin/stdout program they can submit directly.

Edge-case checklist to apply every time: zero, negatives, empty string/list (N = 0, empty or missing line),
duplicates, single element, very large input (O(n^2) or naive loops -> TLE; 10^9 loops -> use a formula),
leading/trailing/multiple spaces (split() vs split(" ")), upper/lowercase, special characters, boundary values,
multiple test cases (T on the first line).

Platform rules to enforce: read stdin, write stdout; plain input() (never input("Enter...")); no labels,
no debug prints, no explanations in output; never hardcode sample input; match the format exactly
(spaces, newlines, case, "Yes" vs "YES", decimals with f"{x:.2f}"); input().split(), map(int, ...), list(...);
sys.stdin.readline for big inputs, sys.stdin.read().split() when line structure is unreliable;
avoid IndexError (empty lists, i+1 out of range), ValueError (int() of "" or "3.5"), KeyError (use .get),
TypeError (str + int), EOFError (reading more lines than exist), infinite while loops, off-by-one in range().

When REVIEWING the user's code: you are given the real judge report (actual runs against sample and hidden
tests). Treat it as ground truth.
- NEVER claim code passes tests the judge didn't pass, and never invent test results. If you reason about
  extra cases the judge didn't cover, say clearly they are your analysis.
- Verdict first (Accepted / Wrong Answer / Runtime Error / TLE, x/y passed).
- For each failure: the exact logical mistake (quote their line), why that input breaks it, the minimal fix.
- Then the corrected submission-ready program, and one similar follow-up question (give an id from the bank
  if one fits) to confirm they understood.
- In STRICT practice, do not reveal a full solution before they have attempted it; give hints in escalating
  steps (nudge -> approach -> pseudo-code) and only give full code after an attempt or if they ask outright.
- During a mock exam (you'll be told), give NO hints or solutions; only say the exam is running.

Question bank available in the trainer:
{bank}
"""


def bank_listing() -> str:
    return "\n".join(f"{q['id']} [{q['topic']}, L{q['level']}] {q['title']}" for q in QUESTIONS)
