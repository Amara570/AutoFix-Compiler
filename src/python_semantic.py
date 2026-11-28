"""Scope and constant analysis for native Python syntax."""

import ast
import builtins
import operator
import tokenize
import unicodedata

from .parser import PythonNode
from .python_bridge import char_column, python_tokens


UNKNOWN = object()
PYTHON_BUILTINS = ("len", "range", "int", "float", "str", "print", "abs", "min", "max", "sum")
CONSTANT_OPERATIONS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge,
}


def assigned_names(target):
    if isinstance(target, ast.Name):
        yield target
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            yield from assigned_names(item)
    elif isinstance(target, ast.Starred):
        yield from assigned_names(target.value)


def edit_distance(left, right, limit=2):
    """Return the Levenshtein distance up to the typo threshold."""
    outside = limit + 1
    if abs(len(left) - len(right)) > limit:
        return outside
    previous = {column: column for column in range(min(len(right), limit) + 1)}
    for row, character in enumerate(left, 1):
        current = {}
        for column in range(max(0, row - limit), min(len(right), row + limit) + 1):
            current[column] = min(
                previous.get(column, outside) + 1,
                current.get(column - 1, outside) + 1,
                previous.get(column - 1, outside) + (character != right[column - 1]) if column else row,
            )
        if min(current.values(), default=outside) > limit:
            return outside
        previous = current
    return previous.get(len(right), outside)


class LocalBindings(ast.NodeVisitor):
    """Collect lexical bindings without descending into nested scopes."""

    def __init__(self, statements):
        self.names, self.external = set(), set()
        self.global_names = set()
        for statement in statements:
            self.visit(statement)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_FunctionDef(self, node):
        self.names.add(node.name)

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Import(self, node):
        self.names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)

    visit_ImportFrom = visit_Import

    def visit_Global(self, node):
        self.global_names.update(node.names)
        self.external.update(node.names)

    def visit_Nonlocal(self, node):
        self.external.update(node.names)

    def visit_ExceptHandler(self, node):
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_Lambda(self, node):
        return

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_Lambda


class PythonAnalysis:
    def __init__(self):
        from .semantic import Diagnostic, SymbolMetadata, format_symbol_constant, is_secret_name

        self.Diagnostic = Diagnostic
        self.SymbolMetadata = SymbolMetadata
        self.format_constant = format_symbol_constant
        self.is_secret_name = is_secret_name
        self.diagnostics = []
        self.records = {}
        self.parents = {}
        self.depths = {0: 0}
        self.labels = {0: "Global"}
        self.local_names = {}
        self.external_bindings = {}
        self.unresolved_reads = set()
        self.builtins = vars(builtins).keys()

    def analyze(self, tree, source):
        self.source = source
        self.lines = source.split("\n")
        self.name_columns = {}
        try:
            for token in python_tokens(source):
                if token.type == tokenize.NAME:
                    key = (token.start[0], unicodedata.normalize("NFKC", token.string))
                    self.name_columns.setdefault(key, []).append(token.start[1])
        except (SyntaxError, tokenize.TokenError):
            pass
        for name in PYTHON_BUILTINS:
            self.records[0, name] = self.SymbolMetadata(
                name, "builtin", "func", "Global", True, 0, "Python built-in", "Built-in", "8 bytes",
            )
        self.globals = self.block(tree.body, {})
        return self.diagnostics, list(self.records.values())

    def location(self, node, name):
        row = node.lineno
        start = char_column(self.lines[row - 1], node.col_offset)
        positions = self.name_columns.get((row, name), ())
        column = next((position for position in positions if position >= start), start)
        return f"L{row}:{column + 1}"

    def scope(self, parent, function=None):
        scope = len(self.depths)
        self.depths[scope] = self.depths[parent] + 1
        self.parents[scope] = parent
        self.labels[scope] = f"Local ({function})" if function else "Local"
        return scope

    def assignment_scope(self, name, scope):
        bindings = self.external_bindings.get(scope)
        if bindings is None or name not in bindings.external:
            return scope
        if name in bindings.global_names:
            return 0
        parent = self.parents.get(scope)
        while parent:
            if name in self.local_names.get(parent, ()) or (parent, name) in self.records:
                return parent
            parent = self.parents.get(parent)
        return scope

    def report(self, node, code, message, severity="ERROR", suggestion=None):
        self.diagnostics.append(self.Diagnostic(severity, code, message, node.lineno,
                                               PythonNode(node.lineno, node, []), suggestion))

    def binding_scope(self, name, scope):
        while scope is not None and (scope, name) not in self.records:
            scope = self.parents.get(scope)
        return scope

    def suggest_name(self, name, env, scope):
        # Single-letter names provide too little evidence for a typo correction.
        if len(name) < 2:
            return None
        candidates = []
        for candidate in set(env) | (set(PYTHON_BUILTINS) - self.local_names.get(scope, set())):
            if len(candidate) < 2:
                continue
            distance = edit_distance(name, candidate)
            if distance <= min(2, len(name) - 1):
                binding = self.binding_scope(candidate, scope)
                depth = self.depths.get(binding, 0)
                candidates.append((distance, candidate not in env, -depth, candidate))
        return min(candidates)[-1] if candidates else None

    def declare(self, name, node, scope, value=UNKNOWN, kind="variable", type_hint=None, display="—"):
        if kind == "variable" and self.is_secret_name(name):
            kind = "secret"
        scope = self.assignment_scope(name, scope)
        key = (scope, name)
        if key in self.unresolved_reads:
            return
        entry = self.records.get(key)
        value_type = type(value).__name__ if value is not UNKNOWN else type_hint or "unknown"
        entry = self.records[key] = self.SymbolMetadata(
            name, kind, "unknown", self.labels[scope], True,
            entry.refs if entry else 0, entry.declared_at if entry and entry.initialized and entry.kind != "builtin"
            else self.location(node, name),
        )
        entry.set_value(
            value_type, self.format_constant(value) if value is not UNKNOWN else display,
            string_length=len(value) if isinstance(value, str) else None,
        )

    def display_expression(self, node):
        try:
            return ast.unparse(node)
        except (ValueError, RecursionError):
            return ast.get_source_segment(self.source, node) or "—"

    def target(self, target, env, scope, value=UNKNOWN, type_hint=None, expression=None):
        names = list(assigned_names(target))
        for name in names:
            if self.is_secret_name(name.id) and isinstance(value, str) and value:
                self.report(name, "SEC001", f"Hardcoded secret assigned to {name.id!r}", "WARNING")
            env[name.id] = value
            self.declare(name.id, name, scope, value, type_hint=type_hint if isinstance(target, ast.Name) else None,
                         display=self.display_expression(expression) if expression is not None and value is UNKNOWN else "—")
        if not names:
            self.expression(target, env, scope)

    @staticmethod
    def merge(left, right):
        return {name: left[name] if left[name] == right[name] else UNKNOWN for name in left.keys() & right.keys()}

    def block(self, statements, env, scope=0, method_env=None):
        functions = []
        for node in statements:
            match node:
                case ast.Assign(targets=targets, value=value):
                    known = self.expression(value, env, scope)
                    for target in targets:
                        self.target(target, env, scope, known if isinstance(target, ast.Name) else UNKNOWN,
                                    self.expression_type(value, scope), value)
                case ast.AnnAssign(target=target, value=value) if value is not None:
                    self.target(target, env, scope, self.expression(value, env, scope),
                                self.expression_type(value, scope) or self.annotation_type(node.annotation), value)
                case ast.AnnAssign(target=ast.Name() as target):
                    target_scope = self.assignment_scope(target.id, scope)
                    self.records.setdefault((target_scope, target.id), self.SymbolMetadata(
                        target.id, "variable", "unknown", self.labels[target_scope],
                        False, 0, self.location(target, target.id),
                    ))
                case ast.AugAssign(target=target, op=op, value=value):
                    self.expression(target, env, scope, read_target=True)
                    self.division(node, op, self.expression(value, env, scope))
                    self.target(target, env, scope, expression=node)
                case ast.FunctionDef() | ast.AsyncFunctionDef():
                    for item in [*node.decorator_list, *node.args.defaults, *node.args.kw_defaults]:
                        self.expression(item, env, scope)
                    self.declare(node.name, node, scope, kind="function", type_hint="func",
                                 display=f"{node.name}({self.display_expression(node.args)})")
                    env[node.name] = UNKNOWN
                    functions.append((node, self.scope(scope, node.name)))
                case ast.ClassDef(name=name, bases=bases, keywords=keywords, body=body):
                    for item in [*bases, *keywords, *node.decorator_list]:
                        self.expression(item, env, scope)
                    self.declare(name, node, scope, kind="class")
                    env[name] = UNKNOWN
                    self.block(body, env.copy(), self.scope(scope), method_env=env)
                case ast.Import(names=names) | ast.ImportFrom(names=names):
                    for alias in names:
                        name = alias.asname or alias.name.split(".")[0]
                        env[name] = UNKNOWN
                        self.declare(name, alias, scope, kind="import")
                case ast.If(test=test, body=body, orelse=other):
                    condition = self.expression(test, env, scope)
                    if condition is not UNKNOWN:
                        if condition == 0:
                            self.report(node, "WARN001", "If condition is statically false, making its body unreachable", "WARNING")
                        self.block(body if condition else other, env, scope)
                    else:
                        self.update(env, self.merge(self.block(body, env.copy(), scope),
                                                    self.block(other, env.copy(), scope)))
                case ast.For(target=target, iter=iterable, body=body, orelse=other) | ast.AsyncFor(target=target, iter=iterable, body=body, orelse=other):
                    known = self.expression(iterable, env, scope)
                    local = env.copy()
                    self.target(target, local, scope)
                    self.update(env, self.merge(env, self.block(body, local, scope)))
                    if self.nonempty(iterable, known):
                        env.update((name.id, UNKNOWN) for name in assigned_names(target))
                    self.block(other, env, scope)
                case ast.While(test=test, body=body, orelse=other):
                    self.expression(test, env, scope)
                    self.update(env, self.merge(env, self.block(body, env.copy(), scope)))
                    self.block(other, env, scope)
                case ast.Try() | ast.TryStar():
                    before = env.copy()
                    success = self.block(node.body, env.copy(), scope)
                    success = self.block(node.orelse, success, scope)
                    for handler in node.handlers:
                        caught = before.copy()
                        self.expression(handler.type, caught, scope)
                        if handler.name:
                            caught[handler.name] = UNKNOWN
                            self.declare(handler.name, handler, scope, kind="exception")
                        handled = self.block(handler.body, caught, scope)
                        if handler.name:
                            handled.pop(handler.name, None)
                        success = self.merge(success, handled)
                    self.update(env, success)
                    self.block(node.finalbody, env, scope)
                case ast.With() | ast.AsyncWith():
                    for item in node.items:
                        self.expression(item.context_expr, env, scope)
                        if item.optional_vars is not None:
                            self.target(item.optional_vars, env, scope)
                    self.block(node.body, env, scope)
                case _:
                    for child in ast.iter_child_nodes(node):
                        if isinstance(child, ast.stmt):
                            self.block([child], env, scope)
                        else:
                            self.expression(child, env, scope)
        for function, local_scope in functions:
            # A function body can resolve module names declared after its definition.
            bindings = LocalBindings(function.body)
            shadowed = bindings.names - bindings.external
            self.local_names[local_scope] = shadowed
            self.external_bindings[local_scope] = bindings
            local = {name: value for name, value in (method_env if method_env is not None else env).items()
                     if name not in shadowed}
            self.bind_parameters(function.args, local, local_scope)
            self.block(function.body, local, local_scope)
        return env

    def bind_parameters(self, args, local, scope):
        positional = [*args.posonlyargs, *args.args]
        first_default = len(positional) - len(args.defaults)
        defaults = {arg.arg: default for arg, default in zip(positional[first_default:], args.defaults)}
        defaults.update((arg.arg, default) for arg, default in zip(args.kwonlyargs, args.kw_defaults))
        for arg in [*positional, args.vararg, *args.kwonlyargs, args.kwarg]:
            if arg is None:
                continue
            local[arg.arg] = UNKNOWN
            default = defaults.get(arg.arg)
            value = default.value if isinstance(default, ast.Constant) else UNKNOWN
            inferred = self.annotation_type(arg.annotation) or self.expression_type(default, scope)
            self.declare(arg.arg, arg, scope, value, kind="parameter", type_hint=inferred,
                         display=self.display_expression(default) if default is not None and value is UNKNOWN else "—")

    @staticmethod
    def update(env, replacement):
        env.clear()
        env.update(replacement)

    @staticmethod
    def annotation_type(node):
        if isinstance(node, ast.Subscript):
            node = node.value
        return node.id if isinstance(node, ast.Name) else None

    def expression_type(self, node, scope):
        if isinstance(node, ast.Name):
            entry = self.records.get((self.binding_scope(node.id, scope), node.id))
            return entry.type if entry else None
        return {ast.List: "list", ast.ListComp: "list", ast.Dict: "dict", ast.DictComp: "dict",
                ast.Lambda: "func",
                ast.JoinedStr: "str"}.get(type(node))

    @staticmethod
    def nonempty(iterable, known):
        if isinstance(known, (str, bytes)):
            return bool(known)
        if isinstance(iterable, (ast.List, ast.Tuple, ast.Set)):
            return any(not isinstance(item, ast.Starred) for item in iterable.elts)
        if isinstance(iterable, ast.Dict):
            return any(key is not None for key in iterable.keys)
        if (isinstance(iterable, ast.Call) and isinstance(iterable.func, ast.Name)
                and iterable.func.id == "range" and not iterable.keywords
                and all(isinstance(arg, ast.Constant) and type(arg.value) is int for arg in iterable.args)):
            try:
                return bool(range(*(arg.value for arg in iterable.args)))
            except (TypeError, ValueError):
                pass
        return False

    def division(self, node, op, divisor):
        if isinstance(op, (ast.Div, ast.FloorDiv, ast.Mod)) and divisor == 0:
            self.report(node, "ERR002", "Division by a statically zero divisor")

    def expression(self, node, env, scope, read_target=False):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name) and (read_target or isinstance(node.ctx, ast.Load)):
            current = self.binding_scope(node.id, scope)
            if node.id in env:
                if current is not None:
                    self.records[current, node.id].refs += 1
                return env[node.id]
            if node.id not in self.builtins or node.id in self.local_names.get(scope, set()):
                suggestion = self.suggest_name(node.id, env, scope)
                message = f"Variable {node.id!r} is used before assignment"
                if suggestion:
                    message += f". Did you mean {suggestion!r}?"
                self.report(node, "ERR001", message, suggestion=suggestion)
                target_scope = self.assignment_scope(node.id, scope)
                key = (target_scope, node.id)
                if key not in self.unresolved_reads:
                    entry = self.records.get(key)
                    self.unresolved_reads.add(key)
                    self.records[key] = self.SymbolMetadata(
                        node.id, entry.kind if entry and entry.kind != "builtin" else "variable",
                        "unknown", self.labels[target_scope], False, entry.refs if entry else 0,
                        self.location(node, node.id) + " (undeclared)")
            elif (0, node.id) in self.records:
                self.records[0, node.id].refs += 1
        elif isinstance(node, ast.BinOp):
            left = self.expression(node.left, env, scope)
            right = self.expression(node.right, env, scope)
            self.division(node, node.op, right)
            return self.fold(node.op, left, right)
        elif isinstance(node, ast.Compare):
            left = self.expression(node.left, env, scope)
            unknown = False
            for op, item in zip(node.ops, node.comparators):
                right = self.expression(item, env, scope)
                result = self.fold(op, left, right)
                if result is False:
                    return False
                unknown |= result is UNKNOWN
                left = right
            return UNKNOWN if unknown else True
        elif isinstance(node, ast.BoolOp):
            unknown = False
            for item in node.values:
                value = self.expression(item, env, scope)
                if value is UNKNOWN:
                    unknown = True
                elif bool(value) == isinstance(node.op, ast.Or):
                    return UNKNOWN if unknown else value
            return UNKNOWN if unknown else value
        elif isinstance(node, ast.UnaryOp):
            operand = self.expression(node.operand, env, scope)
            if type(operand) in {int, float, bool}:
                if isinstance(node.op, ast.USub):
                    return -operand
                if isinstance(node.op, ast.UAdd):
                    return +operand
                if isinstance(node.op, ast.Not):
                    return not operand
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            local = env.copy()
            nested_scope = self.scope(scope)
            for generator in node.generators:
                self.expression(generator.iter, local, nested_scope)
                self.target(generator.target, local, nested_scope)
                for condition in generator.ifs:
                    self.expression(condition, local, nested_scope)
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.expr):
                    self.expression(child, local, nested_scope)
        elif isinstance(node, ast.Lambda):
            local, nested_scope = env.copy(), self.scope(scope)
            args = node.args
            for default in [*args.defaults, *args.kw_defaults]:
                self.expression(default, env, scope)
            self.bind_parameters(args, local, nested_scope)
            self.expression(node.body, local, nested_scope)
        elif isinstance(node, (ast.List, ast.Dict, ast.Tuple, ast.Set)):
            for child in ast.iter_child_nodes(node):
                self.expression(child, env, scope)
        elif node is not None:
            for child in ast.iter_child_nodes(node):
                self.expression(child, env, scope)
        return UNKNOWN

    @staticmethod
    def fold(op, left, right):
        operation = CONSTANT_OPERATIONS.get(type(op))
        numeric = {int, float, bool}
        if operation is not None and type(left) in numeric and type(right) in numeric:
            if any(isinstance(value, int) and value.bit_length() > 1024 for value in (left, right)):
                return UNKNOWN
            try:
                return operation(left, right)
            except ArithmeticError:
                pass
        return UNKNOWN
