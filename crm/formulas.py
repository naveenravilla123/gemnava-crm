"""Safe formula evaluation for formula fields and validation rules.

Formulas use a small expression language (similar to Salesforce formulas) and
are parsed with Python's ast module. Only whitelisted nodes and functions run.
No eval or exec is used.
"""

import ast
import re
from datetime import date, datetime, timezone

MAX_FORMULA_LENGTH = 2000
_BLOCKED_CHARS = ("\\", ";", "\n", "\r")
_LITERALS = {"TRUE": True, "FALSE": False, "NULL": None}


class FormulaError(ValueError):
    pass


_FUNCTIONS = {
    "AND": lambda *a: all(bool(x) for x in a),
    "OR": lambda *a: any(bool(x) for x in a),
    "NOT": lambda a: not bool(a),
    "IF": lambda cond, yes, no="": yes if cond else no,
    "ISBLANK": lambda v: v is None or v == "" or v == [],
    "ISNUMBER": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "ABS": lambda v: abs(float(v)),
    "ROUND": lambda v, digits=0: round(float(v), int(digits)),
    "MIN": lambda *a: min(float(x) for x in a),
    "MAX": lambda *a: max(float(x) for x in a),
    "LEN": lambda v: len(str(v or "")),
    "UPPER": lambda v: str(v or "").upper(),
    "LOWER": lambda v: str(v or "").lower(),
    "CONCAT": lambda *a: "".join(str(x) if x is not None else "" for x in a),
    "CONTAINS": lambda text, part: str(part) in str(text or ""),
    "TODAY": lambda: date.today().isoformat(),
    "NOW": lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
}


def _truthy(value):
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


def validate_formula(formula, allowed_fields=None):
    """Raise FormulaError when a formula is empty, malformed, or uses unknown names."""
    text = _normalize(formula)
    if not text:
        raise FormulaError("Formula is required.")
    if len(text) > MAX_FORMULA_LENGTH:
        raise FormulaError(f"Formula must be {MAX_FORMULA_LENGTH} characters or fewer.")
    tree = _parse(text)
    _check(tree, allowed_fields)
    return text


def _normalize(formula):
    text = str(formula or "").strip()
    for ch in _BLOCKED_CHARS:
        if ch in text:
            raise FormulaError("Formula contains a blocked sequence.")
    # Single = comparison becomes == for Python parsing.
    text = re.sub(r"(?<![<>!=])=(?!=)", "==", text)
    # Text literals use single quotes in formulas; Python ast accepts both.
    return text


def _parse(text):
    try:
        return ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"Formula has a syntax error: {exc.msg}.")


def _check(node, allowed_fields):
    if isinstance(node, ast.Expression):
        _check(node.body, allowed_fields)
        return
    if isinstance(node, ast.Constant):
        if not isinstance(node.value, (str, int, float, bool, type(None))):
            raise FormulaError("Formula has an unsupported constant.")
        return
    if isinstance(node, ast.Name):
        if node.id in _LITERALS:
            return
        if allowed_fields is not None and node.id not in allowed_fields and node.id not in _FUNCTIONS:
            raise FormulaError(f"Unknown field in formula: {node.id}.")
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
            raise FormulaError("Formula uses an unsupported function.")
        if node.keywords:
            raise FormulaError("Formula functions do not accept keyword arguments.")
        for arg in node.args:
            _check(arg, allowed_fields)
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow)):
            raise FormulaError("Formula uses an unsupported operator.")
        _check(node.left, allowed_fields)
        _check(node.right, allowed_fields)
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.Not, ast.USub, ast.UAdd)):
            raise FormulaError("Formula uses an unsupported operator.")
        _check(node.operand, allowed_fields)
        return
    if isinstance(node, ast.BoolOp):
        for value in node.values:
            _check(value, allowed_fields)
        return
    if isinstance(node, ast.Compare):
        _check(node.left, allowed_fields)
        for op in node.ops:
            if not isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                raise FormulaError("Formula uses an unsupported comparison.")
        for comp in node.comparators:
            _check(comp, allowed_fields)
        return
    if isinstance(node, ast.IfExp):
        _check(node.test, allowed_fields)
        _check(node.body, allowed_fields)
        _check(node.orelse, allowed_fields)
        return
    if isinstance(node, (ast.List, ast.Tuple)):
        for item in node.elts:
            _check(item, allowed_fields)
        return
    raise FormulaError("Formula uses an unsupported expression.")


def _eval_node(node, values):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, values)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in _LITERALS:
            return _LITERALS[node.id]
        if node.id in _FUNCTIONS:
            return _FUNCTIONS[node.id]
        return values.get(node.id)
    if isinstance(node, ast.Call):
        fn = _FUNCTIONS[node.func.id]
        args = [_eval_node(arg, values) for arg in node.args]
        return fn(*args)
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, values)
        right = _eval_node(node.right, values)
        if isinstance(node.op, ast.Add):
            if isinstance(left, str) or isinstance(right, str):
                return str(left or "") + str(right or "")
            return (left or 0) + (right or 0)
        left = left or 0
        right = right or 0
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right if right else 0
        if isinstance(node.op, ast.Mod):
            return left % right if right else 0
        return left ** right
    if isinstance(node, ast.UnaryOp):
        val = _eval_node(node.operand, values)
        if isinstance(node.op, ast.Not):
            return not _truthy(val)
        if isinstance(node.op, ast.USub):
            return -(val or 0)
        return +(val or 0)
    if isinstance(node, ast.BoolOp):
        vals = [_truthy(_eval_node(v, values)) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, values)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval_node(comp, values)
            if isinstance(left, str) and isinstance(right, str):
                left, right = left.casefold(), right.casefold()
            if isinstance(op, ast.Eq):
                ok = left == right
            elif isinstance(op, ast.NotEq):
                ok = left != right
            elif isinstance(op, ast.Lt):
                ok = left < right
            elif isinstance(op, ast.LtE):
                ok = left <= right
            elif isinstance(op, ast.Gt):
                ok = left > right
            else:
                ok = left >= right
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval_node(node.body if _truthy(_eval_node(node.test, values)) else node.orelse, values)
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval_node(item, values) for item in node.elts]
    raise FormulaError("Formula uses an unsupported expression.")


def evaluate(formula, values):
    text = _normalize(formula)
    tree = _parse(text)
    _check(tree, None)
    try:
        return _eval_node(tree, values or {})
    except FormulaError:
        raise
    except Exception as exc:  # arithmetic errors, type errors
        raise FormulaError(f"Formula could not be evaluated: {exc}")


def evaluate_condition(formula, values):
    """Return True when a formula or condition matches. Empty condition matches."""
    if not str(formula or "").strip():
        return True
    try:
        return _truthy(evaluate(formula, values))
    except FormulaError:
        return False
