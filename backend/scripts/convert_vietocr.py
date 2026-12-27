# Chuyển mô hình VietOCR (vgg_transformer) sang dạng chạy không cần torch: CNN -> ONNX, transformer -> numpy (.npz)
"""Chạy MỘT LẦN trên máy dev (cần thêm torch + vietocr + onnx, KHÔNG cần trên máy chủ chạy app):

    cd backend
    python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
    python -m pip install --no-deps vietocr einops gdown pyyaml onnx
    python -B scripts/convert_vietocr.py                      # -> data/models/vietocr
    python -B scripts/convert_vietocr.py --out data/models/vietocr --weights /duong/dan/vgg_transformer.pth

Kết quả (khoảng 115 MB): cnn.onnx (phần VGG đọc ảnh), transformer.npz (trọng số transformer, float16),
vocab.json (bảng ký tự + cỡ ảnh). App đọc bằng services/extraction/rules/ocr/line_ocr.py (onnxruntime + numpy).
Mã nguồn VietOCR: Apache-2.0; giấy phép file trọng số phải được xác nhận trước khi dùng thật
(xem docs/specs/vietocr-doc-lai-dong.md).
"""
import argparse
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


# Xuất 3 file mô hình vào thư mục `out`
def convert(out: Path, weights: str | None) -> None:
    import numpy as np
    import torch
    from vietocr.tool.config import Cfg
    from vietocr.tool.translate import build_model
    from vietocr.tool.utils import download_weights

    cfg = Cfg.load_config_from_name("vgg_transformer")
    cfg["device"] = "cpu"
    cfg["cnn"]["pretrained"] = False
    model, vocab = build_model(cfg)
    path = weights or download_weights(cfg["weights"])
    model.load_state_dict(torch.load(path, map_location="cpu"))
    model.eval()

    # Phần VGG như Vgg.forward nhưng dùng chỉ số trục dương (ONNX không nhận permute(-1, 0, 1))
    class Cnn(torch.nn.Module):
        # Giữ tham chiếu tới mô hình gốc
        def __init__(self, m):
            super().__init__()
            self.m = m

        # Ảnh (N, 3, 32, W) -> chuỗi đặc trưng (S, N, 256)
        def forward(self, img):
            v = self.m.cnn.model
            conv = v.last_conv_1x1(v.features(img))
            return conv.transpose(2, 3).flatten(2).permute(2, 0, 1)

    out.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(Cnn(model), (torch.rand(1, 3, 32, 320),), str(out / "cnn.onnx"), input_names=["img"],
                      output_names=["src"], dynamic_axes={"img": {0: "n", 3: "w"}, "src": {0: "s", 1: "n"}},
                      opset_version=17, dynamo=False)
    tensors = {k[len("transformer."):]: v.float().numpy().astype(np.float16)
               for k, v in model.state_dict().items() if k.startswith("transformer.")}
    np.savez(out / "transformer.npz", **tensors)
    data = cfg["dataset"]
    meta = {"chars": vocab.chars, "image_height": data["image_height"], "image_min_width": data["image_min_width"],
            "image_max_width": data["image_max_width"], "d_model": cfg["transformer"]["d_model"],
            "nhead": cfg["transformer"]["nhead"], "num_encoder_layers": cfg["transformer"]["num_encoder_layers"],
            "num_decoder_layers": cfg["transformer"]["num_decoder_layers"]}
    (out / "vocab.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    for f in sorted(out.iterdir()):
        print(f"{f.name}: {f.stat().st_size / 1e6:.1f} MB")


# Đọc tham số dòng lệnh rồi chuyển đổi
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(REPO_ROOT / "data" / "models" / "vietocr"))
    ap.add_argument("--weights", help="file vgg_transformer.pth đã tải sẵn (bỏ trống = tự tải)")
    args = ap.parse_args()
    convert(Path(args.out), args.weights)


if __name__ == "__main__":
    main()
