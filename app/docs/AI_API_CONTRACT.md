# Bài 5 — Hợp đồng dữ liệu dự kiến với nhóm AI

**Trạng thái: thiết kế đề xuất, chưa có kết quả AI thật.**

## Ranh giới nhóm
- Trình: ESP32, Wi-Fi CSI, truyền dữ liệu phục vụ mô hình.
- Kiên: tiền xử lý CSI, suy luận mô hình, xuất nhãn 0/1.
- Long: API nhận kết quả suy luận, Flutter hiển thị/cảnh báo/lịch sử.

## Phản hồi tối thiểu (đề xuất)

```json
{
  "prediction": 1,
  "label": "fall",
  "timestamp": "2026-11-13T10:30:00+07:00",
  "source": "ai"
}
```

- `prediction`: số nguyên `0` (không ngã) hoặc `1` (ngã).
- `label`: `normal` hoặc `fall`, nhất quán với `prediction`.
- `timestamp`: ISO 8601 có múi giờ; phải là thời điểm mẫu/suy luận thực tế, không giả mạo tại Flutter.
- `source`: `api_mock` cho mô phỏng; chỉ dùng `ai` sau khi thực sự suy luận với mô hình.
- `confidence`: tùy chọn; chỉ gửi khi có đầu ra đáng tin cậy của mô hình. Không tự bịa giá trị.

## Đề xuất bổ sung khi tích hợp thật
- `event_id`/`sequence_id` duy nhất để tránh xử lý lại cùng mẫu qua polling.
- `device_id` để nhận diện nguồn và tránh nhầm dữ liệu nhiều ESP32.
- `/prediction/latest` để trả kết quả mới nhất đã suy luận thay vì **sinh mới mỗi khi được gọi**, như API Mock Bài 4.
- Lưu trạng thái kết nối, thời gian mẫu mới nhất, lỗi và thống nhất chính sách dữ liệu quá hạn.
- Kiểm tra nhãn, timestamp, tần suất dữ liệu, độ trễ và biên trường hợp gián đoạn kết nối.

## Những việc tuyệt đối chưa được khẳng định
- Chưa có dữ liệu CSI thực tế đi qua hệ thống này.
- Chưa xác minh accuracy, precision, recall, false alarm rate hay độ trễ mô hình.
- Demo polling 5 giây không có nghĩa hệ thống bảo vệ 24/7, không thay thế thiết bị báo động y tế.
