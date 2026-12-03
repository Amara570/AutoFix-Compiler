"""FastAPI interface for the AutoFix Compiler IDE."""

from bisect import bisect_right
from dataclasses import asdict
from io import StringIO
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import BoundedSemaphore

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.ai_fixer import AIAutoFixer
from src.codegen import CodeGenerator
from src.ir_gen import IRGenerator, repaired_line_map
from src.lexer import Tokenizer, token_end
from src.parser import Parser, python_program
from src.parsing_lab import autofix_cfg, build_parsing_lab, parse_custom_cfg
from src.python_bridge import compile_python, parse_python, recover_python
from src.python_fixer import repair_runtime_division
from src.semantic import SemanticAnalyzer
from src.tac_optimizer import optimize_tac


ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend" / "dist"
PORT = int(os.environ.get("PORT", 8000))
SAMPLES = (
    ("all_bugs", "All Bugs & Security Showcase", "showcase.af", "buggy_test.af"),
    ("divide_by_zero", "Divide by Zero Error", "divide_by_zero.af", "divide_by_zero.af"),
    ("security_secrets", "Hardcoded Secrets & API Keys", "security_secrets.af", "security_secrets.af"),
    ("uninitialized_vars", "Uninitialized Variables", "uninitialized_vars.af", "uninitialized_vars.af"),
    ("dead_code", "Dead Code Elimination", "dead_code.af", "dead_code.af"),
    ("clean_program", "Clean Error-Free Program", "clean_math.af", "clean_math.af"),
    ("python_buggy", "Python Code (Bugs & Auto-Fix)", "app_buggy.py", "app_buggy.py"),
)
EXECUTION_SLOTS = BoundedSemaphore(4)
app = FastAPI(title="AutoFix Compiler")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
if (FRONTEND / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="frontend-assets")


class CompileRequest(BaseModel):
    code: str = Field(max_length=12_000)
    auto_fix: bool = True
    run_output: bool = True


class ParseCFGRequest(BaseModel):
    grammar_text: str = Field(max_length=12_000)
    input_string: str = Field(max_length=4096)


@app.post("/api/parse-cfg")
def parse_cfg(request: ParseCFGRequest):
    try:
        return parse_custom_cfg(request.grammar_text, request.input_string)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/api/autofix-cfg")
def repair_cfg(request: ParseCFGRequest):
    try:
        repair = autofix_cfg(request.grammar_text)
        analysis = parse_custom_cfg(repair["fixed_grammar"], request.input_string)
        return {**repair, **analysis}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/", include_in_schema=False)
def index():
    built_index = FRONTEND / "index.html"
    return FileResponse(built_index if built_index.is_file() else ROOT / "web" / "index.html")


@app.get("/api/samples")
def samples():
    return [
        {"id": preset_id, "title": title, "filename": filename,
         "code": (ROOT / "samples" / source_file).read_text(encoding="utf-8")}
        for preset_id, title, filename, source_file in SAMPLES
    ]


def _decode(stream: bytes | None) -> str:
    return (stream or b"").decode("utf-8", errors="replace").replace("\r\n", "\n")


def _run_python(source: str, *, python_mode: bool = False) -> dict:
    if not EXECUTION_SLOTS.acquire(blocking=False):
        return {"stdout": "", "stderr": "Execution slots are busy. Try again shortly.",
                "exit_code": None, "timed_out": False}

    try:
        # Preserve only Windows loader settings. The generated program sees no API credentials.
        env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
        interpreter = sys.executable
        if interpreter.endswith("uwsgi"):
            interpreter = shutil.which("python3.10") or shutil.which("python3") or sys.executable
        command = [interpreter, "-I", "-u", "-X", "utf8", str(ROOT / "src" / "web_runner.py")]
        if python_mode:
            command.append("--python")
        child = subprocess.run(
            command,
            input=source.encode("utf-8"), capture_output=True, timeout=3, env=env, check=False,
        )
        return {"stdout": _decode(child.stdout), "stderr": _decode(child.stderr),
                "exit_code": child.returncode, "timed_out": False}
    except subprocess.TimeoutExpired as exc:
        return {"stdout": _decode(exc.stdout),
                "stderr": _decode(exc.stderr) + "Execution timed out after 3 seconds.",
                "exit_code": None, "timed_out": True}
    except OSError:
        return {"stdout": "", "stderr": "Could not start the Python runner.",
                "exit_code": None, "timed_out": False}
    finally:
        EXECUTION_SLOTS.release()


def _diagnostic(issue):
    record = {"severity": issue.severity, "code": issue.code,
              "message": issue.message, "line": issue.line}
    if issue.suggestion:
        record["suggestion"] = issue.suggestion
    return record


def _syntax_diagnostic(error):
    message = ("Program nesting exceeds the compiler limit." if isinstance(error, RecursionError)
               else error.msg if isinstance(error, SyntaxError) and hasattr(error, "msg") else str(error))
    location = re.search(r"\bline (\d+)\b", message)
    return {"severity": "ERROR", "code": "SYN001", "message": message,
            "line": getattr(error, "line", None) or getattr(error, "lineno", None) or (int(location[1]) if location else 1),
            "column": getattr(error, "column", None) or getattr(error, "offset", None) or 1}


def _tokens_json(tokens, source, original_source):
    records = []
    line_starts = [0, *(match.end() for match in re.finditer(r"\r\n|[\r\n]", source))]
    original_starts = (line_starts if source == original_source else
                       [0, *(match.end() for match in re.finditer(r"\r\n|[\r\n]", original_source))])
    ascii_source = original_source.isascii()

    def original_offset(offset):
        row = bisect_right(line_starts, offset) - 1
        return original_starts[row] + offset - line_starts[row]

    def editor_position(offset):
        row = bisect_right(original_starts, offset) - 1
        column = offset - original_starts[row]
        if not ascii_source:
            prefix = original_source[original_starts[row]:offset]
            column = len(prefix.encode("utf-16-le", errors="surrogatepass")) // 2
        return row + 1, column + 1

    for index, token in enumerate(tokens):
        record = asdict(token)
        if isinstance(token.value, float) and not math.isfinite(token.value):
            record["value"] = str(token.value)
        start, end = token.start, token.end
        if start is None or end is None:
            line_start = line_starts[token.line - 1]
            start = line_start + token.column - 1
            try:
                end = start if token.type == "EOF" else line_start + token_end(source[line_start:], token)
            except AttributeError:
                end = min(len(source), start + len(str(token.value))) if token.value is not None else start
        start, end = original_offset(start), original_offset(end)
        line, column = editor_position(start)
        end_line, end_column = editor_position(end)
        record.update(index=index, start=start, end=end, span=f"[{start}..{end}]",
                      lexeme=original_source[start:end],
                      editor_range={"line": line, "column": column, "endLine": end_line, "endColumn": end_column})
        records.append(record)
    return records


def _blocks_compilation(issue):
    return issue["severity"] == "ERROR" or issue["code"] == "SEC001"


def _halt_compilation(result, stage, run_output):
    result["halted_stage"] = stage
    result["halt_reason"] = (
        "Syntax Error detected — AST, Symbol Table, and TAC IR cannot be constructed until syntax errors are fixed."
        if stage == "Syntax Analysis" else
        "Semantic Error detected — Three-Address Code (TAC IR) and Optimization are blocked until semantic errors are resolved."
    )
    result["has_syntax_error"] = stage == "Syntax Analysis"
    result["has_semantic_error"] = stage == "Semantic Analysis"
    return _report_compile_failure(result, run_output)


def _report_compile_failure(result, run_output):
    if run_output:
        blocking = [issue for issue in result["remaining_diagnostics"] if _blocks_compilation(issue)]
        python_mode = result["language"] == "python"
        details = []
        for issue in blocking:
            label = ""
            if python_mode:
                kind = {"ERR001": "NameError", "ERR002": "ZeroDivisionError"}.get(issue["code"])
                if issue["code"].startswith("SYN"):
                    kind = "IndentationError" if issue["code"] == "SYN004" else "SyntaxError"
                if kind:
                    label = f"{kind}: "
            details.append(f"[{issue['code']}] Line {issue['line']}: {label}{issue['message']}")
        result["execution_output"] = {
            "stdout": "",
            "stderr": "\n".join([f"Compilation Failed with {len(details)} Error(s):", *details]),
            "exit_code": 1,
            "timed_out": False,
        }
    return result


def _suggest_repair(source, issues, syntax, diagnostics, use_ai):
    fixer = AIAutoFixer(source.split("\n"), issues)
    if use_ai:
        repair = fixer.repair_with_ai(diagnostics)
        if repair is not None:
            return repair
    if syntax:
        recovered = fixer.recover_syntax()
        if recovered == source:
            return None
        checked = Parser(Tokenizer(recovered, "autofix").tokenize()).parse()
        checked_issues = SemanticAnalyzer().analyze(checked)
        for issue in map(_diagnostic, checked_issues):
            if issue not in diagnostics:
                diagnostics.append(issue)
        fixer = AIAutoFixer(recovered.split("\n"), checked_issues)
    return fixer.fix(use_ai=False)


def _runtime_error(execution):
    match = re.match(r"Line (\d+): (\w+): ([^\r\n]*)", execution["stderr"])
    if execution["exit_code"] != 1 or not match:
        return None
    return {"line": int(match[1]), "type": match[2], "message": match[3]}


def _repair_python_execution(result, program, source, execution, auto_fix):
    error = _runtime_error(execution)
    if error is None:
        return execution
    repairable = {"ZeroDivisionError", "NameError", "IndexError", "TypeError"}
    if error["type"] not in repairable:
        return execution
    line_map = repaired_line_map(source, program.source) if source != program.source else {}
    original_line = line_map.get(error["line"], (error["line"], False))[0]
    observed = {"code": "RUN001", "severity": "ERROR", "line": original_line,
                "message": f"{error['type']}: {error['message']}"}
    result["diagnostics"].append(observed)
    for _ in range(2 if auto_fix else 1):
        repair = repair_runtime_division(program, error["line"]) if error["type"] == "ZeroDivisionError" else None
        if repair is None and auto_fix:
            repair = AIAutoFixer(program.source.split("\n"), []).fix_python(use_ai=True, runtime_error=error)
        if repair is None or repair.diagnostics or repair.source == program.source:
            break
        if not auto_fix:
            result["suggested_fixed_source"] = repair.source
            result["suggested_repairs_count"] = len(result["diagnostics"])
            break
        generated = CodeGenerator().generate(repair.ast)
        attempted = _run_python(generated, python_mode=True)
        if attempted["exit_code"] == 0:
            result["suggested_fixed_source"] = repair.source
            result["suggested_repairs_count"] = len(result["diagnostics"])
            result["fixed_source"] = repair.source
            result["generated_python"] = generated
            result["generated_code"] = generated
            result["tac_ir"] = IRGenerator().generate(repair.ast, repaired_line_map(source, repair.source))
            return attempted
        following = _runtime_error(attempted)
        if following is None or following["type"] not in repairable:
            break
        program, error = repair.ast, following
    result["remaining_diagnostics"].append(observed)
    return execution


def _parse_source(source, tokens, language):
    if language == "python":
        return python_program(parse_python(source), source), None
    parser = Parser(tokens, source=source, language=language)
    return parser.parse(), parser.identifier_tokens


def _analyze_program(program, identifiers):
    analyzer = SemanticAnalyzer()
    issues = analyzer.analyze(program, identifier_tokens=identifiers)
    return issues, [asdict(symbol) for symbol in analyzer.symbol_metadata]


def _publish_analysis(result, source, tokens, program, symbols):
    ast_text = StringIO()
    program.pretty_print(file=ast_text)
    result["ast"] = ast_text.getvalue()
    severities = {}
    for issue in result["remaining_diagnostics"]:
        line, severity = issue["line"], issue["severity"]
        if severity == "ERROR" or line not in severities:
            severities[line] = severity
    result["ast_tree"] = program.to_tree(severities)
    result["symbol_table"] = result["symbols"] = symbols
    result["parsing_lab"] = build_parsing_lab(source, tokens, result["language"])


@app.post("/api/compile")
def compile_program(request: CompileRequest):
    source = request.code.replace("\r\n", "\n").replace("\r", "\n")
    result = {"tokens": [], "ast": None, "ast_tree": None, "diagnostics": [], "remaining_diagnostics": [],
              "original_source": request.code, "fixed_source": request.code, "symbol_table": [],
              "suggested_fixed_source": source, "suggested_repairs_count": 0,
              "language": "autofix", "tac_ir": [], "optimized_tac": [], "optimization_log": [],
              "optimization_stats": {"original_count": 0, "optimized_count": 0, "reduction_percent": 0},
              "generated_python": "", "generated_code": "", "symbols": [],
              "parsing_lab": {"statements": [], "empty": not source.strip()}, "execution_output": None,
              "halted_stage": None, "halt_reason": None, "has_syntax_error": False, "has_semantic_error": False}
    try:
        lexer = Tokenizer(source)
        result["language"] = lexer.language
        python_mode = lexer.language == "python"
        if not python_mode:
            lexer = Tokenizer(request.code, "autofix")
        tokens = lexer.tokenize(recover=True)
        result["tokens"] = _tokens_json(tokens, source if python_mode else request.code, request.code)
        syntax = list(map(_syntax_diagnostic, lexer.diagnostics))
        issues = []
        effective_source, effective_tokens = request.code, tokens
        if python_mode or not syntax:
            try:
                program, identifiers = _parse_source(source, tokens, lexer.language)
            except (SyntaxError, RecursionError, ValueError, UnicodeError) as error:
                syntax = [_syntax_diagnostic(error)]
        if not syntax:
            issues, symbols = _analyze_program(program, identifiers)
        result["diagnostics"].extend(syntax)
        result["diagnostics"].extend(_diagnostic(issue) for issue in issues)
        if result["diagnostics"]:
            repair_diagnostics = result["diagnostics"].copy()
            try:
                if python_mode:
                    recovered_source = None
                    if syntax:
                        _, recovered_source, recovered_diagnostics = recover_python(source)
                        if recovered_diagnostics:
                            syntax = list(map(asdict, recovered_diagnostics))
                            result["diagnostics"] = syntax.copy()
                            repair_diagnostics = syntax.copy()
                    repair = AIAutoFixer(source.split("\n"), issues).fix_python(
                        recovered_source=recovered_source, use_ai=request.auto_fix,
                        diagnostics=repair_diagnostics,
                    )
                else:
                    repair = _suggest_repair(source, issues, syntax, repair_diagnostics, request.auto_fix)
                if repair is not None and repair.source != source and request.auto_fix:
                    repaired_tokens = Tokenizer(repair.source, lexer.language).tokenize()
                    repaired_program, repaired_identifiers = _parse_source(repair.source, repaired_tokens, lexer.language)
                    repaired_issues, repaired_symbols = _analyze_program(repaired_program, repaired_identifiers)
                    program, issues, symbols = repaired_program, repaired_issues, repaired_symbols
                    effective_source, effective_tokens = repair.source, repaired_tokens
                    result["diagnostics"] = repair_diagnostics
                    result["fixed_source"] = repair.source
                    syntax = []
            except (SyntaxError, RecursionError, ValueError, UnicodeError):
                repair = None
            if repair is not None:
                if not repair.diagnostics and repair.source != source:
                    result["suggested_fixed_source"] = repair.source
                    result["suggested_repairs_count"] = len(repair_diagnostics)
        result["remaining_diagnostics"] = syntax + [_diagnostic(issue) for issue in issues]
        if syntax:
            return _halt_compilation(result, "Syntax Analysis", request.run_output)

        _publish_analysis(result, effective_source, effective_tokens, program, symbols)
        if any(map(_blocks_compilation, result["remaining_diagnostics"])):
            return _halt_compilation(result, "Semantic Analysis", request.run_output)

        line_map = None
        if request.auto_fix and result["fixed_source"] != request.code:
            line_map = repaired_line_map(source, result["fixed_source"])
        raw_python = python_mode and not request.auto_fix
        generated = request.code if raw_python else CodeGenerator().generate(program)
        if not raw_python:
            compile_python(generated)
        result["tac_ir"] = IRGenerator().generate(program, line_map)
        result["generated_python"] = result["generated_code"] = generated
        if request.run_output:
            execution = _run_python(generated, python_mode=python_mode)
            if python_mode:
                execution = _repair_python_execution(result, program, source, execution, request.auto_fix)
            if execution["exit_code"] not in (0, None):
                execution["stderr"] = f"Runtime Error Report:\n{execution['stderr']}"
                execution["exit_code"] = 1
            result["execution_output"] = execution
        result.update(optimize_tac(result["tac_ir"]))
    except (SyntaxError, RecursionError, ValueError, UnicodeError) as exc:
        issue = _syntax_diagnostic(exc)
        result["diagnostics"].append(issue)
        result["remaining_diagnostics"].append(issue)
        return _report_compile_failure(result, request.run_output)
    return result


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def frontend_fallback(path: str):
    if path.partition("/")[0] in {"api", "assets"}:
        raise HTTPException(status_code=404)

    built_index = FRONTEND / "index.html"
    asset = (FRONTEND / path).resolve()
    if asset.is_relative_to(FRONTEND.resolve()) and asset.is_file():
        return FileResponse(asset)
    if built_index.is_file():
        return FileResponse(built_index)
    if not path:
        return index()
    raise HTTPException(status_code=404)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
