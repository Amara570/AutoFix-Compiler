"""Native Python tokens and localized syntax recovery for the studio."""

import ast
from bisect import bisect_right
import io
import keyword
import re
import tokenize
from uuid import uuid4


_DELIMITERS = {"[": "LBRACKET", "]": "RBRACKET", ",": "COMMA"}
_CLOSERS = {"(": ")", "[": "]", "{": "}"}
_MAX_SYNTAX_EDITS = 32


def python_tokens(source):
    return tokenize.generate_tokens(io.StringIO(source).readline)


def compile_python(source):
    return compile(source, "<autofix>", "exec")


def parse_python(source):
    """Validate Python syntax, including context checks such as return outside a function."""
    tree = ast.parse(source, filename="<autofix>")
    compile(tree, "<autofix>", "exec")
    return tree


def tokenize_python(source):
    from .lexer import LexerError, PythonTokenStream, Token

    tokens, errors = [], []
    starts = [0, *(match.end() for match in re.finditer(r"\n", source))]

    def offset(position):
        row, column = position
        return min(len(source), starts[row - 1] + column) if row <= len(starts) else len(source)

    def scan(text, first_row=1, first_column=0, *, fragment=False):
        def position(location):
            row, column = location
            return row + first_row - 1, column + (first_column if row == 1 else 0)

        for item in python_tokens(text):
            if item.type == tokenize.ENDMARKER:
                continue
            if fragment and item.type in {tokenize.DEDENT, tokenize.INDENT}:
                continue
            kind = tokenize.tok_name[item.type]
            if item.type == tokenize.OP or (item.type == tokenize.NAME and keyword.iskeyword(item.string)):
                kind = _DELIMITERS.get(item.string, item.string)
            elif item.type == tokenize.NAME:
                kind = "IDENTIFIER"
            start, end = position(item.start), position(item.end)
            tokens.append(Token(kind, item.string, start[0], start[1] + 1, offset(start), offset(end)))

    try:
        scan(source)
    except (SyntaxError, tokenize.TokenError) as error:
        if isinstance(error, SyntaxError):
            errors.append(LexerError(error.msg, error.lineno or 1, error.offset or 1))
        else:
            message, (row, column) = error.args
            errors.append(LexerError(message, row, column + 1))
        # The native tokenizer stops at some malformed strings and indentation
        # errors. Continue with line-local tokens for the lexical inspector.
        resume = tokens[-1].end if tokens else 0
        row = bisect_right(starts, resume)
        for index in range(row - 1, len(starts)):
            line_start = starts[index]
            line_end = starts[index + 1] if index + 1 < len(starts) else len(source)
            start = max(line_start, resume)
            if start >= line_end:
                continue
            before = len(tokens)
            try:
                scan(source[start:line_end], index + 1, start - line_start, fragment=True)
            except (SyntaxError, tokenize.TokenError):
                invalid = tokens[-1].end if len(tokens) > before else start
                remainder = source[invalid:line_end].rstrip("\n")
                if remainder:
                    tokens.append(Token("ERRORTOKEN", remainder, index + 1,
                                        invalid - line_start + 1, invalid, invalid + len(remainder)))
    tokens.append(Token("EOF", None, len(starts), len(source) - starts[-1] + 1,
                        len(source), len(source)))
    return PythonTokenStream(tokens, source), errors


def _partial_tokens(source):
    try:
        yield from python_tokens(source)
    except (SyntaxError, tokenize.TokenError):
        return


def char_column(line, byte_column):
    return len(line.encode("utf-8")[:byte_column].decode("utf-8"))


def redact_python(source):
    """Mask literals and comments before requesting an optional model repair."""
    starts = [0, *(match.end() for match in re.finditer(r"\n", source))]
    ranges, fstrings = [], []
    try:
        for token in python_tokens(source):
            if token.type == tokenize.ERRORTOKEN:
                return None
            if token.type == getattr(tokenize, "FSTRING_START", -1):
                fstrings.append(token.start)
            elif token.type == getattr(tokenize, "FSTRING_END", -1):
                start = fstrings.pop()
                if not fstrings:
                    ranges.append((start, token.end, False))
            elif not fstrings and token.type in (tokenize.STRING, tokenize.COMMENT):
                ranges.append((token.start, token.end, token.type == tokenize.COMMENT))
    except (SyntaxError, tokenize.TokenError):
        return None
    if fstrings:
        return None
    # A multiline literal's replacement must keep the original line count.
    masked, originals = source, {}
    for (row, col), (end_row, end_col), comment in reversed(ranges):
        begin, end = starts[row - 1] + col, starts[end_row - 1] + end_col
        marker = f"autofix_redacted_{uuid4().hex}"
        originals[marker] = (source[begin:end], comment, end_row - row)
        value = f"# {marker}" if comment else ('"""' + marker + "\n" * (end_row - row) + '"""'
                                               if end_row != row else repr(marker))
        masked = masked[:begin] + value + masked[end:]
    return masked, originals


def restore_python_literals(source, originals):
    for marker, (literal, comment, newlines) in originals.items():
        if comment:
            pattern = r"#\s*" + marker + r"\b"
        elif newlines:
            pattern = r'(?:"""|\x27\x27\x27)' + marker + "\n" * newlines + r'(?:"""|\x27\x27\x27)'
        else:
            pattern = r"(['\"])" + marker + r"\1"
        source, count = re.subn(pattern, lambda _: literal, source)
        if count != 1:
            return None
    return source


def _closing_edits(source, lines, row, column):
    stack, line_ends = [], {}
    for token in _partial_tokens(source):
        if token.type == tokenize.OP:
            symbol = token.string
            if symbol in _CLOSERS:
                stack.append((symbol, token.start))
            elif stack and symbol == _CLOSERS[stack[-1][0]]:
                stack.pop()
        if token.type not in (tokenize.COMMENT, tokenize.NEWLINE, tokenize.NL,
                              tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
            line_ends[token.end[0]] = token.end[1]
    if not stack:
        return
    # An unclosed delimiter may belong to a multiline expression. Try the
    # nearest statement boundary, then the opener's line and end of input.
    first_symbol = lines[row - 1][column - 1:column]
    if first_symbol not in _CLOSERS:
        return
    margin = len(lines[row - 1]) - len(lines[row - 1].lstrip())
    boundary = next((index for index in range(row + 1, len(lines) + 1)
                     if index in line_ends and len(lines[index - 1]) - len(lines[index - 1].lstrip()) <= margin
                     and re.match(r"[A-Za-z_]\w*(?:\s*\(|\s*=|\s+)|@", lines[index - 1].lstrip())), len(lines) + 1)
    for end_row in dict.fromkeys((max((i for i in line_ends if row <= i < boundary), default=row),
                                 row, max(line_ends, default=row))):
        unclosed = [symbol for symbol, position in stack if position[0] <= end_row]
        if not unclosed:
            continue
        index = line_ends.get(end_row, len(lines[end_row - 1].rstrip()))
        closers = "".join(_CLOSERS[symbol] for symbol in reversed(unclosed))
        yield end_row, index, lines[end_row - 1][:index] + closers + lines[end_row - 1][index:]


def _syntax_edits(source, lines, error):
    row = error.lineno or 1
    if not 1 <= row <= len(lines):
        return
    line = lines[row - 1]
    if error.msg == "expected ':'":
        end = len(line[:(error.offset or 1) - 1].rstrip())
        yield "SYN002", row, end + 1, line[:end] + ":" + line[end:]
    elif "was never closed" in error.msg:
        for end_row, index, replacement in _closing_edits(source, lines, row, error.offset or 1):
            yield "SYN003", end_row, index + 1, replacement
    elif "does not match opening parenthesis" in error.msg:
        index = (error.offset or 1) - 1
        stack = []
        for token in _partial_tokens(source):
            if token.start >= (row, index):
                break
            if token.type == tokenize.OP:
                if token.string in _CLOSERS:
                    stack.append(_CLOSERS[token.string])
                elif stack and token.string == stack[-1]:
                    stack.pop()
        if line[index:index + 1] in stack:
            missing = []
            while stack[-1] != line[index]:
                missing.append(stack.pop())
            yield "SYN003", row, index + 1, line[:index] + "".join(missing) + line[index:]
    elif isinstance(error, IndentationError) and line.strip():
        leading = re.match(r"[ \t]*", line)[0]
        if isinstance(error, TabError):
            previous = next((item for item in reversed(lines[:row - 1]) if item.strip() and not item.lstrip().startswith("#")), "")
            previous_prefix = re.match(r"[ \t]*", previous)[0]
            if "\t" in leading and "\t" not in previous_prefix:
                for width in dict.fromkeys((len(previous_prefix), len(previous_prefix) + 4, len(leading.expandtabs(4)))):
                    yield "SYN004", row, 1, " " * width + line[len(leading):]
            else:
                yield "SYN004", row, 1, leading.expandtabs(8) + line[len(leading):]
        elif "expected an indented block" in error.msg:
            header = re.search(r"on line (\d+)", error.msg)
            if header:
                prefix = re.match(r"[ \t]*", lines[int(header[1]) - 1])[0]
                yield "SYN004", row, 1, prefix + ("\t" if "\t" in prefix else "    ") + line.lstrip()
        elif "unexpected indent" in error.msg or "unindent does not match" in error.msg:
            prefixes = dict.fromkeys(re.match(r"[ \t]*", item)[0] for item in reversed(lines[:row - 1]) if item.strip())
            for prefix in dict.fromkeys((*prefixes, "")):
                yield "SYN004", row, 1, prefix + line[len(leading):]


def recover_python(source):
    """Heal recognizable syntax errors and retain the original line numbering."""
    from .parser import SyntaxDiagnostic

    diagnostics = []
    lines = source.split("\n")
    candidate = source
    seen = {source}
    for _ in range(_MAX_SYNTAX_EDITS + 1):
        try:
            return parse_python(candidate), candidate, diagnostics
        except SyntaxError as error:
            row, column = error.lineno or 1, error.offset or 1
            edits = _syntax_edits(candidate, lines, error)
            for code, edit_row, edit_column, text in edits:
                new_lines = lines.copy()
                new_lines[edit_row - 1] = text
                updated = "\n".join(new_lines)
                if updated in seen:
                    continue
                try:
                    parse_python(updated)
                except SyntaxError as following:
                    if (following.lineno or 0) < row or (
                        following.lineno == row and following.msg == error.msg and following.offset == error.offset
                    ):
                        continue
                seen.add(updated)
                lines, candidate = new_lines, updated
                location = (row, column) if code == "SYN003" else (edit_row, edit_column)
                diagnostics.append(SyntaxDiagnostic(error.msg, *location, code=code))
                break
            else:
                diagnostics.append(SyntaxDiagnostic(error.msg, row, column))
                return ast.Module(body=[], type_ignores=[]), source, diagnostics
    diagnostics.append(SyntaxDiagnostic("Python syntax repair limit exceeded", 1, 1))
    return ast.Module(body=[], type_ignores=[]), source, diagnostics
