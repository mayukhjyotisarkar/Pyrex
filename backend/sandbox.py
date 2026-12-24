import ast
import json
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass

# Limit concurrent sandbox subprocesses to protect server CPU/RAM
_SANDBOX_SEMAPHORE = threading.Semaphore(4)

FORBIDDEN_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.Global,
    ast.Nonlocal,
    ast.AsyncFunctionDef,
    ast.AsyncFor,
    ast.AsyncWith,
    ast.With,
    ast.Await,
    ast.Yield,
    ast.YieldFrom,
)

FORBIDDEN_NAMES = {
    "__import__",
    "eval",
    "exec",
    "compile",
    "open",
    "input",
    "breakpoint",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "dir",
    "memoryview",
    "object",
    "type",
    "classmethod",
    "staticmethod",
    "super",
    "property",
    "help",
    "license",
    "credits",
    "copyright",
}

# Introspection & frame-walking attributes that enable sandbox escape via exceptions/generators/format
FORBIDDEN_ATTRS = {
    "format_map",
    "mro",
    "subclasses",
    "tb_frame",
    "tb_next",
    "f_globals",
    "f_locals",
    "f_builtins",
    "f_back",
    "f_code",
    "gi_frame",
    "gi_code",
    "cr_frame",
    "cr_code",
    "ag_frame",
    "ag_code",
    "func_globals",
    "func_code",
    "co_consts",
}

# Isolated runner script:
# - Strips all module/system references from SAFE_BUILTINS function globals so
#   "{0.__globals__}".format(range) cannot reach sys, io, os, or real __builtins__.
# - Enforces bounded stdout, recursion depth, integer digit cap, and safe pow/range.
_RUNNER_SCRIPT = r"""
import io, json, sys, contextlib

if hasattr(sys, "set_int_max_str_digits"):
    sys.set_int_max_str_digits(1000)
sys.setrecursionlimit(200)

try:
    import resource
    # Cap virtual memory (256 MB) and CPU time (2s) on POSIX hosts
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
except Exception:
    pass


class _BoundedStringIO(io.StringIO):
    def __init__(self, max_chars=8000):
        super().__init__()
        self._max = max_chars
        self._count = 0

    def write(self, s):
        if not isinstance(s, str):
            s = str(s)
        if self._count + len(s) > self._max:
            remaining = max(0, self._max - self._count)
            if remaining:
                super().write(s[:remaining])
                self._count += remaining
            raise MemoryError("Output limit exceeded (max 8,000 characters in sandbox).")
        self._count += len(s)
        return super().write(s)


# Build helper functions in an isolated globals dict containing ZERO stdlib modules
_helper_ns = {
    "__builtins__": {},
    "_range": range,
    "_len": len,
    "_pow": pow,
    "_ValueError": ValueError,
    "_abs": abs,
    "_isinstance": isinstance,
    "_int": int,
    "_float": float,
}
exec(
    "def safe_range(*args):\n"
    "    r = _range(*args)\n"
    "    if _len(r) > 10000:\n"
    "        raise _ValueError('Range limit exceeded (max 10,000 steps in sandbox).')\n"
    "    return r\n"
    "def safe_pow(a, b, mod=None):\n"
    "    if mod is None and _isinstance(b, (_int, _float)) and _abs(b) > 1000:\n"
    "        raise _ValueError('Exponent too large in sandbox (max 1000).')\n"
    "    return _pow(a, b) if mod is None else _pow(a, b, mod)\n",
    _helper_ns,
    _helper_ns,
)

SAFE_BUILTINS = {
    "print": print,
    "len": len,
    "range": _helper_ns["safe_range"],
    "pow": _helper_ns["safe_pow"],
    "sum": sum,
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "sorted": sorted,
    "reversed": reversed,
    "enumerate": enumerate,
    "zip": zip,
    "map": map,
    "filter": filter,
    "any": any,
    "all": all,
    "chr": chr,
    "ord": ord,
    "isinstance": isinstance,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
    "list": list,
    "dict": dict,
    "tuple": tuple,
    "set": set,
    "frozenset": frozenset,
    "True": True,
    "False": False,
    "None": None,
}

code = sys.stdin.read()
buf = _BoundedStringIO(8000)
try:
    namespace = {"__builtins__": SAFE_BUILTINS}
    with contextlib.redirect_stdout(buf):
        exec(compile(code, "<pyrex>", "exec"), namespace, namespace)
    sys.stdout.write(json.dumps({"success": True, "stdout": buf.getvalue()[:4000], "error": None}))
except BaseException as exc:
    sys.stdout.write(
        json.dumps(
            {
                "success": False,
                "stdout": buf.getvalue()[:4000],
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
    )
"""


@dataclass
class ExecutionResult:
    success: bool
    stdout: str
    error: str | None = None


def _clean_subprocess_env() -> dict[str, str]:
    """Return a minimal env stripped of all backend secrets (DB URIs, API/JWT keys)."""
    clean: dict[str, str] = {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    # Preserve minimal Windows/POSIX OS runtime vars needed for Python startup
    for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP"):
        val = os.environ.get(key)
        if val:
            clean[key] = val
    return clean


def validate_ast(code: str) -> str | None:
    """Return an error string if the code contains disallowed syntax or resource bombs, else None."""
    if len(code) > 4000:
        return "Code exceeds 4,000 character limit."
    try:
        tree = ast.parse(code, mode="exec")
    except SyntaxError as exc:
        line_info = f"line {exc.lineno}" if exc.lineno else "syntax"
        return f"SyntaxError ({line_info}): {exc.msg}"

    for node in ast.walk(tree):
        if isinstance(node, FORBIDDEN_NODES):
            return f"Disallowed syntax in sandbox: {type(node).__name__}"
        if isinstance(node, ast.Name) and (
            node.id in FORBIDDEN_NAMES or node.id.startswith("__")
        ):
            return f"Access to '{node.id}' is not permitted in the sandbox."
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr in FORBIDDEN_ATTRS:
                return f"Access to attribute '{node.attr}' is not permitted in the sandbox."
        # Block format-string dunder/introspection traversal like "{0.__globals__}".format(...)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if ".__" in node.value or "[__" in node.value or "['__" in node.value or '["__' in node.value:
                if "{" in node.value and "}" in node.value:
                    return "Format-string attribute introspection is not permitted in the sandbox."
        # Guard against trivial exponentiation & sequence-multiplication memory bombs
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            if isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float)):
                if abs(node.right.value) > 1000:
                    return "Exponent exceeds sandbox limit (max 1,000)."
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            for operand in (node.left, node.right):
                if isinstance(operand, ast.Constant) and isinstance(operand.value, int) and abs(operand.value) > 100_000:
                    if isinstance(node.left, (ast.Constant, ast.List, ast.Tuple)) or isinstance(
                        node.right, (ast.Constant, ast.List, ast.Tuple)
                    ):
                        if any(
                            isinstance(side, (ast.List, ast.Tuple))
                            or (isinstance(side, ast.Constant) and isinstance(side.value, (str, bytes)))
                            for side in (node.left, node.right)
                        ):
                            return "Sequence repetition exceeds sandbox memory limit."
    return None


def execute_python_safely(code: str, timeout_seconds: float = 2.0) -> ExecutionResult:
    """Validate AST and execute beginner Python code in an isolated, secret-free subprocess."""
    validation_error = validate_ast(code)
    if validation_error:
        return ExecutionResult(success=False, stdout="", error=validation_error)

    acquired = _SANDBOX_SEMAPHORE.acquire(timeout=3.0)
    if not acquired:
        return ExecutionResult(
            success=False,
            stdout="",
            error="Sandbox is busy right now. Please retry in a moment.",
        )

    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-c", _RUNNER_SCRIPT],
            input=code,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=timeout_seconds,
            env=_clean_subprocess_env(),
            cwd=tempfile.gettempdir(),
        )
    except subprocess.TimeoutExpired:
        return ExecutionResult(
            success=False,
            stdout="",
            error="TimeoutError: Code took longer than 2 seconds (check for infinite loops!).",
        )
    finally:
        _SANDBOX_SEMAPHORE.release()

    if proc.returncode != 0 and not proc.stdout.strip():
        return ExecutionResult(
            success=False,
            stdout="",
            error="Execution failed in sandbox.",
        )

    try:
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        return ExecutionResult(
            success=bool(data.get("success")),
            stdout=str(data.get("stdout", "")),
            error=data.get("error"),
        )
    except (json.JSONDecodeError, IndexError):
        return ExecutionResult(
            success=False,
            stdout="",
            error="Unexpected sandbox output.",
        )
