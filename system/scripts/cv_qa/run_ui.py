"""Chạy một CV qua giao diện thật bằng Playwright và lưu mọi thứ cần soát vào một thư mục ngoài repo.

Dùng cho quy trình QA bóc CV (agent cv-inspector). Chỉ in đường dẫn và con số, không in nội dung CV.

    python -B -m scripts.cv_qa.run_ui <cv_file> <out_dir> [--position X] [--base http://127.0.0.1]
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from infra.logging_setup import log_error

log = logging.getLogger(__name__)

EXTRACT_TIMEOUT_MS = 240_000


# Đọc sự kiện "done" từ thân SSE của /api/cv/extract
def _sse_done(body: str) -> dict | None:
    event = None
    for line in body.splitlines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:") and event == "done":
            return json.loads(line[5:].strip())
    return None


# Tải một đường dẫn API (cùng phiên trình duyệt) và ghi ra file, trả về True nếu thành công
def _save(page, base: str, path: str, dest: Path) -> bool:
    resp = page.request.get(base + path)
    if not resp.ok:
        return False
    dest.write_bytes(resp.body())
    return True


# Lưu từng trang PNG của một loại xem trước (pdf hoặc original), trả về số trang
def _save_pages(page, base: str, kind: str, run_id: str, out: Path) -> int:
    info = page.request.get(f"{base}/api/preview/{kind}/{run_id}/info")
    if not info.ok:
        return 0
    count = int(info.json().get("page_count") or 0)
    for n in range(1, count + 1):
        _save(page, base, f"/api/preview/{kind}/{run_id}/{n}", out / f"{kind}_p{n}.png")
    return count


# Chạy toàn bộ luồng: tải lên, chờ đọc xong và dựng PDF, lưu ảnh và JSON
def run(cv_file: Path, out: Path, position: str, base: str) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    captured: dict = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        console_errors: list[str] = []
        page.on("console", lambda m: m.type == "error" and console_errors.append(m.text[:200]))

        # Bắt phản hồi của các API quan trọng
        def on_response(resp):
            url = resp.url
            try:
                if "/api/cv/extract" in url and resp.request.method == "POST":
                    captured["extract"] = _sse_done(resp.text())
                elif "/api/pdf/build" in url and resp.request.method == "POST":
                    captured["build"] = resp.json()
                    captured["build_status"] = resp.status
            except Exception as exc:  # phản hồi đã đóng: ghi lại lý do, không dừng luồng
                log_error(log, "QA_CAPTURE_FAILED", "Không đọc được phản hồi API", exc_info=False)
                captured.setdefault("capture_errors", []).append(type(exc).__name__)

        page.on("response", on_response)
        page.goto(base + "/", wait_until="networkidle")
        page.set_input_files('input[type="file"]', str(cv_file))
        if position:
            page.fill('input[placeholder="Bỏ trống sẽ lấy theo CV"]', position)
        with page.expect_response(lambda r: "/api/pdf/build" in r.url, timeout=EXTRACT_TIMEOUT_MS):
            page.get_by_role("button", name="Bắt đầu đọc CV").click()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "ui.png"), full_page=True)

        done = captured.get("extract") or {}
        build = captured.get("build") or {}
        run_id = done.get("run_id") or build.get("run_id")
        summary = {
            "run_id": run_id,
            "build_status": captured.get("build_status"),
            "warnings": done.get("warnings", []),
            "checklist_failed": [c for c in build.get("checklist", []) if not c.get("ok")],
            "status": build.get("status"),
            "page_count": build.get("page_count"),
            "has_photo": bool(done.get("photo_url")),
            "console_errors": console_errors[:20],
            "capture_errors": captured.get("capture_errors", []),
        }
        if run_id:
            summary["original_pages"] = _save_pages(page, base, "original", run_id, out)
            summary["pdf_pages"] = _save_pages(page, base, "pdf", run_id, out)
            if done.get("photo_url"):
                _save(page, base, f"/api/photo/preview/{run_id}", out / "photo.jpg")
                _save(page, base, f"/api/photo/raw/{run_id}", out / "photo_raw.jpg")
        (out / "cv.json").write_text(json.dumps(done.get("cv"), ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "build.json").write_text(json.dumps(build, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        browser.close()
    return summary


# Điểm vào dòng lệnh: in tóm tắt chỉ gồm con số và đường dẫn
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cv_file", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--position", default="")
    ap.add_argument("--base", default="http://127.0.0.1")
    args = ap.parse_args()
    s = run(args.cv_file, args.out_dir, args.position, args.base.rstrip("/"))
    print(f"out={args.out_dir} run_id={'yes' if s['run_id'] else 'NO'} build={s['build_status']} "
          f"orig_pages={s.get('original_pages', 0)} pdf_pages={s.get('pdf_pages', 0)} photo={s['has_photo']} "
          f"warnings={len(s['warnings'])} checklist_failed={len(s['checklist_failed'])} "
          f"console_errors={len(s['console_errors'])}")
    return 0 if s["run_id"] and s["build_status"] == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
