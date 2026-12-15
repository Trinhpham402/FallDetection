# FallDetection

**Hệ thống nghiên cứu phát hiện té ngã bằng Wi-Fi CSI và mô hình CNN-BiLSTM trên ESP32-S3.**

FallDetection khai thác sự thay đổi của kênh truyền Wi-Fi khi con người chuyển động để phân tích hành vi té ngã. Hệ thống sử dụng một bộ phát và một bộ thu ESP32-S3, xử lý dữ liệu trên máy tính Ubuntu và cung cấp giao diện giám sát bằng Flutter.

**Cấu hình triển khai:** 1 TX · 1 RX · Ubuntu · Python/PyTorch · Flutter

## Mục lục

- [1. Tổng quan](#1-tổng-quan)
- [2. Kiến trúc hệ thống](#2-kiến-trúc-hệ-thống)
- [3. Cấu trúc mã nguồn](#3-cấu-trúc-mã-nguồn)
- [4. Yêu cầu triển khai](#4-yêu-cầu-triển-khai)
- [5. Cài đặt và sử dụng](#5-cài-đặt-và-sử-dụng)
- [6. Dữ liệu và giao tiếp](#6-dữ-liệu-và-giao-tiếp)
- [7. Kiểm thử](#7-kiểm-thử)
- [8. Phạm vi và giới hạn](#8-phạm-vi-và-giới-hạn)
- [9. Hướng dẫn phát triển](#9-hướng-dẫn-phát-triển)

## 1. Tổng quan

Dự án triển khai các thành phần từ thu nhận CSI đến suy luận AI và hiển thị kết quả. Các chức năng chính gồm:

- **Thu nhận dữ liệu:** phát probe ESP-NOW, thu CSI HT-LTF và truyền dữ liệu về máy tính qua UDP.
- **Lưu trữ và xử lý:** ghi CSV theo phiên hoặc thu liên tục, tiền xử lý và trích xuất đặc trưng phục vụ mô hình.
- **Suy luận AI:** phân tích CSI bằng CNN-BiLSTM; luồng v20 hỗ trợ dữ liệu đã ghi và cửa sổ trượt từ luồng UDP.
- **Giám sát:** hiển thị trạng thái, lưu lịch sử cục bộ và đánh dấu cảnh báo đúng/sai trên ứng dụng Flutter.
- **Thông báo:** cung cấp mã tích hợp Firebase Cloud Messaging (FCM), Telegram và Zalo.

### Các chế độ hoạt động

| Chế độ | Nguồn dữ liệu | Mục đích |
|---|---|---|
| **MOCK** | Dữ liệu mô phỏng trong ứng dụng hoặc backend demo | Kiểm tra giao diện và luồng tương tác |
| **REPLAY** | CSI đã ghi trong CSV hoặc CSV bên trong ZIP | Kiểm tra tiền xử lý, suy luận và tích hợp API |
| **LIVE** | CSI nhận trực tiếp từ ESP32-S3 qua UDP | Thử nghiệm thu liên tục và suy luận theo cửa sổ trượt |

Các thành phần trên đã có mã nguồn. Trạng thái này không đồng nghĩa hệ thống đã được xác nhận về độ chính xác hoặc độ ổn định trên phần cứng; xem [phạm vi và giới hạn](#8-phạm-vi-và-giới-hạn).

## 2. Kiến trúc hệ thống

```mermaid
flowchart TD
    TX[ESP32-S3 TX] -->|Probe ESP-NOW| RX[ESP32-S3 RX1]
    RX -->|CSI qua UDP / router Wi-Fi| HOST[Ubuntu: thu nhận CSI]
    HOST --> CSV[CSV theo phiên]
    HOST --> BUFFER[Buffer liên tục và CSV thô]
    CSV --> AI[Tiền xử lý và suy luận AI v20]
    BUFFER --> AI
    AI -->|Bật --publish| STATE[state/latest.json]
    STATE --> API[API Python]
    API --> APP[Ứng dụng Flutter]
    STATE --> SENDER[Bộ gửi thông báo]
    SENDER --> CHANNEL[FCM / Telegram / Zalo]
```

### Phân công xử lý

| Thành phần | Vai trò |
|---|---|
| **TX** | Phát probe ESP-NOW trên kênh Wi-Fi đã cấu hình |
| **RX1** | Lọc MAC nguồn TX, thu CSI và chuyển dữ liệu về Ubuntu |
| **Router/AP** | Cung cấp mạng Wi-Fi 2.4 GHz và chuyển tiếp UDP từ RX đến máy tính |
| **Ubuntu** | Thu nhận, lưu trữ, tiền xử lý, suy luận và phục vụ API |
| **Flutter** | Đọc kết quả, hiển thị trạng thái và quản lý lịch sử trên thiết bị |
| **Bộ gửi thông báo** | Đọc sự kiện AI và gửi qua kênh đã cấu hình |

Probe ESP-NOW truyền trực tiếp từ TX đến RX. TX, RX và router phải hoạt động trên cùng kênh Wi-Fi 2.4 GHz. Cấu hình hiện tại sử dụng **RX1 với `node_id=1`**; mã firmware và parser vẫn hỗ trợ ID 2 nhưng không yêu cầu RX2 cho triển khai này.

### Pipeline AI v20

Luồng tiền xử lý chuyển I/Q thô thành biên độ CSI, chọn 47 sóng mang và đưa dữ liệu về 850 bước ở 50 Hz. Mỗi đầu vào gồm 56 kênh đặc trưng chuỗi thời gian và 32 đặc trưng tổng hợp.

Mô hình kết hợp nhánh CNN-BiLSTM với nhánh MLP thông qua cơ chế hợp nhất có cổng. Xác suất té ngã được tính từ các đầu ra phân loại; thống kê chuẩn hóa và ngưỡng quyết định được nạp cùng checkpoint. Các phiên bản v13 và v16 cũng có trong thư mục `model/`; hướng dẫn dưới đây tập trung vào v20.

## 3. Cấu trúc mã nguồn

```text
FallDetection/
├── README.md
├── firmware/
│   ├── wifi_csi_tx/                 # Firmware ESP-IDF cho bộ phát
│   ├── wifi_csi_rx/                 # Firmware ESP-IDF cho bộ thu
│   └── host/
│       ├── collector.py            # Ghi CSV theo phiên 17 giây
│       ├── realtime.py             # Nhận trong RAM, hỗ trợ adapter model
│       └── tests/                  # Kiểm thử giao thức và phần host
├── model/
│   ├── model_v20_arch.py           # Kiến trúc mô hình v20
│   ├── model_v20_preprocess.py     # Tiền xử lý và trích xuất đặc trưng
│   ├── infer_v20_replay.py         # Suy luận từ CSV/ZIP
│   ├── live_csi_v20_continuous.py  # Thu liên tục và suy luận cửa sổ trượt
│   ├── live_csi_v20.py             # Thu từng phiên rồi suy luận
│   ├── watch_new_csv_v20.py        # Xử lý các file CSV mới
│   ├── serve.py                    # API kết quả AI
│   ├── models/                     # Checkpoint và thống kê chuẩn hóa
│   └── ...                         # Các phiên bản khác và tiện ích thông báo
└── app/
    ├── lib/                        # Giao diện, nguồn dữ liệu và dịch vụ
    ├── backend/                    # Backend MOCK/demo và Telegram
    ├── python/                     # Tiện ích Python hỗ trợ ứng dụng
    ├── netlify/                    # Thành phần triển khai web
    └── test/                       # Kiểm thử Flutter
```

Tài liệu thành phần: [Firmware](firmware/README.md) · [TX](firmware/wifi_csi_tx/README.md) · [RX](firmware/wifi_csi_rx/README.md) · [Collector](firmware/host/README.md) · [Receiver và adapter](firmware/host/REALTIME.md).

Một số tài liệu thành phần còn mô tả giai đoạn trước khi tích hợp AI và ứng dụng. Với các luồng v20, sử dụng hướng dẫn trong README này và đối chiếu tùy chọn của script tương ứng.

## 4. Yêu cầu triển khai

| Hạng mục | Yêu cầu |
|---|---|
| Phần cứng | Hai board ESP32-S3, cáp USB dữ liệu và nguồn ổn định |
| Mạng | Router/AP Wi-Fi 2.4 GHz, cố định kênh và băng thông 20 MHz; RX truy cập được Ubuntu qua LAN |
| Firmware | ESP-IDF **v6.0.2**, target **esp32s3** |
| Phần host | Python **3.10+**; collector chỉ sử dụng thư viện chuẩn |
| AI | PyTorch **2.6+**, NumPy, SciPy, pandas, scikit-learn và tqdm |
| Ứng dụng | Flutter SDK có Dart tương thích `app/pubspec.yaml`, hiện yêu cầu **`^3.13.7`** |
| Model | Checkpoint v20 và file thống kê chuẩn hóa tương ứng |

Checkpoint `.pth`/`.pt` được loại trừ khỏi Git. Sau khi clone repo, cần chuẩn bị trọng số riêng; mã nguồn không bảo đảm đi kèm đầy đủ tài nguyên model.

## 5. Cài đặt và sử dụng

Các lệnh dưới đây dành cho Ubuntu/Bash. **Mỗi khối lệnh bắt đầu từ thư mục gốc repo**, trừ khi có ghi chú khác. Mỗi dịch vụ chạy lâu cần một terminal riêng.

### 5.1. Chuẩn bị môi trường Python

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r model/requirements.txt
.venv/bin/python -m pip install pandas scikit-learn tqdm
```

Ba thư viện ở lệnh cuối được sử dụng trong tiền xử lý v20 nhưng chưa có trong `model/requirements.txt`. Cấu hình và phụ thuộc của các bộ gửi thông báo được thiết lập riêng.

Đặt cặp tài nguyên v20 trong `model/models/` với tên mặc định:

```text
model/models/
├── My_CNN_BiLSTM_Joint_Weights_v20_4Datasets_T018.pth
└── train_stats_joint_v20_4Datasets_T018.npz
```

Hai file phải đến từ cùng lần huấn luyện. Script kiểm tra SHA-256 của checkpoint so với stats và kiểm tra kích thước đặc trưng trước khi suy luận. Chỉ nạp checkpoint từ nguồn huấn luyện tin cậy.

### 5.2. Cấu hình thiết bị và thu dữ liệu

1. Cấu hình, build và nạp TX theo [hướng dẫn TX](firmware/wifi_csi_tx/README.md); ghi lại **STA MAC của TX** từ log.
2. Cấu hình RX với `APP_RX_NODE_ID=1`, đúng MAC TX, SSID, mật khẩu và kênh router.
3. Đặt `APP_SERVER_IP` thành IPv4 thật của Ubuntu và `APP_SERVER_PORT=5005`; build và nạp RX theo [hướng dẫn RX](firmware/wifi_csi_rx/README.md).
4. Kiểm tra kết nối mạng và thu một phiên dữ liệu:

```bash
.venv/bin/python firmware/host/collector.py \
  --bind 0.0.0.0 --port 5005 \
  --out captures/rx1_trial01 --countdown 5
```

Collector đếm ngược 5 giây rồi ghi trong 17 giây vào `captures/rx1_trial01.csv`. Dùng tên mới cho mỗi phiên vì collector từ chối ghi đè file đã tồn tại.

Nếu chọn mục tiêu 50 probe/giây, cấu hình TX với `APP_TX_INTERVAL_MS=20`; mặc định Kconfig là 10 ms và cấu hình cục bộ có thể khác. Cần đo tốc độ CSI thực nhận, vì tốc độ probe không bảo đảm tốc độ CSI và collector không tự nội suy về 50 Hz.

`0.0.0.0` là địa chỉ lắng nghe trên máy tính. RX phải gửi đến IPv4 thật của Ubuntu. Kiểm tra CSV có dữ liệu `node_id=1`; RX2 bằng 0 là bình thường trong cấu hình một RX.

### 5.3. Suy luận từ dữ liệu đã ghi — REPLAY

```bash
cd model
../.venv/bin/python infer_v20_replay.py \
  --csv ../captures/rx1_trial01.csv --node 1
```

Kết quả mặc định được ghi vào `model/state/v20_preview.json`. Để xuất kết quả cho API và các bộ gửi đang theo dõi trạng thái, thêm `--publish`:

```bash
cd model
../.venv/bin/python infer_v20_replay.py \
  --csv ../captures/rx1_trial01.csv --node 1 --publish
```

REPLAY là suy luận từ dữ liệu lịch sử. Thời điểm chạy lại file không phải thời điểm xảy ra một ca té ngã trực tiếp.

### 5.4. Khởi động API

Mở một terminal riêng:

```bash
cd model
../.venv/bin/python serve.py --bind 127.0.0.1 --port 8000
```

API đọc `model/state/latest.json`; không tự thu CSI hoặc chạy mô hình. Kết quả chỉ xuất hiện sau khi một luồng suy luận ghi trạng thái bằng `--publish`.

| Endpoint | Chức năng |
|---|---|
| `GET /health` | Kiểm tra dịch vụ API |
| `GET /prediction/latest` | Đọc kết quả AI mới nhất |
| `GET /api/prediction/latest` | Endpoint được ứng dụng Flutter sử dụng |

Kết quả cũ quá 60 giây bị từ chối với HTTP 503. Vì vậy, một lần REPLAY chỉ cung cấp kết quả trong thời gian ngắn; trạng thái giám sát cần được cập nhật bởi các lượt suy luận tiếp theo.

### 5.5. Thu và suy luận liên tục — LIVE

Dừng collector, `realtime.py` hoặc chương trình khác đang sử dụng UDP 5005, sau đó chạy:

```bash
cd model
../.venv/bin/python live_csi_v20_continuous.py \
  --collector ../firmware/host/collector.py \
  --bind 0.0.0.0 --port 5005 --node 1
```

Cần truyền `--collector` như trên vì giá trị mặc định của script hiện là đường dẫn Windows. Chế độ mặc định ghi preview vào `model/state/live_v20_continuous_preview.json`. Thêm `--publish` khi cần xuất sự kiện LIVE cho API và các bộ gửi thông báo.

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `--window-seconds` | `17` | Độ dài cửa sổ CSI lấy từ buffer |
| `--step-seconds` | `3` | Bước lập lịch suy luận |
| `--raw-segment-seconds` | `300` | Thời lượng mỗi đoạn CSV thô |
| `--node` | `1` | Node RX được chọn để xử lý |

Thread nhận UDP tiếp tục thu trong khi tiến trình riêng thực hiện suy luận. Tốc độ cập nhật thực tế phụ thuộc thời gian xử lý và điều kiện dữ liệu; bước 3 giây không phải cam kết độ trễ phát hiện ngã.

CSV thô được giữ trong `model/captures/live_raw_continuous/`. Cần theo dõi dung lượng đĩa khi chạy dài hạn. Script cũng kiểm tra số mẫu, khoảng thời gian, độ mới và tỷ lệ mẫu có cờ invalid trước khi suy luận.

### 5.6. Chạy ứng dụng Flutter

Chạy giao diện với dữ liệu MOCK, không cần backend AI:

```bash
cd app
flutter pub get
flutter run -d chrome
```

Để đọc kết quả AI từ API trên cùng máy, chạy trong terminal dành cho ứng dụng:

```bash
cd app
flutter run -d chrome \
  --dart-define=USE_REAL_AI=true \
  --dart-define=API_BASE_URL=http://127.0.0.1:8000
```

Ứng dụng mặc định dùng MOCK. Cờ `USE_API=true` chọn API MOCK/demo; cờ `USE_REAL_AI=true` chọn API AI có nguồn `replay` hoặc `live`.

Khi chạy trên điện thoại, dùng IP LAN của máy phục vụ API thay cho `127.0.0.1`, đồng thời cấu hình API lắng nghe trên địa chỉ LAN phù hợp. API hiện phục vụ tích hợp trong mạng cục bộ, chưa có cơ chế xác thực để triển khai công khai.

### 5.7. Kết nối các kênh thông báo

Mã tích hợp FCM, Telegram và Zalo nằm trong `app/` và các script hỗ trợ ở `model/`. Mỗi kênh cần cấu hình tài khoản, thông tin thiết bị hoặc chat, quyền truy cập và bộ gửi tương ứng.

`--publish` chỉ ghi trạng thái AI; cờ này không tự khởi động dịch vụ gửi. Các bộ gửi có chính sách riêng cho LIVE, REPLAY, thời hạn dữ liệu và chống gửi trùng. Một số tên file còn hậu tố `v16` dù đã có xử lý v20; kiểm tra đúng phiên bản trước khi chạy. [Tài liệu Telegram v16](model/README_TELEGRAM_V16.md) dành riêng cho bản demo REPLAY v16.

## 6. Dữ liệu và giao tiếp

### Định dạng CSI

Collector ghi CSV với sáu cột:

| Cột | Nội dung |
|---|---|
| `timestamp` | Thời gian cục bộ của RX, đơn vị microsecond |
| `csi_seq` | Bộ đếm CSI của RX |
| `node_id` | ID bộ thu; cấu hình hiện tại dùng `1` |
| `mac` | MAC nguồn TX |
| `len` | Số byte dữ liệu I/Q |
| `buf` | Mảng số nguyên có dấu theo thứ tự `[Q0,I0,Q1,I1,...]` |

WCS2 hiện mang 128 byte I/Q, tương ứng 64 cặp thô. Collector hỗ trợ WCS1/WCS2 và bỏ sự kiện probe WTX1. Timestamp RX không phải UTC; sequence CSI không phải sequence probe TX và có thể reset khi board khởi động lại.

### Kết quả AI

Kết quả v20 chứa nhãn, xác suất, ngưỡng, thời điểm xuất kết quả và thông tin nguồn. Các trường chính gồm:

| Trường | Ý nghĩa |
|---|---|
| `prediction` | `0`: không ngã; `1`: ngã |
| `label` | `normal` hoặc `fall` |
| `fall_probability` | Xác suất té ngã do mô hình tính |
| `threshold` | Ngưỡng ra quyết định |
| `source` | `replay` hoặc `live` |
| `timestamp` | Thời điểm xuất kết quả theo ISO 8601 có múi giờ |
| `event_id` | Mã định danh sự kiện |
| `model_version` | Phiên bản mô hình, ví dụ `v20` |

Các luồng suy luận và API cần dùng chung thư mục trạng thái. Ví dụ trong README chạy từ `model/` để thống nhất các đường dẫn tương đối `models/` và `state/`.

## 7. Kiểm thử

Kiểm thử giao thức, collector và receiver từ thư mục gốc repo:

```bash
python3 -m unittest discover -s firmware/host/tests -v
```

Các bài UDP loopback cần quyền mở socket. Bài đối chiếu encoder C cần trình biên dịch `cc`.

Kiểm thử ứng dụng:

```bash
cd app
flutter test
```

Khi sửa firmware, nạp môi trường ESP-IDF và chạy `idf.py build` trong project TX hoặc RX tương ứng. Kết quả build và kiểm thử phần mềm cần được báo cáo riêng với kết quả đo trên board thật.

## 8. Phạm vi và giới hạn

- **Đánh giá mô hình:** mã nguồn không tự chứng minh accuracy, precision, recall, tỷ lệ báo động giả hoặc độ trễ. Cần đánh giá trên dữ liệu có nhãn và điều kiện triển khai thực tế.
- **Chất lượng CSI:** TX gửi thành công, RX có WTX1 hoặc CSV có dòng dữ liệu chưa đủ để xác nhận đầu vào phù hợp cho model. Cần kiểm tra tốc độ, mất mẫu, cờ invalid và sự tương thích với pipeline huấn luyện.
- **Luồng xử lý:** chỉ chạy một chương trình nhận trên UDP 5005 và một luồng ghi vào cùng `state/latest.json` để tránh xung đột. `live_csi_v20.py` thu từng phiên có khoảng ngắt; `watch_new_csv_v20.py` chỉ theo dõi CSV mới.
- **Receiver tổng quát:** `firmware/host/realtime.py` hỗ trợ adapter riêng và mặc định báo `ai=not_loaded`; đây là luồng khác với tích hợp v20 trong `model/`.
- **Thông báo:** khả năng gửi, nhận và hoạt động nền cần được kiểm tra riêng cho từng kênh và thiết bị. Kết quả MOCK/REPLAY không thay thế thử nghiệm LIVE.

Dự án hiện phục vụ nghiên cứu và thử nghiệm; chưa được xác nhận để sử dụng như thiết bị cảnh báo khẩn cấp hoặc hệ thống giám sát an toàn thực tế.
