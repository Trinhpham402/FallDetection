# CSI Host — Thu nhận dữ liệu trên Ubuntu

**Công cụ Python nhận Wi-Fi CSI từ ESP32-S3 qua UDP, phục vụ thu dataset và kiểm tra luồng dữ liệu.**

Thư mục `host/` cung cấp collector ghi CSV theo phiên và receiver nhận liên tục trong RAM. Cấu hình triển khai của dự án là **1 TX + 1 RX1 + Ubuntu**, sử dụng UDP **5005** và `node_id=1`.

## Mục lục

- [1. Thành phần và phạm vi](#1-thành-phần-và-phạm-vi)
- [2. Chuẩn bị](#2-chuẩn-bị)
- [3. Thu CSV theo phiên](#3-thu-csv-theo-phiên)
- [4. Nhận liên tục trong RAM](#4-nhận-liên-tục-trong-ram)
- [5. Giao thức và dữ liệu](#5-giao-thức-và-dữ-liệu)
- [6. Kiểm thử và xử lý sự cố](#6-kiểm-thử-và-xử-lý-sự-cố)

## 1. Thành phần và phạm vi

| Thành phần | Chức năng | Đầu ra |
|---|---|---|
| `collector.py` | Thu CSI trong một phiên 17 giây | CSV I/Q thô, thống kê trên terminal |
| `realtime.py` | Nhận WCS2 liên tục, quản lý cửa sổ trong RAM | JSON trạng thái; kết quả suy luận nếu có adapter |
| `tests/test_collector.py` | Kiểm tra parser, encoder, CSV và phiên thu | Kết quả kiểm thử host |
| `tests/test_realtime.py` | Kiểm tra buffer, adapter và worker | Kết quả kiểm thử receiver |

```text
ESP32-S3 RX1 → UDP 5005 → collector.py → CSV → pipeline AI
                       hoặc
ESP32-S3 RX1 → UDP 5005 → realtime.py → RAM → adapter tùy chọn
```

Các chương trình trong thư mục này không tự tích hợp mô hình v20. Luồng LIVE v20 nằm ở [`model/live_csi_v20_continuous.py`](../../model/live_csi_v20_continuous.py), sử dụng parser/CSV writer của collector, ghi CSV thô liên tục và suy luận trên cửa sổ trượt. Xem cách chạy AI, API và Flutter trong [README chính](../../README.md).

Chỉ chạy **một chương trình nhận trên UDP 5005** tại một thời điểm. Dừng collector hoặc receiver trước khi chuyển sang luồng LIVE v20.

## 2. Chuẩn bị

- Ubuntu với **Python 3.10+**; collector và receiver mặc định chỉ dùng thư viện chuẩn.
- TX và RX1 đã được cấu hình, nạp firmware và kết nối mạng theo [hướng dẫn TX](../wifi_csi_tx/README.md) và [hướng dẫn RX](../wifi_csi_rx/README.md).
- RX có `APP_RX_NODE_ID=1`, `APP_SERVER_IP` là IPv4 thật của Ubuntu và `APP_SERVER_PORT=5005`.
- Ubuntu truy cập được từ RX qua LAN; kiểm tra firewall và tính năng Client Isolation trên AP nếu không nhận UDP.

`0.0.0.0` là địa chỉ lắng nghe của host, không phải IP đích để cấu hình RX. TX, RX và router phải dùng cùng kênh Wi-Fi 2.4 GHz.

Các lệnh dưới đây chạy từ **thư mục gốc `FallDetection/`**. Đường dẫn đầu ra tương đối được tính theo thư mục đang chạy lệnh.

## 3. Thu CSV theo phiên

### Chạy nhanh

```bash
python3 firmware/host/collector.py \
  --bind 0.0.0.0 --port 5005 \
  --out captures/rx1_trial01 --countdown 5
```

Collector mở UDP, đếm ngược 5 giây, sau đó ghi trong **17 giây** vào `captures/rx1_trial01.csv`. Dữ liệu nhận trước phiên được loại bỏ; thời lượng thu được điều khiển bằng đồng hồ monotonic trên Ubuntu.

### Tham số

| Tùy chọn | Mặc định | Ý nghĩa |
|---|---|---|
| `--bind` | `0.0.0.0` | IPv4 lắng nghe |
| `--port` | `5005` | Cổng UDP, phạm vi 1–65535 |
| `--out` | `captures/trial_YYYYMMDD_HHMMSS` | Prefix hoặc đường dẫn CSV mới |
| `--countdown` | Nhập tương tác | Số giây đếm ngược, số nguyên không âm |

Bỏ `--countdown` để nhập từ terminal; dùng `--countdown 0` để bắt đầu ngay. Nếu tên đầu ra chưa có hậu tố `.csv`, chương trình sẽ thêm hậu tố này. File đã tồn tại bị từ chối, không ghi đè hoặc ghi nối.

### Trình tự xử lý

1. Mở socket và nhận/bỏ dữ liệu trong thời gian chờ, đếm ngược.
2. Tạo file CSV mới, ghi header và loại dữ liệu còn tồn trước phiên.
3. Kiểm tra datagram; ghi CSI WCS1/WCS2, bỏ WTX1 và gói lỗi.
4. In số CSI riêng RX1/RX2 và flush file khoảng mỗi giây.
5. Kết thúc sau 17 giây, đóng file và báo thống kê.

Collector vẫn hỗ trợ node ID 1 và 2, không có tùy chọn lọc riêng node. Với cấu hình một RX, chỉ bật RX1; **RX2 bằng 0 là bình thường**. Phiên không có CSI vẫn kết thúc đúng hạn và có thể tạo CSV chỉ chứa header.

### Thời lượng và tốc độ

| Thông số | Giá trị | Cách hiểu |
|---|---|---|
| Thời gian ghi | 17 giây | Không bao gồm đếm ngược |
| Mục tiêu hiển thị | 50 CSI/giây mỗi RX | Mốc tham chiếu, không phải tốc độ cưỡng bức |
| Số dòng ở đúng 50 CSI/giây | Khoảng 850 từ RX1 | Phụ thuộc dữ liệu thực nhận |

Collector không giảm mẫu, nội suy hoặc kéo dài phiên để đạt đủ 850 dòng. Đặt TX `APP_TX_INTERVAL_MS=20` nếu chọn mục tiêu 50 probe/giây; kiểm tra thêm throttle trên RX. Chu kỳ TX và tốc độ CSI thực nhận là hai đại lượng khác nhau.

### Dừng chương trình và mã thoát

- **Ctrl+C khi đang ghi:** đóng file, giữ phần CSV đã thu.
- **Ctrl+C khi đang chờ/đếm ngược:** hủy trước khi tạo file.

| Mã thoát | Ý nghĩa |
|---|---|
| `0` | Phiên kết thúc đủ thời gian, kể cả khi không có CSI |
| `130` | Dừng hoặc hủy bằng Ctrl+C |
| `1` | Lỗi mạng, cấu hình chạy hoặc file |
| `2` | Đối số dòng lệnh không hợp lệ |

## 4. Nhận liên tục trong RAM

Dừng collector trước khi chạy:

```bash
python3 firmware/host/realtime.py \
  --bind 0.0.0.0 --port 5005 --node-id 1 \
  --window-seconds 5 --expected-rate 50
```

Receiver không ghi CSV và không dừng sau 17 giây. Mặc định chưa nạp model, JSON có `ai=not_loaded`.

| Trạng thái | Ý nghĩa |
|---|---|
| `waiting` | Chưa có dữ liệu trong buffer hoặc luồng đã hết hạn |
| `warming_up` | Đang tích lũy cửa sổ |
| `ready` | Đủ độ dài thời gian và ít nhất 90% số mẫu kỳ vọng |

`ready` chỉ đánh giá sơ bộ thời gian và mật độ mẫu, chưa xác nhận CSI phù hợp cho AI. Cửa sổ 5 giây là cấu hình thử receiver; khi nối model cần dùng thông số từ pipeline huấn luyện.

### Tùy chọn chính

| Tùy chọn | Mặc định | Chức năng |
|---|---|---|
| `--node-id` | `1` | Chọn RX cần nhận |
| `--window-seconds` | `5` | Độ dài cửa sổ trong RAM |
| `--expected-rate` | `50` | Tốc độ dùng để kiểm tra mật độ mẫu |
| `--max-gap` | `0.2` | Khoảng ngắt tối đa trước khi reset cửa sổ, đơn vị giây |
| `--interval` | `1` | Khoảng cách tối thiểu giữa các lần bắt đầu suy luận |
| `--adapter`, `--weights` | Không có | Phải truyền cùng nhau nếu dùng model |

Receiver chỉ chấp nhận **WCS2** đúng node và profile; bỏ WTX1, WCS1, node khác và gói lỗi. Buffer được reset khi có khoảng ngắt lớn, timestamp/sequence lùi, nguồn MAC/kênh thay đổi hoặc vượt 10000 packet. Gói trùng bị bỏ; sequence uint32 quay vòng được xử lý riêng.

Adapter phải cung cấp `create_predictor(*, weights, device)` trả về callable nhận `Window`. Model chạy trên CPU trong một worker; luồng chính tiếp tục nhận UDP và kết quả thuộc cửa sổ đã reset sẽ bị bỏ. Đọc [hợp đồng adapter](REALTIME.md) trước khi tích hợp. Receiver không tự tạo cảnh báo hoặc xuất trạng thái theo API v20.

## 5. Giao thức và dữ liệu

### Datagram UDP

Các số nguyên nhiều byte được mã hóa **little endian**.

| Magic | Kích thước | Collector | Receiver trong RAM |
|---|---|---|---|
| `WCS2` | 40 byte header + 128 byte I/Q | Kiểm tra profile và ghi CSV | Nhận khi đúng node/profile |
| `WCS1` | 32 byte header + I/Q, tối đa 512 byte I/Q | Hỗ trợ tương thích dữ liệu cũ | Bỏ vì thiếu metadata profile |
| `WTX1` | 34 byte | Đếm sự kiện đã bỏ, không ghi CSV | Đếm sự kiện, không đưa vào buffer |

Parser WCS2 yêu cầu profile 1, `sig_mode=1`, `cwb=0`, `mcs=0`, `stbc=0`, `secondary_channel=0`, `sgi=0`, I/Q dài 128 byte và chỉ chấp nhận bit cờ invalid đầu. Xem [encoder RX](../wifi_csi_rx/main/protocol.h) và [`parse_datagram()`](collector.py).

### Schema CSV

```text
timestamp,csi_seq,node_id,mac,len,buf
```

| Cột | Nội dung |
|---|---|
| `timestamp` | `rx_local_us`: thời gian cục bộ RX, microsecond |
| `csi_seq` | Bộ đếm CSI uint32 của RX; có thể reset hoặc quay vòng |
| `node_id` | `1` trong cấu hình hiện tại; parser vẫn hỗ trợ `2` |
| `mac` | MAC nguồn TX |
| `len` | Số byte I/Q; WCS2 hiện là `128` |
| `buf` | Mảng JSON số nguyên có dấu `[-128,127]`, thứ tự `[Q0,I0,Q1,I1,...]` |

128 byte tương ứng 64 cặp Q/I thô. Collector giữ nguyên I/Q, chưa chọn sóng mang, đổi sang biên độ, chuẩn hóa hoặc nội suy; không tạo `.dat`.

CSV sáu cột không lưu RSSI, noise, metadata PHY, timestamp driver hay cờ `first_word_invalid` theo từng dòng. Mẫu có cờ invalid đầu vẫn được giữ nguyên và tính vào tổng dòng; terminal chỉ báo tổng số mẫu này. Receiver trong RAM giữ metadata/cờ để adapter có thể xử lý.

Timestamp RX không phải UTC. Sequence CSI không phải sequence probe TX; WTX1 và WCS2 không được bảo đảm ghép 1:1. Nếu mở rộng nhiều RX, không ghép mẫu chỉ bằng timestamp hoặc sequence cục bộ.

## 6. Kiểm thử và xử lý sự cố

```bash
python3 -m unittest discover -s firmware/host/tests -v
python3 firmware/host/collector.py --help
python3 firmware/host/realtime.py --help
```

Kiểm thử bao gồm parser, I/Q có dấu, encoder C, schema CSV, bảo vệ file cũ, loại dữ liệu trước phiên, Ctrl+C, UDP loopback, buffer, adapter và worker. Bài đối chiếu encoder cần `cc`; bài loopback cần quyền mở socket. Kiểm thử phần mềm không thay thế đo CSI trên ESP32-S3.

| Biểu hiện | Hướng kiểm tra |
|---|---|
| Cổng 5005 đang được dùng | Dừng collector, receiver hoặc luồng LIVE khác |
| CSV chỉ có header | Kiểm tra IP/cổng trên RX, mạng LAN, MAC TX và điều kiện CSI |
| Có WTX1 nhưng không có CSI | Kiểm tra callback/metadata PHY trên RX; WTX1 không chứa CSI |
| RX2 bằng 0 | Bình thường với cấu hình một RX |
| Xuất hiện `node_id=2` | Kiểm tra board hoặc nguồn khác đang gửi vào cùng cổng |
| Tốc độ thấp | Đối chiếu nhịp TX, throttle RX, `q_drop`, `send_fail` và điều kiện Wi-Fi |
| Receiver liên tục reset | Kiểm tra khoảng ngắt, timestamp/sequence, nguồn gửi và `--max-gap` |
| `ai=not_loaded` | Chưa cung cấp adapter/checkpoint; dùng luồng v20 trong `model/` nếu cần tích hợp sẵn |

Khi lưu dataset, ghi kèm nhãn hoạt động, vị trí thiết bị, kênh, chu kỳ TX, throttle RX và điều kiện phòng. Sử dụng trên LAN tin cậy; UDP hiện không mã hóa.
