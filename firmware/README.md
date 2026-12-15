# Firmware thu thập Wi-Fi CSI trên ESP32-S3 — 1 TX + 1 RX

Thư mục `firmware/` chứa firmware bộ phát ESP-NOW (TX), bộ thu CSI (RX) và các công cụ nhận dữ liệu trên Ubuntu. Cấu hình triển khai là **1 TX + 1 RX + máy Ubuntu**. RX dùng `APP_RX_NODE_ID=1`, được gọi là **RX1** trong log và CSV. Dữ liệu CSI có thể được ghi thành CSV theo phiên hoặc nhận liên tục trong RAM để phục vụ xử lý của dự án FallDetection.

Quy trình triển khai: **cấu hình router → nạp TX, lấy STA MAC → nạp một RX với ID 1 → chạy collector → kiểm tra CSI của RX1**.

## 1. Kiến trúc và luồng dữ liệu

```text
ESP32-S3 TX ── ESP-NOW broadcast ──> ESP32-S3 RX1
                                         |
                                        UDP
                                         v
                                 Router/AP 2.4 GHz
                                         |
                                         v
                                 Ubuntu collector
                                         |
                                         v
                                    CSV 17 giây
```

TX và RX đều kết nối Wi-Fi STA với router/AP trên cùng kênh 2.4 GHz. Probe ESP-NOW truyền trực tiếp từ TX đến RX; router chuyển tiếp UDP từ RX đến Ubuntu. Ubuntu phải truy cập được từ RX qua LAN.

| Thành phần | Hoạt động |
|---|---|
| TX | Phát probe `CSIP` 16 byte bằng ESP-NOW broadcast, dùng HT20/MCS0/long GI |
| RX1 | Lọc STA MAC của TX, nhận CSI HT-LTF và sự kiện probe, đưa vào queue rồi gửi UDP |
| Ubuntu collector | Đọc `WCS2`/`WCS1`, bỏ qua `WTX1`, ghi CSI của RX1 vào CSV trong cửa sổ 17 giây |

Firmware và collector vẫn hỗ trợ node ID `1` và `2`. Với cấu hình này, chỉ dùng **một RX có ID 1**; collector vẫn hiển thị cả RX1/RX2 và **RX2 bằng 0 là bình thường**. Không cần RX2 để hoàn tất phiên thu.

Firmware trên ESP32-S3 đảm nhiệm phát/thu và truyền dữ liệu; AI chạy trên máy tính. `host/collector.py` ghi CSV theo phiên 17 giây, còn `host/realtime.py` nhận WCS2 liên tục trong RAM và hỗ trợ adapter model tùy chọn. Luồng LIVE v20, API và ứng dụng Flutter nằm trong `model/` và `app/`; xem [README chính](../README.md). Collector không tự chạy model, chọn sóng mang hoặc xuất MAT.

## 2. Cấu trúc thư mục

```text
firmware/
├── README.md
├── AGENTS.md                       # Hướng dẫn làm việc với mã nguồn
├── wifi_csi_tx/                     # Project ESP-IDF độc lập cho TX
│   ├── CMakeLists.txt
│   ├── sdkconfig.defaults          # Cấu hình nền dùng chung
│   └── main/
│       ├── CMakeLists.txt
│       ├── Kconfig.projbuild        # Wi-Fi, kênh và chu kỳ phát
│       ├── main.c                  # Kết nối Wi-Fi và vòng lặp ESP-NOW
│       └── probe.h                 # Mã hóa CSIP
├── wifi_csi_rx/                     # Project ESP-IDF cho RX; triển khai node ID 1
│   ├── CMakeLists.txt
│   ├── sdkconfig.defaults          # Bật CSI, cấu hình queue và throttle
│   └── main/
│       ├── CMakeLists.txt
│       ├── Kconfig.projbuild        # Node ID, MAC TX và đích UDP
│       ├── main.c                  # Callback CSI/ESP-NOW và task gửi UDP
│       └── protocol.h              # Mã hóa WCS2/WTX1, giải mã CSIP
└── host/
    ├── README.md
    ├── collector.py                # Thu một phiên CSV 17 giây
    ├── realtime.py                 # Nhận liên tục trong RAM, adapter tùy chọn
    ├── REALTIME.md                 # Hợp đồng adapter model
    └── tests/
        ├── test_collector.py       # Giao thức và phiên thu
        └── test_realtime.py        # Buffer, adapter và worker
```

Mỗi project TX/RX có `sdkconfig` cục bộ và thư mục `build/` riêng do ESP-IDF tạo. CSV mặc định được ghi dưới `captures/` theo thư mục chạy collector; cấu hình cục bộ, build và capture được bỏ qua trong Git. Thư mục `firmware/.vscode/` là cấu hình editor cục bộ và được loại khỏi Git bằng `firmware/.gitignore`.

Tài liệu chi tiết: [TX](wifi_csi_tx/README.md) · [RX](wifi_csi_rx/README.md) · [CSI Host](host/README.md) · [Receiver và adapter](host/REALTIME.md) · [README dự án](../README.md).

## 3. Chuẩn bị

- **Hai board ESP32-S3**: một TX và một RX1.
- Cáp USB có dữ liệu và nguồn ổn định cho các board.
- Router/AP Wi-Fi 2.4 GHz, cố định kênh và băng thông 20 MHz. Kênh mặc định trong cấu hình TX/RX là `6`.
- Ubuntu có IPv4 mà RX truy cập được qua LAN. Kiểm tra bằng `ip -4 addr`; dùng IP này làm đích UDP trên RX.
- ESP-IDF **v6.0.2**, target **esp32s3**, để build TX/RX.
- Python **3.10+** để chạy collector; chỉ dùng thư viện chuẩn. Kiểm thử encoder C cần thêm trình biên dịch `cc`.

Nạp môi trường ESP-IDF trong terminal dùng để build, thay đường dẫn theo nơi cài:

```bash
. ~/.espressif/v6.0.2/esp-idf/export.sh
idf.py --version
```

TX có kiểm tra đúng ESP-IDF v6.0.2 và target ESP32-S3 lúc biên dịch. RX kiểm tra target và yêu cầu `CONFIG_ESP_WIFI_CSI_ENABLED=y`, đã đặt trong `sdkconfig.defaults`.

### Chọn chu kỳ phát trước khi thu

| Thông số | Giá trị chọn cho phiên thu | Ý nghĩa |
|---|---|---|
| TX `APP_TX_INTERVAL_MS` | `20` ms trong `sdkconfig.defaults`; Kconfig là `10` ms | 20 ms hướng tới 50 probe/s |
| RX `APP_MIN_CSI_INTERVAL_MS` | `20` ms trong `sdkconfig.defaults`; Kconfig là `0` ms | Giá trị dương bỏ CSI cách mẫu trước dưới khoảng thời gian này; chọn 0 nếu cần thu không throttle |
| Collector `TARGET_RATE` | `50` CSI/s | Mục tiêu cho RX1 được in khi kết thúc phiên |
| Collector `CAPTURE_SECONDS` | `17` giây | Thời lượng ghi, không tính đếm ngược |

Nếu thu theo mục tiêu **50 probe/s**, đặt `APP_TX_INTERVAL_MS=20` trong `menuconfig`, build và nạp lại TX. Mặc định Kconfig là TX `10` ms và RX `0` ms, còn `sdkconfig.defaults` và `sdkconfig` cục bộ có thể đặt giá trị khác. Kiểm tra cấu hình thực tế trên cả TX/RX; đối chiếu thêm log `TX interval=... ms` khi chạy. Thay đổi `sdkconfig.defaults` không tự cập nhật `sdkconfig` đã có.

Nhịp phát probe không bảo đảm nhịp nhận CSI. Giới hạn 20 ms tại RX có thể bỏ mẫu khi các gói đến quá gần nhau. Collector không giảm mẫu, nội suy hoặc kéo dài phiên để đạt đủ số mẫu. Với 50 CSI/s thực nhận, một phiên 17 giây có khoảng 850 dòng từ RX1.

## 4. Cấu hình, build và nạp TX

Từ thư mục gốc `FallDetection/`:

```bash
cd firmware/wifi_csi_tx
# Chỉ chạy khi khởi tạo project, trước khi nhập cấu hình cục bộ:
idf.py set-target esp32s3
idf.py menuconfig
```

Nếu đã có `sdkconfig` đúng target, mở thẳng `idf.py menuconfig`. `set-target` tái tạo cấu hình, không cần chạy lại mỗi lần build.

Trong menu **CSI probe transmitter**, đặt:

| Tùy chọn | Cách cấu hình |
|---|---|
| `APP_WIFI_SSID` | SSID router 2.4 GHz, bắt buộc nhập |
| `APP_WIFI_PASSWORD` | Mật khẩu Wi-Fi; để trống nếu AP mở |
| `APP_WIFI_CHANNEL` | Kênh cố định của router, mặc định `6` |
| `APP_TX_INTERVAL_MS` | `20` ms cho mục tiêu 50 probe/s; mặc định Kconfig là `10` ms |

Lưu rồi build và nạp, thay cổng theo board thực tế:

```bash
idf.py build
idf.py -p /dev/ttyACM0 flash monitor
```

Ghi lại **STA MAC của TX** từ dòng log:

```text
IMPORTANT TX STA MAC = <MAC thực của TX>
```

TX chỉ phát khi đã nhận IP, kênh router đúng cấu hình và gói gửi trước đã có callback. Khi Wi-Fi ngắt, TX tạm dừng phát và tự kết nối lại. Log mỗi 10 giây có `submitted`, `errors`, `mac_fail`, `skipped`; `submitted` tăng chỉ cho biết API đã chấp nhận yêu cầu gửi.

Thoát monitor bằng **Ctrl+]** trước khi chuyển sang nạp board khác.

## 5. Cấu hình, build và nạp một RX (RX1)

Từ thư mục gốc `FallDetection/`, vào project RX:

```bash
cd firmware/wifi_csi_rx
# Chỉ chạy lần đầu nếu chưa có sdkconfig đúng target:
idf.py set-target esp32s3
idf.py menuconfig
```

Trong menu **CSI receiver**, đặt:

| Tùy chọn | Giá trị cần dùng |
|---|---|
| `APP_RX_NODE_ID` | **`1`**, dùng cho RX duy nhất của hệ thống |
| `APP_WIFI_SSID`, `APP_WIFI_PASSWORD` | Thông tin router đang dùng |
| `APP_WIFI_CHANNEL` | Cùng kênh router/TX |
| `APP_TX_MAC` | STA MAC thật lấy từ log TX; mặc định toàn số 0 sẽ bị từ chối |
| `APP_SERVER_IP` | IPv4 thật của Ubuntu; thay giá trị mẫu `192.168.1.100` |
| `APP_SERVER_PORT` | `5005`, trùng cổng collector |
| `APP_MIN_CSI_INTERVAL_MS` | `0` để thu không giới hạn nhịp; nếu dùng `20` ms, ghi rõ trong thông tin phiên thu |
| `APP_QUEUE_DEPTH` | Mặc định `128`, dùng chung cho CSI và sự kiện probe |

Với node ID **1**, lưu cấu hình rồi nạp RX1:

```bash
idf.py build
idf.py -p /dev/ttyACM1 flash monitor
```

Chỉ nạp **một board RX** với node ID **1**. Nếu `build/` còn binary từ lần cấu hình ID 2 trước đó, chọn lại ID 1 rồi build trước khi flash. Không cần chạy lại `set-target` khi chỉnh cấu hình.

Trên RX, kiểm tra log `RX1 filter TX=...`, sau đó xác nhận `Got IP: ...` và `Wi-Fi ready on channel ...`. Nếu router sai kênh cấu hình, RX vô hiệu hóa thu. Callback chỉ đưa gói vào queue; task `udp_worker` thực hiện gửi UDP và báo thống kê mỗi 5 giây. Thoát monitor bằng **Ctrl+]**.

## 6. Thu một phiên CSV trên Ubuntu

Mở terminal khác từ thư mục gốc `FallDetection/`:

```bash
python3 firmware/host/collector.py --bind 0.0.0.0 --port 5005 \
  --out captures/rx1_trial01 --countdown 5
```

Collector mở UDP, đếm ngược 5 giây, loại dữ liệu tồn trước phiên rồi ghi 17 giây vào `captures/rx1_trial01.csv` tính từ thư mục gốc repo. `0.0.0.0` là địa chỉ lắng nghe trên Ubuntu; RX phải gửi tới IPv4 thật của máy này.

- Bỏ `--countdown` để nhập số giây tương tác; dùng `--countdown 0` để bắt đầu ngay.
- Bỏ `--out` để tạo tên `captures/trial_YYYYMMDD_HHMMSS.csv`.
- File đã tồn tại bị từ chối; mỗi trial dùng một tên mới.
- Trong lúc ghi, chương trình báo số CSI riêng RX1/RX2 và flush file khoảng mỗi giây. Kiểm tra số CSI của RX1; RX2 phải bằng 0. Collector không có tùy chọn lọc riêng RX1, nên chỉ bật RX duy nhất này khi thu.
- **Ctrl+C** trong lúc ghi giữ phần CSV đã thu; nhấn khi nhập/đếm ngược sẽ hủy trước khi tạo file.
- Không nhận CSI vẫn kết thúc đúng hạn và tạo CSV chỉ có header. Hoàn tất phiên không đồng nghĩa thu được dữ liệu sử dụng được.

### Giao thức và điều kiện nhận CSI

Các số nguyên nhiều byte trên đường truyền được mã hóa **little endian**.

| Gói | Nội dung | Xử lý tại collector |
|---|---|---|
| `CSIP` | Probe ESP-NOW 16 byte: magic, sequence TX, thời gian cục bộ TX | RX giải mã để tạo `WTX1` |
| `WCS2` | Header 40 byte + 128 byte I/Q; profile 1, HT20/MCS0/long GI | Kiểm tra cấu trúc/metadata rồi ghi CSI vào CSV |
| `WCS1` | Giao thức CSI cũ: header 32 byte + I/Q | Vẫn được parser hỗ trợ để tương thích dữ liệu cũ |
| `WTX1` | Sự kiện RX nhận probe, 34 byte | Đếm số sự kiện đã bỏ qua, không ghi vào CSV |

RX hiện chỉ chấp nhận CSI từ đúng MAC TX và kênh đã cấu hình, có 128 byte I/Q, `sig_mode=1`, `cwb=0`, `mcs=0`, `stbc=0`, `secondary_channel=0`, `sgi=0`, `rx_state=0`. Cấu hình CSI chỉ bật HT-LTF. Giới hạn buffer chung 512 byte trong `protocol.h` không có nghĩa callback chấp nhận mọi độ dài đến 512 byte.

### Định dạng CSV

```text
timestamp,csi_seq,node_id,mac,len,buf
```

| Cột | Ý nghĩa |
|---|---|
| `timestamp` | `rx_local_us`: thời gian cục bộ của RX, microsecond |
| `csi_seq` | Bộ đếm CSI uint32 của RX1; reset khi khởi động lại và có thể quay vòng |
| `node_id` | `1` trong cấu hình một RX; parser vẫn hỗ trợ ID `2` |
| `mac` | MAC nguồn TX |
| `len` | Số byte I/Q, không gồm header; WCS2 hiện là `128` |
| `buf` | Mảng JSON số nguyên có dấu `[-128,127]`, thứ tự `[Q0,I0,Q1,I1,...]` |

`128` byte tương ứng 64 cặp Q/I thô. Collector chưa chuyển sang biên độ, chọn sóng mang hoặc chuẩn hóa. CSV sáu cột không giữ RSSI, noise, metadata PHY hay timestamp driver có trong WCS2.

CSI có cờ `first_word_invalid` vẫn được giữ nguyên buffer và tính vào số dòng đã ghi; terminal báo tổng số mẫu có cờ nhưng CSV không lưu cờ theo từng dòng. Vì vậy, bản ghi qua kiểm tra cấu trúc chưa bảo đảm mọi giá trị CSI đều dùng được cho mô hình.

`timestamp` là thời gian cục bộ của RX1, không phải UTC. Sequence CSI không phải sequence probe TX; `WCS2` và `WTX1` không được bảo đảm có quan hệ 1:1. Cấu hình một RX chỉ dùng dữ liệu RX1, không cần ghép mẫu giữa các RX.

## 7. Kiểm tra sau khi triển khai

Bật **TX + RX1**, kiểm tra Wi-Fi, MAC TX và đích UDP rồi thu một trial mới.

- Xác nhận CSV có dòng CSI với **`node_id=1`**; RX2 bằng 0 trên terminal là đúng với cấu hình này. Nếu xuất hiện ID 2, kiểm tra cấu hình RX hoặc board khác đang gửi vào cùng cổng.
- Đọc số CSI và tốc độ trung bình của RX1, đối chiếu chu kỳ TX và giới hạn nhịp RX đã chọn.
- Xem số gói lỗi, `WTX1` bị bỏ qua và CSI có cờ invalid đầu trên terminal collector.
- Xem log RX: `q_drop` là số gói không vào được queue; `send_fail` là lỗi socket/gửi; `invalid_csi` là CSI không đạt điều kiện; `malformed_tx` là probe lỗi; `offline_drop` là gói bị bỏ khi mạng chưa sẵn sàng. `sent` tính cả CSI và sự kiện probe.
- Ghi kèm nhãn hoạt động, bố trí TX/RX, kênh, chu kỳ phát, cấu hình và thời điểm thử nghiệm khi lưu dataset.

Chỉ nhận `WTX1`, TX báo gửi thành công hoặc RX có `sent` tăng đều chưa chứng minh có CSI. Build và kiểm thử host cần được báo riêng với kết quả đo radio trên board thật.

CSV từ RX1 là đầu vào cho pipeline CNN-BiLSTM trên Ubuntu. Mã tiền xử lý và suy luận v20 hiện có trong `model/`; cần chuẩn bị đúng checkpoint và thống kê chuẩn hóa. Thời lượng collector 17 giây là giới hạn phiên thu, không phải quy tắc chung cho mọi model; pipeline v20 hiện dùng 850 bước ở 50 Hz. Xem [README dự án](../README.md) để chạy REPLAY, LIVE, API và Flutter.

### Kiểm tra luồng liên tục trong RAM

Dừng collector trước khi chuyển sang receiver vì cùng sử dụng UDP 5005. Từ thư mục gốc repo:

```bash
python3 firmware/host/realtime.py --bind 0.0.0.0 --port 5005 \
  --node-id 1 --window-seconds 5 --expected-rate 50
```

Receiver không ghi CSV và không có giới hạn 17 giây. Mặc định chỉ xuất JSON trạng thái với `ai=not_loaded`; cửa sổ 5 giây phục vụ thử receiver. Adapter model cho luồng này được mô tả trong [REALTIME.md](host/REALTIME.md). Nếu dùng tích hợp v20 sẵn có, chạy `model/live_csi_v20_continuous.py` theo README chính; không chạy đồng thời các bộ nhận trên cùng cổng.

## 8. Sự cố thường gặp

| Biểu hiện | Hướng kiểm tra |
|---|---|
| Build TX báo sai phiên bản/target | Nạp môi trường ESP-IDF v6.0.2, kiểm tra target ESP32-S3 |
| TX không phát hoặc RX không thu | Xem kết nối Wi-Fi, IP và kênh thực tế của router; cố định kênh trùng `APP_WIFI_CHANNEL` |
| RX báo `Invalid RX configuration` | Kiểm tra SSID, độ dài mật khẩu, STA MAC TX hợp lệ và IPv4 collector |
| Không có UDP trên Ubuntu | Kiểm tra IP đích trên RX, cổng, firewall và Client Isolation của AP |
| Chỉ có WTX1, không có CSI | Kiểm tra MAC TX, callback CSI và điều kiện PHY HT20/MCS0/long GI trên phần cứng |
| Collector hiển thị RX2 bằng 0 | Bình thường khi chỉ dùng RX1; kiểm tra RX1 có CSI |
| Chỉ có dữ liệu ID 2 | Đặt `APP_RX_NODE_ID=1` trên RX đang dùng, build rồi flash lại |
| CSI ít hoặc queue drop tăng | Kiểm tra throttle, `q_drop`, `send_fail`, nhiễu Wi-Fi và nhịp gửi TX |
| Collector báo file đã tồn tại | Đặt tên trial mới; collector không ghi đè hoặc ghi nối |
| Collector báo cổng đang được dùng | Dừng collector cũ hoặc chọn cổng khác và cấu hình RX tương ứng |

## 9. Kiểm thử khi phát triển

Từ thư mục gốc `FallDetection/`:

```bash
python3 -m unittest discover -s firmware/host/tests -v
python3 -m py_compile firmware/host/collector.py
python3 firmware/host/collector.py --help
python3 firmware/host/realtime.py --help
```

Bộ test kiểm tra parser WCS1/WCS2/WTX1, dữ liệu I/Q có dấu, encoder C, sáu cột CSV, bảo vệ file cũ, loại gói trước phiên, Ctrl+C và UDP loopback với phiên đủ 17 giây. Các test realtime kiểm tra buffer, reset, sequence wrap, adapter, worker và loại kết quả quá hạn. Cần quyền mở socket loopback; test encoder C bị skip nếu thiếu `cc`.

Khi sửa TX/RX, chạy `idf.py build` trong project tương ứng sau khi nạp môi trường ESP-IDF. Giữ SSID/mật khẩu riêng trong `sdkconfig` cục bộ, không đưa vào `sdkconfig.defaults` dùng chung và không sửa `build/config/sdkconfig.h` tự sinh. ESP-NOW broadcast và UDP hiện không mã hóa; sử dụng trên LAN tin cậy.
