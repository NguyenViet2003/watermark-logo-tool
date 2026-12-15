# Watermark / Logo Tool

Gỡ logo, watermark và lật/xoay ảnh hàng loạt bằng AI LaMa (generative erase) hoặc inpainting cổ điển.

Mã nguồn và hướng dẫn đầy đủ nằm trong [`nguon_goc/`](nguon_goc/):

- [`nguon_goc/README.md`](nguon_goc/README.md) — hướng dẫn chi tiết
- [`nguon_goc/watermark_tool.py`](nguon_goc/watermark_tool.py) — toàn bộ chương trình (một file)
- [`nguon_goc/Chay_cong_cu.bat`](nguon_goc/Chay_cong_cu.bat) — bấm đúp để chạy trên Windows

## Chạy nhanh

```bash
pip install -r nguon_goc/requirements.txt
python nguon_goc/watermark_tool.py
```

Chế độ AI xoá sạch nhất (tuỳ chọn, model ~196MB tự tải lần đầu):

```bash
pip install -r nguon_goc/requirements-ai.txt
```

## Build EXE

`nguon_goc/WatermarkTool.spec` (PyInstaller) — `pyinstaller nguon_goc/WatermarkTool.spec`.

EXE đã build (`WatermarkTool.exe`, ~80 MB) không nằm trong repo.
