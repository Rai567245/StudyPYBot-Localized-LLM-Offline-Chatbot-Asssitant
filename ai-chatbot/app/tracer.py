"""Step-by-step tracing of a small Python program (used by the Visualize button)."""
import json

MARK = "@@STUDYTRACE@@"
MAX_STEPS = 400

_RUNNER = r'''
import sys, io, json, types, re, traceback
class _Stop(BaseException):
    pass
steps, buf, real_out = [], io.StringIO(), sys.stdout

def short(v):
    if isinstance(v, types.FunctionType):
        return "function"
    if isinstance(v, type):
        return "class"
    try:
        r = repr(v)
    except BaseException:
        return "?"
    return r if len(r) <= 48 else r[:45] + "..."

def snap(frame):
    out = []
    for k, v in list(frame.f_locals.items()):
        if k.startswith("__") or isinstance(v, types.ModuleType):
            continue
        out.append([k, short(v)])
        if len(out) >= 14:
            break
    return out

def tracer(frame, event, arg):
    if frame.f_code.co_filename != "<yours>":
        return None
    if event == "line":
        if len(steps) >= MAX_STEPS:
            raise _Stop()
        name = frame.f_code.co_name
        steps.append({"line": frame.f_lineno, "vars": snap(frame), "o": buf.tell(),
                      "fn": "" if name == "<module>" else name})
    return tracer

def describe(exc):
    if isinstance(exc, SyntaxError):
        return "".join(traceback.format_exception_only(type(exc), exc)).replace("<yours>", "<string>")
    lines = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == "<yours>"]
    where = f'File "<string>", line {lines[-1]}\n' if lines else ""
    return where + f"{type(exc).__name__}: {exc}"

report = {"steps": steps, "error": "", "note": "", "out": ""}
ns = {"__name__": "__main__"}
try:
    code = compile(SOURCE, "<yours>", "exec")
except SyntaxError as exc:
    report["error"] = describe(exc)
else:
    sys.stdout = buf
    sys.settrace(tracer)
    try:
        exec(code, ns)
    except _Stop:
        report["note"] = f"Stopped after {MAX_STEPS} steps."
    except SystemExit:
        pass
    except BaseException as exc:
        report["error"] = describe(exc)
    finally:
        sys.settrace(None)
        sys.stdout = real_out
    found = re.findall(r'line (\d+)', report["error"])
    steps.append({"line": int(found[-1]) if found and report["error"] else 0, "vars": snap(types.SimpleNamespace(f_locals=ns)),
                  "o": buf.tell(), "fn": "", "end": True})
report["out"] = buf.getvalue()[:20000]
print("\n" + MARK + json.dumps(report), file=real_out)
'''

def build_tracer(code):
    return f"SOURCE = {code!r}\nMAX_STEPS = {MAX_STEPS}\nMARK = {MARK!r}\n" + _RUNNER

def read_trace(stdout):
    """Return the trace report, or None if the program never got to print it."""
    _before, found, tail = stdout.rpartition("\n" + MARK)
    if not found:
        return None
    try:
        return json.loads(tail)
    except ValueError:
        return None