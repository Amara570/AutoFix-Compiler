"""Generate Python source from a verified AutoFix AST."""

import keyword
import math
import unicodedata

from .parser import (
    AssignNode,
    BinOpNode,
    EnvNode,
    Expression,
    IfNode,
    LiteralNode,
    PrintNode,
    Program,
    PythonProgram,
    Statement,
    UnaryOpNode,
    VarNode,
    WhileNode,
)


class CodeGenerator:
    def generate(self, program: Program) -> str:
        """Return executable Python source."""
        if isinstance(program, PythonProgram):
            return program.source.rstrip() + "\n"
        self._uses_environment = False
        lines = self._block(program.statements, depth=0)
        if self._uses_environment:
            lines[:0] = ["import os", ""]
        return "\n".join(lines) + "\n"

    def _block(self, statements: list[Statement], depth: int) -> list[str]:
        indent = "    " * depth
        lines: list[str] = []
        for node in statements:
            if isinstance(node, AssignNode):
                lines.append(f"{indent}{self._identifier(node.name)} = {self._expression(node.value)}")
            elif isinstance(node, PrintNode):
                lines.append(f"{indent}print({self._expression(node.value)})")
            elif isinstance(node, IfNode):
                lines.append(f"{indent}if {self._expression(node.condition)}:")
                lines.extend(self._block(node.then_body, depth + 1))
                if node.else_body is not None:
                    lines.append(f"{indent}else:")
                    lines.extend(self._block(node.else_body, depth + 1))
            elif isinstance(node, WhileNode):
                lines.append(f"{indent}while {self._expression(node.condition)}:")
                lines.extend(self._block(node.body, depth + 1))
            else:
                raise TypeError(f"Unsupported statement {type(node).__name__}")
        return lines or [f"{indent}pass"]

    def _expression(self, node: Expression) -> str:
        if isinstance(node, EnvNode):
            self._uses_environment = True
            return f"os.getenv({node.name!r})"
        if isinstance(node, VarNode):
            return self._identifier(node.name)
        if isinstance(node, LiteralNode):
            if isinstance(node.value, float) and math.isinf(node.value):
                return "-1e309" if node.value < 0 else "1e309"
            return repr(node.value)
        if isinstance(node, UnaryOpNode):
            return f"({node.operator}{self._expression(node.operand)})"
        if isinstance(node, BinOpNode):
            left = self._expression(node.left)
            right = self._expression(node.right)
            return f"({left} {node.operator} {right})"
        raise TypeError(f"Unsupported expression {type(node).__name__}")

    @staticmethod
    def _identifier(name: str) -> str:
        # Python normalizes identifiers, so encode noncanonical names to avoid collisions.
        if (
            not name.isidentifier()
            or keyword.iskeyword(name)
            or name == "print"
            or name == "os"
            or name.startswith(("_af_", "__"))
            or unicodedata.normalize("NFKC", name) != name
        ):
            return "_af_" + name.encode("utf-8").hex()
        return name
