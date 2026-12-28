"""서버 묶음을 만들 때 모델을 받는다. 내 컴퓨터에서 쓰던 것과 똑같은지 지문으로 확인한다."""
import hashlib
import sys
import urllib.request
from pathlib import Path

HF = "https://huggingface.co/Systran/faster-whisper-medium/resolve/main/"
FILES = [
    ("cutout/birefnet-tiny.onnx", "https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx", "5600024376f572a557870a5eb0afb1e5961636bef4e1e22132025467d0f03333"),
    ("whisper-medium/model.bin", HF + "model.bin", "9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae"),
    ("whisper-medium/config.json", HF + "config.json", "3622a2ddc41ec0e0fd4e68c13c6830f03b90c38d89aaad184de02c8c642cf807"),
    ("whisper-medium/tokenizer.json", HF + "tokenizer.json", "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
    ("whisper-medium/vocabulary.txt", HF + "vocabulary.txt", "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
]
for name, url, want in FILES:
    out, h = Path(sys.argv[1]) / name, hashlib.sha256()
    out.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=60) as r, open(out, "wb") as f:
        while chunk := r.read(1 << 20):
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != want:
        raise SystemExit(f"받은 파일이 달라요: {name}")
    print(name, "확인")
