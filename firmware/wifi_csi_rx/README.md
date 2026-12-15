# ESP32-S3 RX — Bộ thu Wi-Fi CSI và truyền UDP

**Firmware nhận CSI từ TX, giữ dữ liệu I/Q thô và chuyển về Ubuntu để xử lý.**

Cấu hình triển khai của FallDetection sử dụng **1 TX + 1 RX1 + Ubuntu**. RX duy nhất có `APP_RX_NODE_ID=1`. Mã nguồn vẫn hỗ trợ ID 2 để mở rộng, nhưng không cần nạp hoặc bật RX2 cho cấu hình hiện tại.

## Mục lục

- [1. Kiến trúc và luồng xử lý](#1-kiến-trúc-và-luồng-xử-lý)
- [2. Yêu cầu triển khai](#2-yêu-cầu-triển-khai)
- [3. Cấu hình RX1](#3-cấu-hình-rx1)
- [4. Build, nạp và khởi động](#4-build-nạp-và-khởi-động)
- [5. Profile CSI và giao thức UDP](#5-profile-csi-và-giao-thức-udp)
- [6. Xác minh dữ liệu](#6-xác-minh-dữ-liệu)
- [7. Xử lý sự cố và mở rộng](#7-xử-lý-sự-cố-và-mở-rộng)

## 1. Kiến trúc và luồng xử lý

```text
TX ── ESP-NOW broadcast ──> RX1
                            │
              ┌─────────────┴──────────────┐
              ▼                            ▼
        CSI callback                ESP-NOW callback
        WCS2: I/Q thô               WTX1: sự kiện probe
              │                            │
              └─────────────┬──────────────┘
                            ▼
                     FreeRTOS Queue
                            ▼
                       udp_worker
                            │ UDP qua router
                            ▼
                          Ubuntu
```

| Thành phần mã nguồn | Vai trò |
|---|---|
| `wifi_sta_start()` | Kết nối AP, cấu hình Wi-Fi STA và băng thông 20 MHz |
| `wifi_event()` | Quản lý trạng thái mạng, kiểm tra kênh và kết nối lại |
| `wifi_csi_cb()` | Lọc MAC TX/profile CSI, áp dụng throttle và đưa WCS2 vào queue |
| `esp_now_recv_cb()` | Giải mã CSIP từ TX và đưa sự kiện WTX1 vào queue |
| `udp_worker()` | Gửi các bản ghi trong queue đến máy tính, ghi thống kê |
| `main/protocol.h` | Mã hóa WCS2/WTX1 và giải mã CSIP |

Callback CSI chỉ sao chép/đưa dữ liệu vào queue, không gọi UDP trực tiếp. WCS2 và WTX1 dùng chung queue nhưng được tạo từ hai callback độc lập; không bảo đảm đầy đủ, đúng thứ tự ghép cặp hoặc có tỷ lệ 1:1.

## 2. Yêu cầu triển khai

- Board ESP32-S3 với cáp USB dữ liệu và nguồn ổn định.
- **ESP-IDF v6.0.2**, target **esp32s3**.
- TX đã nạp firmware; có **STA MAC thật của TX** từ serial log.
- TX, RX và router/AP cùng kênh Wi-Fi 2.4 GHz, băng thông 20 MHz.
- IPv4 Ubuntu truy cập được từ RX qua LAN, cổng UDP mặc định **5005**.

RX kiểm tra target ESP32-S3 và yêu cầu `CONFIG_ESP_WIFI_CSI_ENABLED=y` lúc biên dịch; tùy chọn CSI đã được đặt trong `sdkconfig.defaults`. Khác với TX, mã RX không có kiểm tra bắt buộc đúng số phiên bản ESP-IDF lúc biên dịch; sử dụng v6.0.2 theo môi trường của dự án.

```text
wifi_csi_rx/
├── CMakeLists.txt
├── sdkconfig.defaults       # Bật CSI, đặt throttle và queue
└── main/
    ├── CMakeLists.txt
    ├── Kconfig.projbuild    # Node, Wi-Fi, MAC TX và đích UDP
    ├── main.c              # Callback, kết nối mạng và task gửi
    └── protocol.h          # Định dạng gói trên đường truyền
```

## 3. Cấu hình RX1

### Chuẩn bị môi trường

Nạp ESP-IDF trong terminal dùng để build, thay đường dẫn theo nơi cài:

```bash
. ~/.espressif/v6.0.2/esp-idf/export.sh
idf.py --version
```

Từ thư mục gốc `FallDetection/`:

```bash
cd firmware/wifi_csi_rx
```

Các lệnh ESP-IDF tiếp theo chạy trong `firmware/wifi_csi_rx/`. Chỉ khi khởi tạo project, chọn target trước khi nhập cấu hình riêng:

```bash
idf.py set-target esp32s3
```

Nếu đã có `sdkconfig` đúng target, mở trực tiếp:

```bash
idf.py menuconfig
```

`set-target` tái tạo cấu hình; không cần chạy lại mỗi lần build hoặc đổi node ID.

### Menu CSI receiver

| Tùy chọn | Mặc định Kconfig | Thiết lập cho RX1 |
|---|---|---|
| `APP_RX_NODE_ID` | `1` | **`1`**, RX duy nhất trong cấu hình hiện tại |
| `APP_WIFI_SSID` | Trống | SSID AP 2.4 GHz |
| `APP_WIFI_PASSWORD` | Trống | Mật khẩu Wi-Fi; để trống nếu AP mở |
| `APP_WIFI_CHANNEL` | `6` | Cùng kênh với AP và TX, phạm vi 1–13 |
| `APP_SERVER_IP` | `192.168.1.100` | Thay bằng IPv4 thật của Ubuntu |
| `APP_SERVER_PORT` | `5005` | Trùng cổng chương trình nhận trên host |
| `APP_TX_MAC` | `00:00:00:00:00:00` | Thay bằng STA MAC thật lấy từ TX |
| `APP_MIN_CSI_INTERVAL_MS` | `0` | Chọn theo phiên đo; xem bảng throttle bên dưới |
| `APP_QUEUE_DEPTH` | `128` | Queue chung cho CSI và sự kiện probe, phạm vi 4–256 |

Firmware từ chối cấu hình có SSID rỗng, MAC TX toàn số 0/multicast hoặc IPv4 đích không phù hợp. Không đặt `APP_SERVER_IP=0.0.0.0` hay loopback `127.x.x.x`; dùng IP LAN thật của Ubuntu. Kiểm tra địa chỉ máy tính bằng `ip -4 addr`.

### Throttle và cấu hình có hiệu lực

| Nguồn/giá trị | Cách hiểu |
|---|---|
| Kconfig: `APP_MIN_CSI_INTERVAL_MS=0` | Không giới hạn khoảng cách mẫu tại RX |
| `sdkconfig.defaults`: `CONFIG_APP_MIN_CSI_INTERVAL_MS=20` | Bỏ CSI đến cách mẫu đã chấp nhận trước đó dưới 20 ms |
| `sdkconfig` cục bộ | Cấu hình dùng cho bản build; cần kiểm tra qua menuconfig |

Giá trị 20 ms có thể làm mất mẫu khi gói đến gần nhau, kể cả khi TX phát mục tiêu 20 ms/probe. Đặt 0 nếu cần thu không throttle, hoặc giữ giới hạn đã chọn và ghi rõ trong thông tin dataset. Cả hai giá trị đều không bảo đảm tốc độ CSI thực nhận.

Thay `sdkconfig.defaults` không tự cập nhật `sdkconfig` đã có. Giữ thông tin Wi-Fi riêng trong `sdkconfig`, không sửa `build/config/sdkconfig.h` tự sinh.

## 4. Build, nạp và khởi động

Trong project RX, sau khi lưu cấu hình node ID 1:

```bash
idf.py build
idf.py -p /dev/ttyACM1 flash monitor
```

Thay cổng serial bằng thiết bị thực tế. Thoát monitor bằng **Ctrl+]**.

Kiểm tra các thông tin sau trên log; thứ tự xuất hiện có thể khác do khởi tạo bất đồng bộ:

```text
RX1 filter TX=<MAC TX> -> <IPv4 Ubuntu>:5005
Got IP: <IPv4 RX>
Wi-Fi ready on channel <kênh đã cấu hình>
```

Dòng `RX1 filter TX=...` xác nhận thông số khởi tạo. Chỉ khi có IP và kênh phù hợp, firmware mới bật trạng thái sẵn sàng để thu/gửi dữ liệu. Khi mất kết nối hoặc mất IP, trạng thái sẵn sàng bị xóa; firmware tự kết nối lại khi Wi-Fi ngắt.

`main_task: Returned from app_main()` có thể xuất hiện sau khởi tạo bình thường; các callback và `udp_worker` tiếp tục chạy. Nếu dòng này đi kèm `Invalid RX configuration`, cần sửa cấu hình vì quá trình khởi tạo đã dừng sớm.

## 5. Profile CSI và giao thức UDP

### Điều kiện nhận CSI

RX chỉ đưa CSI vào queue khi đúng MAC nguồn TX, đúng kênh và mạng đã sẵn sàng. Callback kiểm tra thêm:

| Thuộc tính | Giá trị yêu cầu |
|---|---|
| Độ dài I/Q | **128 byte**, buffer khác rỗng |
| `sig_mode` | `1` |
| `cwb` | `0` — băng thông 20 MHz |
| `mcs` | `0` |
| `stbc` | `0` |
| `secondary_channel` | `0` |
| `sgi` | `0` — long GI |
| `rx_state` | `0` |

Cấu hình CSI bật **HT-LTF**, tắt LLTF, STBC HT-LTF2, LTF merge và channel filter; dùng scale tự động, `shift=0`. Firmware cũng bật promiscuous với bộ lọc management frames. Hiệu quả thu thực tế cần được xác minh trên thiết bị.

`CSI_MAX_BYTES=512` là giới hạn buffer/encoder chung, **không phải dải độ dài mà callback hiện chấp nhận**. Đầu ra WCS2 của firmware này vẫn là 128 byte I/Q thô, tương ứng 64 cặp `[Q,I]`.

### Bản ghi UDP

Các số nguyên nhiều byte được mã hóa **little endian**, không gửi trực tiếp struct C.

| Gói | Kích thước hiện tại | Nội dung |
|---|---|---|
| `WCS2` | **168 byte** = 40 header + 128 I/Q | CSI, metadata RX và profile PHY |
| `WTX1` | **34 byte** | Sự kiện RX nhận probe CSIP, sequence và timestamp TX/RX |

Header WCS2 chứa node ID, kênh, RSSI, noise, cờ invalid đầu, profile 1, chiều dài I/Q, sequence CSI, thời gian cục bộ RX, MAC TX, metadata PHY và timestamp driver. Chi tiết offset nằm trong [`main/protocol.h`](main/protocol.h).

Cờ `first_word_invalid` được giữ ở bit 0; mẫu mang cờ vẫn được gửi với buffer nguyên vẹn. Tầng host/model phải quyết định cách xử lý các byte đầu không hợp lệ. Collector CSV sáu cột không lưu cờ này theo từng dòng; receiver trong RAM có giữ cờ.

Profile 1 và log có cụm `52 data carriers` không có nghĩa firmware đã chọn 52 sóng mang: RX gửi nguyên 64 cặp thô. Luồng v20 hiện thực hiện lựa chọn 47 sóng mang trong tiền xử lý trên máy tính.

Firmware hiện phát WCS2 và WTX1. WCS1 là định dạng cũ được parser collector hỗ trợ, không phải đầu ra của callback RX hiện tại. Timestamp/sequence của TX và RX là cục bộ; không ghép WCS2 với WTX1 chỉ bằng sequence.

## 6. Xác minh dữ liệu

### Thu một phiên

Bật TX và RX1. Trên Ubuntu, từ thư mục gốc `FallDetection/`:

```bash
python3 firmware/host/collector.py \
  --bind 0.0.0.0 --port 5005 \
  --out captures/rx1_validation01 --countdown 5
```

Sau phiên thu, kiểm tra:

1. CSV có bản ghi CSI với `node_id=1`, MAC nguồn đúng TX và `len=128`.
2. Số mẫu, tốc độ thực nhận và dữ liệu I/Q phù hợp với phiên đo; RX2 bằng 0 là bình thường.
3. Thống kê gói lỗi/cờ invalid trên host và các bộ đếm RX.
4. Ghi kèm nhãn hoạt động, bố trí TX/RX, kênh, nhịp TX và throttle RX.

Chỉ có WTX1 hoặc `sent` tăng chưa đủ chứng minh thu được CSI. Để chạy AI, API và Flutter sau bước kiểm tra dữ liệu, xem [README chính](../../README.md). Dừng collector trước khi chuyển sang receiver hoặc LIVE v20 trên cùng UDP 5005.

### Đọc thống kê RX

`udp_worker` in thống kê tích lũy khoảng mỗi 5 giây:

| Trường | Ý nghĩa |
|---|---|
| `sent` | Tổng bản ghi gửi UDP thành công tại API, gồm cả CSI và WTX1 |
| `q_drop` | Bản ghi không vào được queue vì queue đầy |
| `send_fail` | Lỗi tạo/cấu hình socket hoặc gửi UDP |
| `invalid_csi` | CSI đúng nguồn/kênh nhưng không đạt kiểm tra buffer/profile |
| `malformed_tx` | Probe từ TX không giải mã được thành CSIP hợp lệ |
| `offline_drop` | Bản ghi đã lấy khỏi queue bị bỏ vì mạng không sẵn sàng |

Các bộ đếm trên không đo toàn bộ mất gói radio. CSI bị throttle bỏ trước khi tăng sequence; thành công tại `sendto()` cũng không bảo đảm Ubuntu đã nhận datagram.

## 7. Xử lý sự cố và mở rộng

| Biểu hiện | Hướng kiểm tra |
|---|---|
| `Invalid RX configuration` | Kiểm tra SSID, độ dài mật khẩu, STA MAC TX và IPv4 đích |
| Không có IP hoặc liên tục `Disconnected` | Kiểm tra AP 2.4 GHz, thông tin đăng nhập, nguồn, tín hiệu và mã reason trong log |
| `capture disabled` do sai kênh | Cố định kênh AP và đồng nhất `APP_WIFI_CHANNEL` trên TX/RX |
| Có WTX1 nhưng không có WCS2 | Kiểm tra callback CSI, MAC nguồn và profile HT20/MCS0/long GI |
| `sent` tăng nhưng host không nhận | Kiểm tra IP/cổng đích, firewall, LAN và Client Isolation |
| CSI ít hoặc `q_drop` tăng | Kiểm tra throttle, nhịp TX, tải queue, lỗi UDP và nhiễu kênh |
| Log nhắc 52 sóng mang | Đây là mô tả profile; dữ liệu truyền vẫn là 128 byte I/Q thô |
| Host thấy ID 2 ngoài dự kiến | Chọn lại ID 1, build/nạp RX hoặc kiểm tra nguồn gửi khác |

### Khi mở rộng thêm RX2

Chỉ thực hiện khi cần thử nghiệm nhiều RX: dùng cùng project, đổi `APP_RX_NODE_ID=2`, build lại rồi nạp board thứ hai. Khi quay lại RX1, đổi ID về 1 và build lại trước khi flash vì `build/` chứa binary của lần build gần nhất.

Timestamp và sequence của các RX chưa được đồng bộ. Không giả định hai RX có mẫu tương ứng hoặc pipeline AI tự hợp nhất dữ liệu; luồng v20 trong hướng dẫn hiện chọn một node.

Giữ mật khẩu Wi-Fi trong cấu hình cục bộ. ESP-NOW broadcast và UDP hiện không mã hóa; sử dụng trên LAN tin cậy. Build thành công và kiểm thử host cần được báo cáo riêng với kết quả đo trên phần cứng.

**Tài liệu liên quan:** [README chính](../../README.md) · [Firmware TX](../wifi_csi_tx/README.md) · [CSI Host](../host/README.md).
