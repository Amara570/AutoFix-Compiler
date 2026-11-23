"""Apply source-local repairs to Python while preserving unaffected text."""

import ast
import re
from textwrap import dedent, indent

from .parser import python_program
from .python_bridge import char_column
from .semantic import SemanticAnalyzer


def repair_python(source):
    from .ai_fixer import FixResult

    seen = {source}
    try:
        program = analyze_python(source)
    except (SyntaxError, ValueError):
        return None
    issues = SemanticAnalyzer().analyze(program)
    for _ in range(3):
        before = source
        # Scope and spans can shift even within a pass, so recheck each edit.
        for _ in range(min(len(issues), 32)):
            parents = {child: node for node in ast.walk(program.syntax) for child in ast.iter_child_nodes(node)}
            for issue in sorted(issues, key=lambda issue: issue.code != "WARN001"):
                candidate = edit(source, program.syntax, parents, issue)
                if not candidate or candidate in seen:
                    continue
                try:
                    updated = analyze_python(candidate)
                except (SyntaxError, ValueError, UnicodeError):
                    continue
                seen.add(candidate)
                source, program = candidate, updated
                issues = SemanticAnalyzer().analyze(program)
                break
            else:
                break
        if not issues or before == source:
            break
    return FixResult(source, program, issues)


def analyze_python(source):
    tree = ast.parse(source, filename="<autofix>")
    compile(tree, "<autofix>", "exec")
    return python_program(tree, source)


def repair_runtime_division(program, line):
    """Repair a runtime zero divisor when the failing source line is unambiguous."""
    operations = [node for node in ast.walk(program.syntax)
                  if isinstance(node, (ast.BinOp, ast.AugAssign))
                  and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod))
                  and node.lineno <= line <= node.end_lineno]
    if len(operations) != 1:
        return None
    operation = operations[0]
    lines = program.source.split("\n")
    region(lines, operation.right if isinstance(operation, ast.BinOp) else operation.value, "1")
    return repair_python("\n".join(lines))


def region(lines, node, replacement):
    first, last = node.lineno - 1, node.end_lineno - 1
    start, end = char_column(lines[first], node.col_offset), char_column(lines[last], node.end_col_offset)
    lines[first:last + 1] = [lines[first][:start] + replacement + lines[last][end:]]


def edit(source, tree, parents, issue):
    lines = source.split("\n")
    node = issue.ast_node.syntax
    match issue.code:
        case "ERR002":
            region(lines, node.right if isinstance(node, ast.BinOp) else node.value, "1")
        case "ERR001":
            if issue.suggestion:
                region(lines, node, issue.suggestion)
                return "\n".join(lines)
            owner = node
            while owner in parents and not isinstance(owner, ast.stmt):
                owner = parents[owner]
            if not isinstance(owner, ast.stmt):
                return None
            row = owner.lineno - 1
            start = char_column(lines[row], owner.col_offset)
            prefix = lines[row][:start]
            parent = parents.get(node)
            default = "[]" if isinstance(parent, ast.Subscript) and parent.value is node else "0"
            initialization = f"{node.id} = {default}"
            if not prefix.strip():
                lines.insert(row, prefix + initialization)
            elif isinstance(owner, ast.If) and lines[row].lstrip().startswith("elif "):
                return None
            else:
                lines[row] = prefix + initialization + "; " + lines[row][start:]
        case "SEC001":
            owner = node
            while owner in parents and not isinstance(owner, ast.stmt):
                owner = parents[owner]
            if not isinstance(owner, (ast.Assign, ast.AnnAssign)) or owner.value is None:
                return None
            names = {item.id for item in ast.walk(tree) if isinstance(item, ast.Name)}
            module = "os" if "os" not in names else "autofix_os"
            while module in names:
                module += "_"
            existing = [alias.asname or alias.name for item in tree.body if isinstance(item, ast.Import)
                        for alias in item.names if alias.name == "os"]
            if "os" in existing and not any(isinstance(item, ast.Name) and item.id == "os"
                                            and isinstance(item.ctx, ast.Store) for item in ast.walk(tree)):
                module = "os"
            region(lines, owner.value, f'{module}.getenv("{node.id.upper()}")')
            if module not in existing:
                preamble = 0
                for item in tree.body:
                    is_doc = item is tree.body[0] and isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str)
                    if is_doc or (isinstance(item, ast.ImportFrom) and item.module == "__future__"):
                        preamble = item.end_lineno
                    else:
                        break
                if preamble == 0:
                    preamble = tree.body[0].lineno - 1
                    if isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and tree.body[0].decorator_list:
                        preamble = tree.body[0].decorator_list[0].lineno - 1
                lines.insert(preamble, "import os" if module == "os" else f"import os as {module}")
        case "WARN001":
            return strip_dead_branch(source, lines, parents, node)
        case _:
            return None
    return "\n".join(lines)


def strip_dead_branch(source, lines, parents, node):
    row = node.lineno - 1
    leading = re.match(r"[ \t]*", lines[row])[0]
    if lines[row].lstrip().startswith("elif "):
        if not node.orelse:
            del lines[row:node.end_lineno]
        elif lines[node.orelse[0].lineno - 1].lstrip().startswith("elif "):
            del lines[row:node.orelse[0].lineno - 1]
        else:
            # The final else belongs to the surviving preceding if or elif.
            end = next((index for index in range(node.body[-1].end_lineno, node.orelse[0].lineno)
                        if lines[index].startswith(leading + "else")), None)
            if end is None:
                return None
            del lines[row:end]
        return "\n".join(lines)
    if node.orelse:
        first = node.orelse[0]
        first_row = first.lineno - 1
        if lines[first_row].lstrip().startswith("elif "):
            replacement = lines[first_row:node.end_lineno]
            replacement[0] = leading + replacement[0].lstrip()[2:]
        elif lines[first_row][:char_column(lines[first_row], first.col_offset)].strip():
            replacement = [leading + ast.unparse(item) for item in node.orelse]
        else:
            replacement = indent(dedent("\n".join(lines[first_row:node.end_lineno])), leading).split("\n")
    else:
        parent = parents[node]
        only_statement = any(isinstance(value, list) and value == [node] for _, value in ast.iter_fields(parent))
        replacement = [leading + "pass"] if only_statement and not isinstance(parent, ast.Module) else []
    lines[row:node.end_lineno] = replacement
    return "\n".join(lines)
