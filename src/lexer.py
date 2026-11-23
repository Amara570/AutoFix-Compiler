"""Tokenize AutoFix source text."""

import ast
import re
import tokenize
from dataclasses import dataclass

from .python_bridge import python_tokens, tokenize_python

@dataclass(frozen=True)
class Token:
    type: str
    value: str | int | float | None
    line: int
    column: int
    start: int | None = None
    end: int | None = None


class PythonTokenStream(list[Token]):
    def __init__(self, tokens: list[Token], source: str):
        super().__init__(tokens)
        self.source = source


class LexerError(SyntaxError):
    def __init__(self, message: str, line: int, column: int):
        super().__init__(f"{message} at line {line}, column {column}")
        self.line = line
        self.column = column


_KEYWORDS = {"if", "else", "while", "print", "let", "var", "true", "false"}
_TOKEN = re.compile(
    r'(?P<SPACE>[^\S\r\n]+)|(?P<NEWLINE>\r\n|[\r\n])'
    r'|(?P<NUMBER>[0-9]+(?:\.[0-9]*)?|\.[0-9]+)'
    r'|(?P<IDENTIFIER>[^\W\d]\w*)'
    r'|(?P<STRING>"(?:[^"\\\r\n]|\\[^\r\n])*"|\'(?:[^\'\\\r\n]|\\[^\r\n])*\')'
    r'|(?P<COMMENT>(?:\#|//)[^\r\n]*)'
    r'|(?P<SYMBOL>==|!=|<=|>=|[+*/<>=(){};-])'
)
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"', "'": "'"}
_COLON_HEADERS = re.compile(r"^[ \t]*(?:def|if|elif|else|for|while|class|try|except|finally|with)\b", re.M)


def detect_language(source: str) -> str:
    lines = source.split("\n")
    if lines and re.match(r"^#!.*\bpython(?:[0-9.]*)?\b", lines[0]):
        return "python"
    python = False
    assigned = set()
    comment_row = 0
    try:
        line = []
        for token in python_tokens(source):
            if token.start[0] == comment_row and token.type not in (tokenize.NEWLINE, tokenize.NL):
                continue
            if token.type in (tokenize.NEWLINE, tokenize.NL):
                if token.type == tokenize.NEWLINE or not line:
                    line = []
                continue
            if token.type == tokenize.OP and token.string == ":" and line:
                if line[0] in {"if", "elif", "else", "while", "for", "def", "class", "try",
                               "except", "finally", "with", "match", "case", "async"}:
                    python = True
            if token.type == tokenize.NAME and token.string in {
                "def", "elif", "for", "return", "import", "from", "True", "False", "None",
                "and", "or", "not", "lambda", "class", "assert", "raise", "yield",
            } and not (not line and re.match(r"\s*=", lines[token.end[0] - 1][token.end[1]:])):
                python = True
            if token.type == tokenize.OP and token.string in {"{", "}"}:
                if token.string == "{" and (
                    line == ["else"] or line == ["}", "else"]
                    or (line and line[0] in {"if", "while"} and line[-1] == ")")
                ):
                    return "autofix"
                python = True
            if token.type == tokenize.OP and token.string in {"%", "**", "[", "]", "+=", "-=", "*=", "/=", "<<", ">>", "&", "|", "^", "~", ":="}:
                python = True
            if token.type == tokenize.OP and token.string == "=" and len(line) == 1:
                assigned.add(line[0])
            if token.type == tokenize.OP and token.string == "//":
                remainder = lines[token.end[0] - 1][token.end[1]:].lstrip()
                if line and (re.match(r"[+\-.(\d]", remainder) or remainder in assigned):
                    python = True
                else:
                    # This may be an .af line comment. Ignore its apparent Python tokens.
                    comment_row = token.start[0]
                    line = []
                    continue
            if token.type == tokenize.NAME and token.string in {"let", "var"} and not line:
                if re.match(r"\s+[^\W\d]\w*\s*=", lines[token.end[0] - 1][token.end[1]:]):
                    return "autofix"
            if token.type == getattr(tokenize, "FSTRING_START", -1) or (
                token.type == tokenize.STRING and (
                    token.string[0] not in {"'", '"'} or token.string.startswith(('"""', "'''"))
                )
            ):
                python = True
            if token.type == tokenize.NUMBER and not re.fullmatch(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+", token.string):
                python = True
            if token.type not in {tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT}:
                line.append(token.string)
    except (SyntaxError, tokenize.TokenError):
        pass
    if python:
        return "python"
    # Prefer .af where both languages accept the same text.
    if _COLON_HEADERS.search(source) or re.search(r"[,(.:@=]|^\s*pass\b", source, re.M):
        try:
            tree = ast.parse(source)
            if any(isinstance(node, (ast.Attribute, ast.Tuple, ast.Dict, ast.Set, ast.Pass, ast.IfExp, ast.AnnAssign))
                   or isinstance(node, ast.Assign) and len(node.targets) > 1
                   or isinstance(node, ast.Call) and (
                       not isinstance(node.func, ast.Name)
                       or node.func.id not in {"print", "env"}
                       or len(node.args) != 1
                       or node.keywords
                   ) for node in ast.walk(tree)):
                return "python"
        except SyntaxError as error:
            if error.msg == "expected ':'":
                return "python"
        except (ValueError, RecursionError):
            pass
    return "autofix"


def token_end(line: str, token: Token) -> int:
    """Return the exclusive, zero-based end column in the original line."""
    return _TOKEN.match(line, token.column - 1).end()


class Tokenizer:
    def __init__(self, source: str, language: str | None = None):
        self.source = source
        self.language = language or detect_language(source)
        self.diagnostics: list[LexerError] = []

    def tokenize(self, *, recover: bool = False) -> list[Token]:
        if self.language == "python":
            tokens, self.diagnostics = tokenize_python(self.source)
            if self.diagnostics and not recover:
                raise self.diagnostics[0]
            return tokens
        tokens = []
        self.diagnostics.clear()
        offset = 0
        line = column = 1
        while offset < len(self.source):
            match = _TOKEN.match(self.source, offset)
            if match is None:
                char = self.source[offset]
                message = "Unterminated string" if char in "\"'" else f"Unexpected character {char!r}"
                error = LexerError(message, line, column)
                if not recover:
                    raise error
                self.diagnostics.append(error)
                skipped = len(re.match(r"[^\r\n]+", self.source[offset:])[0]) if char in "\"'" else 1
                offset += skipped
                column += skipped
                continue

            kind = match.lastgroup
            lexeme = match.group()
            if kind == "NEWLINE":
                line += 1
                column = 1
            else:
                if kind not in {"SPACE", "COMMENT"}:
                    value = lexeme
                    if kind == "NUMBER":
                        try:
                            value = float(lexeme) if "." in lexeme else int(lexeme)
                        except ValueError:
                            error = LexerError("Integer literal exceeds the compiler limit", line, column)
                            if not recover:
                                raise error from None
                            self.diagnostics.append(error)
                            column += len(lexeme)
                            offset = match.end()
                            continue
                    elif kind == "STRING":
                        value = re.sub(
                            r"\\(.)", lambda escape: _ESCAPES.get(escape[1], escape[0]),
                            lexeme[1:-1],
                        )
                    elif kind == "SYMBOL" or lexeme in _KEYWORDS:
                        kind = lexeme
                    tokens.append(Token(kind, value, line, column, offset, match.end()))
                column += len(lexeme)
            offset = match.end()

        tokens.append(Token("EOF", None, line, column, offset, offset))
        return tokens
