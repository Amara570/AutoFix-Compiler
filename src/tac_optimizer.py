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
_REFERENCES = re.compile(r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|([^\W\d]\w*)""")
_BRANCH = re.compile(r"(IF\w* )(.+)( GOTO \S+)", re.DOTALL | re.IGNORECASE)
_TAC_PREFIX = re.compile(r"^(?:CALL|PARAM|RETURN|ITER|NEXT|RAISE) ", re.IGNORECASE)
_AMBIGUOUS_FLOAT = re.compile(r"\b(?:inf|nan)\b")
_BOUNDARIES = {"LABEL", "JUMP", "COND_JUMP", "FUNC_BEGIN", "FUNC_END", "RETURN", "IMPORT", "PYTHON"}


def _expression(text):
    if (not text.isascii() and unicodedata.normalize("NFKC", text) != text) or _AMBIGUOUS_FLOAT.search(text):
        return None
    return _parse_expression(text)


def _parse_expression(text):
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


def _read_names(text, node=None):
    if node is None and unicodedata.normalize("NFKC", text) == text:
        node = _parse_expression(text)
    if node is not None:
        return {part.id for part in ast.walk(node)
                if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load)}
    # Opaque instructions can contain reads that aren't Python expressions.
    return set(filter(None, _REFERENCES.findall(text)))


def _reads(row, target, rhs):
    op, instruction = row["op"], row["instruction"]
    if op in {"LABEL", "JUMP", "FUNC_BEGIN", "FUNC_END", "IMPORT"}:
        return set()
    if op == "COND_JUMP":
        branch = _BRANCH.fullmatch(instruction)
        if branch:
            return _read_names(branch[2])
    if op in {"CALL", "PARAM"} and instruction.startswith("PARAM "):
        argument = instruction.removeprefix("PARAM ")
        if unicodedata.normalize("NFKC", argument) == argument:
            return _read_names(argument, _parse_expression(f"(lambda: None)({argument})"))
        return _read_names(argument)
    text = rhs if target is not None else instruction
    if op == "ASSIGN" and target is None:
        lhs, separator, rhs = instruction.partition(" = ")
        if separator:
            try:
                destination = ast.parse(f"{lhs} = None").body[0].targets[0]
            except (SyntaxError, ValueError, RecursionError):
                return _read_names(instruction)
            return _read_names(lhs, destination) | _read_names(rhs)
    if op in {"CALL", "RETURN", "PYTHON"}:
        text = _TAC_PREFIX.sub("", text)
    if op == "ASSIGN" and text.startswith(("CONCAT ", "FORMAT ")) and _parse_expression(text) is None:
        text = text.split(" ", 1)[1]
    return _read_names(text)


def _parameter_declarations(rows):
    for position, row in enumerate(rows):
        if row["op"] != "FUNC_BEGIN":
            continue
        end = position + 1
        while end < len(rows) and rows[end]["op"] == "PARAM":
            end += 1
        # Python IR uses PARAM for both formal parameters and call arguments.
        # If the function starts with a call, its arity identifies the trailing arguments.
        declaration_end = end
        if end < len(rows) and rows[end]["op"] == "CALL":
            call = re.fullmatch(r"(?:\w+ = )?CALL .+, (\d+)", rows[end]["instruction"])
            if call:
                declaration_end = max(position + 1, end - int(call[1]))
        yield from range(position + 1, declaration_end)


def get_used_vars(instructions):
    """Return the names read by the supplied TAC dictionaries."""
    declarations = set(_parameter_declarations(instructions))
    return {name for position, row in enumerate(instructions) if position not in declarations
            for name in _reads(row, *_assignment(row))}


def _function_ends(rows):
    functions = []
    ends = {}
    for position, row in enumerate(rows):
        if row["op"] == "FUNC_BEGIN":
            functions.append(position)
        elif row["op"] == "FUNC_END" and functions:
            ends[functions.pop()] = position
    return ends


def _successors(rows, function_ends):
    labels = {row["instruction"].split()[-1].rstrip(":"): position
              for position, row in enumerate(rows) if row["op"] == "LABEL"}
    for position, row in enumerate(rows):
        op = row["op"]
        following = function_ends.get(position, position) + 1
        edges = []
        if op not in {"JUMP", "RETURN", "FUNC_END"} and following < len(rows):
            edges.append(following)
        if op in {"JUMP", "COND_JUMP"}:
            destination = labels.get(row["instruction"].split()[-1])
            if destination is not None:
                edges.append(destination)
        yield edges


def _has_exception_regions(rows):
    return any(row["op"] == "PYTHON" and row["instruction"].startswith("TRY_BEGIN ")
               for row in rows)


def _remove_unreachable(rows, log):
    simplified = []
    for row in rows:
        branch = _BRANCH.fullmatch(row["instruction"]) if row["op"] == "COND_JUMP" else None
        if branch:
            prefix, condition, jump = branch.groups()
            guard = prefix.strip().upper()
            value = _literal(_expression(condition))
            if guard in {"IF", "IF_TRUE", "IF_FALSE"} and value is not _MISSING:
                taken = bool(value) == (guard != "IF_FALSE")
                _record(log, row, "Unreachable Branch Removal", jump.strip() if taken else "",
                        "Simplified a jump with a constant condition.", "JUMP")
                if not taken:
                    continue
        simplified.append(row)

    # Exception handlers and finally blocks have implicit incoming edges.
    if not simplified or _has_exception_regions(simplified):
        return simplified

    function_ends = _function_ends(simplified)
    successors = list(_successors(simplified, function_ends))
    reachable = set()
    pending = [0]
    while pending:
        position = pending.pop()
        if position in reachable:
            continue
        reachable.add(position)
        pending.extend(successors[position])
        if position in function_ends:
            pending.extend((position + 1, function_ends[position]))

    remaining = []
    for position, row in enumerate(simplified):
        if position in reachable:
            remaining.append(row)
        else:
            _record(log, row, "Unreachable Branch Removal", "",
                    "Removed an unreachable instruction.")
    return remaining


def _dead_stores(rows, log):
    assignments = [_assignment(row) for row in rows]
    declarations = set(_parameter_declarations(rows))
    reads = [set() if position in declarations else _reads(row, *assignments[position])
             for position, row in enumerate(rows)]
    successors = list(_successors(rows, _function_ends(rows)))
    predecessors = [[] for _ in rows]
    for position, edges in enumerate(successors):
        for successor in edges:
            predecessors[successor].append(position)

    live_in = [set() for _ in rows]
    live_out = [set() for _ in rows]
    pending = deque(reversed(range(len(rows))))
    queued = set(pending)
    while pending:
        position = pending.popleft()
        queued.remove(position)
        target, _ = assignments[position]
        outgoing = set().union(*(live_in[successor] for successor in successors[position]))
        live_out[position] = outgoing
        incoming = reads[position] | (outgoing - {target})
        if incoming != live_in[position]:
            live_in[position] = incoming
            for predecessor in predecessors[position]:
                if predecessor not in queued:
                    pending.append(predecessor)
                    queued.add(predecessor)

    # Function bodies may read bindings from enclosing scopes. The TAC does
    # not encode captures or the exceptional edges of opaque Python regions.
    scopes = [None]
    parents = {}
    scope_reads = defaultdict(set)
    bindings = defaultdict(set)
    row_scopes = []
    for position, row in enumerate(rows):
        if row["op"] == "FUNC_BEGIN":
            parents[position] = scopes[-1]
            scopes.append(position)
        scope = scopes[-1]
        row_scopes.append(scope)
        scope_reads[scope].update(reads[position])
        target = assignments[position][0]
        if target is not None:
            bindings[scope].add(target)
        elif position in declarations:
            bindings[scope].add(row["instruction"].removeprefix("PARAM "))
        if row["op"] == "FUNC_END" and len(scopes) > 1:
            scopes.pop()
    captured = defaultdict(set)
    for scope in parents:
        for name in scope_reads[scope] - bindings[scope]:
            owner = parents[scope]
            while owner is not None and name not in bindings[owner]:
                owner = parents[owner]
            captured[owner].add(name)
    opaque_reads = get_used_vars(rows) if _has_exception_regions(rows) else set()

    external_bindings = set().union(*(names for row, names in zip(rows, reads)
                                      if row["op"] == "PYTHON"
                                      and row["instruction"].startswith(("global ", "nonlocal "))))

    remaining = []
    for position, row in enumerate(rows):
        target, rhs = assignments[position]
        if (target is not None and row["op"] in {"ASSIGN", "BINOP", "PYTHON"}
                and target not in live_out[position] and target not in opaque_reads
                and target not in external_bindings
                and target not in captured[row_scopes[position]]
                and _side_effect_free(_parse_expression(rhs) or _parse_expression(rhs.removeprefix("CONCAT ")))):
            _record(log, row, "Dead Code Elimination", "",
                    f"Dead Code Elimination: removed unused assignment to '{target}'")
        else:
            remaining.append(row)
    return remaining


def _side_effect_free(node):
    if node is None:
        return False
    return not any(isinstance(part, (ast.Call, ast.Await, ast.Yield, ast.YieldFrom,
                                     ast.NamedExpr, ast.comprehension))
                   for part in ast.walk(node))


def optimize_tac(instructions):
    """Optimize to a fixed point and retain each instruction's original index for inspection."""
    rows = [dict(row, original_index=row["index"], optimizer_changed=False) for row in instructions]
    log = []
    # AutoFix can bind names that look like Python literals in the shared TAC.
    if not any(_assignment(row)[0] in {"True", "False", "None"} for row in rows):
        changed = True
        while changed:
            previous_changes = len(log)
            _constant_folding(rows, log)
            _algebraic_simplification(rows, log)
            _propagation(rows, log)
            rows = _remove_unreachable(rows, log)
            rows = _dead_stores(rows, log)
            changed = len(log) != previous_changes
    original, optimized = len(instructions), len(rows)
    for index, row in enumerate(rows):
        row["index"] = index
    return {"optimized_tac": rows, "optimization_log": log, "optimization_stats": {
        "original_count": original, "optimized_count": optimized,
        "reduction_percent": round((original - optimized) * 100 / original, 2) if original else 0,
    }}
