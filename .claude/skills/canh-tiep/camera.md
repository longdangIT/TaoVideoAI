# Ngôn ngữ máy quay

Mỗi cảnh chọn **3 thứ**: cỡ cảnh + góc đặt máy + chuyển động máy. Ghi gọn vào trường `camera` của `shot.json`
(vd `medium close-up · low angle · slow arc left`), rồi viết vào prompt bằng cụm tiếng Anh ở cột "Cụm prompt".

## 1. Cỡ cảnh (khung rộng hay hẹp)

| Cỡ cảnh | Cụm prompt | Dùng khi |
|---|---|---|
| Toàn cảnh lớn | `extreme wide establishing shot, figures tiny in the landscape` | Mở một địa điểm, nhấn sự cô độc / nhỏ bé |
| Toàn cảnh | `wide shot, full environment visible` | Cho thấy ai ở đâu, quan hệ vị trí |
| Toàn thân | `full shot, head to toe` | Dáng người, hành động cả cơ thể |
| Trung toàn (ngang gối) | `medium-wide shot, framed from the knees up` | Hai, ba người cùng hành động |
| Trung cảnh | `medium shot, waist up` | Hội thoại, cử chỉ tay |
| Cận trung | `medium close-up, chest up` | Hội thoại cảm xúc, phản ứng |
| Cận | `close-up on the face` | Cảm xúc mạnh, quyết định, phát hiện |
| Đặc tả | `extreme close-up on the eyes` / `on the hands` | Khoảnh khắc then chốt, căng thẳng tột độ |
| Cảnh chèn (insert) | `insert shot of <đồ vật>, macro detail` | Manh mối, đồ vật quan trọng (chìa khoá, vết bầm, dấu giày) |

## 2. Góc đặt máy (máy nhìn từ đâu)

| Góc | Cụm prompt | Dùng khi |
|---|---|---|
| Ngang tầm mắt | `eye-level camera` | Trung tính, đời thường |
| Hất lên (máy thấp) | `low-angle shot looking up at <nhân vật>` | Nhân vật mạnh, đe doạ (kẻ ác, người hùng quyết tâm) |
| Chúc xuống (máy cao) | `high-angle shot looking down on <nhân vật>` | Nhân vật yếu thế, bị đè nặng, cô đơn |
| Từ trên xuống thẳng | `top-down bird's-eye view` | Sơ đồ không gian, xác chết, bàn cờ, cảnh lạ mắt |
| Sát đất | `worm's-eye view from ground level` | Bước chân, kịch tính, quái vật / người khổng lồ |
| Nghiêng khung | `Dutch angle, tilted frame` | Bất an, điên loạn, sai trái (dùng ít) |
| Qua vai | `over-the-shoulder shot from behind <A> toward <B>` | Hội thoại: đặt người xem vào vị trí A |
| Góc nhìn nhân vật | `POV shot through <nhân vật>'s eyes` | Người xem thấy đúng cái nhân vật thấy (lỗ khoá, cửa sổ, bóng tối) |
| Nhìn nghiêng | `profile shot, side view` | Đối đầu hai người, suy tư |
| Từ phía sau | `shot from behind <nhân vật>, we see what they see` | Bước vào nơi lạ, đối diện mối đe doạ |
| Khung trong khung | `framed through a doorway / window / between bars` | Bị theo dõi, bị giam, rình rập |
| Qua tiền cảnh | `shot through foreground <cành cây / song sắt / rèm>, partly obscured` | Cảm giác có người nhìn trộm |
| Phản chiếu | `seen in the reflection of a mirror / dark window / puddle` | Hai mặt của nhân vật, phát hiện bất ngờ |
| Bóng đổ | `only the shadow on the wall is visible` | Bạo lực không cần thấy máu, bí ẩn |

## 3. Chuyển động máy (trong 10 giây)

| Chuyển động | Cụm prompt | Dùng khi |
|---|---|---|
| Đứng yên | `locked-off static camera` | Để diễn xuất tự nói, khoảnh khắc lặng |
| Đẩy vào | `slow push-in` | Dồn chú ý vào phát hiện / cảm xúc (**đừng lạm dụng**) |
| Kéo ra | `slow pull-back revealing <cái gì đó>` | Tiết lộ bối cảnh, cô lập nhân vật, kết cảnh |
| Đi ngang | `lateral tracking shot moving left to right alongside <nhân vật>` | Đi bộ, nói chuyện khi di chuyển, lướt qua căn phòng |
| Đi theo sau | `following shot from behind as <nhân vật> walks` | Bước vào nơi nguy hiểm |
| Lùi trước mặt | `leading shot, camera backs away in front of <nhân vật>` | Nhân vật tiến tới đầy quyết tâm / hoảng loạn |
| Vòng quanh | `slow orbit / arc around <nhân vật>` | Khoảnh khắc nhận ra, suy nghĩ dồn dập |
| Lia ngang | `slow pan from <A> to <B>` | Nối hai thứ có liên quan, quét không gian |
| Lia dọc | `tilt up from <chân / đồ vật> to <mặt / trần>` | Tiết lộ chiều cao, đi theo manh mối (sợi dây → lỗ thông gió) |
| Lia nhanh | `fast whip pan to <cái gì đó>` | Giật mình, chuyển sự chú ý đột ngột (dùng ít) |
| Cần cẩu lên | `crane up and over <cảnh>` | Mở rộng tầm nhìn, kết cảnh, rời xa |
| Cần cẩu xuống | `crane down from high above into <cảnh>` | Mở cảnh, đi vào câu chuyện |
| Cầm tay | `handheld camera, slight shake` | Hành động, hoảng loạn, rượt đuổi |
| Chuyển nét | `rack focus from <tiền cảnh> to <hậu cảnh>` | Chuyển chú ý giữa hai lớp: đồ vật → người, người → mối nguy phía sau |
| Lộ ra từ sau vật | `camera slides out from behind <cột / cánh cửa> to reveal <cảnh>` | Tiết lộ có kịch tính |
| Dolly zoom | `dolly zoom (vertigo effect) on <nhân vật>` | Choáng váng, sốc tột độ (rất ít, engine dễ làm sai) |
| Nâng thấp lên cao | `low tracking shot at ground level, rising up to <mặt>` | Mở màn kịch tính, dấu chân dẫn tới người |

## 4. Gợi ý theo loại nhịp

| Nhịp truyện | Gợi ý kết hợp |
|---|---|
| Mở địa điểm mới | toàn cảnh lớn · máy cao · crane down **hoặc** slow pan |
| Bước vào nơi nguy hiểm | toàn thân · từ phía sau · following shot |
| Hội thoại hai người | qua vai + cắt ngược (shot / reverse shot), cận trung, đứng yên hoặc drift rất nhẹ |
| Kẻ ác xuất hiện | toàn thân · hất lên · đứng yên hoặc leading shot; hoặc chỉ thấy bóng đổ |
| Nhân vật yếu thế, tuyệt vọng | trung cảnh · chúc xuống · pull-back cô lập |
| Phát hiện manh mối | cảnh chèn đặc tả · tilt / rack focus từ vật sang mặt nhân vật |
| Suy luận, nhận ra sự thật | cận · ngang tầm mắt · slow orbit |
| Căng thẳng chờ đợi | góc nhìn nhân vật / khung trong khung · đứng yên, để im lặng kéo dài |
| Hành động, hoảng loạn | cầm tay · nhiều góc ngắn · whip pan |
| Hồi tưởng | khung qua tiền cảnh mờ / phản chiếu · chuyển động chậm, mềm |
| Cảm xúc lắng, kết cảnh | toàn cảnh · pull-back hoặc crane up, đứng yên ở cuối |

## 5. Luật đa dạng (bắt buộc)

1. **Ghi `camera`** trong mỗi `shot.json` theo dạng `cỡ cảnh · góc · chuyển động`.
2. **Không lặp chuyển động ở hai cảnh liền nhau** (trừ `continue`, là cùng một lượt quay). Push-in tối đa khoảng
   1/4 số cảnh mỗi hồi.
3. **Xen kẽ cỡ cảnh**: hai cảnh cận liền nhau thì cảnh sau phải rộng hơn, và ngược lại. Mỗi địa điểm mới nên mở
   bằng một cảnh rộng (hoặc cố ý mở bằng đặc tả rồi kéo ra).
4. **Mỗi hồi dùng ít nhất 5 chuyển động khác nhau** và ít nhất 1 lần mỗi loại góc lạ (qua vai, góc nhìn nhân vật,
   khung trong khung, bóng đổ, chúc / hất).
5. **Một cảnh 10 giây chỉ một chuyển động chính.** Đừng ghép push-in + orbit + crane trong cùng cảnh.
6. **Giữ trục 180 độ** trong hội thoại: ai đứng bên trái thì giữ bên trái qua các cảnh `cut`. Đổi trục thì phải có
   một cảnh chuyển (đi ngang qua, toàn cảnh).
7. **Keyframe khớp điểm bắt đầu của chuyển động**: crane down thì keyframe chụp từ trên cao; pull-back thì
   keyframe là khung chặt; tilt up thì keyframe bắt đầu ở chân / đồ vật.
8. **`continue`**: chuyển động phải bắt đầu từ đúng khung của `last.png` cảnh trước, và nên khác chuyển động của
   cảnh trước (vd cảnh trước push-in thì cảnh nối tiếp pan / pull-back).
9. Trong `video_prompt`, viết chuyển động thành một câu riêng, rõ ràng, ví dụ
   `Camera: slow lateral tracking shot from left to right.` để engine không bỏ qua.

## 6. Lưu ý với engine hiện tại (tmtools)

- Đẩy máy sát mặt nhân vật nữ trẻ dễ làm engine vẽ già đi: với các nhân vật này giữ ở cận trung trở ra, dùng
  orbit / pan thay cho push-in.
- Dolly zoom, whip pan và chuyển động phức tạp có thể ra sai: dùng ít, ưu tiên các chuyển động đơn.
- Góc nhìn nhân vật và khung trong khung cần mô tả rõ vật làm khung ở tiền cảnh (`dark doorway frame in the
  foreground`), nếu không engine thường bỏ qua.
