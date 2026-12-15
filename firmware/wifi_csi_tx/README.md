# ESP32-S3 TX — Bộ phát probe ESP-NOW

**Firmware phát tín hiệu phục vụ thu Wi-Fi CSI trong hệ thống FallDetection.**

TX kết nối router bằng Wi-Fi STA và phát probe ESP-NOW broadcast trực tiếp đến RX. Cấu hình triển khai hiện tại sử dụng **1 TX + 1 RX1 + Ubuntu**; TX đảm nhiệm phát probe, còn việc thu CSI và suy luận thuộc RX/máy tính.

## Mục lục

- [1. Vai trò và luồng hoạt động](#1-vai-trò-và-luồng-hoạt-động)
- [2. Yêu cầu và cấu trúc project](#2-yêu-cầu-và-cấu-trúc-project)
- [3. Cấu hình](#3-cấu-hình)
- [4. Build, nạp và theo dõi](#4-build-nạp-và-theo-dõi)
- [5. Giao thức probe](#5-giao-thức-probe)
- [6. Xác minh và xử lý sự cố](#6-xác-minh-và-xử-lý-sự-cố)

## 1. Vai trò và luồng hoạt động

```text
TX ── ESP-NOW broadcast / CSIP ──> RX1 ── CSI qua UDP ──> Ubuntu
```

TX và RX cùng kết nối AP 2.4 GHz để hoạt động trên cùng kênh. Probe truyền trực tiếp qua ESP-NOW; router chuyển tiếp lưu lượng UDP từ RX đến Ubuntu.

Firmware thực hiện:

1. Khởi tạo NVS, Event Group và semaphore kiểm soát gửi.
2. Khởi động Wi-Fi STA, đặt băng thông 20 MHz, tắt tiết kiệm điện và in STA MAC.
3. Khởi tạo ESP-NOW broadcast với PHY **HT20 / MCS0 / long GI**.
4. Phát khi đã nhận IP, kênh đúng cấu hình và gói trước đã có callback.
5. Tạm dừng khi mất kết nối, tự kết nối lại và tránh phát dồn để bù nhịp đã lỡ.

TX không cần IP/cổng Ubuntu trong cấu hình; các thông số đích UDP được thiết lập trên RX.

## 2. Yêu cầu và cấu trúc project

- Board **ESP32-S3**, cáp USB dữ liệu và nguồn ổn định.
- **ESP-IDF v6.0.2**, target **esp32s3**; mã TX kiểm tra cả phiên bản và target lúc biên dịch.
- Router/AP Wi-Fi 2.4 GHz cố định kênh, băng thông 20 MHz.

```text
wifi_csi_tx/
├── CMakeLists.txt
├── sdkconfig.defaults       # Cấu hình nền, hiện đặt chu kỳ TX 20 ms
└── main/
    ├── CMakeLists.txt
    ├── Kconfig.projbuild    # SSID, mật khẩu, kênh và chu kỳ phát
    ├── main.c              # Wi-Fi, ESP-NOW, callback và vòng lặp phát
    └── probe.h             # Mã hóa CSIP 16 byte
```

`sdkconfig` lưu cấu hình cục bộ, `build/` chứa kết quả ESP-IDF tự sinh. Không sửa `build/config/sdkconfig.h` và không đưa thông tin Wi-Fi riêng vào `sdkconfig.defaults`.

## 3. Cấu hình

### Chuẩn bị môi trường

Nạp môi trường ESP-IDF trong terminal dùng để build; thay đường dẫn nếu cài ở nơi khác:

```bash
. ~/.espressif/v6.0.2/esp-idf/export.sh
idf.py --version
```

Từ thư mục gốc `FallDetection/`:

```bash
cd firmware/wifi_csi_tx
```

Các lệnh ESP-IDF tiếp theo chạy trong `firmware/wifi_csi_tx/`. Với project mới, chọn target **trước khi nhập cấu hình riêng**:

```bash
idf.py set-target esp32s3
```

`set-target` tái tạo cấu hình; chỉ dùng khi khởi tạo hoặc cần đổi target. Nếu đã có `sdkconfig` đúng ESP32-S3, mở trực tiếp:

```bash
idf.py menuconfig
```

### Menu CSI probe transmitter

| Tùy chọn | Mặc định Kconfig | Thiết lập triển khai |
|---|---|---|
| `APP_WIFI_SSID` | Trống | SSID mạng 2.4 GHz, bắt buộc nhập |
| `APP_WIFI_PASSWORD` | Trống | Mật khẩu AP; để trống nếu mạng mở |
| `APP_WIFI_CHANNEL` | `6` | Kênh cố định của AP, phạm vi 1–13 |
| `APP_TX_INTERVAL_MS` | `10` ms | Chọn theo mục tiêu thu, phạm vi 10–60000 ms |

### Chu kỳ phát và cấu hình có hiệu lực

| Nguồn cấu hình | Giá trị TX hiện tại |
|---|---|
| `main/Kconfig.projbuild` | `APP_TX_INTERVAL_MS=10`, mục tiêu 100 probe/giây |
| `sdkconfig.defaults` | `CONFIG_APP_TX_INTERVAL_MS=20`, mục tiêu 50 probe/giây |
| `sdkconfig` cục bộ | Giá trị dùng cho bản build trên máy, kiểm tra bằng menuconfig và log |

Với cấu hình thu hướng tới 50 probe/giây, đặt **20 ms** trong menuconfig rồi build/nạp lại. Thay `sdkconfig.defaults` không tự cập nhật `sdkconfig` đã có. Chu kỳ phát là mục tiêu lập lịch, không bảo đảm tốc độ CSI tại RX.

SSID phải khác rỗng và tối đa 32 byte; mật khẩu tối đa 64 byte theo kiểm tra của firmware. Lưu cấu hình trước khi thoát menuconfig.

## 4. Build, nạp và theo dõi

Trong project TX:

```bash
idf.py build
idf.py -p /dev/ttyACM0 flash monitor
```

Thay `/dev/ttyACM0` bằng cổng thực tế. Thoát monitor bằng **Ctrl+]**. Khi đổi mã nguồn, Wi-Fi, kênh hoặc chu kỳ phát, build và nạp lại firmware.

Sau khi khởi động, tìm dòng:

```text
IMPORTANT TX STA MAC = <STA MAC thực của board TX>
```

Ghi lại MAC này để cấu hình **`APP_TX_MAC` trên RX**. Dòng `Router channel=...`, `TX interval=... ms` cho biết kênh và chu kỳ của bản firmware đang chạy.

## 5. Giao thức probe

Probe `CSIP` dài **16 byte**, mã hóa trong [`main/probe.h`](main/probe.h). Các trường nhiều byte dùng **little endian** và không phụ thuộc padding của struct C.

| Offset | Kích thước | Nội dung |
|---|---|---|
| `0` | 4 byte | Magic `CSIP` |
| `4` | 4 byte | `tx_seq`, uint32 |
| `8` | 8 byte | `tx_local_us`, uint64, microsecond |

Sequence tăng cho mỗi lần gọi gửi, kể cả khi API trả lỗi; reset khi TX khởi động lại. Timestamp là thời gian cục bộ TX, chưa đồng bộ với RX hoặc Ubuntu.

RX có thể chuyển probe thành sự kiện UDP `WTX1`. Sự kiện này phục vụ quan sát luồng probe, không chứa CSI hoặc nhãn té ngã; callback probe và callback CSI không được bảo đảm ghép 1:1.

## 6. Xác minh và xử lý sự cố

### Đọc thống kê TX

Firmware in thống kê tích lũy khoảng mỗi 10 giây:

| Trường | Ý nghĩa |
|---|---|
| `submitted` | Số yêu cầu gửi được API chấp nhận |
| `errors` | Số lần API gửi trả lỗi ngay lập tức |
| `mac_fail` | Số callback báo gửi thất bại |
| `skipped` | Số nhịp bỏ qua do chưa sẵn sàng, sai kênh hoặc gói trước chưa xong |

`submitted` tăng hoặc callback broadcast báo thành công chưa chứng minh RX nhận được CSI. Cần kiểm tra WCS2 và dữ liệu I/Q tại RX/Ubuntu.

### Quy trình kiểm tra

1. Xác nhận TX kết nối AP đúng kênh và log đúng chu kỳ đã chọn.
2. Ghi STA MAC vào cấu hình RX1, sau đó build/nạp RX.
3. Chạy [collector](../host/README.md), xác nhận CSV có CSI với `node_id=1`.
4. Kiểm tra tạm dừng/kết nối lại khi AP mất rồi phục hồi; đo lại tốc độ CSI thực nhận.

| Biểu hiện | Hướng kiểm tra |
|---|---|
| Build báo sai phiên bản/target | Nạp đúng ESP-IDF v6.0.2 và chọn ESP32-S3 |
| `Invalid Wi-Fi configuration` | Nhập SSID hợp lệ và kiểm tra độ dài thông tin Wi-Fi |
| `probes paused` do sai kênh | Cố định kênh AP khớp `APP_WIFI_CHANNEL` |
| Wi-Fi ngắt liên tục | Kiểm tra AP 2.4 GHz, thông tin đăng nhập, nguồn và tín hiệu |
| `errors` hoặc `mac_fail` tăng | Đọc lỗi ESP-NOW và kiểm tra điều kiện radio |
| `skipped` tăng liên tục | Kiểm tra kết nối, kênh và callback gửi; nếu callback không về, semaphore chưa được trả |
| TX gửi nhưng host không có CSI | Kiểm tra MAC/profile CSI trên RX và đích UDP; xử lý tiếp theo [README RX](../wifi_csi_rx/README.md) |

Giữ mật khẩu trong cấu hình cục bộ. ESP-NOW broadcast hiện không mã hóa; triển khai trong môi trường thử nghiệm tin cậy. Kết quả build cần được báo cáo riêng với kiểm chứng radio trên thiết bị.

**Tài liệu liên quan:** [README chính](../../README.md) · [Firmware RX](../wifi_csi_rx/README.md) · [CSI Host](../host/README.md).
