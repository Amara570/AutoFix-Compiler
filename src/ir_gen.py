"""Lower AutoFix programs to linear three-address code."""

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Literal

from .parser import (
    AssignNode, BinOpNode, EnvNode, Expression, IfNode, LiteralNode, Node,
    PrintNode, Program, PythonProgram, Statement, UnaryOpNode, VarNode, WhileNode,
)


Op = Literal["ASSIGN", "BINOP", "LABEL", "JUMP", "COND_JUMP", "CALL",
             "FUNC_BEGIN", "PARAM", "RETURN", "FUNC_END", "IMPORT", "PYTHON"]


@dataclass(frozen=True)
class Instruction:
    index: int
    op: Op
    instruction: str
    source_line: int
    is_optimized: bool
    temporary: bool = False


def repaired_line_map(original: str, repaired: str) -> dict[int, tuple[int, bool]]:
    """Map repaired lines to editor lines and flag additions and replacements."""
    before, after = original.split("\n"), repaired.split("\n")
    mapping = {}
    for change, start, stop, first, last in SequenceMatcher(
        None, [line.lstrip() for line in before], [line.lstrip() for line in after],
        autojunk=False,
    ).get_opcodes():
        for row in range(first, last):
            # Inserted lines use the nearest following original line, or the last at EOF.
            original_row = min(start + row - first, max(start, stop - 1), len(before) - 1)
            mapping[row + 1] = (original_row + 1, change != "equal" or before[original_row] != after[row])
    return mapping


class IRGenerator:
    def generate(
        self, program: Program, line_map: dict[int, tuple[int, bool]] | None = None,
    ) -> list[dict]:
        if isinstance(program, PythonProgram):
            from .python_ir import PythonIRGenerator

            return PythonIRGenerator().generate_python(program.syntax, line_map)
        self._instructions: list[Instruction] = []
        self._lines = line_map or {}
        self._next_temp = self._next_label = 0
        self._names: set[str] = set()
        self._temporaries: set[str] = set()
        self._collect_names(program)
        self._block(program.statements)
        return [asdict(instruction) for instruction in self._instructions]

    def _collect_names(self, node: Node) -> None:
        if isinstance(node, (AssignNode, VarNode)):
            self._names.add(node.name)
        for value in vars(node).values():
            if isinstance(value, Node):
                self._collect_names(value)
            elif isinstance(value, list):
                for child in value:
                    self._collect_names(child)

    def _temp(self) -> str:
        while f"t{self._next_temp}" in self._names:
            self._next_temp += 1
        name = f"t{self._next_temp}"
        self._next_temp += 1
        self._temporaries.add(name)
        return name

    def _label(self) -> str:
        name = f"L{self._next_label}"
        self._next_label += 1
        return name

    def _emit(self, op: Op, instruction: str, line: int) -> None:
        source_line, optimized = self._lines.get(line, (line, False))
        target, assignment, _ = instruction.partition(" = ")
        temporary = bool(assignment and target in self._temporaries)
        self._instructions.append(Instruction(
            len(self._instructions), op, instruction, source_line, optimized, temporary,
        ))

    def _block(self, statements: list[Statement]) -> None:
        for node in statements:
            self._statement(node)

    def _statement(self, node: Statement) -> None:
        line = node.line
        match node:
            case AssignNode(name=name, value=value):
                self._emit("ASSIGN", f"{name} = {self._expression(value)}", line)
            case PrintNode(value=value):
                self._emit("CALL", f"PARAM {self._expression(value)}", line)
                self._emit("CALL", "CALL print, 1", line)
            case IfNode(condition=condition, then_body=then_body, else_body=else_body):
                alternate = self._label()
                end = alternate if else_body is None else self._label()
                self._branch(condition, alternate, line)
                self._block(then_body)
                if else_body is not None:
                    self._emit("JUMP", f"GOTO {end}", line)
                    self._emit("LABEL", f"LABEL {alternate}:", line)
                    self._block(else_body)
                self._emit("LABEL", f"LABEL {end}:", line)
            case WhileNode(condition=condition, body=body):
                start, end = self._label(), self._label()
                self._emit("LABEL", f"LABEL {start}:", line)
                self._branch(condition, end, line)
                self._block(body)
                self._emit("JUMP", f"GOTO {start}", line)
                self._emit("LABEL", f"LABEL {end}:", line)

    def _branch(self, condition: Expression, target: str, line: int) -> None:
        value = self._expression(condition)
        if isinstance(condition, (VarNode, LiteralNode)):
            temp = self._temp()
            self._emit("ASSIGN", f"{temp} = {value}", condition.line)
            value = temp
        self._emit("COND_JUMP", f"IF_FALSE {value} GOTO {target}", line)

    def _expression(self, node: Expression) -> str:
        match node:
            case VarNode(name=name):
                return name
            case LiteralNode(value=value):
                return repr(value)
            case EnvNode(name=name):
                temp = self._temp()
                self._emit("CALL", f"PARAM {name!r}", node.line)
                self._emit("CALL", f"{temp} = CALL env, 1", node.line)
            case UnaryOpNode(operator=operator, operand=operand):
                value = self._expression(operand)
                temp = self._temp()
                self._emit("ASSIGN", f"{temp} = {operator}{value}", node.line)
            case BinOpNode(left=left, operator=operator, right=right):
                lhs, rhs = self._expression(left), self._expression(right)
                temp = self._temp()
                self._emit("BINOP", f"{temp} = {lhs} {operator} {rhs}", node.line)
            case _:
                raise TypeError(f"Unsupported expression {type(node).__name__}")
        return temp
