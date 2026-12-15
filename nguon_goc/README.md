# Xóa logo & lật / xoay ảnh hàng loạt

Công cụ Python **gỡ logo / watermark** và **lật / xoay ảnh** — một ảnh hay cả thư mục —
bằng **AI LaMa (generative erase)** hoặc inpainting cổ điển.

Hỗ trợ JPG, PNG, WEBP, BMP, TIFF; **không bao giờ đè lên ảnh gốc**; có giao diện kéo khung
chọn vùng cần xóa, xem trước trước/sau, chọn từng ảnh và **xóa logo + lật trong cùng một lượt**.

Toàn bộ chương trình nằm trong **một file duy nhất**: `watermark_tool.py`.

| Cần mở | Để làm gì |
| --- | --- |
| **`Chay_cong_cu.bat`** | **Bấm đúp file này để chạy** (tự kiểm tra/cài thư viện còn thiếu) |
| `watermark_tool.py` | Toàn bộ mã nguồn — chỉ mở khi muốn xem/sửa code |

## Cài đặt

```bash
pip install -r requirements.txt      # Pillow (bắt buộc)
```

Chế độ AI xóa sạch nhất (chỉ cần một lần, model ~196MB tự tải ở lần chạy đầu):

```bash
pip install -r requirements-ai.txt   # simple-lama-inpainting, torch
```

`numpy` và `opencv-python` là **không bắt buộc** — chỉ giúp chế độ “Nhanh (inpainting)”
đẹp hơn; nếu thiếu, tool tự dùng bộ lọc trong Pillow.

Cần Python 3.9+ (Windows đã có sẵn tkinter). Có GPU NVIDIA thì AI chạy nhanh hơn nhiều.

## Hai chế độ xóa logo

| Chế độ | Cách hoạt động | Chất lượng | Tốc độ (ảnh 1536×2752) |
| --- | --- | --- | --- |
| **AI LaMa** (khuyên dùng) | Model học sâu sinh lại nội dung vùng bị che — giống “generative erase” | Sạch, gần như không thấy vết | ~3–12s/ảnh (GPU), chậm hơn trên CPU |
| **Nhanh** | Inpainting cổ điển (OpenCV Telea) tô loang từ viền vào | Nhanh nhưng vùng xóa **bị nhẵn/mờ** nếu nền nhiều chi tiết | <1s/ảnh |

## Xóa logo video (giữ nguyên âm thanh)

Bấm **“Xóa logo video…”** ở góc phải tiêu đề, hoặc dùng dòng lệnh:

```bash
python watermark_tool.py video -i "clip.mp4" --box "77,87,98.5,99.5" --method lama -o "clip_daxoa.mp4"
```

- **Thêm một hoặc nhiều video**: bấm **“Thêm video…”** (giữ `Ctrl`/`Shift` để chọn nhiều file)
  hoặc **“Thêm thư mục…”** để lấy tất cả video trong thư mục. Video được tick ☑ sẵn;
  bỏ tick những video không muốn xử lý (có **Chọn tất cả / Bỏ chọn / Đảo chọn / Bỏ khỏi danh sách**).
- Bấm vào một video trong danh sách → tua tới khung có logo → **kéo khung** quanh logo →
  bấm **“Xem thử khung này”** để kiểm tra trước → **“Bắt đầu xóa”**.
- **Cùng một vùng logo áp dụng cho mọi video được tick** (toạ độ theo % nên dùng được cho video
  khác kích thước). Khung logo phải **cố định** trong suốt video (watermark tĩnh).
- Chọn **thư mục lưu**, mỗi video ra một file `<tên video>_daxoa.mp4`; tiến trình hiển thị
  theo từng video và từng khung, có **Hủy** để dừng cả loạt.
- Xử lý từng khung bằng đúng lõi của phần ảnh (AI LaMa hoặc inpainting).
- Video ra là **H.264 + AAC**, giữ nguyên âm thanh gốc (cần `ffmpeg` trong PATH; thiếu thì
  video ra không có tiếng).
- Tốc độ tham khảo (GTX 1650): AI ~9 khung/s ở 640×360, ~4 khung/s ở 720p;
  chế độ Nhanh ~13 khung/s.
- Vùng xóa được tự nới thêm ~0,5% cạnh ngắn để lấy hết viền mờ/quầng sáng quanh logo.
- Video ra là H.264 CRF 16–18 (chọn ở mục “Chất lượng”), âm thanh AAC 192 kbps.
- Có thể **Hủy** giữa chừng; file dở dang sẽ bị xóa.

## Lật / xoay ảnh — **mỗi ảnh giữ kiểu lật riêng, chọn kiểu là ảnh lật ngay**

Năm kiểu: **lật ngang** (trái ↔ phải), **lật dọc** (trên ↔ dưới), **lật 180°**,
**xoay 90° sang trái**, **xoay 90° sang phải** — cộng thêm **“Không lật (giữ nguyên ảnh)”**.

- Chọn kiểu ở ô **Kiểu của ảnh này** → ảnh xem trước **lật ngay lập tức**, không phải bấm nút lật riêng.
- **Mỗi ảnh giữ kiểu lật riêng của nó** (như một thuộc tính của ảnh, không phải một cài đặt chung):
  - Ảnh 1 chọn **Lật ngang** → chỉ ảnh 1 lật; **bấm sang ảnh 2 thì ảnh 2 vẫn nguyên trạng**.
  - **Quay lại ảnh 1 vẫn thấy nó đã lật** (kiểu lật không bị mất, không bị "reset" khi bạn xem ảnh khác).
  - Dòng chữ ngay dưới ô **Kiểu** cho biết có bao nhiêu ảnh trong danh sách đang mang kiểu lật.
  - Muốn một ảnh trở lại bình thường: mở ảnh đó rồi chọn lại **“Không lật (giữ nguyên ảnh)”**.
- **Chỉ lật 1 ảnh**: bấm vào ảnh đó trong danh sách, chọn kiểu, rồi bấm **“Xóa logo trên ảnh đang mở”**
  (không cần tick ☑, không cần vẽ vùng logo) → ảnh đó được lật và lưu vào `da_lat`, **không đụng ảnh khác**.
  **Muốn lật nhiều ảnh**: mở từng ảnh và chọn kiểu cho nó (mỗi ảnh 1 lần), rồi tick ☑ các ảnh đó
  (hoặc **Chọn tất cả**) và bấm **“Xóa logo trên N ảnh được tick ☑”** — chỉ những ảnh có kiểu lật mới ra file lật.
- Sau đó bấm **“Xóa logo trên ảnh đang mở”** hoặc **“Xóa logo trên TẤT CẢ ảnh đã chọn”**:
  - **Có vùng logo** → mỗi ảnh ra **một file vừa sạch logo vừa đã lật / xoay** (nếu ảnh đó có kiểu lật),
    lưu **chung vào đúng ô “Lưu kết quả”** (khung *Thư mục* — mặc định `da_xoa`); ảnh có lật thêm đuôi
    `_daxoa_lat`, ảnh không lật giữ đuôi `_daxoa`.
  - **Không có vùng logo** → **chỉ lật ảnh**, tự lưu vào `<thư mục ảnh>\da_lat` (ảnh không có kiểu lật thì bỏ qua).
- Muốn **chỉ xóa logo** (không lật): để ô **Kiểu** ở **“Không lật (giữ nguyên ảnh)”**.

Phần lật / xoay **không có nút riêng và không cần chọn thư mục lưu**. Dòng chữ trong mục này luôn
hiện đường dẫn kết quả, kèm nút **“Mở thư mục”** để mở nhanh.

Lật thì **giữ nguyên kích thước**; xoay 90° thì đổi chiều rộng–cao. Ảnh gốc luôn được giữ lại
(không bao giờ bị ghi đè).

## Cách dùng (giao diện)

Cửa sổ mở ở **1220 × 780** và **tự canh cho vừa đủ một màn hình**: mọi mục và nút hành động đều
nhìn thấy ngay, **không phải kéo xuống**. Danh sách ảnh chỉ cao **4 dòng** (không để khoảng trắng
thừa), nhường chỗ cho ảnh xem trước — ở cỡ mặc định ảnh xem trước là **241 × 432 px**.
Khi cửa sổ hẹp lại, **ảnh xem trước tự thu nhỏ trước** để giữ danh sách ảnh đủ dòng; kéo cửa sổ
to ra thì ảnh xem trước lại lớn theo.

Bố cục hai cột **chia đều**: khung **Chọn vùng logo** rộng **ngang bằng danh sách ảnh**, nên
chỗ kéo vùng logo luôn rộng rãi. Cột trái gồm: danh sách ảnh → danh sách vùng cần xóa → hàng
chỉnh (độ mờ, bán kính, phương pháp); cột phải là khung ảnh xem trước (không có vền đen thừa).

1. Chạy **`Chay_cong_cu.bat`** hoặc `python watermark_tool.py`.
2. **Thư mục ảnh**: công cụ tự nạp thư mục chứa tool (hoặc bấm **Chọn…**).
   - Ảnh **xóa logo** lưu vào ô **Lưu kết quả** (mặc định `da_xoa`).
   - Ảnh **lật / xoay** tự lưu vào `da_lat`; bản **xóa logo + lật** tự lưu **chung vào ô
     Lưu kết quả** với đuôi `_daxoa_lat` (không cần chọn thư mục, không đè file xóa logo).
3. Bấm một ảnh trong danh sách bên trái → ảnh hiện ở khung bên phải.
   **Chọn ảnh để xử lý** bằng ô tick ☑ ở cột đầu (bấm vào ô, hoặc chọn dòng rồi nhấn `Space`;
   dùng **Chọn tất cả** / **Bỏ chọn** / **Đảo chọn** cho nhanh).
   ⚠️ Khi mở thư mục, tool **không tick sẵn ảnh nào** — nút **“Xóa logo trên ảnh được tick ☑”**
   chỉ chạy đúng những ảnh bạn đã tick. Muốn làm **cả thư mục** thì bấm **Chọn tất cả** trước;
   muốn làm **một ảnh** thì chỉ cần bấm **“Xóa logo trên ảnh đang mở”** (không cần tick).
   Số ảnh đang tick hiện ở góc phải và ngay trên nút hành động
   (ví dụ “Xóa logo trên 3 ảnh được tick ☑”).
   Danh sách **tự xếp theo thời gian — mới nhất trước** (giống xem trong thư mục Windows);
   muốn khác thì đổi ở ô **Xếp theo**: *Thời gian (mới nhất trước)* / *Thời gian (cũ nhất trước)* /
   *Tên file (A → Z)*.
4. **Xóa logo**: kéo chuột trên ảnh tạo khung bao quanh logo → bấm **“Thêm vùng đang kéo”**.
   - Ô **Tỉ lệ khung xem** (*16:9 — ngang rộng*, *4:3 — ngang*, *1:1 — vuông*, *3:4 — dọc*,
     *9:16 — dọc cao (điện thoại)* — mặc định 9:16, hợp ảnh dọc) quy định **cỡ lớn nhất** của
     ảnh xem trước. Ảnh luôn **vừa khít**, **giữ đúng tỉ lệ thật**, **không bao giờ bị cắt**
     và không bị phóng to quá cỡ thật. Khung chỉ hiện **đúng ảnh** — không có nền/viền đen thừa.
     Kéo vùng logo luôn chính xác.
   - Thêm nhiều vùng nếu ảnh có nhiều logo.
   - Chọn vùng trong danh sách rồi bấm **“Xóa vùng đã chọn”** nếu kéo nhầm.
   - Chọn **Phương pháp xóa** (mặc định `Tự động (AI nếu đã cài)`):
     `AI LaMa — sạch nhất, không mờ vết` hoặc `Nhanh — inpainting cổ điển (có thể mờ)`.
   - Bấm **“Xóa logo trên ảnh đang mở”** hoặc **“Xóa logo trên TẤT CẢ ảnh đã chọn”**
     (dùng chung các vùng đã chọn — tiện khi logo nằm cùng một chỗ trên nhiều ảnh).
5. **Lật / xoay + xóa logo**: chọn **Kiểu của ảnh này** ở mục *Lật / xoay ảnh* — ảnh xem trước **lật ngay**.
   Rồi bấm nút **xóa logo** như bước 4:
   - **có vùng logo** → ra file **vừa sạch logo vừa đã lật**, lưu vào ô **Lưu kết quả** (đuôi `_daxoa_lat`);
   - **không có vùng logo** → **chỉ lật ảnh**, tự lưu vào `<thư mục ảnh>\da_lat`.
   Muốn chỉ xóa logo thì để ô **Kiểu** ở **“Không lật (giữ nguyên ảnh)”**.
   **Lưu ý:** kiểu lật là **của riêng từng ảnh** — bạn lật ảnh 1 thì ảnh 2 vẫn nguyên trạng; quay lại ảnh 1
   vẫn thấy nó đã lật. Dòng dưới ô **Kiểu** cho biết có bao nhiêu ảnh đang mang kiểu lật.
6. Nút **“Xem ảnh gốc”** để so sánh trước/sau; làm tiếp thao tác khác nếu muốn.

## Lệnh dòng (CLI) — chạy hàng loạt không cần giao diện

```bash
python watermark_tool.py remove -i "anh.jpg" --box "77,87,98.5,99.5" -o "out" --method lama
python watermark_tool.py remove -i "D:\anh" --box "77,87,98.5,99.5" --box "2,2,12,8" --method auto
python watermark_tool.py remove -i "D:\anh" --box "77,87,98.5,99.5" --flip ngang --method lama
python watermark_tool.py flip   -i "anh.jpg" --mode ngang
python watermark_tool.py flip   -i "D:\anh" --mode 180 --recursive
```

**`remove` — xóa logo** (thêm `--flip` là xóa logo **và** lật/xoay trong cùng một file)

| Tham số | Ý nghĩa |
| --- | --- |
| `--input`, `-i` | File ảnh hoặc thư mục ảnh |
| `--box` | Vùng xóa `x0,y0,x1,y1` theo **phần trăm** ảnh (dùng nhiều lần cho nhiều vùng) |
| `--flip` | Xóa logo xong **lật / xoay luôn**: `horizontal`, `vertical`, `both`, `rotate90ccw`, `rotate90cw` — hoặc `ngang`, `doc`, `180`, `trai`, `phai` |
| `--output`, `-o` | Thư mục kết quả (mặc định `<input>_da_xoa`, hoặc `<input>_da_xoa_lat` khi có `--flip`) |
| `--suffix` | Hậu tố khi lưu cùng thư mục (mặc định `_daxoa`, hoặc `_daxoa_lat` khi có `--flip`) |
| `--method` | `lama` (AI), `fast` (cổ điển), `auto` (tự chọn) |
| `--radius` | Bán kính inpainting (0 = tự động) |
| `--feather` | Độ mờ mép vùng xóa (mặc định 3) |
| `--quality` | Chất lượng JPG/WEBP (mặc định 92) |
| `--recursive` | Xử lý cả thư mục con |
| `--overwrite` | Ghi đè file kết quả đã có |

**`flip` — lật / xoay ảnh**

| Tham số | Ý nghĩa |
| --- | --- |
| `--input`, `-i` | File ảnh hoặc thư mục ảnh |
| `--mode`, `-m` | `horizontal`, `vertical`, `both`, `rotate90ccw`, `rotate90cw` — hoặc gõ tắt `ngang`, `doc`, `180`, `trai`, `phai` |
| `--output`, `-o` | Thư mục kết quả (mặc định `<input>_da_lat`) |
| `--suffix` | Hậu tố khi lưu cùng thư mục (mặc định `_lat`) |
| `--quality`, `--recursive`, `--overwrite` | Giống lệnh `remove` |

## Kết quả đo trên ảnh mẫu

So với ảnh gốc chưa từng bị watermark, RMSE trong vùng logo (càng nhỏ càng giống ảnh gốc):

| | RMSE |
| --- | --- |
| Ảnh còn watermark | 22.3 |
| Xóa kiểu nhanh (inpainting) | 14.2 |
| **Xóa bằng AI LaMa** | **11.2** |

Phần ảnh **ngoài** vùng logo gần như không đổi (RMSE ~0.75 — chỉ do nén lại JPEG),
kích thước ảnh giữ nguyên.

Đo riêng cho chế độ **xóa logo + lật trong một lượt** (ảnh 1536×2752,
lật ngang, đo trong vùng logo đã lật):

| Cách làm | RMSE so với ảnh sạch đã lật | RMSE so với ảnh còn logo đã lật |
| --- | --- | --- |
| Chỉ lật (logo vẫn còn) | 24.9 | 0.7 |
| **Xóa logo + lật (1 lượt)** | **14.2** | 28.6 |

Nghĩa là bản gộp đã xóa logo thật (cách ảnh sạch 14.2) chứ không còn giữ logo (28.6), và
phần ảnh ngoài vùng logo vẫn khớp bản lật (RMSE 0.71 → đúng chiều lật).

> Không thể khôi phục **chính xác 100%** pixel gốc như chưa từng có logo (AI phải “đoán” lại
> nội dung), nhưng với AI LaMa thì không còn vệt mờ nhẵn như kiểu tô loang — mắt thường khó nhận ra.
> Chức năng lật / xoay thì **không mất dữ liệu**, chỉ đổi hướng ảnh.

## Ghi chú kỹ thuật

- Ảnh được xoay đúng hướng EXIF trước khi xử lý; **file gốc không bị sửa**.
- Vùng xóa được lưu theo tỉ lệ 0–1 nên dùng lại được cho ảnh khác độ phân giải.
- Vùng xóa được nới rộng thêm một chút và làm mờ mép để không hằn viền.
- LaMa chạy trên vùng cắt quanh mask (kèm ngữ cảnh) nên chỉ mất vài giây thay vì xử lý cả ảnh.
- Model AI được nạp sẵn ở luồng nền ngay khi mở tool; lần đầu sẽ tải model ~196MB.
- Khi quét ảnh, tool tự bỏ qua các file `logo_gemini*.png` còn lại từ chức năng đóng watermark
  trước đây — bạn có thể xóa chúng nếu không cần.
