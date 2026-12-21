"""Vân tay cấu trúc bóc CV cho cả kho CV thật, để biết một lần sửa luật có làm hỏng CV khác không.

Gọi API đang chạy (Docker) nên ảnh cũng được OCR như thật. Chỉ lưu và in mã băm, con số — không lưu nội dung CV.

    python -B -m scripts.cv_qa.fingerprint save      # ghi mốc
    python -B -m scripts.cv_qa.fingerprint compare   # so với mốc, in CV nào đổi và đổi ở mục nào
"""

import argparse
import glob
import hashlib
import json
import os
import sys
import time
import urllib.request
import uuid
from pathlib import Path

QA_ROOT = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "fillcv-qa"
BASELINE = QA_ROOT / "fingerprint_baseline.json"
CORPUS_GLOBS = [
    str(Path.home() / ".claude" / "uploads" / "*" / "*.pdf"),
    str(QA_ROOT / "*" / "cv.*"),
]
MIME = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
PAUSE_S = 4.5  # giới hạn 15 lượt đọc CV mỗi phút


# Băm ngắn một giá trị bất kỳ
def _h(value) -> str:
    return hashlib.sha1(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:8]


# Liệt kê các file CV trong kho, khoá theo mã băm nội dung (không dùng tên file)
def corpus() -> dict[str, Path]:
    files: dict[str, Path] = {}
    for pattern in CORPUS_GLOBS:
        for name in glob.glob(pattern):
            path = Path(name)
            if path.suffix.lower() in MIME:
                files[hashlib.sha1(path.read_bytes()).hexdigest()[:10]] = path
    return dict(sorted(files.items()))


# Gửi một CV tới /api/cv/extract và trả về hồ sơ trong sự kiện "done"
def extract(base: str, path: Path) -> dict | None:
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"cv{path.suffix.lower()}\"\r\n"
            f"Content-Type: {MIME[path.suffix.lower()]}\r\n\r\n").encode() + path.read_bytes() + \
        f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(base + "/api/cv/extract", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        event = None
        for raw in resp.read().decode("utf-8").splitlines():
            if raw.startswith("event:"):
                event = raw[6:].strip()
            elif raw.startswith("data:") and event == "done":
                return json.loads(raw[5:].strip())
    return None


# Vân tay của một hồ sơ: họ tên/chức danh và từng mục (loại, số mục con, băm nội dung)
def fingerprint(done: dict) -> dict:
    cv = done.get("cv") or {}
    out = {"name": _h(cv.get("full_name")), "title": _h(cv.get("target_title")),
           "photo": bool(done.get("photo_url")), "warnings": len(done.get("warnings") or [])}
    for i, sec in enumerate(cv.get("sections") or []):
        count = sum(len(sec.get(k) or []) for k in ("paragraphs", "bullets", "cards", "tags", "jobs", "education"))
        out[f"s{i}:{sec.get('type')}"] = f"{count}#{_h(sec)}"
    return out


# Chạy cả kho, trả về {mã CV: vân tay}
def run_all(base: str) -> dict:
    result = {}
    files = corpus()
    for n, (key, path) in enumerate(files.items()):
        if n:
            time.sleep(PAUSE_S)
        done = extract(base, path)
        result[key] = fingerprint(done) if done else {"error": True}
        print(f"{n + 1}/{len(files)} {key} sections={len(result[key]) - 4}", flush=True)
    return result


# Điểm vào: save ghi mốc, compare so với mốc
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["save", "compare", "path"])
    ap.add_argument("key", nargs="?", help="với path: mã CV cần lấy đường dẫn (để chạy run_ui)")
    ap.add_argument("--base", default="http://127.0.0.1")
    args = ap.parse_args()
    if args.mode == "path":
        print(corpus().get(args.key, ""))
        return 0
    current = run_all(args.base.rstrip("/"))
    if args.mode == "save":
        QA_ROOT.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps(current, indent=1), encoding="utf-8")
        print(f"saved {len(current)} -> {BASELINE}")
        return 0
    old = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    changed = 0
    for key, fp in current.items():
        if key not in old:
            print(f"NEW {key}")
            continue
        diff = sorted(k for k in set(fp) | set(old[key]) if fp.get(k) != old[key].get(k))
        if diff:
            changed += 1
            print(f"CHANGED {key}: {', '.join(diff)}")
    print(f"compared={len(current)} changed={changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
