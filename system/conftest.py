# Cấu hình pytest dùng chung: không sinh __pycache__ và cập nhật .pytest_cache ở thư mục gốc
import os
import sys

import pytest

# Đặt trước khi nạp module test hoặc tiến trình con để không sinh thư mục __pycache__
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True


# Trỏ cache pytest ra ../.pytest_cache đã chuẩn hoá trước khi plugin cacheprovider khởi tạo
@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    root_cache = (config.rootpath.parent / ".pytest_cache").resolve()
    if (
        root_cache.is_dir()
        and not any(a.startswith("--cache-dir") or a.startswith("cache_dir=") for a in config.invocation_params.args)
    ):
        config._inicache["cache_dir"] = str(root_cache)
