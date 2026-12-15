# CSI realtime trực tiếp trên Ubuntu

Luồng chạy: **RX1 → UDP → buffer trong RAM → adapter tiền xử lý/model → kết quả ở terminal**. Không tạo hoặc đọc file capture CSV; không có giới hạn phiên 17 giây. Checkpoint là file trọng số được nạp một lần lúc khởi động.

`realtime.py` là receiver tổng quát với adapter tùy chọn. Mặc định chương trình chỉ kiểm tra luồng CSI và báo `ai=not_loaded`; cần cung cấp adapter/checkpoint phù hợp để suy luận. Pipeline v20 đã có trong `model/` và dùng luồng LIVE riêng, xem [README chính](../../README.md). Tài liệu này mô tả cách tích hợp model vào receiver trong RAM.

## Chạy bộ nhận ngay

Từ thư mục gốc `FallDetection/`:

```bash
python3 firmware/host/realtime.py --bind 0.0.0.0 --port 5005 \
  --node-id 1 --window-seconds 5 --expected-rate 50
```

Dừng `collector.py` trước khi chạy vì cùng dùng cổng UDP 5005. RX cần gửi đến IPv4 thật của Ubuntu, cổng 5005. Nhấn Ctrl+C để dừng.

Terminal xuất JSON mỗi giây với `ai=not_loaded` cùng trạng thái:

- `waiting`: chưa nhận hoặc vừa mất luồng CSI.
- `warming_up`: đang tích lũy cửa sổ.
- `ready`: có đủ khoảng thời gian và ít nhất 90% số mẫu kỳ vọng. Đây là kiểm tra liên tục/tốc độ sơ bộ, không chứng minh CSI tốt cho model.

`samples`, `span_s`, `rate_hz` mô tả buffer hiện tại; `counts` là bộ đếm tích lũy. `sequence_missing` chỉ đo lỗ hổng sequence sau bước lọc/throttle của RX, không đo toàn bộ probe TX bị mất. `first_word_invalid` đếm mẫu mang cờ invalid; raw bytes/cờ vẫn được giữ cho adapter xử lý.

Chỉ nhận WCS2 có profile HT20/MCS0/LGI đã được parser kiểm tra, đúng node được chọn. Bỏ WTX1, gói lỗi, node khác và WCS1 vì WCS1 không cung cấp đủ metadata PHY để xác định profile. Timestamp lùi (có thể reboot hoặc UDP đảo thứ tự), sequence lùi, nguồn MAC/kênh thay đổi hoặc khoảng ngắt lớn hơn `--max-gap` (mặc định 0.2 giây) sẽ xóa cửa sổ. Giới hạn RAM là 10000 packet; vượt giới hạn cũng xóa buffer thay vì âm thầm dùng cửa sổ thiếu lịch sử.

## Tích hợp adapter model

Chốt các thông số từ pipeline train: thời gian cửa sổ, tần số lấy mẫu, thứ tự và tập sóng mang, bộ lọc, chuẩn hóa, tensor shape, thứ tự nhãn và ngưỡng quyết định. Giá trị mặc định 5 giây của receiver chỉ để thử luồng; không phải yêu cầu đầu vào của model.

Tạo Python adapter với hàm:

```python
def create_predictor(*, weights: str, device: str):
    # Nạp checkpoint và tham số chuẩn hóa từ train một lần.
    # Trả về callable predict(window).
    ...
```

`predict(window)` nhận `Window` bất biến có:

- `packets`: tuple các `collector.Packet` theo thứ tự thời gian RX. `rx_local_us` là microsecond; `iq` là bytes thô int8 theo `[Q0,I0,Q1,I1,...]`; `flags & 1` đánh dấu bốn byte đầu không hợp lệ. Các trường MAC, PHY, RSSI, sequence được giữ nguyên.
- `generation`: tăng mỗi lần buffer bị reset.

Receiver giữ một mẫu ở/trước biên trái để adapter có thể nội suy theo timestamp. Số packet có thể thay đổi; adapter cần chọn chính xác khoảng thời gian, xử lý missing/invalid và resample đúng như train. Không tự bỏ bốn byte rồi dịch toàn bộ chỉ số sóng mang. Receiver không giả định biên độ/pha, FFT shift hoặc shape tensor của model mới.

Predictor trả về `dict` có thể xuất JSON, ví dụ các trường xác suất lớp, nhãn và quyết định theo ngưỡng được kiểm chứng. Với PyTorch, adapter cần `model.eval()` khi nạp và `torch.inference_mode()` bên trong callable chạy ở worker. Các exception hoặc đầu ra không hợp lệ làm chương trình báo lỗi và dừng; không thay bằng kết quả dự đoán giả.

Sau khi có adapter thật, chạy lệnh dưới đây, thay các đường dẫn ví dụ bằng file hiện có:

```bash
.venv/bin/python firmware/host/realtime.py --bind 0.0.0.0 --port 5005 \
  --window-seconds 5 --expected-rate 50 --interval 1 \
  --adapter /duong/dan/model_adapter.py --weights /duong/dan/model_moi.pth
```

Model chạy trên CPU trong một worker riêng, còn main loop tiếp tục nhận UDP. Mỗi lượt lấy cửa sổ mới nhất; không xếp hàng các lượt suy luận cũ. `--interval` đặt khoảng cách tối thiểu giữa các lần bắt đầu suy luận; thời gian xử lý dài hơn sẽ giảm tốc độ cập nhật. Kết quả từ generation cũ hoặc sau khi luồng hết hạn sẽ bị bỏ. `compute_ms` bao gồm tiền xử lý/model trong callable, không phải độ trễ phát hiện té ngã. Dịch vụ hiện chỉ xuất kết quả, chưa có logic cảnh báo/UI.

## Kiểm thử

```bash
python3 -m unittest discover -s firmware/host/tests -v
```

Bộ kiểm thử bao gồm kiểm tra buffer, reset, dữ liệu thưa, sequence wrap, adapter và worker; bài UDP loopback cần quyền mở socket. Predictor trong test chỉ dùng để kiểm tra hạ tầng, không xác nhận khả năng phát hiện té ngã hoặc phần cứng ESP32.
