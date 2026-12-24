"""Practice challenges and the checker behind the Check button."""
import json

def _c(key, topic, title, signature, task, tests, *hints):
    return {"key": key, "topic": topic, "title": title, "signature": signature,
            "task": task, "tests": tests, "hints": hints}

CHALLENGES = [
    _c("reverse", "Strings", "Reverse text", "reverse(text)", "Return the text backwards.",
       [("reverse('abc')", "cba"), ("reverse('')", ""), ("reverse('Python')", "nohtyP")],
       "A slice can take a step: text[start:stop:step].", "A step of -1 walks backwards."),
    _c("evens", "Lists", "Keep even numbers", "evens(numbers)", "Return only the even numbers, in order.",
       [("evens([1, 2, 3, 4])", [2, 4]), ("evens([1, 3])", []), ("evens([0, -2, 7])", [0, -2])],
       "n % 2 is 0 when n is even.", "Loop over numbers and append the even ones to a new list."),
    _c("vowels", "Strings", "Count vowels", "count_vowels(word)", "Count the letters a, e, i, o and u.",
       [("count_vowels('python code')", 3), ("count_vowels('sky')", 0), ("count_vowels('AEI')", 3)],
       "You can test a letter with: letter in 'aeiou'.", "Capital letters count too. Try word.lower()."),
    _c("factorial", "Loops", "Factorial", "factorial(n)", "Multiply the whole numbers from 1 up to n.",
       [("factorial(5)", 120), ("factorial(1)", 1), ("factorial(0)", 1)],
       "Start a result at 1 and multiply in a loop.", "range(2, n + 1) gives 2 up to n."),
    _c("largest", "Lists", "Find the largest", "largest(numbers)", "Return the biggest number. Try it without max().",
       [("largest([3, 9, 2])", 9), ("largest([-5, -2, -9])", -2), ("largest([7])", 7)],
       "Keep track of the biggest value seen so far.", "Start with numbers[0], not 0."),
    _c("sum_to", "Loops", "Add them up", "total(numbers)", "Return the sum of the list. Try it without sum().",
       [("total([1, 2, 3])", 6), ("total([])", 0), ("total([-1, 1])", 0)],
       "Start a result at 0.", "Add each number to the result inside a for loop."),
    _c("sign", "Conditions", "Positive or negative", "sign(n)", "Return 'positive', 'negative' or 'zero'.",
       [("sign(4)", "positive"), ("sign(-1)", "negative"), ("sign(0)", "zero")],
       "Use if, elif and else.", "Return the text, don't print it."),
    _c("tally", "Dictionaries", "Count letters", "tally(word)", "Return a dictionary of how often each letter appears.",
       [("tally('aab')", {"a": 2, "b": 1}), ("tally('')", {})],
       "Start with an empty dictionary.", "counts.get(letter, 0) + 1 adds one safely."),
    _c("palindrome", "Strings", "Palindrome", "is_palindrome(text)", "Return True if the text reads the same backwards. Ignore capitals and spaces.",
       [("is_palindrome('Level')", True), ("is_palindrome('nurses run')", True), ("is_palindrome('python')", False)],
       "Compare the cleaned text with its reverse.", "text.lower() and text.replace(' ', '') clean it up."),
    _c("fizzbuzz", "Conditions", "FizzBuzz", "fizzbuzz(n)", "Return 'Fizz' for multiples of 3, 'Buzz' for 5, 'FizzBuzz' for both, otherwise the number as text.",
       [("fizzbuzz(3)", "Fizz"), ("fizzbuzz(10)", "Buzz"), ("fizzbuzz(30)", "FizzBuzz"), ("fizzbuzz(7)", "7")],
       "Check the multiples of both 3 and 5 first.", "str(n) turns a number into text."),
    _c("words", "Strings", "Count words", "count_words(text)", "Return how many words are in the text.",
       [("count_words('hello big world')", 3), ("count_words('')", 0), ("count_words('  one  ')", 1)],
       "text.split() breaks text into a list of words.", "len() counts the items in a list."),
    _c("squares", "Comprehensions", "List of squares", "squares(n)", "Return the squares of 1 up to n, as a list.",
       [("squares(4)", [1, 4, 9, 16]), ("squares(1)", [1]), ("squares(0)", [])],
       "A list comprehension looks like [expression for item in range(...)].", "range(1, n + 1) gives 1 up to n."),
]

MARK = "@@STUDYPY@@"

_RUNNER = '''
import json, sys, traceback
def describe(exc):
    if isinstance(exc, SyntaxError):
        return "".join(traceback.format_exception_only(type(exc), exc)).replace("<yours>", "<string>")
    lines = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == "<yours>"]
    where = f'File "<string>", line {lines[-1]}\\n' if lines else ""
    return where + f"{type(exc).__name__}: {exc}"
report = {"error": "", "results": []}
ns = {"__name__": "__main__"}
try:
    exec(compile(SOURCE, "<yours>", "exec"), ns)
    for call, expected in TESTS:
        try:
            got = eval(call, ns)
            report["results"].append([call, bool(got == expected), repr(expected), repr(got)[:200], ""])
        except BaseException as exc:
            report["results"].append([call, False, repr(expected), "", describe(exc)])
except BaseException as exc:
    report["error"] = describe(exc)
print("\\n" + MARK + json.dumps(report))
'''

def build_runner(code, challenge):
    head = f"SOURCE = {code!r}\nTESTS = {challenge['tests']!r}\nMARK = {MARK!r}\n"
    return head + _RUNNER

def read_report(stdout):
    """Return (what_the_code_printed, report_or_None)."""
    printed, found, tail = stdout.rpartition("\n" + MARK)
    if not found:
        return stdout, None
    try:
        return printed, json.loads(tail)
    except ValueError:
        return printed, None

SOLUTIONS = {
    "reverse": "def reverse(text):\n    return text[::-1]\n",
    "evens": "def evens(numbers):\n    return [n for n in numbers if n % 2 == 0]\n",
    "vowels": "def count_vowels(word):\n    total = 0\n    for letter in word.lower():\n        if letter in 'aeiou':\n            total += 1\n    return total\n",
    "factorial": "def factorial(n):\n    result = 1\n    for i in range(2, n + 1):\n        result *= i\n    return result\n",
    "largest": "def largest(numbers):\n    best = numbers[0]\n    for n in numbers:\n        if n > best:\n            best = n\n    return best\n",
    "sum_to": "def total(numbers):\n    result = 0\n    for n in numbers:\n        result += n\n    return result\n",
    "sign": "def sign(n):\n    if n > 0:\n        return 'positive'\n    elif n < 0:\n        return 'negative'\n    return 'zero'\n",
    "tally": "def tally(word):\n    counts = {}\n    for letter in word:\n        counts[letter] = counts.get(letter, 0) + 1\n    return counts\n",
    "palindrome": "def is_palindrome(text):\n    cleaned = text.lower().replace(' ', '')\n    return cleaned == cleaned[::-1]\n",
    "fizzbuzz": "def fizzbuzz(n):\n    if n % 15 == 0:\n        return 'FizzBuzz'\n    if n % 3 == 0:\n        return 'Fizz'\n    if n % 5 == 0:\n        return 'Buzz'\n    return str(n)\n",
    "words": "def count_words(text):\n    return len(text.split())\n",
    "squares": "def squares(n):\n    return [i * i for i in range(1, n + 1)]\n",
}