"""Plain-language explanations for common Python errors (offline and instant)."""
import re

HINTS = {
    "SyntaxError": ("Python couldn't read this line.", "Check the spot marked ^ for an extra symbol, or a missing colon, quote or bracket."),
    "IndentationError": ("The spacing at the start of a line is wrong.", "Indent lines inside if, for, def and class by 4 spaces."),
    "TabError": ("Tabs and spaces are mixed.", "Use 4 spaces for every indent level."),
    "NameError": ("You used a name Python doesn't know yet.", "Check the spelling, define it before using it, and put quotes around text."),
    "UnboundLocalError": ("A function used a variable before giving it a value.", "Assign it first, or pass it in as a parameter."),
    "TypeError": ("A value has the wrong type for this operation, or a call has the wrong arguments.", "Check the types. For example, use str(age) before joining a number to text."),
    "ValueError": ("The type is right but the value isn't usable.", "Check the value first. int('abc') fails this way."),
    "IndexError": ("You asked for a position that doesn't exist.", "Positions start at 0, so the last one is len(items) - 1."),
    "KeyError": ("That key isn't in the dictionary.", "Check the spelling, or use my_dict.get(key)."),
    "AttributeError": ("This value doesn't have that method or attribute.", "Check the spelling and what type the value really is."),
    "ZeroDivisionError": ("You divided by zero.", "Check the divisor is not 0 before dividing."),
    "ModuleNotFoundError": ("Python can't find that module.", "Check the spelling, or install it with pip."),
    "ImportError": ("That name couldn't be imported from the module.", "Check the spelling of what you're importing."),
    "FileNotFoundError": ("The file wasn't found.", "Code here runs in an empty temporary folder, so use a full path or create the file first."),
    "RecursionError": ("A function kept calling itself.", "Add a base case that stops the recursion."),
    "EOFError": ("input() got nothing to read.", "The Playground can't take typed input yet. Set the value in your code instead."),
}


def explain(stderr, timed_out=False):
    """Return (explanation_text, line_number_or_None)."""
    if timed_out:
        return ("Your code ran too long and was stopped.\n"
                "Try: check that every while loop can end."), None
    lines = [ln for ln in stderr.strip().splitlines() if ln.strip()]
    last = lines[-1] if lines else ""
    found = re.match(r"([\w.]+)(?::\s*(.*))?$", last)
    name = found.group(1) if found else ""
    numbers = re.findall(r'File "<string>", line (\d+)', stderr)
    line = int(numbers[-1]) if numbers else None
    what, tip = HINTS.get(name, ("Python stopped with an error.",
                                 "Read the last line of the message, or use Ask the bot."))
    if name == "SyntaxError":
        message = found.group(2) or ""
        if ";;" in stderr:
            tip = "Remove the extra ;. Python lines don't need a semicolon at the end."
        elif "never closed" in message:
            tip = "Add the matching closing bracket."
        elif "expected ':'" in message:
            tip = "Add a colon at the end of the line."
        elif "unterminated" in message:
            tip = "Add the closing quote."
    where = f"Line {line}: " if line else ""
    return f"{where}{what}\nTry: {tip}", line