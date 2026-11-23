"""FastAPI interface for the AutoFix Compiler IDE."""

from bisect import bisect_right
from dataclasses import asdict
from io import StringIO
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore
from traceback import format_exception_only

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.ai_fixer import AIAutoFixer
from src.codegen import CodeGenerator
from src.ir_gen import IRGenerator, repaired_line_map
from src.lexer import Tokenizer, token_end
from src.parser import Parser
from src.python_bridge import compile_python
from src.python_fixer import repair_runtime_division
from src.semantic import SemanticAnalyzer


ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend" / "dist"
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
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
if (FRONTEND / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="frontend-assets")


class CompileRequest(BaseModel):
    code: str = Field(max_length=12_000)
    auto_fix: bool = True
    run_output: bool = True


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
        command = [sys.executable, "-I", "-u", "-X", "utf8", str(ROOT / "src" / "web_runner.py")]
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


def _tokens_json(tokens, source):
    records = []
    line_starts = [0, *(match.end() for match in re.finditer(r"\r\n|[\r\n]", source))]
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
        record.update(index=index, start=start, end=end, span=f"[{start}..{end}]")
        records.append(record)
    return records


def _report_compile_failure(result, run_output):
    if run_output:
        blocking = [issue for issue in result["remaining_diagnostics"]
                    if issue["severity"] == "ERROR" or issue["code"] == "SEC001"]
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
            result["tac_ir"] = IRGenerator().generate(repair.ast, repaired_line_map(source, repair.source))
            return attempted
        following = _runtime_error(attempted)
        if following is None or following["type"] not in repairable:
            break
        program, error = repair.ast, following
    result["remaining_diagnostics"].append(observed)
    return execution


@app.post("/api/compile")
def compile_program(request: CompileRequest):
    source = request.code.replace("\r\n", "\n").replace("\r", "\n")
    result = {"tokens": [], "ast": "", "ast_tree": None, "diagnostics": [], "remaining_diagnostics": [],
              "original_source": request.code, "fixed_source": request.code, "symbol_table": [],
              "suggested_fixed_source": source, "suggested_repairs_count": 0,
              "language": "autofix", "tac_ir": [], "generated_python": "", "execution_output": None}
    try:
        lexer = Tokenizer(source)
        result["language"] = lexer.language
        python_mode = lexer.language == "python"
        if not python_mode:
            lexer = Tokenizer(request.code, "autofix")
        tokens = lexer.tokenize(recover=True)
        result["tokens"] = _tokens_json(tokens, source if python_mode else request.code)
        if python_mode and source != request.code:
            original_starts = [0, *(match.end() for match in re.finditer(r"\r\n|[\r\n]", request.code))]
            normalized_starts = [0, *(match.end() for match in re.finditer(r"\n", source))]
            for record in result["tokens"]:
                for key in ("start", "end"):
                    offset = record[key]
                    row = bisect_right(normalized_starts, offset) - 1
                    record[key] = offset + original_starts[row] - normalized_starts[row]
                record["span"] = f"[{record['start']}..{record['end']}]"
        parser = Parser(tokens, source=source, language=lexer.language)
        program = parser.parse(recover=True)
        lexer_issues = [] if python_mode and parser.diagnostics else list(map(_syntax_diagnostic, lexer.diagnostics))
        syntax = sorted(
            [*lexer_issues, *map(asdict, parser.diagnostics)],
            key=lambda issue: (issue["line"], issue["column"]),
        )
        result["diagnostics"].extend(syntax)
        ast_text = StringIO()
        program.pretty_print(file=ast_text)
        result["ast"] = ast_text.getvalue()
        analyzer = SemanticAnalyzer()
        issues = analyzer.analyze(program, identifier_tokens=parser.identifier_tokens)
        result["symbol_table"] = [asdict(symbol) for symbol in analyzer.symbol_metadata]
        result["diagnostics"].extend(_diagnostic(issue) for issue in issues)
        severities = {}
        for issue in result["diagnostics"]:
            line, severity = issue["line"], issue["severity"]
            if severity == "ERROR" or line not in severities:
                severities[line] = severity
        result["ast_tree"] = program.to_tree(severities)
        if result["diagnostics"]:
            repair_diagnostics = result["diagnostics"].copy()
            try:
                if python_mode:
                    repair = AIAutoFixer(source.split("\n"), issues).fix_python(
                        recovered_source=parser.recovered_source, use_ai=request.auto_fix,
                        diagnostics=repair_diagnostics,
                    )
                else:
                    repair = _suggest_repair(source, issues, syntax, repair_diagnostics, request.auto_fix)
            except (SyntaxError, RecursionError, ValueError, UnicodeError):
                repair = None
            if repair is not None:
                if not repair.diagnostics and repair.source != source:
                    result["suggested_fixed_source"] = repair.source
                    result["suggested_repairs_count"] = len(repair_diagnostics)
                if request.auto_fix:
                    result["diagnostics"] = repair_diagnostics
                    program, issues = repair.ast, repair.diagnostics
                    result["fixed_source"] = repair.source
                    syntax = []
        result["remaining_diagnostics"] = syntax + [_diagnostic(issue) for issue in issues]
        line_map = None
        if request.auto_fix and result["fixed_source"] != request.code:
            line_map = repaired_line_map(source, result["fixed_source"])
        result["tac_ir"] = IRGenerator().generate(program, line_map)
        raw_python = python_mode and not request.auto_fix
        if raw_python:
            try:
                compile_python(request.code)
            except SyntaxError as error:
                if not syntax:
                    issue = _syntax_diagnostic(error)
                    result["diagnostics"].append(issue)
                    result["remaining_diagnostics"].append(issue)
                if request.run_output:
                    summary = f"Line {error.lineno or 1}: {type(error).__name__}: {error.msg}"
                    result["execution_output"] = {
                        "stdout": "", "exit_code": 1, "timed_out": False,
                        "stderr": summary + "\n" + "".join(format_exception_only(type(error), error)),
                    }
                return result
        elif syntax:
            return _report_compile_failure(result, request.run_output)

        generated = request.code if raw_python else CodeGenerator().generate(program)
        if not raw_python:
            compile_python(generated)
        result["generated_python"] = generated
        if not raw_python and any(issue.severity == "ERROR" or issue.code == "SEC001" for issue in issues):
            return _report_compile_failure(result, request.run_output)
        if request.run_output:
            execution = _run_python(generated, python_mode=python_mode)
            if python_mode:
                execution = _repair_python_execution(result, program, source, execution, request.auto_fix)
            if execution["exit_code"] not in (0, None):
                execution["stderr"] = f"Runtime Error Report:\n{execution['stderr']}"
                execution["exit_code"] = 1
            result["execution_output"] = execution
    except (SyntaxError, RecursionError, ValueError, UnicodeError) as exc:
        issue = _syntax_diagnostic(exc)
        result["diagnostics"].append(issue)
        result["remaining_diagnostics"].append(issue)
        return _report_compile_failure(result, request.run_output)
    return result
