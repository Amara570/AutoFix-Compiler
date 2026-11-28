"""Build predictive and canonical LR parsers for source statements."""

import ast
from bisect import bisect_right
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
import re

from .lexer import Tokenizer

EPSILON = "ε"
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


def _grammar(terminals, shape, closing, *, lr):
    rules = [("S′", ("S",))] if lr else []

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
            if lr:
                add(head, *(f"{head} {operator} {child}" for operator in others),
                    f"{head} is IsNot {child}", child)
            else:
                add(head, f"{child} CompareTail")
                add("CompareTail", *(f"{operator} {child} CompareTail" for operator in others),
                    f"is IsNot {child} CompareTail", "")
            add("IsNot", "not", "")
        elif lr:
            add(head, *(f"{head} {operator} {child}" for operator in operators), child)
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
    if lr:
        add("F", "Atom", *(f"F {suffix}" for suffix in postfix))
    else:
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
    reachable = {"S", "S′"} if lr else {"S"}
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


def _put(row, symbol, value, *, conflicts=None, key=None):
    existing = row.setdefault(symbol, value)
    if existing == value:
        return
    if conflicts is None:
        raise ValueError(f"Parsing table conflict on {symbol}")
    entries = conflicts.setdefault((key, symbol), [existing])
    if value not in entries:
        entries.append(value)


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


def _ll_tables(rules, *, start="S", conflicts=None):
    first, follow = _first_follow(rules, start)
    table = {head: {} for head in first}
    for rule in rules:
        head, body = rule
        starts = _sequence_first(body, first)
        lookaheads = starts - {EPSILON}
        if EPSILON in starts:
            lookaheads |= follow[head]
        for terminal in lookaheads:
            _put(table[head], terminal, rule, conflicts=conflicts, key=head)
    sets = {head: {"first": sorted(first[head]), "follow": sorted(follow[head])} for head in first}
    return sets, table


def _lr_tables(rules, *, conflicts=None, state_limit=None, item_limit=None):
    first = _first_sets(rules)
    by_head = defaultdict(list)
    for number, (head, _) in enumerate(rules):
        by_head[head].append(number)

    def closure(seed):
        items = set(seed)
        pending = list(seed)
        while pending:
            rule, dot, lookahead = pending.pop()
            _, body = rules[rule]
            if dot == len(body) or body[dot] not in by_head:
                continue
            for number in by_head[body[dot]]:
                for terminal in _sequence_first((*body[dot + 1:], lookahead), first):
                    item = (number, 0, terminal)
                    if item not in items:
                        items.add(item)
                        if item_limit is not None and len(items) > item_limit:
                            raise ValueError("LR(1) closure exceeds the lab's item limit.")
                        pending.append(item)
        return frozenset(items)

    initial = closure({(0, 0, "$")})
    states = [initial]
    indices = {initial: 0}
    action, goto = {}, {}
    item_count = len(initial)
    for index, items in enumerate(states):
        state = f"I{index}"
        action[state], goto[state] = {}, {}
        transitions = defaultdict(set)
        for rule, dot, lookahead in sorted(items):
            _, body = rules[rule]
            if dot < len(body):
                transitions[body[dot]].add((rule, dot + 1, lookahead))
            else:
                _put(action[state], lookahead, f"Reduce r{rule}" if rule else "Accept",
                     conflicts=conflicts, key=state)
        for symbol, seed in sorted(transitions.items()):
            target = closure(seed)
            if target not in indices:
                item_count += len(target)
                if state_limit is not None and len(states) >= state_limit:
                    raise ValueError("The grammar exceeds the lab's 256-state canonical LR(1) limit.")
                if item_limit is not None and item_count > item_limit:
                    raise ValueError("The canonical LR(1) collection exceeds the lab's item limit.")
                indices[target] = len(states)
                states.append(target)
            number = indices[target]
            if symbol in by_head:
                goto[state][symbol] = f"I{number}"
            else:
                _put(action[state], symbol, f"Shift s{number}", conflicts=conflicts, key=state)
    return action, goto


@lru_cache(maxsize=128)
def _tables(terminals, shape, closing):
    ll_rules = _grammar(set(terminals), shape, closing, lr=False)
    lr_rules = _grammar(set(terminals), shape, closing, lr=True)
    first_follow, ll = _ll_tables(ll_rules)
    action, goto = _lr_tables(lr_rules)
    lr_first, lr_follow = _first_follow(lr_rules, lr_rules[0][0])
    payload = {
        "terminals": (*terminals, "$"),
        "grammar": [_production(rule) for rule in ll_rules],
        "first_follow": first_follow,
        "ll1_table": {head: {terminal: _production(rule) for terminal, rule in row.items()}
                      for head, row in ll.items()},
        "lr1_grammar": [_production(rule) for rule in lr_rules],
        "lr1_first_follow": {head: {"first": sorted(values), "follow": sorted(lr_follow[head])}
                             for head, values in lr_first.items()},
        "lr1_action": action,
        "lr1_goto": goto,
        "lr1_table": {"action": action, "goto": goto},
    }
    return ll, lr_rules, payload


def _ll_trace(terminals, table, compact, *, start="S", limit=None):
    stack = ["$", start]
    cursor = 0
    trace = []
    while True:
        symbol, lookahead = stack[-1], terminals[cursor]
        if limit is not None and (len(trace) >= limit or len(stack) > 256):
            action, detail = "Error", "The parser exceeded the lab's step or stack limit."
        elif symbol == lookahead and symbol not in table:
            action = "Accept" if symbol == "$" else "Match"
            detail = lookahead if action == "Match" else ""
        else:
            rule = table.get(symbol, {}).get(lookahead)
            if rule is None:
                action, detail = "Error", f"No prediction for {symbol} with lookahead {lookahead}."
            else:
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


def _lr_trace(terminals, rules, action_table, goto_table, compact, *, limit=None):
    states, symbols, trace = ["I0"], [], []
    cursor = 0
    while True:
        stopped = limit is not None and (len(trace) >= limit or len(states) > 256)
        transition = "Error" if stopped else action_table[states[-1]].get(terminals[cursor], "Error")
        action, _, argument = transition.partition(" ")
        detail, target = "", None
        if action == "Shift":
            target = f"I{argument[1:]}"
            detail = f"{terminals[cursor]} → {target}"
        elif action == "Reduce":
            rule = rules[int(argument[1:])]
            detail = f"{argument} · {_production(rule)}"
            head, body = rule
            target = goto_table[states[-len(body) - 1]][head]
        elif action == "Error":
            detail = ("The parser exceeded the lab's step or stack limit." if stopped else
                      f"No action in {states[-1]} with lookahead {terminals[cursor]}.")
        row = dict(step=len(trace) + 1, input_index=cursor, action=action, detail=detail)
        if limit is not None and action == "Reduce":
            row["production"] = {"head": head, "body": body}
        if target:
            row["target"] = target
        if not compact:
            row.update(state_stack=states.copy(), symbol_stack=symbols.copy(), input=terminals[cursor:])
        trace.append(row)
        if action in {"Accept", "Error"}:
            return trace
        if action == "Shift":
            states.append(target)
            symbols.append(terminals[cursor])
            cursor += 1
        else:
            if body:
                del states[-len(body):]
                del symbols[-len(body):]
            states.append(target)
            symbols.append(head)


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
        ll, lr_rules, tables = _tables(tuple(sorted(set(kinds))), shape, closing)
        compact = len(terminals) > 256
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
            "ll1_trace": _ll_trace(terminals, ll, compact),
            "lr1_trace": _lr_trace(terminals, lr_rules, tables["lr1_action"], tables["lr1_goto"], compact),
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


def _remove_direct_recursion(rules):
    grouped = defaultdict(list)
    occupied = {symbol for head, body in rules for symbol in (head, *body)}
    for head, body in rules:
        grouped[head].append(body)
    effective, transformed = [], []
    for head, bodies in grouped.items():
        recursive = [body[1:] for body in bodies if body[:1] == (head,)]
        base = [body for body in bodies if body[:1] != (head,)]
        if not recursive or not base:
            # Without a base case this nonterminal cannot derive a finite string.
            effective.extend((head, body) for body in bodies)
            continue
        transformed.append(head)
        recursive = [body for body in recursive if body]
        if not recursive:
            effective.extend((head, body) for body in base)
            continue
        tail = head + "'"
        while tail in occupied:
            tail += "'"
        occupied.add(tail)
        effective.extend((head, (*body, tail)) for body in base)
        effective.extend((tail, (*body, tail)) for body in recursive)
        effective.append((tail, ()))
    return tuple(effective), transformed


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


def _trace_details(trace, tokens, start, table, goto, *, is_lr):
    """Attach table coordinates and changes to the tree visible before each action."""
    frontier = [] if is_lr else ["start"]
    new_nodes = [] if is_lr else [{"id": "start", "symbol": start}]
    new_edges = []
    for row in trace:
        step, action = row["step"], row["action"]
        lookahead = tokens[row["input_index"]]
        state = row["state_stack"][-1] if is_lr else row["stack"][-1]
        production = row.get("production")
        rule = _production((production["head"], production["body"])) if production else None
        table_cell = ({"table": "ACTION" if is_lr else "M", "row": state, "column": lookahead,
                       "value": table[state].get(lookahead)} if state in table else None)
        row.update(lookahead=lookahead, remaining_input=row["input"], action_type=action.upper(),
                   rule_used=rule, table_cell=table_cell, tree_nodes=new_nodes, tree_edges=new_edges)
        new_nodes, new_edges = [], []
        if is_lr:
            row["stack"] = row["state_stack"]
        if action == "Expand":
            parent = frontier.pop()
            body = production["body"]
            new_nodes = [{"id": f"{step}-{index}", "symbol": symbol}
                         for index, symbol in enumerate(body or (EPSILON,))]
            new_edges = [{"from": parent, "to": node["id"]} for node in new_nodes]
            if body:
                frontier.extend(node["id"] for node in reversed(new_nodes))
            row["explanation"] = f"With {state} on top and lookahead {lookahead!r}, expand using {rule}."
        elif action == "Match":
            new_nodes = [{"id": frontier.pop(), "symbol": lookahead, "matched": True}]
            row["explanation"] = f"The top terminal matches {lookahead!r}. Pop it and advance the input."
        elif action == "Shift":
            frontier.append(step)
            new_nodes = [{"id": step, "symbol": lookahead, "matched": True}]
            row["explanation"] = f"ACTION shifts {lookahead!r} from {state} into {row['target']}."
        elif action == "Reduce":
            count = len(production["body"])
            previous_state = row["state_stack"][-count - 1]
            head = production["head"]
            row["goto_cell"] = {"table": "GOTO", "row": previous_state, "column": head,
                                "value": goto[previous_state][head]}
            children = frontier[-count:] if count else [f"{step}-epsilon"]
            if count:
                del frontier[-count:]
            else:
                new_nodes.append({"id": children[0], "symbol": EPSILON})
            frontier.append(step)
            new_nodes.append({"id": step, "symbol": head})
            new_edges = [{"from": step, "to": child} for child in children]
            row["explanation"] = f"Reduce by {rule}. GOTO from {previous_state} on {head} enters {row['target']}."
        elif action == "Accept":
            row["explanation"] = f"The input is complete and the parser has recognized {start}."
        else:
            row["explanation"] = row["detail"]


def parse_custom_cfg(grammar_text, input_string, mode):
    """Build one deterministic parser and run it against a custom input."""
    mode = mode.lower().replace("(", "").replace(")", "")
    if mode not in {"ll1", "lr1"}:
        raise ValueError("Parser mode must be LL(1) or LR(1).")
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
    conflicts = {}
    is_lr = mode == "lr1"
    ll_display, lr_action, lr_goto, transformed = {}, {}, {}, []
    if is_lr:
        augmented = start + "'"
        while augmented in nonterminals or augmented in terminals:
            augmented += "'"
        effective = ((augmented, (start,)), *original)
        lr_action, lr_goto = _lr_tables(effective, conflicts=conflicts, state_limit=256, item_limit=12_000)
        first, follow = _first_follow(effective, augmented)
        normalize = str
        display = {state: row.copy() for state, row in lr_action.items()}
    else:
        effective, transformed = _remove_direct_recursion(original)
        sets, ll_table = _ll_tables(effective, start=start, conflicts=conflicts)
        first = {head: values["first"] for head, values in sets.items()}
        follow = {head: values["follow"] for head, values in sets.items()}
        normalize = _production
        display = ll_display = {head: {terminal: _production(rule) for terminal, rule in row.items()}
                                for head, row in ll_table.items()}
    first = {head: sorted(values) for head, values in first.items()}
    follow = {head: sorted(values) for head, values in follow.items()}
    conflict_list = []
    for (row, column), values in sorted(conflicts.items()):
        alternatives = [normalize(value) for value in values]
        display[row][column] = " / ".join(alternatives)
        conflict_list.append({"row": row, "column": column, "alternatives": alternatives})
    if conflict_list:
        parser_name = "LR(1)" if is_lr else "LL(1)"
        detail = f"The grammar has {len(conflict_list)} {parser_name} table conflict(s). Resolve them to run this parser."
        stack = {"state_stack": ["I0"], "symbol_stack": []} if is_lr else {"stack": ["$", start]}
        trace = [dict(step=1, input_index=0, input=tokens, action="Error", detail=detail, **stack)]
    elif is_lr:
        trace = _lr_trace(tokens, effective, lr_action, lr_goto, False, limit=640)
    else:
        trace = _ll_trace(tokens, ll_table, False, start=start, limit=640)
    _trace_details(trace, tokens, start, display, lr_goto, is_lr=is_lr)
    if conflict_list:
        cell = conflict_list[0]
        trace[0]["table_cell"] = {"table": "ACTION" if is_lr else "M", "row": cell["row"],
                                  "column": cell["column"], "value": display[cell["row"]][cell["column"]]}
    final = trace[-1]
    accepted = final["action"] == "Accept"
    if accepted:
        status = "Input string is valid according to the CFG."
    elif conflict_list or final["detail"].startswith("The parser exceeded"):
        status = final["detail"]
    else:
        status = f"Syntax Error at token {final['lookahead']!r}. {final['detail']}"
    grammar = [_production(rule) for rule in effective]
    return {
        "accepted": accepted, "status_message": status, "mode": mode, "start": start,
        "original_grammar": [_production(rule) for rule in original],
        "effective_grammar": grammar, "transformed_nonterminals": transformed,
        "first_sets": first, "follow_sets": follow, "tokens": tokens, "terminals": columns,
        "table": {"action": display, "goto": lr_goto} if is_lr else ll_display,
        "trace": trace, "tree_format": "delta", "conflicts": conflict_list,
    }
