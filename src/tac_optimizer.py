"""Optimize TAC without altering the input instructions or generated Python."""

import ast
import math
import operator
import re
import unicodedata
from collections import Counter, defaultdict, deque


_MISSING = object()
_FOLD = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow, ast.LShift: operator.lshift, ast.RShift: operator.rshift,
    ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor,
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}
_TOTAL_INT_OPS = {ast.Add, ast.Sub, ast.Mult, ast.BitAnd, ast.BitOr, ast.BitXor}
_REFERENCES = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|(?<!\w)(t[0-9]+)(?!\w)''')
_BRANCH = re.compile(r"(IF_\w+ )(.+)( GOTO \S+)", re.DOTALL)
_AMBIGUOUS_FLOAT = re.compile(r"\b(?:inf|nan)\b")
_BOUNDARIES = {"LABEL", "JUMP", "COND_JUMP", "FUNC_BEGIN", "FUNC_END", "RETURN", "IMPORT", "PYTHON"}


def _expression(text):
    if (not text.isascii() and unicodedata.normalize("NFKC", text) != text) or _AMBIGUOUS_FLOAT.search(text):
        return None
    try:
        return ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        return None


def _literal(node):
    if isinstance(node, ast.Constant):
        value = node.value
    elif (isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub))
          and isinstance(node.operand, ast.Constant) and type(node.operand.value) in {int, float}):
        value = -node.operand.value if isinstance(node.op, ast.USub) else node.operand.value
    else:
        return _MISSING
    if (value is None or type(value) is bool or
            type(value) is int and value.bit_length() <= 1024 or
            type(value) is float and math.isfinite(value) or
            type(value) is str and len(value) <= 4096):
        return value
    return _MISSING


def _assignment(row):
    if row["op"] in {"ASSIGN", "BINOP", "CALL", "PYTHON"}:
        target, separator, rhs = row["instruction"].partition(" = ")
        if separator and target.isidentifier():
            return target, rhs
    return None, ""


def _operation(node):
    if isinstance(node, ast.BinOp) and type(node.op) in _FOLD:
        return node.left, type(node.op), node.right
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _FOLD:
        return node.left, type(node.ops[0]), node.comparators[0]
    return None


def _boundary(row, target):
    return (row["op"] in _BOUNDARIES
            or row["op"] == "CALL" and not row["instruction"].startswith("PARAM ")
            or row["op"] in {"ASSIGN", "BINOP"} and target is None)


def _record(log, row, name, after, description, op="ASSIGN"):
    log.append({
        "pass_name": name, "before": row["instruction"], "after": after,
        "line_saved": int(not after), "description": description,
        "original_index": row["original_index"], "source_line": row["source_line"],
    })
    if after:
        row.update(instruction=after, op=op, optimizer_changed=True)


def _constant_folding(rows, log):
    known = {}
    for row in rows:
        target, rhs = _assignment(row)
        if _boundary(row, target):
            known.clear()
            continue
        if target is None:
            continue
        node = _expression(rhs)
        operation = _operation(node) if row["op"] == "BINOP" else None
        value = _literal(node)
        if operation:
            left, op, right = operation
            operands = [known.get(part.id, _MISSING) if isinstance(part, ast.Name) else _literal(part)
                        for part in (left, right)]
            if all(type(part) in {int, float, bool} for part in operands):
                first, second = operands
                if not (op in {ast.Pow, ast.LShift, ast.RShift} and abs(second) > 128):
                    try:
                        folded = _FOLD[op](first, second)
                    except (ArithmeticError, TypeError, ValueError):
                        folded = _MISSING
                    if (type(folded) is bool or type(folded) is int and folded.bit_length() <= 1024
                            or type(folded) is float and math.isfinite(folded)):
                        value = folded
                        _record(log, row, "Constant Folding", f"{target} = {folded!r}",
                                "Evaluated a constant binary expression at compile time.")
        known.pop(target, None)
        if row["temporary"] and value is not _MISSING:
            known[target] = value


def _is_int(node, known):
    return node.id in known if isinstance(node, ast.Name) else type(_literal(node)) is int


def _opaque_expression(node, integers):
    if isinstance(node, ast.Name) or _literal(node) is not _MISSING:
        return False
    operation = _operation(node)
    return not (operation and _is_int(operation[0], integers) and _is_int(operation[2], integers))


def _update_ints(known, target, node):
    operation = _operation(node)
    integer = _is_int(node, known) or (operation and operation[1] in _TOTAL_INT_OPS
                                      and _is_int(operation[0], known) and _is_int(operation[2], known))
    known.discard(target)
    if integer:
        known.add(target)


def _algebraic_simplification(rows, log):
    integers = set()
    for row in rows:
        target, rhs = _assignment(row)
        if _boundary(row, target):
            integers.clear()
            continue
        if target is None:
            continue
        node = _expression(rhs)
        operation = _operation(node) if row["op"] == "BINOP" else None
        if operation:
            left, op, right = operation
            lhs, rhs_value = _literal(left), _literal(right)
            operand, constant = (right, lhs) if op in {ast.Add, ast.Mult} and type(lhs) is int else (left, rhs_value)
            if type(constant) is int and _is_int(operand, integers):
                text = ast.unparse(operand)
                replacement, new_op, description = None, "ASSIGN", "Removed an integer identity operation."
                if op in {ast.Add, ast.Sub} and constant == 0 or op is ast.Mult and constant == 1:
                    replacement = text
                elif op is ast.Mult and constant == 0:
                    replacement, description = "0", "Replaced integer multiplication by zero with zero."
                elif op is ast.Mult and constant == 2:
                    replacement, new_op = f"{text} + {text}", "BINOP"
                    description = "Strength reduction replaced integer multiplication by two with addition."
                if replacement is not None:
                    _record(log, row, "Algebraic Simplification", f"{target} = {replacement}", description, new_op)
        if _opaque_expression(node, integers):
            integers.clear()
        _update_ints(integers, target, node)


def _rewrite_operands(row, target, rhs, copies):
    def resolve(node, original):
        return copies[node.id][0] if isinstance(node, ast.Name) and node.id in copies else original

    if target is not None and row["op"] in {"ASSIGN", "BINOP"}:
        node = _expression(rhs)
        if isinstance(node, ast.Name):
            return f"{target} = {resolve(node, rhs)}"
        operation = _operation(node) if row["op"] == "BINOP" else None
        if operation:
            left, _, right = operation
            if any(not isinstance(part, ast.Name) and _literal(part) is _MISSING for part in (left, right)):
                return row["instruction"]
            new_left = _expression(copies[left.id][0]) if isinstance(left, ast.Name) and left.id in copies else left
            new_right = _expression(copies[right.id][0]) if isinstance(right, ast.Name) and right.id in copies else right
            if new_left is not left or new_right is not right:
                if isinstance(node, ast.BinOp):
                    node.left, node.right = new_left, new_right
                else:
                    node.left, node.comparators = new_left, [new_right]
                return f"{target} = {ast.unparse(node)}"
    elif row["instruction"].startswith(("PARAM ", "RETURN ")):
        prefix, operand = row["instruction"].split(" ", 1)
        return f"{prefix} {resolve(_expression(operand), operand)}"
    elif row["op"] == "COND_JUMP":
        match = _BRANCH.fullmatch(row["instruction"])
        if match:
            prefix, operand, suffix = match.groups()
            return prefix + resolve(_expression(operand), operand) + suffix
    return row["instruction"]


def _propagation(rows, log):
    definitions = Counter(_assignment(row)[0] for row in rows if row["temporary"])
    copies = {}
    integers = set()
    for row in rows:
        target, rhs = _assignment(row)
        if copies:
            replacement = _rewrite_operands(row, target, rhs, copies)
            if replacement != row["instruction"]:
                _record(log, row, "Constant & Copy Propagation", replacement,
                        "Substituted a value from a single-assignment temporary in the same basic block.", row["op"])
                target, rhs = _assignment(row)
        if _boundary(row, target):
            copies.clear()
            integers.clear()
        elif target is not None:
            node = _expression(rhs)
            if _opaque_expression(node, integers):
                copies.clear()
                integers.clear()
            else:
                copies = {name: fact for name, fact in copies.items() if name != target and fact[1] != target}
            _update_ints(integers, target, node)
            if row["op"] == "ASSIGN" and definitions[target] == 1 and row["temporary"]:
                if isinstance(node, ast.Name) or _literal(node) is not _MISSING:
                    copies[target] = (rhs, node.id if isinstance(node, ast.Name) else None)


def _dead_temporaries(rows, log):
    uses, candidates = Counter(), defaultdict(list)
    dependencies = []
    defined, integers = set(), set()
    for position, row in enumerate(rows):
        target, rhs = _assignment(row)
        references = [name for name in _REFERENCES.findall(rhs if target is not None else row["instruction"]) if name]
        dependencies.append(references)
        uses.update(references)
        if _boundary(row, target):
            defined.clear()
            integers.clear()
            continue
        if target is not None:
            node = _expression(rhs)
            operation = _operation(node)
            safe = (_literal(node) is not _MISSING or isinstance(node, ast.Name) and node.id in defined
                    or operation and operation[1] in _TOTAL_INT_OPS
                    and _is_int(operation[0], integers) and _is_int(operation[2], integers))
            if safe and row["temporary"] and row["op"] in {"ASSIGN", "BINOP"}:
                candidates[target].append(position)
            if _opaque_expression(node, integers):
                defined.clear()
                integers.clear()
            defined.add(target)
            _update_ints(integers, target, node)

    pending = deque(name for name in candidates if not uses[name])
    removed = set()
    while pending:
        for position in candidates[pending.popleft()]:
            removed.add(position)
            _record(log, rows[position], "Dead Temporary Elimination", "",
                    "Removed a side-effect-free temporary assignment with no remaining reads.")
            for name in dependencies[position]:
                uses[name] -= 1
                if not uses[name] and name in candidates:
                    pending.append(name)
    return [row for position, row in enumerate(rows) if position not in removed]


def optimize_tac(instructions):
    """Run four passes and retain each instruction's original index for inspection."""
    rows = [dict(row, original_index=row["index"], optimizer_changed=False) for row in instructions]
    log = []
    # AutoFix can bind names that look like Python literals in the shared TAC.
    if not any(_assignment(row)[0] in {"True", "False", "None"} for row in rows):
        _constant_folding(rows, log)
        _algebraic_simplification(rows, log)
        _propagation(rows, log)
        rows = _dead_temporaries(rows, log)
    original, optimized = len(instructions), len(rows)
    for index, row in enumerate(rows):
        row["index"] = index
    return {"optimized_tac": rows, "optimization_log": log, "optimization_stats": {
        "original_count": original, "optimized_count": optimized,
        "reduction_percent": round((original - optimized) * 100 / original, 2) if original else 0,
    }}
