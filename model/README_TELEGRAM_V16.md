# WiFi Fall Monitor — Telegram AI v16 REPLAY (bản vá độc lập)

## Điều đã xác minh

- Bản vá được tạo dựa trên `serve.py`, `telegram_demo.py`, `server.py` trong ZIP do bạn cung cấp.
- Chỉ **thêm** `serve_v16_telegram_demo.py`; không sửa `serve.py`, `server.py`, `telegram_demo.py`, Flutter, model hoặc APK.
- Giữ nguyên endpoint `/health`, `/prediction`, `/prediction/latest`, `/api/prediction/latest`, CORS và TTL 60 giây theo `serve.py` gốc.
- Có kiểm thử offline; **chưa xác minh Telegram thật** trên bot/tài khoản của bạn.

## 1. Chép file

Copy duy nhất `serve_v16_telegram_demo.py` vào:

`C:\FlutterProjects\CSI_AI_Starter\serve_v16_telegram_demo.py`

Đảm bảo `serve.py` gốc vẫn nằm ở cùng thư mục, không ghi đè.

## 2. Khởi động Backend AI + Telegram demo

1. Dừng Terminal cũ đang chạy `serve.py` bằng `Ctrl+C` (cùng cổng 8000).
2. Trong VS Code mở Terminal PowerShell mới và chạy:

```powershell
cd C:\FlutterProjects\CSI_AI_Starter
.\.venv\Scripts\python.exe .\serve_v16_telegram_demo.py --allow-replay-demo
```

3. Nhập Bot Token **trực tiếp trong Terminal** khi được hỏi, không nhập vào mã nguồn, không gửi lên chat.
4. Nhắn `/start` hoặc `hi` cho bot Telegram đã tạo, rồi chọn số thứ tự chat của bạn.
5. Kiểm tra điện thoại nhận tin **`[DEMO] ... ĐÂY KHÔNG PHẢI CẢNH BÁO NGÃ`**.
6. Giữ Terminal Backend đang chạy.

Nếu không thấy chat, thử gửi tin mới cho bot rồi nhấn Enter. Nếu cổng 8000 bận, dừng `serve.py` hoặc server MOCK đang chạy.

## 3. Gửi một kết quả NGÃ từ dữ liệu CSI đã thu

Mở **Terminal khác** rồi chạy, sau khi Backend mới đã khởi động:

```powershell
cd C:\FlutterProjects\CSI_AI_Starter
.\.venv\Scripts\python.exe .\infer_v16_replay.py --zip .\Test_v16_heldout_25.zip --member FA/FA17.csv --node 1 --publish
```

Trong Terminal backend chờ dòng:

`[TELEGRAM] SENT: Telegram TEST/REPLAY (1 lan cho file CSI)`

Kiểm tra Telegram có tin **`[DEMO/REPLAY] AI v16 PHÁT HIỆN NGÃ (THỬ NGHIỆM)`**. Flutter Chrome tiếp tục dùng `API_BASE_URL=http://127.0.0.1:8000` và Dashboard/Cảnh báo/Lịch sử không cần sửa. Nếu app tự dừng do mất focus, nhấn Bắt đầu giám sát tự động lại.

### Nếu không thấy tin

- Dòng `SKIP: da gui cho phien CSI nay`: file FA17 đã được thông báo ở lượt thử trước. Dùng file ngã khác, ví dụ `--member FA/FA24.csv`.
- Dòng `SKIP: cooldown`: cần qua 60 giây trước khi thử file khác.
- Dòng `SKIP: chi gui du doan NGA v16 REPLAY moi`: dữ liệu không thỏa điều kiện (không ngã, v13, LIVE, quá 60 giây, v.v.).
- Tin Telegram không gửi được: kiểm tra Internet, bot còn hoạt động và chat đã nhấn `/start`.
- Không gửi vì chạy `infer_v16_replay.py` trước khi Backend mới mở: kết quả cũ bị bỏ qua có chủ đích. Chạy lại lệnh `--publish` **sau** khi Backend mở.

## 4. An toàn dữ liệu

- Chỉ gửi Telegram khi `source=replay`, `model_version=v16`, `prediction=1`, dữ liệu mới trong vòng 60 giây và là một phiên CSI chưa được gửi. Không gửi khi Flutter chỉ đọc API.
- Chỉ gửi **một tin ngã REPLAY cho mỗi file CSI/thiết bị/model**, kể cả khi chạy lại cùng file hoặc thay `event_id`. Lịch sử chống gửi trùng lưu ở `state/telegram_v16_demo_sent.json` (chỉ tên file, model và thiết bị, **không lưu Bot Token**).
- Mặc định có cooldown 60 giây. Không gửi cho dữ liệu `source=live` — luồng LIVE cần kiểm thử và thiết kế an toàn riêng.
- Backend chỉ bind `127.0.0.1`, không mở Internet và không chạy song song với MOCK server trên cổng 8000.
- Đây là thông báo **DEMO/REPLAY** từ CSI đã thu, không phải thông báo ngã thật hay hệ thống giám sát an toàn.

## 5. Quay về Backend AI cũ

Dừng `serve_v16_telegram_demo.py` với `Ctrl+C`, rồi:

```powershell
cd C:\FlutterProjects\CSI_AI_Starter
.\.venv\Scripts\python.exe .\serve.py --bind 127.0.0.1 --port 8000
```

Không cần khôi phục Flutter vì bản vá không thay đổi code Flutter.

## 6. Kiểm thử offline tùy chọn

Copy `test_telegram_v16_demo.py` vào cạnh file trên, rồi:

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_telegram_v16_demo
```

Không gửi Telegram thật trong các bài test này.
