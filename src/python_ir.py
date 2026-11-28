"""Lower the Python AST into the shared instruction format."""

import ast
from dataclasses import asdict

from .ir_gen import IRGenerator


OPERATORS = dict(zip(
    [ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
     ast.LShift, ast.RShift, ast.BitOr, ast.BitXor, ast.BitAnd, ast.MatMult,
     ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot, ast.In, ast.NotIn,
     ast.UAdd, ast.USub, ast.Not, ast.Invert],
    "+ - * / // % ** << >> | ^ & @ == != < <= > >= is is_not in not_in + - not ~".split(),
    strict=True,
))


class PythonIRGenerator(IRGenerator):
    def generate_python(self, tree, line_map):
        self._instructions = []
        self._lines = line_map or {}
        self._next_temp = self._next_label = 0
        self._temporaries = set()
        self._names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                self._names.add(node.id)
            elif isinstance(node, ast.arg):
                self._names.add(node.arg)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                   ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
                self._names.add(node.name)
            elif isinstance(node, ast.alias):
                self._names.add(node.asname or node.name.split(".")[0])
            elif isinstance(node, ast.MatchMapping) and node.rest:
                self._names.add(node.rest)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                self._names.update(node.names)
        self._loops = []
        self._block(tree.body)
        return [asdict(row) for row in self._instructions]

    def _statement(self, node):
        line = node.lineno
        match node:
            case ast.Assign(targets=targets, value=value):
                rhs = self._expression(value)
                for target in targets:
                    self._emit("ASSIGN", f"{ast.unparse(target)} = {rhs}", line)
            case ast.AnnAssign(target=target, value=value) if value is not None:
                self._emit("ASSIGN", f"{ast.unparse(target)} = {self._expression(value)}", line)
            case ast.AugAssign(target=target, op=op, value=value):
                lhs = ast.unparse(target)
                rhs = self._expression(value)
                temp = self._operation(lhs, op, rhs, line)
                self._emit("ASSIGN", f"{lhs} = {temp}", line)
            case ast.Expr(value=ast.Call() as call):
                self._call(call, result=False)
            case ast.Expr(value=value):
                self._expression(value)
            case ast.FunctionDef(name=name, args=args, body=body) | ast.AsyncFunctionDef(name=name, args=args, body=body):
                self._emit("FUNC_BEGIN", f"FUNC_BEGIN {name}", line)
                for parameter in [*args.posonlyargs, *args.args, args.vararg, *args.kwonlyargs, args.kwarg]:
                    if parameter is not None:
                        self._emit("PARAM", f"PARAM {parameter.arg}", parameter.lineno)
                self._block(body)
                self._emit("FUNC_END", f"FUNC_END {name}", node.end_lineno)
            case ast.ClassDef(name=name, body=body):
                self._emit("PYTHON", f"CLASS_BEGIN {name}", line)
                self._block(body)
                self._emit("PYTHON", f"CLASS_END {name}", node.end_lineno)
            case ast.Return(value=value):
                operand = self._expression(value) if value is not None else "None"
                self._emit("RETURN", f"RETURN {operand}", line)
            case ast.If(test=test, body=body, orelse=other):
                alternate = self._label()
                end = self._label() if other else alternate
                self._emit("COND_JUMP", f"IF_FALSE {self._expression(test)} GOTO {alternate}", line)
                self._block(body)
                if other:
                    self._emit("JUMP", f"GOTO {end}", line)
                    self._emit("LABEL", f"LABEL {alternate}:", line)
                    self._block(other)
                self._emit("LABEL", f"LABEL {end}:", line)
            case ast.While(test=test, body=body, orelse=other):
                self._loop(body, other, line, condition=test)
            case ast.For(target=target, iter=iterable, body=body, orelse=other) | ast.AsyncFor(target=target, iter=iterable, body=body, orelse=other):
                iterator = self._temp()
                value = self._expression(iterable)
                self._emit("CALL", f"{iterator} = ITER {value}", line)
                self._loop(body, other, line, iterator=iterator, target=target)
            case ast.Break() | ast.Continue() if self._loops:
                start, end = self._loops[-1]
                self._emit("JUMP", f"GOTO {end if isinstance(node, ast.Break) else start}", line)
            case ast.Import() | ast.ImportFrom():
                self._emit("IMPORT", ast.unparse(node), line)
            case ast.Try() | ast.TryStar():
                self._try(node)
            case ast.Raise(exc=exc):
                value = f" {self._expression(exc)}" if exc is not None else ""
                self._emit("PYTHON", f"RAISE{value}", line)
            case ast.Pass():
                return
            case _:
                self._emit("PYTHON", ast.unparse(node), line)

    def _try(self, node):
        dispatch = self._label()
        final = self._label() if node.finalbody else None
        end = self._label()
        self._emit("PYTHON", f"TRY_BEGIN EXCEPT {dispatch}" + (f" FINALLY {final}" if final else ""), node.lineno)
        self._block(node.body)
        self._emit("PYTHON", "TRY_END", node.body[-1].end_lineno)
        self._block(node.orelse)
        self._emit("JUMP", f"GOTO {final or end}", node.lineno)
        self._emit("LABEL", f"LABEL {dispatch}:", node.lineno)
        for handler in node.handlers:
            next_handler = self._label() if handler.type is not None else None
            if next_handler:
                self._emit("COND_JUMP", f"IF_EXCEPTION_NOT {self._expression(handler.type)} GOTO {next_handler}", handler.lineno)
            if handler.name:
                self._emit("ASSIGN", f"{handler.name} = EXCEPTION", handler.lineno)
            self._block(handler.body)
            self._emit("JUMP", f"GOTO {final or end}", handler.end_lineno)
            if next_handler:
                self._emit("LABEL", f"LABEL {next_handler}:", handler.end_lineno)
        self._emit("PYTHON", "RERAISE", node.lineno)
        if final:
            self._emit("LABEL", f"LABEL {final}:", node.finalbody[0].lineno)
            self._block(node.finalbody)
        self._emit("LABEL", f"LABEL {end}:", node.end_lineno)

    def _loop(self, body, other, line, *, condition=None, iterator=None, target=None):
        start, exhausted = self._label(), self._label()
        end = self._label() if other else exhausted
        self._emit("LABEL", f"LABEL {start}:", line)
        if iterator is None:
            self._emit("COND_JUMP", f"IF_FALSE {self._expression(condition)} GOTO {exhausted}", line)
        else:
            self._emit("COND_JUMP", f"IF_EXHAUSTED {iterator} GOTO {exhausted}", line)
            self._emit("CALL", f"{ast.unparse(target)} = NEXT {iterator}", line)
        self._loops.append((start, end))
        self._block(body)
        self._loops.pop()
        self._emit("JUMP", f"GOTO {start}", line)
        self._emit("LABEL", f"LABEL {exhausted}:", line)
        if other:
            self._block(other)
            self._emit("LABEL", f"LABEL {end}:", line)

    def _operation(self, left, op, right, line):
        temp = self._temp()
        symbol = OPERATORS[type(op)].replace("_", " ")
        self._emit("BINOP", f"{temp} = {left} {symbol} {right}", line)
        return temp

    def _call(self, node, *, result):
        function = self._expression(node.func)
        arguments = [self._expression(arg) for arg in node.args]
        arguments.extend(
            f"{kw.arg}={self._expression(kw.value)}" if kw.arg else f"**{self._expression(kw.value)}"
            for kw in node.keywords
        )
        for arg in arguments:
            self._emit("PARAM", f"PARAM {arg}", node.lineno)
        call = f"CALL {function}, {len(arguments)}"
        if not result:
            self._emit("CALL", call, node.lineno)
            return None
        temp = self._temp()
        self._emit("CALL", f"{temp} = {call}", node.lineno)
        return temp

    def _expression(self, node):
        line = node.lineno
        match node:
            case ast.Name() | ast.Constant():
                return ast.unparse(node)
            case ast.Attribute(value=value, attr=attr):
                return f"{self._expression(value)}.{attr}"
            case ast.Starred(value=value):
                return f"*{self._expression(value)}"
            case ast.List(elts=items):
                values = [self._expression(item) for item in items]
                temp = self._temp()
                self._emit("ASSIGN", f"{temp} = [{', '.join(values)}]", line)
                return temp
            case ast.Dict(keys=keys, values=values):
                pairs = []
                for key, value in zip(keys, values):
                    label = self._expression(key) + ": " if key is not None else "**"
                    pairs.append(label + self._expression(value))
                temp = self._temp()
                self._emit("ASSIGN", f"{temp} = {{{', '.join(pairs)}}}", line)
                return temp
            case ast.Subscript(value=value, slice=index):
                operand = self._expression(value)
                key = self._expression(index)
                temp = self._temp()
                self._emit("ASSIGN", f"{temp} = {operand}[{key}]", line)
                return temp
            case ast.Slice(lower=lower, upper=upper, step=step):
                bounds = (lower, upper) if step is None else (lower, upper, step)
                return ":".join(self._expression(bound) if bound is not None else "" for bound in bounds)
            case ast.JoinedStr(values=values):
                parts = [self._expression(value) for value in values]
                temp = self._temp()
                self._emit("ASSIGN", f"{temp} = CONCAT {', '.join(parts)}", line)
                return temp
            case ast.FormattedValue(value=value, conversion=conversion, format_spec=spec):
                operand = self._expression(value)
                conversion = f" !{chr(conversion)}" if conversion >= 0 else ""
                format_spec = f" : {self._expression(spec)}" if spec is not None else ""
                temp = self._temp()
                self._emit("ASSIGN", f"{temp} = FORMAT {operand}{conversion}{format_spec}", line)
                return temp
            case ast.Call():
                return self._call(node, result=True)
            case ast.BinOp(left=left, op=op, right=right):
                return self._operation(self._expression(left), op, self._expression(right), line)
            case ast.UnaryOp(op=op, operand=operand):
                value = self._expression(operand)
                temp = self._temp()
                self._emit("ASSIGN", f"{temp} = {OPERATORS[type(op)]} {value}", line)
                return temp
            case ast.BoolOp(op=op, values=values):
                temp, end = self._temp(), self._label()
                guard = "IF_FALSE" if isinstance(op, ast.And) else "IF_TRUE"
                for value in values[:-1]:
                    self._emit("ASSIGN", f"{temp} = {self._expression(value)}", line)
                    self._emit("COND_JUMP", f"{guard} {temp} GOTO {end}", line)
                self._emit("ASSIGN", f"{temp} = {self._expression(values[-1])}", line)
                self._emit("LABEL", f"LABEL {end}:", line)
                return temp
            case ast.Compare(left=left, ops=ops, comparators=comparators):
                lhs = self._expression(left)
                if len(ops) == 1:
                    return self._operation(lhs, ops[0], self._expression(comparators[0]), line)
                result, end = self._temp(), self._label()
                for index, (op, rhs_node) in enumerate(zip(ops, comparators)):
                    rhs = self._expression(rhs_node)
                    comparison = self._operation(lhs, op, rhs, line)
                    self._emit("ASSIGN", f"{result} = {comparison}", line)
                    if index < len(ops) - 1:
                        self._emit("COND_JUMP", f"IF_FALSE {result} GOTO {end}", line)
                    lhs = rhs
                self._emit("LABEL", f"LABEL {end}:", line)
                return result
            case _:
                temp = self._temp()
                self._emit("PYTHON", f"{temp} = {ast.unparse(node)}", line)
                return temp
