"""Parse AutoFix tokens into an abstract syntax tree."""

from __future__ import annotations

import ast
from collections.abc import Sequence
from dataclasses import dataclass, fields
from typing import TextIO

from .lexer import PythonTokenStream, Token
from .python_bridge import recover_python


@dataclass
class Node:
    line: int

    def to_tree(self, severities: dict[int, str], node_id: str = "0") -> dict:
        """Serialize this node and its children for the graphical inspector."""
        children = []
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(value, Node):
                children.append(value.to_tree(severities, f"{node_id}.{len(children)}"))
            elif isinstance(value, list):
                for child in value:
                    children.append(child.to_tree(severities, f"{node_id}.{len(children)}"))

        match self:
            case AssignNode(name=name):
                label = f"{name} = …"
            case BinOpNode(operator=operator) | UnaryOpNode(operator=operator):
                label = f"Operator {operator}"
            case VarNode(name=name) | EnvNode(name=name):
                label = name
            case LiteralNode(value=value):
                label = repr(value)
            case IfNode():
                label = "Conditional"
            case WhileNode():
                label = "Loop"
            case PrintNode():
                label = "Print value"
            case Program(statements=statements):
                count = len(statements)
                label = f"{count} statement{'s' if count != 1 else ''}"
            case _:
                label = type(self).__name__

        severity = severities.get(self.line)
        return {"id": node_id, "type": type(self).__name__, "label": label, "line": self.line,
                "has_error": severity is not None, "severity": severity, "children": children}

    def pretty_print(self, *, file: TextIO | None = None) -> None:
        """Print this node and its children to the given stream or stdout."""
        self._print(0, file=file)

    def _print(self, depth: int, label: str = "", *, file: TextIO | None) -> None:
        indent = "  " * depth
        print(f"{indent}{label}{type(self).__name__} (line {self.line})", file=file)
        for field in fields(self):
            if field.name == "line":
                continue
            value = getattr(self, field.name)
            prefix = f"{indent}  {field.name}:"
            if isinstance(value, Node):
                value._print(depth + 1, f"{field.name}: ", file=file)
            elif isinstance(value, list) and value:
                print(prefix, file=file)
                for child in value:
                    child._print(depth + 2, file=file)
            else:
                print(f"{prefix} {value!r}", file=file)


@dataclass
class Program(Node):
    statements: list[Statement]


@dataclass
class PythonNode(Node):
    syntax: ast.AST
    children: list[PythonNode]

    def to_tree(self, severities: dict[int, str], node_id: str = "0") -> dict:
        label = getattr(self.syntax, "name", None) or getattr(self.syntax, "id", None)
        if isinstance(self.syntax, ast.Constant):
            label = repr(self.syntax.value)
        elif isinstance(self.syntax, ast.arg):
            label = self.syntax.arg
        elif isinstance(self.syntax, (ast.Import, ast.ImportFrom)):
            label = ast.unparse(self.syntax)
        elif isinstance(self.syntax, ast.BinOp):
            label = type(self.syntax.op).__name__
        severity = severities.get(self.line)
        return {"id": node_id, "type": type(self).__name__ if type(self) is not PythonNode else type(self.syntax).__name__,
                "label": label or type(self.syntax).__name__, "line": self.line, "has_error": severity is not None,
                "severity": severity, "children": [child.to_tree(severities, f"{node_id}.{i}")
                                                   for i, child in enumerate(self.children)]}


class FuncDefNode(PythonNode):
    pass


class ReturnNode(PythonNode):
    pass


class ForNode(PythonNode):
    pass


class ImportNode(PythonNode):
    pass


class ListNode(PythonNode):
    pass


class IndexNode(PythonNode):
    pass


class AugAssignNode(PythonNode):
    pass


@dataclass
class PythonProgram(Program):
    syntax: ast.Module
    source: str

    def pretty_print(self, *, file: TextIO | None = None) -> None:
        print(ast.dump(self.syntax, indent=2), file=file)


def _python_node(syntax: ast.AST, line: int = 1) -> PythonNode:
    node_types = {
        ast.FunctionDef: FuncDefNode, ast.AsyncFunctionDef: FuncDefNode, ast.Return: ReturnNode,
        ast.For: ForNode, ast.AsyncFor: ForNode, ast.Import: ImportNode, ast.ImportFrom: ImportNode,
        ast.List: ListNode, ast.Subscript: IndexNode, ast.AugAssign: AugAssignNode,
    }
    line = getattr(syntax, "lineno", line)
    children = [_python_node(child, line) for child in ast.iter_child_nodes(syntax)
                if not isinstance(child, (ast.expr_context, ast.operator, ast.unaryop, ast.boolop, ast.cmpop))]
    return node_types.get(type(syntax), PythonNode)(line, syntax, children)


def python_program(syntax: ast.Module, source: str) -> PythonProgram:
    return PythonProgram(1, [_python_node(node) for node in syntax.body], syntax, source)


@dataclass
class AssignNode(Node):
    name: str
    value: Expression


@dataclass
class BinOpNode(Node):
    left: Expression
    operator: str
    right: Expression


@dataclass
class UnaryOpNode(Node):
    operator: str
    operand: Expression


@dataclass
class IfNode(Node):
    condition: Expression
    then_body: list[Statement]
    else_body: list[Statement] | None


@dataclass
class WhileNode(Node):
    condition: Expression
    body: list[Statement]


@dataclass
class PrintNode(Node):
    value: Expression


@dataclass
class VarNode(Node):
    name: str


@dataclass
class LiteralNode(Node):
    value: str | int | float | bool


@dataclass
class EnvNode(Node):
    name: str


Statement = AssignNode | IfNode | WhileNode | PrintNode
Expression = BinOpNode | UnaryOpNode | VarNode | LiteralNode | EnvNode


class ParserError(SyntaxError):
    def __init__(self, message: str, token: Token, expected: str | None):
        super().__init__(message)
        self.token = token
        self.line = token.line
        self.column = token.column
        self.expected = expected


@dataclass(frozen=True)
class SyntaxDiagnostic:
    message: str
    line: int
    column: int
    severity: str = "ERROR"
    code: str = "SYN001"


class Parser:
    def __init__(self, tokens: Sequence[Token], *, source: str | None = None, language: str | None = None):
        if not tokens or tokens[-1].type != "EOF":
            raise ValueError("Expected a token sequence ending in EOF")
        self.tokens = tokens
        python_tokens = isinstance(tokens, PythonTokenStream)
        self.source = tokens.source if source is None and python_tokens else source
        self.language = language or ("python" if python_tokens else "autofix")
        self.position = 0
        self.spans: dict[int, tuple[int, int]] = {}
        self.identifier_tokens: dict[int, Token] = {}
        self.diagnostics: list[SyntaxDiagnostic] = []
        self.recover = False
        self.recovered_source: str | None = None

    def parse(self, *, recover: bool = False) -> Program:
        self.position = 0
        self.spans.clear()
        self.identifier_tokens.clear()
        self.diagnostics.clear()
        self.recover = recover
        self.recovered_source = None
        if self.language == "python":
            source = self.source or ""
            if recover:
                syntax, self.recovered_source, self.diagnostics = recover_python(source)
                source = self.recovered_source
            else:
                syntax = ast.parse(source)
            return python_program(syntax, source)
        return Program(self.tokens[0].line, self._statements({"EOF"}))

    def _statements(self, stop: set[str]) -> list[Statement]:
        statements = []
        while self._current.type not in stop:
            if self._current.type == ";":
                self._take()
                continue
            start = self.position
            try:
                statements.append(self._statement())
            except ParserError as error:
                if not self.recover:
                    raise
                self._record(error)
                self._synchronize(start, stop)
        return statements

    def _record(self, error: ParserError) -> None:
        self.diagnostics.append(SyntaxDiagnostic(str(error), error.line, error.column))

    def _synchronize(self, start: int, stop: set[str]) -> None:
        line = self.tokens[start].line
        while self._current.type not in stop:
            if self._current.type == ";":
                self._take()
                return
            if self.position > start and self._current.line > line:
                return
            self._take()

    @property
    def _current(self) -> Token:
        return self.tokens[self.position]

    def _take(self) -> Token:
        token = self._current
        self.position += 1
        return token

    def _expect(self, kind: str) -> Token:
        if self._current.type != kind:
            raise self._error(f"Expected {kind!r}", kind)
        return self._take()

    def _error(self, message: str, expected: str | None = None) -> ParserError:
        token = self._current
        found = ("end of input" if token.type == "EOF" else
                 "string literal" if token.type == "STRING" else repr(token.value))
        return ParserError(
            f"{message}, found {found} at line {token.line}, column {token.column}",
            token, expected,
        )

    def _statement(self) -> Statement:
        start = self.position
        node = self._read_statement()
        self.spans[id(node)] = (start, self.position)
        return node

    def _read_statement(self) -> Statement:
        token = self._current
        if token.type in {"IDENTIFIER", "let", "var"}:
            if token.type != "IDENTIFIER":
                self._take()
            name = self._expect("IDENTIFIER")
            self._expect("=")
            node = AssignNode(token.line, name.value, self._expression())
            self.identifier_tokens[id(node)] = name
            return node
        if token.type == "print":
            self._take()
            return PrintNode(token.line, self._parenthesized_expression())
        if token.type == "while":
            self._take()
            condition = self._parenthesized_expression()
            return WhileNode(token.line, condition, self._block())
        if token.type == "if":
            self._take()
            condition = self._parenthesized_expression()
            then_body = self._block()
            else_body = None
            if self._current.type == "else":
                self._take()
                else_body = self._block()
            return IfNode(token.line, condition, then_body, else_body)
        raise self._error("Expected a statement", "statement")

    def _block(self) -> list[Statement]:
        self._expect("{")
        statements = self._statements({"}", "else", "EOF"})
        if self.recover and self._current.type != "}":
            self._record(self._error("Expected '}'", "}"))
        else:
            self._expect("}")
        return statements

    def _parenthesized_expression(self) -> Expression:
        self._expect("(")
        value = self._expression()
        self._expect(")")
        return value

    def _expression(self) -> Expression:
        return self._binary(self._comparison, ("==", "!="))

    def _comparison(self) -> Expression:
        return self._binary(self._sum, ("<", ">", "<=", ">="))

    def _sum(self) -> Expression:
        return self._binary(self._product, ("+", "-"))

    def _product(self) -> Expression:
        return self._binary(self._unary, ("*", "/"))

    def _binary(self, parse_operand, operators: tuple[str, ...]) -> Expression:
        start = self.position
        left = parse_operand()
        while self._current.type in operators:
            operator = self._take()
            left = BinOpNode(operator.line, left, operator.type, parse_operand())
            self.spans[id(left)] = (start, self.position)
        return left

    def _unary(self) -> Expression:
        start = self.position
        if self._current.type in {"+", "-"}:
            operator = self._take()
            node = UnaryOpNode(operator.line, operator.type, self._unary())
        else:
            node = self._primary()
        self.spans[id(node)] = (start, self.position)
        return node

    def _primary(self) -> Expression:
        token = self._current
        if token.type in {"NUMBER", "STRING"}:
            self._take()
            return LiteralNode(token.line, token.value)
        if token.type in {"true", "false"}:
            self._take()
            return LiteralNode(token.line, token.type == "true")
        if token.type == "IDENTIFIER":
            self._take()
            if token.value == "env" and self._current.type == "(":
                self._take()
                name = self._expect("STRING")
                self._expect(")")
                return EnvNode(token.line, name.value)
            node = VarNode(token.line, token.value)
            self.identifier_tokens[id(node)] = token
            return node
        if token.type == "(":
            return self._parenthesized_expression()
        raise self._error("Expected an expression", "expression")
