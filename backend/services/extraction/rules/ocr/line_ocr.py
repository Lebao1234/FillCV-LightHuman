"""Đọc lại chữ từng đoạn dòng bằng VietOCR (vgg_transformer) sau khi Tesseract đã tìm bố cục.

Tesseract đọc sai font tròn (chữ "a" một nét -> o/d, "y" -> u, "3" -> 5) mà vẫn báo độ tin cậy cao; VietOCR đọc đúng.
Không cần torch trên máy chủ: phần CNN chạy bằng onnxruntime, phần transformer viết bằng numpy (giải mã tham lam có
bộ nhớ đệm khoá/giá trị, nhiều dòng một lượt, phần đệm được che nên kết quả giống hệt bản torch gốc).
Mô hình tạo bằng scripts/convert_vietocr.py, đặt ở OCR_LINE_MODEL_DIR. Thiếu mô hình/onnxruntime -> tự tắt.
Luật thay chữ: docs/specs/vietocr-doc-lai-dong.md (mục 3).
"""
import difflib
import json
import logging
import math
import re
import statistics
import threading
import time
import unicodedata
from functools import lru_cache
from pathlib import Path

from infra import settings
from infra.logging_setup import log_error
from services.extraction.rules.common import rulebook

log = logging.getLogger(__name__)

BATCH = 16                       # số đoạn giải mã cùng lúc
MAX_LEN = 128                    # số ký tự tối đa của một đoạn
MIN_SIMILARITY = 0.5             # hai bản đọc giống nhau dưới mức này -> nghi đọc nhầm hình vẽ, giữ Tesseract
MIN_BLOCK_SIMILARITY = 0.75      # khối lệch số từ: giống từ mức này mới thay
MAX_LEN_DIFF = 2                 # cặp từ 1-1 dài/ngắn hơn quá số chữ này -> nghi chèn/mất chữ, giữ Tesseract
MIN_SECONDS = 3.0                # còn ít thời gian hơn mức này trong hạn của trang -> thôi đọc lại
TAB_GAP = 1.6                    # như ocr.TAB_GAP: khoảng trống lớn hơn (x chiều cao chữ) thì sang đoạn mới
MAX_RATIO = 20                   # đoạn dài hơn (x chiều cao chữ) thì cắt: ảnh 32 x 512 của VietOCR không bị nén
QUOTES = set("“”\"'‘’«»")
QUOTE_MISREADS = set("?'\"")
_CONTACT = re.compile(r"@|https?:|www\.|\d(?:[\s.\-]?\d){7,}", re.IGNORECASE)
_lock = threading.Lock()


# Bộ đọc VietOCR đã nạp: phiên onnxruntime của CNN + trọng số transformer (numpy float32)
class _Model:
    # Nạp mô hình từ thư mục (cnn.onnx, transformer.npz, vocab.json)
    def __init__(self, folder):
        import numpy as np
        import onnxruntime as ort

        meta = json.loads((folder / "vocab.json").read_text(encoding="utf-8"))
        self.chars = meta["chars"]
        self.height, self.min_w, self.max_w = meta["image_height"], meta["image_min_width"], meta["image_max_width"]
        self.dm, self.nh = meta.get("d_model", 256), meta.get("nhead", 8)
        self.n_enc, self.n_dec = meta.get("num_encoder_layers", 6), meta.get("num_decoder_layers", 6)
        with np.load(folder / "transformer.npz") as w:
            self.p = {k: w[k].astype(np.float32) for k in w.files}
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = settings.ocr_line_threads()
        opts.inter_op_num_threads = 1
        self.cnn = ort.InferenceSession(str(folder / "cnn.onnx"), opts, providers=["CPUExecutionProvider"])

    # Ảnh một đoạn dòng -> mảng (1, 3, cao, rộng) như process_image của VietOCR
    def _prep(self, crop):
        import numpy as np
        from PIL import Image

        w, h = crop.size
        new_w = math.ceil(int(self.height * w / max(h, 1)) / 10) * 10
        new_w = min(max(new_w, self.min_w), self.max_w)
        arr = np.asarray(crop.convert("RGB").resize((new_w, self.height), Image.LANCZOS), dtype=np.float32)
        return (arr.transpose(2, 0, 1) / 255.0)[None]

    # Lớp tuyến tính x @ W^T + b
    def _lin(self, x, name):
        return x @ self.p[name + ".weight"].T + self.p[name + ".bias"]

    # Chuẩn hoá lớp (LayerNorm, eps như torch)
    def _ln(self, x, name):
        m = x.mean(-1, keepdims=True)
        v = ((x - m) ** 2).mean(-1, keepdims=True)
        return (x - m) / (v + 1e-5) ** 0.5 * self.p[name + ".weight"] + self.p[name + ".bias"]

    # Chiếu q/k/v theo in_proj của nn.MultiheadAttention: part 0 = q, 1 = k, 2 = v
    def _proj(self, x, name, part):
        d = self.dm
        return x @ self.p[name + ".in_proj_weight"][part * d:(part + 1) * d].T + self.p[name + ".in_proj_bias"][part * d:(part + 1) * d]

    # (n, L, d) -> (n, đầu, L, d/đầu)
    def _heads(self, x):
        return x.reshape(x.shape[0], x.shape[1], self.nh, self.dm // self.nh).transpose(0, 2, 1, 3)

    # Attention nhiều đầu; `bias` che vị trí đệm
    def _attend(self, q, k, v, bias=None):
        import numpy as np

        s = q @ k.transpose(0, 1, 3, 2) / math.sqrt(self.dm // self.nh)
        if bias is not None:
            s = s + bias
        s = np.exp(s - s.max(-1, keepdims=True))
        s /= s.sum(-1, keepdims=True)
        o = s @ v
        return o.transpose(0, 2, 1, 3).reshape(q.shape[0], q.shape[2], self.dm)

    # Bộ mã hoá transformer cho MỘT đoạn: (S, d) -> bộ nhớ (S, d)
    def _encode(self, src):
        x = (src * math.sqrt(self.dm) + self.p["pos_enc.pe"][:src.shape[0], 0])[None]
        for i in range(self.n_enc):
            pre = f"transformer.encoder.layers.{i}."
            sa = pre + "self_attn"
            att = self._attend(self._heads(self._proj(x, sa, 0)), self._heads(self._proj(x, sa, 1)),
                               self._heads(self._proj(x, sa, 2)))
            x = self._ln(x + self._lin(att, sa + ".out_proj"), pre + "norm1")
            x = self._ln(x + self._ff(x, pre), pre + "norm2")
        return self._ln(x, "transformer.encoder.norm")[0]

    # Khối feed-forward (Linear -> ReLU -> Linear)
    def _ff(self, x, pre):
        import numpy as np

        return self._lin(np.maximum(self._lin(x, pre + "linear1"), 0), pre + "linear2")

    # Giải mã tham lam nhiều đoạn cùng lúc; bộ nhớ dài ngắn khác nhau được đệm và che
    def _decode(self, mems):
        import numpy as np

        n, smax = len(mems), max(m.shape[0] for m in mems)
        mem = np.zeros((n, smax, self.dm), np.float32)
        bias = np.full((n, 1, 1, smax), -1e9, np.float32)
        for j, m in enumerate(mems):
            mem[j, :m.shape[0]] = m
            bias[j, ..., :m.shape[0]] = 0
        cross = [(self._heads(self._proj(mem, f"transformer.decoder.layers.{i}.multihead_attn", 1)),
                  self._heads(self._proj(mem, f"transformer.decoder.layers.{i}.multihead_attn", 2)))
                 for i in range(self.n_dec)]
        keys = [[] for _ in range(self.n_dec)]
        vals = [[] for _ in range(self.n_dec)]
        tok = np.ones(n, np.int64)                                     # 1 = bắt đầu câu
        out: list[list[int]] = [[] for _ in range(n)]
        alive = np.ones(n, bool)
        for t in range(MAX_LEN):
            x = (self.p["embed_tgt.weight"][tok] * math.sqrt(self.dm) + self.p["pos_enc.pe"][t, 0])[:, None]
            for i in range(self.n_dec):
                pre = f"transformer.decoder.layers.{i}."
                sa, ca = pre + "self_attn", pre + "multihead_attn"
                keys[i].append(self._heads(self._proj(x, sa, 1)))
                vals[i].append(self._heads(self._proj(x, sa, 2)))
                att = self._attend(self._heads(self._proj(x, sa, 0)), np.concatenate(keys[i], 2),
                                   np.concatenate(vals[i], 2))
                x = self._ln(x + self._lin(att, sa + ".out_proj"), pre + "norm1")
                att = self._attend(self._heads(self._proj(x, ca, 0)), *cross[i], bias)
                x = self._ln(x + self._lin(att, ca + ".out_proj"), pre + "norm2")
                x = self._ln(x + self._ff(x, pre), pre + "norm3")
            tok = self._lin(self._ln(x[:, 0], "transformer.decoder.norm"), "fc").argmax(-1)
            for j in np.flatnonzero(alive):
                if tok[j] == 2:                                        # 2 = hết câu
                    alive[j] = False
                else:
                    out[j].append(int(tok[j]))
            if not alive.any():
                break
        return ["".join(self.chars[i - 4] for i in ids if i >= 4) for ids in out]

    # Đọc chữ của nhiều ảnh đoạn dòng
    def read(self, crops) -> list[str]:
        mems = [self._encode(self.cnn.run(None, {"img": self._prep(c)})[0][:, 0]) for c in crops]
        return self._decode(mems)


# Nạp mô hình một lần cho cả tiến trình (mỗi thư mục); lỗi thì ném ra, lru_cache không nhớ lỗi
@lru_cache(maxsize=1)
def _load(folder: str) -> "_Model":
    t = time.monotonic()
    model = _Model(Path(folder))
    log.info("Đã nạp mô hình đọc dòng VietOCR (%.1f giây)", time.monotonic() - t)
    return model


# Bộ đọc dòng dùng chung (None nếu tắt/thiếu mô hình/nạp lỗi). Lỗi nạp không được nhớ: lỗi thoáng qua (thiếu bộ nhớ
# lúc đó) không tắt VietOCR tới khi khởi động lại app, lượt sau thử nạp lại
def _model():
    folder = settings.ocr_line_model_dir()
    if not settings.ocr_line_model_enabled() or not (folder / "cnn.onnx").is_file():
        return None
    try:
        return _load(str(folder))
    except Exception as e:
        log_error(log, "LINE_OCR_LOAD_FAILED", "Không nạp được mô hình VietOCR (%s) — chỉ dùng Tesseract",
                  type(e).__name__, level=logging.WARNING, exc_info=False)
        return None


# Có bộ đọc dòng VietOCR dùng được không
def available() -> bool:
    return _model() is not None


# Nạp sẵn mô hình VietOCR (gọi ở luồng nền lúc khởi động) để CV ảnh đầu tiên không mất ~30 giây chờ nạp
def preload() -> bool:
    return available()


# Bỏ dấu + chữ thường để so độ giống giữa hai bản đọc
def _fold(text: str) -> str:
    return rulebook.norm(text).replace(" ", "")


# Đếm dấu (thanh + mũ/móc) của một chữ
def _marks(text: str) -> int:
    return sum(unicodedata.combining(c) > 0 for c in unicodedata.normalize("NFD", text))


# Chọn chữ cho MỘT từ đã khớp cặp giữa hai bản đọc
def _pick_word(tess: str, viet: str) -> str:
    if not any(c.isalnum() for c in tess) or viet.lower() == tess.lower():
        return tess                                                    # "|", "-", "&"; khác mỗi hoa/thường
    if _fold(viet) == _fold(tess) and (_marks(viet) < _marks(tess) or len(_symbols(viet)) < len(_symbols(tess))):
        return tess                                                    # VietOCR hay rơi nét nhỏ: "nghỉ" -> "nghi", "(QLNS)." -> "(QLNS)"
    if len(viet) == len(tess):                                         # “Ô -> ?Ô, 150–250 -> 150?250: giữ ký hiệu Tesseract
        viet = "".join(t if (t in QUOTES and v in QUOTE_MISREADS) or (t in "-–—" and v == "?") else v
                       for t, v in zip(tess, viet, strict=True))
    return viet


# Gộp nhiều từ Tesseract thành một từ mang chữ `text`, khung bao chung
def _join(words: list[dict], text: str) -> dict:
    x0, y0 = min(w["x"] for w in words), min(w["y"] for w in words)
    x1, y1 = max(w["x"] + w["w"] for w in words), max(w["y"] + w["h"] for w in words)
    return {**words[0], "text": text, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
            "conf": statistics.fmean(w["conf"] for w in words)}


# Ký hiệu (không phải chữ/số/khoảng trắng) của một chuỗi, giữ thứ tự
def _symbols(text: str) -> str:
    return "".join(c for c in text if not c.isalnum() and not c.isspace())


# Ghép chữ VietOCR vào các từ Tesseract của MỘT đoạn theo luật an toàn; trả danh sách từ mới.
# Hai bản đọc được căn theo từ (difflib trên chữ đã bỏ dấu): cặp từ khớp 1-1 thì chọn từng từ; khối lệch số từ chỉ
# được thay (gộp thành một từ) khi rất giống và không mất ký hiệu; còn lại giữ Tesseract — tránh mất từ
# ("Ngắn hạn" -> "Ngắn"), chèn chữ lạ ("yêu" -> "thuyêu") hay mất "_" ("TP_Budget" -> "TP Budget")
def merge_segment(words: list[dict], text: str) -> list[dict]:
    tess = " ".join(w["text"] for w in words)
    toks = text.split()
    if not toks or _CONTACT.search(tess):
        return words                                                   # thông tin liên hệ: giữ bản dùng để xoá
    a, b = _fold(tess), _fold(" ".join(toks))
    if not a or difflib.SequenceMatcher(None, a, b).ratio() < MIN_SIMILARITY:
        return words                                                   # khác quá xa: nghi đọc nhầm hình vẽ
    out: list[dict] = []
    matcher = difflib.SequenceMatcher(None, [_fold(w["text"]) for w in words], [_fold(t) for t in toks],
                                      autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        old, new = words[i1:i2], toks[j1:j2]
        if op == "equal" or (op == "replace" and len(old) == len(new)):
            out += [w if abs(len(_fold(w["text"])) - len(_fold(t))) > MAX_LEN_DIFF
                    else {**w, "text": _pick_word(w["text"], t)} for w, t in zip(old, new, strict=True)]
        elif op == "replace" and _symbols(" ".join(w["text"] for w in old)) == _symbols(" ".join(new)) and \
                difflib.SequenceMatcher(None, _fold(" ".join(w["text"] for w in old)),
                                        _fold(" ".join(new))).ratio() >= MIN_BLOCK_SIMILARITY:
            out.append(_join(old, " ".join(new)))                     # "Quỏn lú kênhTiktok" -> một từ
        else:
            out += old                                                 # từ thừa/thiếu: giữ Tesseract
    return out


# Chia các từ đã làm sạch thành đoạn: [(khoá dòng, [từ])]; "•" và khoảng trống lớn ngăn đoạn; đoạn quá dài so với
# chiều cao chữ được cắt ở ranh giới từ — VietOCR ép ảnh về cao 32, rộng tối đa 512 điểm ảnh, dòng dài bị nén dẹp
# thì đọc cụt/sai ("Backend" -> "Backe")
def segments(groups: dict) -> list[tuple[tuple, list[dict]]]:
    out = []
    for key, ws in groups.items():
        body = [w["h"] for w in ws if w["text"] != "•"]
        if not body:
            continue
        height = statistics.median(body)
        cur: list[dict] = []
        for w in ws:
            gap = cur and w["x"] - (cur[-1]["x"] + cur[-1]["w"]) > height * TAB_GAP
            too_long = cur and w["x"] + w["w"] - cur[0]["x"] > height * MAX_RATIO
            if w["text"] == "•" or gap or too_long:
                if cur:
                    out.append((key, cur))
                cur = []
            if w["text"] != "•":
                cur.append(w)
        if cur:
            out.append((key, cur))
    return out


# Đoạn có đáng gửi VietOCR không: phải có chữ/số và không phải thông tin liên hệ
def _worth_reading(tess: str) -> bool:
    return any(c.isalnum() for c in tess) and not _CONTACT.search(tess)


# Đọc lại chữ các từ OCR (đã qua ocr.clean_words) của một trang bằng VietOCR; không có mô hình -> trả nguyên
def reread(img, words: list[dict], group_lines, deadline: float | None, read=None) -> list[dict]:
    """`group_lines`: ocr._group_lines (truyền vào để tránh import vòng). `read`: hàm đọc ảnh -> chữ (thay được khi
    kiểm thử); mặc định dùng mô hình VietOCR."""
    if read is None:
        model = _model()
        if model is None:
            return words
        read = model.read
    # Bỏ trước khi đọc: đoạn liên hệ (luật giữ Tesseract) và đoạn không có chữ/số ("|", "-"): đọc chỉ tốn thời gian
    segs = [(k, ws) for k, ws in segments(group_lines(words)) if _worth_reading(" ".join(w["text"] for w in ws))]
    if not segs:
        return words
    rgb = img.convert("RGB")
    replaced: dict[int, list[dict]] = {}
    t = time.monotonic()
    with _lock:                                                        # một lượt đọc dòng tại một thời điểm (giữ CPU)
        for b in range(0, len(segs), BATCH):
            if deadline is not None and deadline - time.monotonic() < MIN_SECONDS:
                log.warning("Hết thời gian đọc lại dòng bằng VietOCR — giữ chữ Tesseract cho %d đoạn còn lại",
                            len(segs) - b)
                break
            chunk = segs[b:b + BATCH]
            crops = []
            for _key, ws in chunk:
                x0, y0 = min(w["x"] for w in ws), min(w["y"] for w in ws)
                x1, y1 = max(w["x"] + w["w"] for w in ws), max(w["y"] + w["h"] for w in ws)
                pad = (y1 - y0) // 4
                crops.append(rgb.crop((max(0, x0 - pad), max(0, y0 - pad), min(rgb.width, x1 + pad),
                                       min(rgb.height, y1 + pad))))
            try:
                texts = read(crops)
            except Exception as e:
                log_error(log, "LINE_OCR_FAILED", "VietOCR đọc lỗi (%s) — giữ chữ Tesseract", type(e).__name__,
                          level=logging.WARNING, exc_info=False)
                break
            for (_key, ws), text in zip(chunk, texts, strict=True):
                replaced[id(ws[0])] = merge_segment(ws, text)
    log.info("VietOCR đọc lại %d/%d đoạn trong %.1f giây", len(replaced), len(segs), time.monotonic() - t)
    seg_of = {id(w): ws for _key, ws in segs for w in ws}
    out, done = [], set()
    for w in words:
        ws = seg_of.get(id(w))
        if ws is None or id(ws[0]) not in replaced:
            out.append(w)
        elif id(ws[0]) not in done:
            done.add(id(ws[0]))
            out.extend(replaced[id(ws[0])])
    return out
