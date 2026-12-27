# Khoá cấu trúc thư mục services/extraction/rules: đường import phải trỏ tới file có thật và đúng chiều phụ thuộc
import ast
import importlib
from pathlib import Path

SYSTEM = Path(__file__).resolve().parents[1]
RULES = SYSTEM / "services" / "extraction" / "rules"
PREFIX = "services.extraction.rules"
ROOT_MODULES = {"extractor", "analysis", "measure"}
# Gói con -> các gói con khác được phép import (trong cùng gói luôn được)
ALLOWED = {
    "common": set(),
    "reading": {"common"},
    "language": {"common", "reading"},
    "ocr": {"common", "reading", "language"},
    "structure": {"common", "reading"},
    "content": {"common", "reading", "structure"},
}


# Mọi file .py trong backend/ (bỏ thư mục môi trường ảo, cache)
def _py_files() -> list[Path]:
    skip = {".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
    return [p for p in SYSTEM.rglob("*.py") if not skip & set(p.parts)]


# Các đường import trỏ vào rules/ trong một file (kể cả import lười trong thân hàm): (dòng, module, tên được import)
def _rules_imports(path: Path) -> list[tuple[int, str, list[str]]]:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(PREFIX):
            out.append((node.lineno, node.module, [a.name for a in node.names]))
        elif isinstance(node, ast.Import):
            out += [(node.lineno, a.name, []) for a in node.names if a.name.startswith(PREFIX)]
    return out


# Đường dẫn module "services.extraction.rules.a.b" -> file a/b.py (None nếu là gói/thư mục)
def _module_file(module: str) -> Path | None:
    parts = module[len(PREFIX):].strip(".").split(".")
    path = RULES.joinpath(*parts)
    return path.with_suffix(".py") if path.with_suffix(".py").is_file() else None


# Mọi đường import vào rules/ trỏ tới file .py có thật — chặn lỗi "gói namespace rỗng" khi còn sót tên module cũ
def test_rules_imports_point_to_real_files():
    bad = []
    for path in _py_files():
        for line, module, names in _rules_imports(path):
            where = f"{path.relative_to(SYSTEM)}:{line}"
            if module == PREFIX:
                bad += [f"{where} import {n} (chỉ được {sorted(ROOT_MODULES)})" for n in names if n not in ROOT_MODULES]
            elif _module_file(module):                              # from <gói>.<module> import tên: tên phải có thật
                mod = importlib.import_module(module)
                bad += [f"{where} {module} không có tên {n}" for n in names if n != "*" and not hasattr(mod, n)]
            elif RULES.joinpath(*module[len(PREFIX) + 1:].split(".")).is_dir():
                pkg_dir = RULES.joinpath(*module[len(PREFIX) + 1:].split("."))
                if not names:                                       # "import <gói>": gói namespace rỗng
                    bad.append(f"{where} import {module}: là thư mục, dùng 'from {module} import <module>'")
                bad += [f"{where} {module} import {n}: không có file {n}.py" for n in names
                        if not (pkg_dir / f"{n}.py").is_file()]
            else:
                bad.append(f"{where} {module}: không có file tương ứng")
    assert not bad, "\n".join(bad)


# Gói con chỉ import gói được phép (theo ALLOWED) và không import extractor/analysis/measure ở gốc
def test_rules_subpackages_follow_dependency_direction():
    bad = []
    for pkg, allowed in ALLOWED.items():
        for path in (RULES / pkg).glob("*.py"):
            for line, module, names in _rules_imports(path):
                rest = module[len(PREFIX):].strip(".").split(".") if module != PREFIX else []
                target = rest[0] if rest else None
                if target is None or target in ROOT_MODULES:
                    bad.append(f"{pkg}/{path.name}:{line} import {module} {names} (gói con không import tầng gốc)")
                elif target != pkg and target not in allowed:
                    bad.append(f"{pkg}/{path.name}:{line} import {target} (chỉ được {sorted(allowed) or 'không gì'})")
    assert not bad, "\n".join(bad)


# Thư mục đúng như spec: chỉ các gói con đã khai báo, không có __init__.py, ở gốc chỉ còn 3 module
def test_rules_layout_matches_spec():
    dirs = {p.name for p in RULES.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert dirs == set(ALLOWED)
    assert not list(RULES.rglob("__init__.py"))
    assert {p.stem for p in RULES.glob("*.py")} == ROOT_MODULES


# Trong rules/ không dùng import tương đối ("from .lines import ...") — các test trên chỉ đọc đường dẫn tuyệt đối
def test_rules_has_no_relative_imports():
    bad = [f"{p.relative_to(SYSTEM)}:{n.lineno}" for p in RULES.rglob("*.py")
           for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))) if isinstance(n, ast.ImportFrom) and n.level]
    assert not bad, "\n".join(bad)
