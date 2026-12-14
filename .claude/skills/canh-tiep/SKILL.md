---
name: canh-tiep
description: Agent tự quyết định, viết và tạo video cho cảnh tiếp theo của một dự án video truyện (python -m tvai), rồi dừng chờ người dùng duyệt. Dùng khi người dùng gõ /canh-tiep, hoặc nói "làm cảnh tiếp", "làm tiếp 5 cảnh", "chạy tiếp truyện". Tham số: <slug> [số cảnh, mặc định 1].
---

# Làm cảnh tiếp theo

Tham số: `<slug>` và số cảnh N (mặc định 1). Thiếu slug thì xem `projects/`; nếu chỉ có
một dự án thì dùng dự án đó, còn không thì hỏi người dùng.

Mỗi cảnh phải được người dùng duyệt rồi mới làm cảnh sau, vì cảnh sau nối tiếp từ khung cuối
của cảnh trước. Vì vậy "làm N cảnh" nghĩa là: làm cảnh 1 → dừng chờ duyệt → khi người dùng
"ok" thì chốt cảnh và tự làm cảnh tiếp, cho đến đủ N cảnh. Gặp ⛔ (mã thoát 2) thì dừng và báo.

**Chế độ tự duyệt** (`status` ghi `Chế độ duyệt: auto`): CLI tự duyệt video ngay khi render xong, nên không
dừng chờ và không chạy `approve`. Sau mỗi cảnh: cập nhật `state.json` → `commit-shot` → xem `last.png` cảnh vừa
làm → viết cảnh sau. Làm đến đủ N cảnh (hoặc hết outline) rồi báo một lần. "Làm tất cả rồi dựng" thì dựng
`edit.json` và `export` ở cuối. Mỗi bước vẫn chỉ render 1 lần.

## 1. Nắm tình hình
- `python -m tvai status <slug>`. Có "Việc đang chặn" thì báo và dừng.
- Có cảnh đang dở thì xử lý cảnh đó trước:
  - đã được duyệt → chốt cảnh (bước 4)
  - cần làm lại → sửa theo góp ý rồi render lại
  - đang chờ xem → nhắc người dùng xem
- Đọc `story/outline.md`, `story/state.json`, đoạn cuối `story/log.md`, góp ý gần đây trong `review.md`.

## 2. Quyết định và lập cảnh
- Quyết định cảnh theo mục "Quyết định cảnh tiếp theo" trong CLAUDE.md.
- Nếu cảnh cần một nhân vật, bối cảnh hoặc phiên bản ngoại hình chưa có: tạo nó
  (new-asset / new-version / gen-asset), báo đường dẫn ảnh, rồi **dừng chờ duyệt**.
- `python -m tvai new-shot <slug>` → điền `shots/<NNN>/shot.json`:
  `beat`, `location`, `characters` (xoá ai không có mặt, ghi `action`),
  `camera`, `lighting`, **`ambience`** (bắt buộc), `dialogue`, `narration`, **`transition`** (bắt buộc, xem bảng trong
  CLAUDE.md), `keyframe_prompt` (mọi kiểu trừ `continue`), `video_prompt`, `transforms`,
  `consistency_prefix`.
- Viết prompt **sau khi xem `last.png` của cảnh trước** (vị trí, hướng nhìn, ánh sáng, đồ vật), không chép
  nguyên kịch bản viết sẵn.
- **Chọn góc máy theo [camera.md](camera.md)**: mỗi cảnh chọn cỡ cảnh + góc đặt máy + chuyển động máy, ghi vào
  `camera` dạng `medium close-up · low angle · slow arc left`, và viết thành câu `Camera: ...` riêng trong
  `video_prompt`. Trước khi chọn, xem `camera` của 2–3 cảnh trước để **không lặp** (luật đa dạng ở mục 5 của
  camera.md). Keyframe phải chụp đúng điểm bắt đầu của chuyển động.
- `python -m tvai render <slug> <NNN> <stage> --dry-run` để kiểm tra những ảnh sẽ gửi đi.

## 3. Tạo video rồi dừng
- `transition = continue`: chỉ `render ... video`.
- Các kiểu khác: `render ... keyframe` rồi `render ... video` ngay, không dừng ở ảnh.
- **Không tự chấm, không tự tạo lại.** Báo cho người dùng một dòng gồm: số cảnh, beat, đường dẫn
  `video.mp4`, credit đã dùng / còn lại. Rồi ⏸ chờ.

## 4. Khi người dùng trả lời
- **"ok / đạt / duyệt":**
  1. `approve <slug> shot <NNN>`
  2. cập nhật `story/state.json`: vị trí, thể chất, cảm xúc, đồ vật, `version` của từng nhân vật
     và bối cảnh, `summary_so_far`, `open_threads`, `act`, `story_time`, `next_beat_hint`
  3. `commit-shot <slug> <NNN> --summary "<1–2 câu chuyện gì đã xảy ra>"`
  4. Nếu cảnh có `transforms`: làm theo mục "Biến đổi ngoại hình / bối cảnh" trong CLAUDE.md
     rồi dừng chờ duyệt. Nếu không và còn cảnh trong N: quay lại bước 1.
- **Báo lỗi:** làm theo mục "Làm lại cảnh khi người dùng báo lỗi" trong CLAUDE.md, rồi ⏸ chờ lại.

## 5. Khi xong N cảnh hoặc phải dừng
Tóm tắt:
- các cảnh đã chốt
- việc đang chờ người dùng
- hướng đi bạn định cho cảnh kế tiếp
