"""Execute compiler-generated Python in the web server's child process."""

import ast
import linecache
import math
import operator
import re
import sys
import traceback
from types import SimpleNamespace


_OPERATIONS = {"Add": operator.add, "Sub": operator.sub,
               "Mult": operator.mul, "Div": operator.truediv, "FloorDiv": operator.floordiv,
               "Mod": operator.mod, "Pow": operator.pow, "LShift": operator.lshift,
               "RShift": operator.rshift, "BitAnd": operator.and_, "BitOr": operator.or_,
               "BitXor": operator.xor}
_OUTPUT_LIMIT = 32_768
_output_size = 0


def bounded_print(*values, sep=" ", end="\n"):
    global _output_size
    text = sep.join(map(str, values)) + end
    _output_size += len(text.encode("utf-8"))
    if _output_size > _OUTPUT_LIMIT:
        raise ValueError("Program output exceeded 32 KiB.")
    sys.stdout.write(text)


def bounded_operation(name, left, right):
    if name == "Mult":
        sequence, count = (right, left) if isinstance(right, (str, bytes, list, tuple)) else (left, right)
        if isinstance(sequence, (str, bytes, list, tuple)) and isinstance(count, int) and len(sequence) * max(0, count) > 16_384:
            raise ValueError("Program sequence exceeded the execution size limit.")
    if name in {"Pow", "LShift"} and isinstance(right, int) and right > 4096:
        raise ValueError("Program integer exceeded the execution size limit.")
    if name == "Mod" and isinstance(left, (str, bytes)):
        raise ValueError("Use an f-string for formatting in the web runner.")
    value = _OPERATIONS[name](left, right)
    if isinstance(value, int) and value.bit_length() > 4096:
        raise ValueError("Program integer exceeded the execution size limit.")
    if isinstance(value, (str, bytes, list, tuple)) and len(value) > 16_384:
        raise ValueError("Program sequence exceeded the execution size limit.")
    return value


class BoundArithmetic(ast.NodeTransformer):
    def visit_Import(self, node):
        # Environment reads are evaluated against an empty mapping in the web runner.
        if len(node.names) == 1 and node.names[0].name == "os" and node.names[0].asname is None:
            return None
        raise ValueError("Unsupported import in generated program.")

    def visit_Call(self, node):
        function = node.func
        if (
            isinstance(function, ast.Attribute)
            and isinstance(function.value, ast.Name)
            and function.value.id == "os"
            and function.attr == "getenv"
        ):
            return ast.copy_location(ast.Constant(None), node)
        return self.generic_visit(node)

    def visit_BinOp(self, node):
        self.generic_visit(node)
        return ast.copy_location(ast.Call(
            func=ast.Name(id="__bounded_operation", ctx=ast.Load()),
            args=[ast.Constant(type(node.op).__name__), node.left, node.right],
            keywords=[],
        ), node)


_MODULES = {
    "math": SimpleNamespace(**{name: getattr(math, name) for name in (
        "ceil", "cos", "e", "exp", "fabs", "floor", "hypot", "isclose", "log", "log10",
        "pi", "sin", "sqrt", "tan", "tau", "trunc",
    )}),
    "os": SimpleNamespace(getenv=lambda name, default=None: default),
}
_BUILTINS = {item.__name__: item for item in (
    abs, all, any, bool, enumerate, float, int, len, max, min, reversed, round, str, sum, zip,
    ArithmeticError, AssertionError, Exception, IndexError, KeyError, LookupError,
    NameError, RuntimeError, TypeError, ValueError, ZeroDivisionError,
)}
_METHODS = {
    list: {"append", "count", "index", "pop", "reverse"},
    dict: {"get", "items", "keys", "values", "pop"},
    str: {"capitalize", "casefold", "count", "endswith", "find", "lower", "lstrip",
          "rstrip", "split", "startswith", "strip", "title", "upper"},
}
_METHOD_NAMES = set().union(*_METHODS.values())
_PYTHON_NODES = (
    ast.Module, ast.Expr, ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Name, ast.Constant,
    ast.If, ast.While, ast.For, ast.Break, ast.Continue, ast.Pass, ast.Return,
    ast.FunctionDef, ast.Lambda, ast.arguments, ast.arg, ast.Call, ast.keyword,
    ast.Import, ast.ImportFrom, ast.alias, ast.Attribute, ast.BinOp, ast.UnaryOp, ast.BoolOp,
    ast.Compare, ast.IfExp, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Subscript, ast.Slice,
    ast.JoinedStr, ast.FormattedValue, ast.Starred, ast.NamedExpr,
    ast.Try, ast.ExceptHandler, ast.Raise, ast.Assert,
    ast.Load, ast.Store, ast.operator, ast.unaryop, ast.boolop, ast.cmpop,
)


def bounded_range(*args):
    values = range(*args)
    if len(values) > 16_384:
        raise ValueError("Range exceeded the web runner size limit.")
    return values


def import_module(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name not in _MODULES:
        raise ValueError(f"Import {name!r} is unavailable in the web runner.")
    return _MODULES[name]


def bounded_method(value, name, *args, **kwargs):
    if name not in _METHODS.get(type(value), ()):
        raise AttributeError(f"{type(value).__name__!r} object has no supported method {name!r}")
    if name == "append" and len(value) >= 16_384:
        raise ValueError("List exceeded the execution size limit.")
    return getattr(value, name)(*args, **kwargs)


class BoundPython(BoundArithmetic):
    def __init__(self):
        self.modules = {}
        self.line = None
        self.method_calls = set()

    def validate(self, tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.line = node.lineno
                for alias in node.names:
                    if alias.name not in _MODULES:
                        raise ValueError(f"Import {alias.name!r} is unavailable in the web runner.")
                    self.modules[alias.asname or alias.name] = alias.name
        calls = {node.func for node in ast.walk(tree) if isinstance(node, ast.Call)}
        for node in ast.walk(tree):
            self.line = getattr(node, "lineno", None)
            if not isinstance(node, _PYTHON_NODES):
                raise ValueError(f"{type(node).__name__} is unavailable in the web runner.")
            names = (getattr(node, field, None) for field in ("id", "arg", "name", "asname"))
            if any(isinstance(name, str) and name.startswith("__") for name in names):
                raise ValueError("Reserved Python names are unavailable in the web runner.")
            if isinstance(node, ast.ImportFrom):
                if node.level or node.module not in _MODULES or any(
                    alias.name.startswith("_") or not hasattr(_MODULES[node.module], alias.name) for alias in node.names
                ):
                    raise ValueError(f"Import from {node.module!r} is unavailable in the web runner.")
            if isinstance(node, ast.Attribute):
                module = self.modules.get(node.value.id) if isinstance(node.value, ast.Name) else None
                if (isinstance(node.ctx, ast.Load) and module is None
                        and node in calls and node.attr in _METHOD_NAMES):
                    self.method_calls.add(node)
                elif not isinstance(node.ctx, ast.Load) or module is None or node.attr.startswith("_") or not hasattr(_MODULES[module], node.attr):
                    raise ValueError("Only supported module members may be accessed in the web runner.")
            if isinstance(node, ast.FormattedValue) and node.format_spec is not None:
                parts = node.format_spec.values
                if any(not isinstance(part, ast.Constant) or not isinstance(part.value, str) for part in parts):
                    raise ValueError("Dynamic f-string format specifications are unavailable in the web runner.")
                if any(len(digits) > 3 for digits in re.findall(r"\d+", "".join(part.value for part in parts))):
                    raise ValueError("F-string formatting exceeded the web runner size limit.")
            if isinstance(node, (ast.BinOp, ast.AugAssign)) and type(node.op).__name__ not in _OPERATIONS:
                raise ValueError(f"{type(node.op).__name__} is unavailable in the web runner.")
        self.line = None

    def visit_Import(self, node):
        return node

    def visit_Call(self, node):
        method = node.func
        if method in self.method_calls:
            self.generic_visit(node)
            return ast.copy_location(ast.Call(
                ast.Name("__bounded_method", ast.Load()),
                [method.value, ast.Constant(method.attr), *node.args], node.keywords,
            ), node)
        return self.generic_visit(node)

    def visit_AugAssign(self, node):
        if not isinstance(node.target, ast.Name):
            self.line = node.lineno
            raise ValueError("Augmented assignments require a variable in the web runner.")
        operation = ast.BinOp(ast.Name(node.target.id, ast.Load()), node.op, node.value)
        return ast.copy_location(ast.Assign([node.target], self.visit_BinOp(operation)), node)


def main():
    transformer = None
    try:
        source = sys.stdin.read()
        linecache.cache["<autofix>"] = (len(source), None, source.splitlines(keepends=True), "<autofix>")
        tree = ast.parse(source, filename="<autofix>")
        scope = {"__builtins__": {}, "print": bounded_print, "__bounded_operation": bounded_operation}
        if "--python" in sys.argv:
            transformer = BoundPython()
            transformer.validate(tree)
            scope["__builtins__"] = {**_BUILTINS, "range": bounded_range, "__import__": import_module}
            scope["__bounded_method"] = bounded_method
        else:
            transformer = BoundArithmetic()
        tree = ast.fix_missing_locations(transformer.visit(tree))
        exec(compile(tree, "<autofix>", "exec"), scope)
    except Exception as exc:
        frames = [frame for frame in traceback.extract_tb(exc.__traceback__) if frame.filename == "<autofix>"]
        line = next((frame.lineno for frame in reversed(frames)),
                    getattr(exc, "lineno", None) or getattr(transformer, "line", None))
        location = f"Line {line}: " if line else ""
        message = exc.msg if isinstance(exc, SyntaxError) else str(exc)
        print(f"{location}{type(exc).__name__}: {message}", file=sys.stderr)
        if frames and "--python" in sys.argv:
            print("Traceback (most recent call last):", file=sys.stderr)
            sys.stderr.writelines(traceback.format_list(frames))
            sys.stderr.writelines(traceback.format_exception_only(type(exc), exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
