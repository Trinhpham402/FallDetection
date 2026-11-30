# FallDetection

Dự án nghiên cứu phát hiện té ngã bằng Wi-Fi CSI và AI trên ESP32-S3, triển khai theo cấu hình **1 TX + 1 RX + máy Ubuntu**. TX phát probe, RX thu CSI và gửi về Ubuntu để ghi dữ liệu. Hướng phát triển là dùng CSI từ một RX làm đầu vào cho mô hình CNN-BiLSTM trên Ubuntu; thư mục `model/` hiện trống, chưa có pipeline suy luận trong repo. Phần ứng dụng giao diện và độ chính xác trên phần cứng thực cần được phát triển, đánh giá.

Repo: [Trinhpham402/FallDetection](https://github.com/Trinhpham402/FallDetection).

## 1. Bắt đầu từ đâu?

1. Đọc cấu trúc và trạng thái dự án bên dưới.
2. Làm theo [hướng dẫn tham gia và sử dụng Git](CONTRIBUTING.md) để cấu hình máy, lấy mã nguồn và tạo nhánh làm việc.
3. Chạy kiểm thử host trước khi sửa mã; không cần board để bắt đầu phần này.
4. Nếu làm với ESP32-S3, làm theo quy trình một RX bên dưới; dùng các bước cấu hình TX và RX1 trong [hướng dẫn firmware](firmware/README.md).
5. Chọn một việc nhỏ, thống nhất phạm vi trong Issue và gửi Pull Request (PR) khi hoàn thành.

## 2. Cấu trúc dự án

```text
FallDetection/
├── README.md                  # Giới thiệu và lộ trình cho người mới
├── CONTRIBUTING.md            # Quy trình cộng tác và hướng dẫn Git
├── .gitignore                 # Quy tắc bỏ qua tệp cục bộ/tự sinh
├── firmware/
│   ├── README.md              # Thiết lập, build và thu CSI
│   ├── wifi_csi_tx/           # Firmware bộ phát ESP-NOW
│   ├── wifi_csi_rx/           # Firmware RX; dùng node ID 1 cho cấu hình một RX
│   └── host/
│       ├── collector.py       # Thu dữ liệu UDP thành CSV
│       └── tests/             # Kiểm thử collector và giao thức
├── app/                       # Chưa có mã ứng dụng
│   └── .gitkeep
└── model/                     # Hiện trống; dành cho mô hình AI dùng dữ liệu một RX
```

`.gitignore` được đưa lên repo để cả nhóm dùng chung quy tắc loại trừ. `.gitkeep` là tệp rỗng theo quy ước để Git giữ thư mục rỗng; có thể xóa khi thư mục đã có mã nguồn.

## 3. Kiến trúc một TX, một RX

```text
ESP32-S3 TX ── ESP-NOW ──> ESP32-S3 RX1 ── UDP qua router ──> Ubuntu collector ──> CSV
```

- Dùng **hai board ESP32-S3**: một TX và một RX. RX dùng `APP_RX_NODE_ID=1` và được gọi là RX1 trong log/CSV.
- TX phát probe ESP-NOW trực tiếp đến RX; RX thu CSI và gửi về máy Ubuntu qua router Wi-Fi 2.4 GHz. TX, RX và router phải cùng kênh Wi-Fi; Ubuntu phải truy cập được từ RX qua LAN.
- Collector nhận `WCS2` và `WCS1`, chỉ lưu bản ghi CSI; bỏ qua sự kiện probe `WTX1`.
- Mỗi phiên thu có đếm ngược và ghi trong 17 giây. CSV gồm `timestamp`, `csi_seq`, `node_id`, `mac`, `len`, `buf`.
- Collector hiện không tạo `.dat`; repo chưa có `check_capture.py`, `export_esp_fi.py`, pipeline huấn luyện hoặc suy luận AI.
- Firmware và collector vẫn hỗ trợ hai node ID. Với cấu hình một RX, chỉ bật RX1; collector vẫn hiển thị RX1/RX2, trong đó **RX2 bằng 0 là bình thường**. Không cần RX2 để kết thúc phiên thu.

Collector hiển thị mục tiêu 50 CSI/giây cho RX, trong khi mặc định Kconfig của TX là 10 ms/probe, tương đương mục tiêu phát 100 probe/giây. Nếu chọn mục tiêu 50 probe/giây, đặt `APP_TX_INTERVAL_MS=20` trong cấu hình TX rồi build/nạp lại. `sdkconfig.defaults` và `sdkconfig` cục bộ có thể đặt giá trị khác; kiểm tra cấu hình thực tế trên TX/RX trước khi thu. Cần đo tốc độ CSI thực nhận; collector không tự nội suy hay giảm mẫu về 50 Hz. Ở tốc độ thực nhận 50 CSI/giây, một phiên 17 giây có khoảng 850 dòng từ RX1.

Nhận được probe hoặc chạy kiểm thử thành công chưa chứng minh có CSI tốt trên phần cứng. Cần xác nhận CSV có dữ liệu CSI của RX1; `WTX1` không thay thế mẫu CSI. `timestamp` và `csi_seq` là thời gian và bộ đếm cục bộ của RX, có thể reset khi board khởi động lại.

### Quy trình triển khai một RX

1. Chuẩn bị hai board ESP32-S3, router Wi-Fi 2.4 GHz cố định kênh/băng thông 20 MHz và máy Ubuntu trong cùng LAN.
2. Cấu hình, build và nạp TX theo [README TX](firmware/wifi_csi_tx/README.md). Ghi lại **STA MAC của TX** từ log.
3. Cấu hình RX với `APP_RX_NODE_ID=1`, đúng STA MAC TX, Wi-Fi/kênh của router, `APP_SERVER_IP` là IPv4 thật của Ubuntu và `APP_SERVER_PORT=5005`. Build và nạp **một RX** theo các bước RX1 trong [README RX](firmware/wifi_csi_rx/README.md).
4. Chạy collector từ thư mục gốc `FallDetection/`, dùng tên mới cho mỗi phiên:

   ```bash
   python3 firmware/host/collector.py --bind 0.0.0.0 --port 5005 \
     --out captures/rx1_trial01 --countdown 5
   ```

5. Sau đếm ngược 5 giây, collector ghi trong 17 giây vào `captures/rx1_trial01.csv`. Kiểm tra có dòng `node_id=1`, số CSI, tốc độ nhận và log mất gói của RX. Ghi kèm nhãn hoạt động, vị trí TX/RX và cấu hình của từng phiên để phục vụ đánh giá mô hình.

`0.0.0.0` là địa chỉ lắng nghe trên Ubuntu; IP đích cấu hình trên RX phải là IPv4 thật của máy. README chi tiết của RX và collector vẫn mô tả cả RX1/RX2; khi triển khai theo tài liệu này, chỉ thực hiện phần TX và RX1.

## 4. Hướng phát triển mô hình AI cho một RX

Luồng dự kiến trên Ubuntu:

```text
CSI của RX1 → kiểm tra chất lượng → tiền xử lý → cửa sổ dữ liệu → CNN-BiLSTM → kết quả dự đoán
```

Đầu vào mỗi lần suy luận chỉ lấy CSI từ **RX1 (`node_id=1`)**, không cần ghép dữ liệu với RX2. Cần triển khai và xác nhận tiền xử lý, lựa chọn sóng mang, tần số lấy mẫu, độ dài cửa sổ, chuẩn hóa và ánh xạ nhãn phù hợp với checkpoint trước khi chạy suy luận. Thời lượng thu CSV 17 giây chưa xác định độ dài cửa sổ đầu vào của mô hình.

Đây là hướng phát triển, chưa phải chức năng đã có trong repo. Cần đánh giá bằng dữ liệu thu thực tế từ cấu hình một TX/một RX trước khi kết luận độ chính xác phát hiện té ngã.

## 5. Thử phần host trước khi có board

Cần Python 3.10+ và trình biên dịch C (`cc`) để chạy đầy đủ kiểm thử. Collector chỉ dùng thư viện chuẩn Python.

Từ thư mục gốc `FallDetection/`:

```bash
python3 --version
python3 -m unittest discover -s firmware/host/tests -v
python3 firmware/host/collector.py --help
```

Kiểm thử có dùng UDP loopback, nên môi trường phải cho phép mở socket. Bài kiểm thử phiên thu đầy đủ chạy khoảng 17 giây; nếu thiếu `cc`, bài đối chiếu encoder C sẽ bị bỏ qua.

Để thu dữ liệu từ board, xem [hướng dẫn firmware](firmware/README.md) và [hướng dẫn collector](firmware/host/README.md).

## 6. Cùng phát triển

Nhóm dùng quy trình **Issue → nhánh riêng → commit → PR → review → merge vào `main`**. Mỗi PR tập trung vào một thay đổi có thể kiểm tra được. Hướng dẫn từng lệnh, xử lý xung đột và lỗi thường gặp nằm trong [CONTRIBUTING.md](CONTRIBUTING.md).

Giữ mật khẩu Wi-Fi trong `sdkconfig` cục bộ; không commit token, khóa riêng, dữ liệu capture, build hoặc môi trường Python. Khi cần chia sẻ dataset/checkpoint, thống nhất nơi lưu và mô tả phiên bản trong tài liệu thay vì tự thêm tệp lớn vào repo.
