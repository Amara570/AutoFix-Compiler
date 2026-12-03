"""Build a predictive LL(1) parser for source statements."""

import ast
from bisect import bisect_right
from collections import defaultdict, deque
from dataclasses import replace
from functools import lru_cache
import re

from .lexer import Tokenizer

EPSILON = "ε"
_BLOCKED_ERROR = (
    "Cannot construct LL(1) parse tree: grammar contains LL(1) conflicts, left recursion, "
    "or common prefixes. Click 'Auto-Fix Grammar' to resolve."
)
LEVELS = (
    ("Or", ("or",)), ("And", ("and",)), ("Not", ("not",)),
    ("Compare", ("==", "!=", "<", "<=", ">", ">=", "is", "is not", "in", "not in")),
    ("BitOr", ("|",)), ("BitXor", ("^",)), ("BitAnd", ("&",)),
    ("BitShift", ("<<", ">>")), ("E", ("+", "-")), ("T", ("*", "/", "//", "%", "@")),
    ("Unary", ("+", "-", "~")), ("Power", ("**",)),
)
ASSIGNMENTS = ("=", "+=", "-=", "*=", "/=", "//=", "%=", "**=", "@=", "&=", "|=", "^=", "<<=", ">>=", ":=")
CONTROL = {"if", "elif", "while", "else", "for", "def", "class", "try", "finally", "except", "with"}
IGNORED = {"NL", "COMMENT", "INDENT", "DEDENT"}


def _grammar(terminals, shape, closing):
    rules = []

    def add(head, *bodies):
        rules.extend((head, tuple(body.split())) for body in bodies)

    levels = [(head, [operator for operator in operators
                      if operator in terminals or (operator == "is not" and {"is", "not"} <= terminals)
                      or (operator == "not in" and {"not", "in"} <= terminals)])
              for head, operators in LEVELS]
    levels = [(head, operators) for head, operators in levels if operators]
    base = levels[0][0] if levels else "F"
    conditional = {"if", "else"} <= terminals
    expr = "Expression" if conditional or "lambda" in terminals else base
    if conditional:
        add("Expression", f"{base} Conditional")
        add("Conditional", f"if {base} else {expr}", "")
    elif expr != base:
        add("Expression", base)
    if "lambda" in terminals:
        add("Expression", f"lambda LambdaParams : {expr}")
        add("LambdaParams", "id LambdaTail", "")
        add("LambdaTail", ", LambdaParams", "")

    sequence = "Sequence" if "," in terminals else expr
    if sequence != expr:
        add("Sequence", f"{expr} TupleTail")
        add("TupleTail", ", OptionalTuple", "")
        add("OptionalTuple", "Sequence", "")
    ending = f" {closing}" if closing else ""
    if shape in {"let", "var"}:
        add("S", f"{shape} id = {expr}")
    elif shape == "print":
        add("S", "print ( Args )")
    elif shape in {"if", "elif", "while"}:
        add("S", f"{shape} {expr}{ending}")
    elif shape in {"else", "try", "finally", "pass", "break", "continue"}:
        add("S", f"{shape}{ending}")
    elif shape in {"return", "yield", "raise", "assert", "except", "with", "del"}:
        if "as" in terminals and shape in {"except", "with"}:
            add("S", f"{shape} {expr} as id{ending}")
        else:
            add("S", f"{shape} OptionalExpr{ending}")
            add("OptionalExpr", sequence, "")
    elif shape == "for":
        add("S", f"for id in {expr}{ending}")
    elif shape in {"def", "class"}:
        add("S", f"{shape} id Header{ending}")
        if shape == "class":
            add("Header", "")
        add("Header", "( Args ) ReturnType")
        add("ReturnType", "")
        if "->" in terminals:
            add("ReturnType", f"-> {expr}")
    elif shape in {"import", "from", "global", "nonlocal"}:
        if shape == "from":
            add("S", f"from {expr} import Names")
        else:
            add("S", f"{shape} Names")
        add("Names", f"{expr} Alias MoreNames")
        add("Alias", "as id", "") if "as" in terminals else add("Alias", "")
        add("MoreNames", ", Names", "") if "," in terminals else add("MoreNames", "")
    else:
        add("S", f"{sequence} Annotation RootAssignment")
        add("RootAssignment", *(f"{operator} {sequence} RootAssignment"
                               for operator in ASSIGNMENTS if operator in terminals), "")

    assignments = [operator for operator in ASSIGNMENTS if operator in terminals]
    add("Assignment", *(f"{operator} {expr} Assignment" for operator in assignments), "")
    add("Annotation", "")
    if ":" in terminals:
        add("Annotation", f": {expr}")
    for index, (head, operators) in enumerate(levels):
        child = levels[index + 1][0] if index + 1 < len(levels) else "F"
        if head in {"Unary", "Not"}:
            add(head, *(f"{operator} {head}" for operator in operators), child)
        elif head == "Power":
            rhs = "Unary" if any(name == "Unary" for name, _ in levels) else head
            # The optional power tail is right associative and admits a unary exponent.
            add(head, f"{child} PowerTail")
            add("PowerTail", f"** {rhs}", "")
        elif head == "Compare" and "is not" in operators:
            # Factor the common prefix for a single predictive lookahead.
            others = [operator for operator in operators if operator not in {"is", "is not"}]
            add(head, f"{child} CompareTail")
            add("CompareTail", *(f"{operator} {child} CompareTail" for operator in others),
                f"is IsNot {child} CompareTail", "")
            add("IsNot", "not", "")
        else:
            tail = f"{head}'"
            add(head, f"{child} {tail}")
            add(tail, *(f"{operator} {child} {tail}" for operator in operators), "")

    index_rule = "Subscripts" if ":" in terminals else "Args"
    postfix = [body for opening, body in (("(", "( Args )"), ("[", f"[ {index_rule} ]"), (".", ". id"))
               if opening in terminals]
    if index_rule == "Subscripts" and "[" in terminals:
        add("Subscripts", f"{expr} Slice SubscriptTail", ": SliceEnd SubscriptTail")
        add("Slice", ": SliceEnd", "")
        add("SliceEnd", f"OptionalIndex Stride")
        add("OptionalIndex", expr, "")
        add("Stride", ": OptionalIndex", "")
        add("SubscriptTail", ", Subscripts", "") if "," in terminals else add("SubscriptTail", "")
    atoms = [token for token in ("id", "num", "lit") if token in terminals]
    if "(" in terminals:
        atoms.append("( Args )")
    if "[" in terminals:
        atoms.append("[ Args ]")
    if "{" in terminals and closing != "{":
        atoms.append("{ Items }")
        add("Items", f"{expr} ItemValue ItemTail", "")
        add("ItemValue", f": {expr}", "")
        add("ItemTail", ", Items", "")
        if "for" in terminals:
            add("ItemTail", "Comprehension")
    add("Atom", *(atoms or ["id"]))
    add("F", "Atom Postfix")
    add("Postfix", *(f"{suffix} Postfix" for suffix in postfix), "")
    add("Args", f"{expr} Annotation Assignment ArgTail", "")
    add("ArgTail", ", Args", "") if "," in terminals else add("ArgTail", "")
    if "for" in terminals:
        add("ArgTail", "Comprehension")
        add("Comprehension", f"for id in {expr} CompTail")
        add("CompTail", "Comprehension", "")
        if "if" in terminals and not conditional:
            add("CompTail", f"if {expr} CompTail")

    # Exclude helpers that the selected statement form cannot reach.
    reachable = {"S"}
    heads = {head for head, _ in rules}
    while True:
        expanded = reachable | {symbol for head, body in rules if head in reachable for symbol in body if symbol in heads}
        if expanded == reachable:
            return tuple(rule for rule in rules if rule[0] in reachable)
        reachable = expanded


def _production(rule):
    head, body = rule
    return f"{head} → {' '.join(body) or EPSILON}"


def _sequence_first(sequence, first):
    result = set()
    for symbol in sequence:
        options = first.get(symbol, {symbol})
        result.update(options - {EPSILON})
        if EPSILON not in options:
            return result
    return result | {EPSILON}


def _first_sets(rules):
    first = {head: set() for head, _ in rules}
    changed = True
    while changed:
        changed = False
        for head, body in rules:
            before = len(first[head])
            first[head].update(_sequence_first(body, first))
            changed |= len(first[head]) != before
    return first


def _first_follow(rules, start):
    first = _first_sets(rules)
    follow = {head: set() for head in first}
    follow[start].add("$")
    changed = True
    while changed:
        changed = False
        for head, body in rules:
            for index, symbol in enumerate(body):
                if symbol in follow:
                    before = len(follow[symbol])
                    suffix = _sequence_first(body[index + 1:], first)
                    follow[symbol].update(suffix - {EPSILON})
                    if EPSILON in suffix:
                        follow[symbol].update(follow[head])
                    changed |= len(follow[symbol]) != before

    return first, follow


def _grammar_warnings(rules, first):
    warnings = []
    corners = {head: set() for head in first}
    prefixes = defaultdict(list)
    direct = set()
    for rule in rules:
        head, body = rule
        if body:
            prefixes[head, body[0]].append(rule)
        if body[:1] == (head,):
            direct.add(head)
        for symbol in body:
            if symbol not in first:
                break
            corners[head].add(symbol)
            if EPSILON not in first[symbol]:
                break

    for head, leading in corners.items():
        if head in leading:
            kind = "Direct" if head in direct else "Nullable-prefix"
            warnings.append({"type": "Left Recursion", "non_terminal": head,
                             "message": f"{kind} left recursion lets {head} expand to itself before consuming a terminal, which prevents LL(1) prediction."})
        queue = deque((symbol,) for symbol in sorted(leading - {head}))
        visited = set(leading) | {head}
        while queue:
            path = queue.popleft()
            next_symbols = corners[path[-1]]
            if head in next_symbols:
                cycle = " → ".join((head, *path, head))
                warnings.append({"type": "Left Recursion", "non_terminal": head,
                                 "message": f"Indirect left recursion follows {cycle} before consuming a terminal, which prevents LL(1) prediction."})
                break
            for symbol in sorted(next_symbols - visited):
                visited.add(symbol)
                queue.append((*path, symbol))

    for (head, _), alternatives in prefixes.items():
        if len(alternatives) < 2:
            continue
        bodies = [body for _, body in alternatives]
        prefix = []
        for symbols in zip(*bodies):
            if len(set(symbols)) > 1:
                break
            prefix.append(symbols[0])
        shared = " ".join(prefix)
        warnings.append({"type": "Left Factoring", "non_terminal": head, "prefix": prefix,
                         "productions": [_production(rule) for rule in alternatives],
                         "message": f"Alternatives for {head} share the prefix {shared!r}. Factor it out so the parser can choose after the shared prefix."})
    return warnings


def _ll_tables(rules, *, start="S"):
    rules = tuple(dict.fromkeys(rules))
    first, follow = _first_follow(rules, start)
    table = {head: {} for head in first}
    for rule in rules:
        head, body = rule
        starts = _sequence_first(body, first)
        for terminal in sorted((starts - {EPSILON}) | (follow[head] if EPSILON in starts else set())):
            origins = set()
            if terminal in starts:
                origins.add("FIRST")
            if EPSILON in starts and terminal in follow[head]:
                origins.add("FOLLOW")
            table[head].setdefault(terminal, {})[rule] = origins

    conflicts = []
    for head, row in table.items():
        for terminal, cell in row.items():
            if len(cell) > 1:
                first_count = sum("FIRST" in origins for origins in cell.values())
                kind = "FIRST/FIRST" if first_count > 1 else "FIRST/FOLLOW" if first_count else "FOLLOW/FOLLOW"
                conflicts.append({"non_terminal": head, "terminal": terminal, "type": kind,
                                  "productions": [_production(rule) for rule in cell]})
    sets = {head: {"first": sorted(first[head]), "follow": sorted(follow[head])} for head in first}
    return sets, table, conflicts, _grammar_warnings(rules, first)


def _display_table(table):
    return {head: {terminal: [_production(rule) for rule in cell] for terminal, cell in row.items()}
            for head, row in table.items()}


@lru_cache(maxsize=128)
def _tables(terminals, shape, closing):
    rules = _grammar(set(terminals), shape, closing)
    first_follow, ll, conflicts, warnings = _ll_tables(rules)
    columns = set(terminals) | {terminal for row in ll.values() for terminal in row}
    payload = {
        "terminals": (*sorted(columns - {"$"}), "$"),
        "grammar": [_production(rule) for rule in rules],
        "first_follow": first_follow,
        "ll1_table": _display_table(ll),
        "conflicts": conflicts,
        "grammar_warnings": warnings,
        "is_ll1": not (conflicts or warnings),
    }
    return ll, payload


def _ll_trace(terminals, table, compact, *, start="S", limit=None):
    stack = ["$", start]
    cursor = 0
    trace = []
    while True:
        symbol, lookahead = stack[-1], terminals[cursor]
        cell = table.get(symbol, {}).get(lookahead, {})
        if len(cell) > 1:
            return []
        if limit is not None and (len(trace) >= limit or len(stack) > 256):
            action, detail = "Error", "The parser exceeded the lab's step or stack limit."
        elif symbol == lookahead and symbol not in table:
            action = "Accept" if symbol == "$" else "Match"
            detail = lookahead if action == "Match" else ""
        else:
            if not cell:
                action, detail = "Error", f"No prediction for {symbol} with lookahead {lookahead}."
            else:
                rule = next(iter(cell))
                action, detail = "Expand", _production(rule)
        row = dict(step=len(trace) + 1, input_index=cursor, action=action, detail=detail)
        if limit is not None and action == "Expand":
            row["production"] = {"head": rule[0], "body": rule[1]}
        if not compact:
            row.update(stack=stack.copy(), input=terminals[cursor:])
        trace.append(row)
        if action in {"Accept", "Error"}:
            return trace
        stack.pop()
        if action == "Match":
            cursor += 1
        else:
            stack.extend(reversed(rule[1]))


def _literals(tokens):
    opening = None
    depth = 0
    for token in tokens:
        if token.type in {"FSTRING_START", "TSTRING_START"}:
            if opening is None:
                opening = token
            depth += 1
        elif token.type in {"FSTRING_END", "TSTRING_END"} and opening is not None:
            depth -= 1
            if not depth:
                yield replace(opening, type="STRING", end=token.end)
                opening = None
        elif opening is None:
            yield token
        elif token.type == "EOF":
            yield replace(opening, end=token.start)
            yield token


def _statements(tokens, language):
    statement = []
    delimiters = []
    for token in _literals(tokens):
        kind = token.type
        if kind in IGNORED:
            continue
        boundary = kind in {"NEWLINE", "EOF"} or (not delimiters and kind == ";")
        closes_block = language == "autofix" and not delimiters and kind == "}"
        new_line = language == "autofix" and not delimiters and statement and token.line != statement[-1].line
        if boundary or closes_block or new_line:
            if statement:
                yield statement
                statement = []
                delimiters.clear()
            if boundary or closes_block:
                continue
        statement.append(token)
        if not delimiters and statement[0].type in CONTROL and (
            kind == ":" or (language == "autofix" and kind == "{")
        ):
            yield statement
            statement = []
        elif kind in {"(", "LBRACKET", "{"}:
            delimiters.append({"(": ")", "LBRACKET": "RBRACKET", "{": "}"}[kind])
        elif delimiters and kind == delimiters[-1]:
            delimiters.pop()
    if statement:
        yield statement


_TOKEN_KIND = {
    "IDENTIFIER": "id", "NUMBER": "num", "STRING": "lit",
    "True": "lit", "False": "lit", "None": "lit", "true": "lit", "false": "lit",
    "LBRACKET": "[", "RBRACKET": "]", "COMMA": ",",
}


def _terminal(token):
    if token.type == "IDENTIFIER" and token.value in {"and", "or", "not"}:
        return token.value
    return _TOKEN_KIND.get(token.type, token.type)


def _editor_column(source, line_start, offset):
    return len(source[line_start:offset].encode("utf-16-le", errors="surrogatepass")) // 2 + 1


def _blocked_parse():
    return {"trace": [], "parse_tree": None, "accepted": False,
            "error": _BLOCKED_ERROR, "status_message": _BLOCKED_ERROR}


def build_parsing_lab(source_code, tokens=None, language=None):
    if not source_code.strip():
        return {"statements": [], "empty": True}
    # Python token offsets are based on normalized newlines. Convert back to the
    # editor's original offsets when displaying the exact source slice.
    normalized = source_code.replace("\r\n", "\n").replace("\r", "\n")
    if tokens is None:
        lexer = Tokenizer(normalized, language)
        tokens, language = lexer.tokenize(recover=True), lexer.language
        offset_source = normalized
    else:
        offset_source = normalized if language == "python" else source_code
    removed = ([match.end() - index - 1 for index, match in enumerate(re.finditer(r"\r\n", source_code))]
               if offset_source != source_code else [])
    line_starts = [0, *(match.end() for match in re.finditer(r"\r\n|\n|\r", offset_source))]
    counts = defaultdict(int)
    statements = []
    for statement in _statements(tokens, language):
        first, last = statement[0], statement[-1]
        if first.start is None or last.end is None:
            continue
        start = first.start + bisect_right(removed, first.start)
        end = last.end + bisect_right(removed, last.end)
        expression = source_code[start:end]
        line = first.line
        counts[line] += 1
        suffix = f"-{counts[line]}" if counts[line] > 1 else ""
        kinds = tuple(map(_terminal, statement))
        shape = kinds[0] if first.type != "IDENTIFIER" else "expression"
        closing = kinds[-1] if shape in CONTROL and kinds[-1] in {":", "{"} else ""
        terminals = (*kinds, "$")
        ll, tables = _tables(tuple(sorted(set(kinds))), shape, closing)
        compact = len(terminals) > 256
        if tables["is_ll1"]:
            parsing = {"ll1_trace": _ll_trace(terminals, ll, compact)}
        else:
            parsing = {**_blocked_parse(), "ll1_trace": []}
        end_line = bisect_right(line_starts, last.end - 1)
        statements.append({
            "id": f"line-{line}{suffix}",
            "line": line,
            "column": _editor_column(offset_source, line_starts[line - 1], first.start),
            "end_line": end_line,
            "end_column": _editor_column(offset_source, line_starts[end_line - 1], last.end),
            "source": expression,
            "expression": expression,
            "tokens": terminals,
            **tables,
            **parsing,
        })
    return {"statements": statements, "empty": False}


_RULE_LINE = re.compile(r"\s*(\S+?)\s*(?:->|::=|→)\s*(.*?)\s*")
_GRAMMAR_TOKEN = re.compile(
    r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|<[^<>\s]+>'''
    r"|[^\W\d]\w*['′]*|\d+(?:\.\d+)?|==|!=|<=|>=|\*\*|//|&&|\|\||[^\s]"
)
_EPSILON_ALIASES = {"eps", "epsilon", EPSILON}


def _read_cfg(grammar_text):
    productions = []
    quoted = set()
    for number, line in enumerate(grammar_text.splitlines(), 1):
        if not line.strip():
            continue
        match = _RULE_LINE.fullmatch(line)
        if not match:
            raise ValueError(f"Grammar line {number}: expected a production such as S -> a S b | eps.")
        head, rhs = match.groups()
        if (head in _EPSILON_ALIASES | {"$", "|"} or
                not re.fullmatch(r"(?:[^\W\d]\w*['′]*|<[^<>\s]+>)", head)):
            raise ValueError(f"Grammar line {number}: invalid nonterminal {head!r}.")
        body = []
        for token in (*_GRAMMAR_TOKEN.findall(rhs), "|"):
            if token == "|":
                if any(symbol in _EPSILON_ALIASES and not literal for symbol, literal in body):
                    if len(body) != 1:
                        raise ValueError(f"Grammar line {number}: epsilon must be an entire alternative.")
                    body = []
                productions.append((head, tuple(symbol for symbol, _ in body)))
                body = []
                continue
            literal = token.startswith(('"', "'")) and len(token) > 1
            if literal:
                try:
                    token = ast.literal_eval(token)
                except (SyntaxError, ValueError) as error:
                    raise ValueError(f"Grammar line {number}: invalid quoted terminal.") from error
                if not token or token != token.strip() or not token.isprintable() or token in {"$", EPSILON}:
                    raise ValueError(f"Grammar line {number}: invalid or reserved quoted terminal.")
                quoted.add(token)
            elif token in {"'", '"', "$"}:
                raise ValueError(f"Grammar line {number}: invalid or reserved symbol {token!r}.")
            if len(token) > 64:
                raise ValueError("Grammar symbols are limited to 64 characters.")
            body.append((token, literal))
            if len(body) > 24:
                raise ValueError("A production can contain at most 24 symbols.")
    if not productions:
        raise ValueError("Enter at least one grammar production.")
    if len(productions) > 160:
        raise ValueError("The lab accepts up to 160 grammar productions.")
    heads = {head for head, _ in productions}
    collision = heads & quoted
    if collision:
        raise ValueError(f"Use distinct names for terminals and nonterminals: {', '.join(sorted(collision))}.")
    return tuple(dict.fromkeys(productions))


def _fresh_nonterminal(head, occupied):
    base = head.rstrip("'\u2032")
    if head.startswith("<"):
        candidates = (f"<{head[1:-1]}_prime>",)
    else:
        candidates = (f"{head}'", f"{base}_prime")
    for candidate in candidates:
        if len(candidate) <= 64 and candidate not in occupied:
            occupied.add(candidate)
            return candidate
    index = 1
    while f"Grammar_prime{index}" in occupied:
        index += 1
    candidate = f"Grammar_prime{index}"
    occupied.add(candidate)
    return candidate


def _cfg_symbol_text(symbol):
    if (symbol in _EPSILON_ALIASES | {"|"} or symbol.startswith(('"', "'"))
            or not _GRAMMAR_TOKEN.fullmatch(symbol)):
        return repr(symbol)
    return symbol


def _rule_order(grouped):
    """Visit leading dependencies first, keeping the start production first in the output."""
    visited = set()
    order = []

    def visit(head):
        if head in visited:
            return
        visited.add(head)
        for body in grouped[head]:
            if body and body[0] in grouped:
                visit(body[0])
        order.append(head)

    for head in grouped:
        visit(head)
    return order


def _eliminate_left_recursion(grouped, occupied, fixes):
    order = _rule_order(grouped)
    for index, head in enumerate(order):
        bodies = grouped[head]
        for earlier in order[:index]:
            if not any(body[:1] == (earlier,) for body in bodies):
                continue
            # Substitute only a leading dependency that can return to this head.
            pending = [earlier]
            visited = set()
            while pending:
                symbol = pending.pop()
                if symbol == head:
                    break
                if symbol not in visited:
                    visited.add(symbol)
                    pending.extend(body[0] for body in grouped[symbol] if body and body[0] in grouped)
            else:
                continue
            expanded = dict.fromkeys(
                replacement
                for body in bodies
                for replacement in (
                    ((*prefix, *body[1:]) for prefix in grouped[earlier])
                    if body[:1] == (earlier,) else (body,)
                )
            )
            if len(expanded) > 160:
                raise ValueError("Left-recursion elimination exceeds the lab's production limit.")
            updated = list(expanded)
            if updated != bodies:
                fixes.append(f"Substituted {earlier} in {head} to eliminate indirect left recursion.")
                bodies = updated
                grouped[head] = bodies

        recursive = [body[1:] for body in bodies if body[:1] == (head,)]
        bases = [body for body in bodies if body[:1] != (head,)]
        if not recursive or not bases:
            continue
        suffixes = [suffix for suffix in recursive if suffix]
        if suffixes:
            helper = _fresh_nonterminal(head, occupied)
            grouped[head] = [(*body, helper) for body in bases]
            grouped[helper] = [(*suffix, helper) for suffix in suffixes] + [()]
        else:
            grouped[head] = bases
        alternatives = " | ".join(" ".join(body) or EPSILON for body in bodies)
        fixes.append(f"Eliminated direct left recursion on {head} -> {alternatives}.")


def _reachable_heads(grouped, roots):
    reachable = set()
    pending = list(roots)
    while pending:
        head = pending.pop()
        if head in reachable:
            continue
        reachable.add(head)
        pending.extend(symbol for body in grouped[head] for symbol in body if symbol in grouped)
    return reachable


def _prune_unreachable(grouped, roots, fixes):
    reachable = _reachable_heads(grouped, roots)
    removed = [head for head in grouped if head not in reachable]
    if removed:
        for head in removed:
            del grouped[head]
        fixes.append(f"Removed unreachable nonterminals after left-recursion elimination: {', '.join(removed)}.")


def _factor_prefixes(grouped, occupied, fixes):
    pending = deque(grouped)
    while pending:
        head = pending.popleft()
        bodies = grouped[head]
        prefixes = defaultdict(list)
        for body in bodies:
            for length in range(1, len(body) + 1):
                prefixes[body[:length]].append(body)
        prefix = max((key for key, members in prefixes.items() if len(members) > 1),
                     key=len, default=())
        if not prefix:
            continue
        helper = _fresh_nonterminal(head, occupied)
        selected = prefixes[prefix]
        grouped[helper] = [body[len(prefix):] for body in selected]
        selected_set = set(selected)
        first = selected[0]
        grouped[head] = [(*prefix, helper) if body == first else body
                         for body in bodies if body == first or body not in selected_set]
        fixes.append(f"Left-factored common prefix {' '.join(prefix)!r} on {head} into {helper}.")
        pending.extend((head, helper))

def autofix_cfg(grammar_text: str, input_string: str = ""):
    """Repair supported CFG issues and analyze the resulting grammar and input."""
    if len(grammar_text) > 12_000:
        raise ValueError("Grammar exceeds the lab's size limit.")
    rules = _read_cfg(grammar_text)
    occupied = {symbol for head, body in rules for symbol in (head, *body)}
    grouped = {}
    for head, body in rules:
        grouped.setdefault(head, []).append(body)

    start = rules[0][0]
    initially_reachable = _reachable_heads(grouped, (start,))
    roots = (start, *(head for head in grouped if head not in initially_reachable))
    fixes = []
    seen = set()
    for _ in range(160):
        signature = tuple((head, tuple(bodies)) for head, bodies in grouped.items())
        if signature in seen:
            break
        seen.add(signature)
        before = len(fixes)
        _eliminate_left_recursion(grouped, occupied, fixes)
        if len(fixes) > before:
            _prune_unreachable(grouped, roots, fixes)
        _factor_prefixes(grouped, occupied, fixes)
        if len(fixes) == before:
            break
        if sum(map(len, grouped.values())) > 160 or any(
            len(body) > 24 for bodies in grouped.values() for body in bodies
        ):
            raise ValueError("Grammar repair exceeds the lab's production limits.")

    fixed = grammar_text if not fixes else "\n".join(
        f"{head} -> " + " | ".join(" ".join(map(_cfg_symbol_text, body)) or EPSILON for body in bodies)
        for head, bodies in grouped.items()
    )
    analysis = parse_custom_cfg(fixed, input_string)
    return {"fixed_grammar": fixed, "applied_fixes": fixes, **analysis,
            "first": analysis["first_sets"], "follow": analysis["follow_sets"]}


def _cfg_input(input_string, terminals):
    ordered = sorted(terminals, key=lambda symbol: (-len(symbol), symbol))
    remaining = input_string.strip()
    tokens = []
    while remaining and remaining != "$":
        token = next((symbol for symbol in ordered if remaining.startswith(symbol)), None)
        if token is None:
            if remaining.startswith("$"):
                raise ValueError("The end marker $ is allowed only at the end of the input.")
            token = _GRAMMAR_TOKEN.match(remaining)[0]
        tokens.append(token)
        if len(tokens) > 192:
            raise ValueError("The lab accepts inputs of up to 192 tokens.")
        remaining = remaining[len(token):].lstrip()
    return (*tokens, "$")


def _trace_details(trace, tokens, start, table):
    """Attach table coordinates and changes to the tree visible before each action."""
    frontier = ["start"]
    new_nodes = [{"id": "start", "symbol": start}]
    new_edges = []
    for row in trace:
        step, action = row["step"], row["action"]
        lookahead = tokens[row["input_index"]]
        symbol = row["stack"][-1]
        production = row.get("production")
        rule = _production((production["head"], production["body"])) if production else None
        table_cell = ({"table": "M", "row": symbol, "column": lookahead,
                       "value": table[symbol].get(lookahead)} if symbol in table else None)
        row.update(lookahead=lookahead, remaining_input=row["input"], action_type=action.upper(),
                   rule_used=rule, table_cell=row.get("table_cell", table_cell), tree_nodes=new_nodes, tree_edges=new_edges)
        new_nodes, new_edges = [], []
        if action == "Expand":
            parent = frontier.pop()
            body = production["body"]
            new_nodes = [{"id": f"{step}-{index}", "symbol": symbol}
                         for index, symbol in enumerate(body or (EPSILON,))]
            new_edges = [{"from": parent, "to": node["id"]} for node in new_nodes]
            if body:
                frontier.extend(node["id"] for node in reversed(new_nodes))
            row["explanation"] = f"With {symbol} on top and lookahead {lookahead!r}, expand using {rule}."
        elif action == "Match":
            new_nodes = [{"id": frontier.pop(), "symbol": lookahead, "matched": True}]
            row["explanation"] = f"The top terminal matches {lookahead!r}. Pop it and advance the input."
        elif action == "Accept":
            row["explanation"] = f"The input is complete and the parser has recognized {start}."
        else:
            row["explanation"] = row["detail"]


def parse_custom_cfg(grammar_text, input_string):
    """Build one deterministic parser and run it against a custom input."""
    if len(grammar_text) > 12_000 or len(input_string) > 4096:
        raise ValueError("Grammar or input exceeds the lab's size limit.")
    original = _read_cfg(grammar_text)
    start = original[0][0]
    nonterminals = {head for head, _ in original}
    terminals = {symbol for _, body in original for symbol in body if symbol not in nonterminals}
    if len(nonterminals) + len(terminals) > 128:
        raise ValueError("The lab accepts up to 128 distinct grammar symbols.")
    tokens = _cfg_input(input_string, terminals)
    columns = [*sorted(terminals | (set(tokens) - {"$"})), "$"]
    sets, ll_table, conflicts, warnings = _ll_tables(original, start=start)
    first = {head: values["first"] for head, values in sets.items()}
    follow = {head: values["follow"] for head, values in sets.items()}
    display = _display_table(ll_table)
    is_ll1 = not (conflicts or warnings)
    parsing = _blocked_parse()
    if is_ll1:
        trace = _ll_trace(tokens, ll_table, False, start=start, limit=640)
        _trace_details(trace, tokens, start, display)
        final = trace[-1]
        accepted = final["action"] == "Accept"
        if accepted:
            status = "Input string is valid according to the CFG."
        elif final["detail"].startswith("The parser exceeded"):
            status = final["detail"]
        else:
            status = f"Syntax Error at token {final['lookahead']!r}. {final['detail']}"
        nodes = {}
        edges = []
        for row in trace:
            for node in row["tree_nodes"]:
                nodes[node["id"]] = node
            edges.extend(row["tree_edges"])
        tree = {"root": "start", "nodes": list(nodes.values()), "edges": edges}
        parsing = {"accepted": accepted, "status_message": status, "trace": trace,
                   "tree_format": "delta", "parse_tree": tree}
    grammar = [_production(rule) for rule in original]
    return {
        **parsing,
        "start": start,
        "original_grammar": grammar,
        "effective_grammar": grammar, "transformed_nonterminals": [],
        "first_sets": first, "follow_sets": follow, "tokens": tokens, "terminals": columns,
        "table": display,
        "conflicts": conflicts, "grammar_warnings": warnings, "is_ll1": is_ll1,
    }
