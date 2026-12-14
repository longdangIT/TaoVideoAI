# TaoVideoAI

Dựng video truyện bằng AI theo từng cảnh. **Claude Code là Agent đạo diễn**: viết kịch bản,
tự quyết định cảnh tiếp theo dựa trên truyện, bối cảnh và trạng thái nhân vật, gọi API tạo
ảnh/video. **Bạn là người duyệt mọi kết quả**: outline, ảnh nhân vật/bối cảnh, từng video
cảnh, ngân sách và bản dựng cuối. Agent không tự chấm và không tự tạo lại.

## Cài đặt

```powershell
pip install -r requirements.txt
```

```powershell
Copy-Item .env.example .env
```

Mở `.env`, điền `TMTOOLS_API_KEY`. Cần có `ffmpeg` trong PATH (máy này đã có).

## Dùng trong Claude Code

Mở thư mục này trong Claude Code rồi nói chuyện bình thường:

| Bạn nói | Agent làm |
|---|---|
| "Tạo dự án mới về ..." | Tạo dự án, viết story bible và outline, chờ bạn duyệt |
| "Duyệt outline" | Ghi nhận duyệt, rồi tạo nhân vật và bối cảnh |
| "Ảnh minh v1 ok" / "sửa tóc ngắn hơn" | Duyệt, hoặc tạo lại theo góp ý |
| `/canh-tiep <slug> 5` | Tự viết và tạo cảnh tiếp theo, dừng chờ bạn xem video. Bạn "ok" thì chốt rồi làm cảnh sau, đủ 5 cảnh |
| "Cảnh 3 ok" | Chốt cảnh 3, cập nhật trạng thái truyện, làm cảnh tiếp |
| "Cảnh 3 lỗi: nhân vật quay lưng, cần nhìn thẳng" | Ghi góp ý, sửa phân cảnh, chạy lại riêng cảnh 3 |
| "Ghép phim" | Ghép các cảnh đã xong thành một video |

Agent **không tự duyệt thay bạn**. Mọi lần duyệt được ghi vào `approval_log` trong `project.json`,
góp ý của bạn được ghi vào `shots/<NNN>/review.md`.

## Studio: giao diện dựng phim

```powershell
python -m tvai studio <slug>
```

Trình duyệt mở `http://127.0.0.1:8765`. Giao diện kiểu CapCut, chạy trên máy bạn:

- **Thư viện (trái):** các cảnh quay kèm trạng thái, nhân vật, bối cảnh (ảnh từng phiên bản, hồ sơ giọng), các bản đã xuất.
- **Màn hình xem (giữa):** phát cả timeline liền mạch, đúng thứ tự và điểm cắt.
- **Timeline (dưới):** track **V1 hình** (dải khung hình) và track **A1 âm thanh** (sóng âm) tách riêng.
  - Kéo thân clip hình để đổi thứ tự, kéo mép để cắt.
  - `S` tách clip tại đầu phát, `Delete` bỏ clip khỏi timeline, `Ctrl+Z` / `Ctrl+Y` hoàn tác / làm lại.
  - **Tách âm thanh**: đoạn âm có điểm cắt riêng, kéo sớm hoặc muộn hơn hình (J-cut / L-cut).
- **Thuộc tính (phải):**
  - Hình ảnh: điểm vào/ra, duyệt cảnh hoặc báo lỗi.
  - Âm thanh: âm lượng 0–200%, fade vào/ra, tắt tiếng.
  - Phân cảnh: sửa beat, chuyển cảnh, lời thoại, âm môi trường, prompt. Xem trước (dry-run) rồi mới render thật.
- **Xuất phim:** ffmpeg dựng đúng theo bản dựng ra `renders/`, không tốn credit. Chạy được cả ngoài Studio: `python -m tvai export <slug> [--resolution 1080p]`.
- **📺 YouTube:** làm thumbnail 1280×720, soạn tiêu đề, mô tả, mục lục, hashtag và tag cho từng truyện.

Bản dựng lưu ở `projects/<slug>/edit.json` và tự lưu khi sửa. Xoá clip khỏi timeline không xoá file gốc.
Nút render trong Studio vẫn đi qua CLI nên giữ nguyên ngân sách và giới hạn 1 lượt mỗi bước.

## Tạo ảnh hàng loạt từ CSV

tmtools không có lệnh tạo hàng loạt, nên `batch-images` gọi API lần lượt cho từng dòng có `media_type=image`,
lấy cột `prompt`, tải ảnh về và lưu chung một thư mục, số ảnh trùng `scene_id` trong CSV: `008_image.png`, `009_image.png`…
(`--numbering seq` nếu muốn đánh số liên tục 001, 002…). Mặc định lưu vào thư mục `image` cạnh file CSV, hoặc chỉ định bằng `--out`.
File `index.csv` trong thư mục đó ghi ảnh nào ứng với `scene_id` nào.

```powershell
python -m tvai batch-images "D:\...\scene_text.csv"
```

```powershell
python -m tvai batch-images "D:\...\scene_text.csv" --run --limit 3
```

Tạo video từ các dòng `media_type=video` (5 credit mỗi video, lưu `001_video.mp4`… vào thư mục `video`):

```powershell
python -m tvai batch-images "D:\...\scene_text.csv" --media video --workers 1 --run
```

Không có `--run` thì chỉ xem trước số ảnh và số credit. Ảnh đã có thì bỏ qua, nên chạy lại là làm tiếp phần còn thiếu.
Gặp lỗi hết credit hoặc lỗi không rõ đã bị trừ tiền thì dừng cả loạt. Sổ ghi ở `image/batch_log.jsonl`.

## Âm thanh

Tiếng của phim lấy luôn từ video engine tạo ra, không lồng tiếng riêng. Mỗi nhân vật có một
**hồ sơ giọng** cố định (`voice` trong `asset.json`), người dẫn truyện có `audio.narrator_voice`
trong `project.json`. Mỗi lần tạo video, CLI tự ghép vào prompt: tiếng môi trường, ai nói, giọng
thế nào, nói gì. Nhờ vậy giọng được mô tả giống hệt nhau ở mọi cảnh.

## Những gì giữ an toàn cho tiền của bạn

- Mỗi dự án có `budget.max_credits`. Hết ngân sách thì CLI chặn, chờ bạn nâng.
- Mỗi cảnh chỉ được tạo 1 lần. Muốn tạo lại phải có bạn báo lỗi, mỗi lần báo được thêm 1 lượt.
- Cảnh chưa được bạn duyệt thì không chốt được và Agent không sang cảnh sau.
- Nếu không rõ một lần gọi API đã bị trừ credit hay chưa (hết thời gian chờ, lỗi 502/504),
  CLI không tự gửi lại.
- `checkpoint_every_shots` (mặc định 0 = tắt): đặt N để Agent dừng sau mỗi N cảnh cho bạn xem.
- Muốn chạy thử không tốn tiền: `python -m tvai new-project thu --title "Thử" --provider fake`.

## Cấu trúc

```
tvai/
  providers/base.py     giao diện chung (đổi nhà cung cấp chỉ cần thêm 1 file)
  providers/tmtools.py  gọi tmtools.io.vn
  providers/fake.py     ảnh/video giả bằng ffmpeg để chạy thử
  project.py            trạng thái dự án (JSON/Markdown)
  media.py              ffmpeg: khung cuối, cắt khung hình, ghép phim
  studio/               giao diện dựng phim (server Python + HTML/CSS/JS)
  cli.py                các lệnh python -m tvai ...
CLAUDE.md               luật làm việc của Agent
.claude/skills/canh-tiep/SKILL.md   vòng làm từng cảnh
projects/<slug>/        mỗi dự án một thư mục
```

## Lưu ý về tmtools

Theo OpenAPI công khai của trang, dịch vụ chạy trên một nhóm tài khoản Meta Muse được tự động
hoá, không phải máy chủ GPU riêng. Nó có thể ngừng hoạt động đột ngột. Vì vậy phần gọi API
được tách riêng trong `tvai/providers/`, để khi cần có thể đổi sang nhà cung cấp chính thức.
