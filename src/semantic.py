"""Check AutoFix programs with static constant and initialization analysis."""

from __future__ import annotations

import json
import operator
from dataclasses import dataclass, fields
from typing import Literal

from .lexer import Token

from .parser import (
    AssignNode,
    BinOpNode,
    EnvNode,
    Expression,
    IfNode,
    LiteralNode,
    Node,
    PrintNode,
    Program,
    PythonProgram,
    Statement,
    UnaryOpNode,
    VarNode,
    WhileNode,
)


@dataclass(frozen=True)
class Diagnostic:
    severity: Literal["ERROR", "WARNING"]
    code: str
    message: str
    line: int
    ast_node: Node
    suggestion: str | None = None


@dataclass(frozen=True)
class Symbol:
    type: type | None = None
    value: str | int | float | bool | None = None


@dataclass
class SymbolMetadata:
    name: str
    kind: str
    type: str
    scope: str
    initialized: bool
    refs: int
    declared_at: str
    value: str = "Uninitialized"
    size: str = "0 bytes"

    def set_value(self, inferred: str, value: str, *, string_length: int | None = None) -> None:
        self.type = inferred if inferred in _SYMBOL_SIZES or inferred == "str" else "unknown"
        self.value = value
        self.size = _SYMBOL_SIZES.get(self.type, "0 bytes")
        if self.type == "str":
            self.size = ("1 byte/char" if string_length is None else
                         "1 byte" if string_length == 1 else f"{string_length} bytes")


_SYMBOL_SIZES = {"int": "4 bytes", "float": "4 bytes", "bool": "1 byte",
                 "list": "8 bytes", "dict": "8 bytes", "func": "8 bytes"}


def format_symbol_constant(value) -> str:
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    try:
        return repr(value)
    except ValueError:
        return hex(value)


def _autofix_expression_text(node: Expression, *, nested=False) -> str:
    if isinstance(node, LiteralNode):
        return format_symbol_constant(node.value)
    if isinstance(node, EnvNode):
        return f"env({format_symbol_constant(node.name)})"
    if isinstance(node, VarNode):
        return node.name
    if isinstance(node, UnaryOpNode):
        return node.operator + _autofix_expression_text(node.operand, nested=True)
    left = _autofix_expression_text(node.left, nested=True)
    right = _autofix_expression_text(node.right, nested=True)
    expression = f"{left} {node.operator} {right}"
    return f"({expression})" if nested else expression


class SymbolTable(dict[str, Symbol]):
    """Map definitely assigned names to their known types and values."""

    def merge(self, other: SymbolTable) -> SymbolTable:
        """Keep facts that hold on both paths."""
        merged = SymbolTable()
        for name in self.keys() & other.keys():
            left, right = self[name], other[name]
            if left.type is right.type:
                merged[name] = left if left.value == right.value else Symbol(left.type)
            else:
                merged[name] = Symbol()
        return merged


_SECRET_PARTS = ("pass", "pwd", "secret", "token", "key", "auth")


def is_secret_name(name: str) -> bool:
    return any(part in name.casefold() for part in _SECRET_PARTS)


_BINARY_OPERATIONS = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
}
_UNARY_OPERATIONS = {"+": operator.pos, "-": operator.neg}


class SemanticAnalyzer:
    def __init__(self):
        self.symbol_table = SymbolTable()
        self._assignment_values: dict[int, Symbol] | None = None
        self.symbol_metadata: list[SymbolMetadata] = []

    def analyze(self, program: Program, *, identifier_tokens: dict[int, Token] | None = None) -> list[Diagnostic]:
        if isinstance(program, PythonProgram):
            from .python_semantic import PYTHON_BUILTINS, UNKNOWN, PythonAnalysis

            analysis = PythonAnalysis()
            diagnostics, self.symbol_metadata = analysis.analyze(program.syntax, program.source)
            self.symbol_table = SymbolTable.fromkeys(PYTHON_BUILTINS, Symbol())
            self.symbol_table.update(
                (name, Symbol() if value is UNKNOWN else Symbol(type(value), value))
                for name, value in analysis.globals.items()
            )
            return diagnostics
        diagnostics: list[Diagnostic] = []
        self._assignment_values = {} if identifier_tokens is not None else None
        self.symbol_metadata = []
        self.symbol_table = self._block(program.statements, SymbolTable(), diagnostics)
        if identifier_tokens is not None:
            self.symbol_metadata = self._describe_symbols(program, diagnostics, identifier_tokens)
        return diagnostics

    def _describe_symbols(
        self, program: Program, diagnostics: list[Diagnostic], tokens: dict[int, Token],
    ) -> list[SymbolMetadata]:
        records: dict[str, SymbolMetadata] = {}
        declared: set[str] = set()
        bad_reads = {id(issue.ast_node) for issue in diagnostics if issue.code == "ERR001"}

        def location(node: Node) -> str:
            token = tokens.get(id(node))
            return f"L{token.line}:{token.column}" if token is not None else f"L{node.line}:1"

        def visit(node: Node) -> None:
            if isinstance(node, AssignNode):
                visit(node.value)
                declared.add(node.name)
                if node.name not in records:
                    kind = "secret" if is_secret_name(node.name) else "variable"
                    records[node.name] = SymbolMetadata(
                        node.name, kind, "unknown", "Global", True, 0, location(node),
                    )
                entry = records[node.name]
                if entry.initialized:
                    inferred = self._assignment_values.get(id(node), Symbol())
                    if isinstance(node.value, LiteralNode) and inferred.type is None:
                        inferred = Symbol(type(node.value.value), node.value.value)
                    value = inferred.value
                    entry.set_value(
                        inferred.type.__name__ if inferred.type is not None else "unknown",
                        format_symbol_constant(value) if value is not None else _autofix_expression_text(node.value),
                        string_length=len(value) if isinstance(value, str) else None,
                    )
            elif isinstance(node, VarNode):
                entry = records.get(node.name)
                if id(node) in bad_reads:
                    if entry is None or entry.initialized:
                        records[node.name] = SymbolMetadata(
                            node.name, "secret" if is_secret_name(node.name) else "variable", "unknown",
                            "Global", False, entry.refs if entry else 0,
                            location(node) + " (undeclared)",
                        )
                elif entry is not None and node.name in declared:
                    entry.refs += 1
            elif isinstance(node, (IfNode, WhileNode)):
                visit(node.condition)
                branches = (node.then_body, node.else_body) if isinstance(node, IfNode) else (node.body,)
                for branch in branches:
                    if branch is not None:
                        for statement in branch:
                            visit(statement)
            else:
                for field in fields(node):
                    child = getattr(node, field.name)
                    if isinstance(child, Node):
                        visit(child)

        for node in program.statements:
            visit(node)
        return list(records.values())

    @staticmethod
    def _report(
        diagnostics: list[Diagnostic] | None,
        severity: Literal["ERROR", "WARNING"],
        code: str,
        message: str,
        node: Node,
    ) -> None:
        if diagnostics is not None:
            diagnostics.append(Diagnostic(severity, code, message, node.line, node))

    def _block(
        self,
        statements: list[Statement],
        symbols: SymbolTable,
        diagnostics: list[Diagnostic] | None,
    ) -> SymbolTable:
        symbols = SymbolTable(symbols)
        for node in statements:
            if isinstance(node, AssignNode):
                if (
                    is_secret_name(node.name)
                    and isinstance(node.value, LiteralNode)
                    and isinstance(node.value.value, str)
                    and node.value.value != ""
                ):
                    self._report(
                        diagnostics, "WARNING", "SEC001",
                        f"Hardcoded secret assigned to {node.name!r}", node,
                    )
                value = self._expression(node.value, symbols, diagnostics)
                symbols[node.name] = value
                if self._assignment_values is not None and diagnostics is not None:
                    self._assignment_values[id(node)] = value
            elif isinstance(node, PrintNode):
                self._expression(node.value, symbols, diagnostics)
            elif isinstance(node, IfNode):
                condition = self._expression(node.condition, symbols, diagnostics).value
                if condition == 0:
                    self._report(
                        diagnostics, "WARNING", "WARN001",
                        "If condition is statically false, making its body unreachable", node,
                    )
                    symbols = self._block(node.else_body or [], symbols, diagnostics)
                elif condition is not None and bool(condition):
                    symbols = self._block(node.then_body, symbols, diagnostics)
                else:
                    then_symbols = self._block(node.then_body, symbols, diagnostics)
                    else_symbols = self._block(node.else_body or [], symbols, diagnostics)
                    symbols = then_symbols.merge(else_symbols)
            elif isinstance(node, WhileNode):
                symbols = self._loop(node, symbols, diagnostics)
        return symbols

    def _loop(
        self,
        node: WhileNode,
        entry: SymbolTable,
        diagnostics: list[Diagnostic] | None,
    ) -> SymbolTable:
        initial = self._expression(node.condition, entry, None).value
        if initial is not None and not initial:
            self._expression(node.condition, entry, diagnostics)
            return entry

        # A loop header can be reached from entry or from the previous iteration.
        # Merging only loses facts, so this converges without simulating iterations.
        header = entry
        while True:
            body_exit = self._block(node.body, header, None)
            next_header = header.merge(body_exit)
            if next_header == header:
                break
            header = next_header

        if diagnostics is not None:
            loop_diagnostics: list[Diagnostic] = []
            self._expression(node.condition, header, loop_diagnostics)
            self._block(node.body, header, loop_diagnostics)
            if header != entry:
                first_iteration: list[Diagnostic] = []
                self._expression(node.condition, entry, first_iteration)
                self._block(node.body, entry, first_iteration)
                seen = {(item.code, id(item.ast_node)) for item in loop_diagnostics}
                loop_diagnostics.extend(
                    item for item in first_iteration
                    if item.code != "WARN001" and (item.code, id(item.ast_node)) not in seen
                )
            diagnostics.extend(loop_diagnostics)
        return header

    def _expression(
        self,
        node: Expression,
        symbols: SymbolTable,
        diagnostics: list[Diagnostic] | None,
    ) -> Symbol:
        if isinstance(node, LiteralNode):
            return Symbol(type(node.value), node.value)
        if isinstance(node, EnvNode):
            return Symbol(str)
        if isinstance(node, VarNode):
            if node.name in symbols:
                return symbols[node.name]
            self._report(
                diagnostics, "ERROR", "ERR001",
                f"Variable {node.name!r} is used before assignment", node,
            )
            return Symbol()
        if isinstance(node, UnaryOpNode):
            operand = self._expression(node.operand, symbols, diagnostics)
            return self._fold(_UNARY_OPERATIONS[node.operator], operand)

        left = self._expression(node.left, symbols, diagnostics)
        right = self._expression(node.right, symbols, diagnostics)
        if node.operator == "/" and right.value == 0:
            self._report(diagnostics, "ERROR", "ERR002", "Division by zero", node)
            return Symbol()
        return self._fold(_BINARY_OPERATIONS[node.operator], left, right)

    @staticmethod
    def _fold(operation, *operands: Symbol) -> Symbol:
        if any(operand.value is None for operand in operands):
            types = tuple(operand.type for operand in operands)
            if all(kind in (int, float, bool) for kind in types):
                if operation in (operator.eq, operator.ne, operator.lt, operator.gt, operator.le, operator.ge):
                    return Symbol(bool)
                if operation is operator.truediv or float in types:
                    return Symbol(float)
                return Symbol(int)
            return Symbol()
        values = tuple(operand.value for operand in operands)
        if operation is operator.mul and len(values) == 2:
            left, right = values
            if isinstance(right, str):
                left, right = right, left
            if isinstance(left, str) and isinstance(right, int):
                if len(left) * max(0, right) > 16_384:
                    return Symbol(str)
        if any(
            (isinstance(value, str) and len(value) > 16_384)
            or (isinstance(value, int) and value.bit_length() > 4096)
            for value in values
        ):
            return Symbol()
        try:
            value = operation(*values)
        except (ArithmeticError, TypeError, ValueError):
            return Symbol()
        return Symbol(type(value), value)
