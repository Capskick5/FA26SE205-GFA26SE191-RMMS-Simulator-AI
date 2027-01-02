# RMMS — Simulator + AI Scheduler (FA26SE205 · GFA26SE191)

Phần của hệ thống RMMS chạy bằng Python:

| Thư mục | Là gì | Nói chuyện với ai |
|---|---|---|
| `contracts/` | Hợp đồng giao tiếp: `mqtt.md` (robot), `ai-api.md` (AI) | Backend đọc để làm cho khớp |
| `ai-scheduler/` | Chia việc: ưu tiên, chọn robot, gom việc, xếp thứ tự điểm | Backend, **chỉ qua HTTP** |
| `simulator/` | Robot mô phỏng trên Webots, thay robot thật + toà nhà | Backend, **chỉ qua MQTT** |
| `demo/` | "Backend giả" để chạy AI + Webots khi chưa có backend thật | Gọi AI + gửi MQTT |
| `demo-data/` | File mẫu để chạy thử: nhiệm vụ Excel, bản đồ tầng 4–5, kết quả phải ra | Import trên web |

Backend (.NET) và Frontend (React) nằm ở repo khác. AI không biết Webots; Webots không biết AI: cả hai chỉ nói với backend.

## 1. AI Scheduler nghĩ thế nào

Bài toán: có một hàng đơn chờ và vài robot đi được hoặc sắp về của **một tầng**. Chuyến kế của mỗi robot chở đơn nào, ghé các khoa theo
thứ tự nào? Backend hỏi lại mỗi khi có gì đổi; robot sẵn sàng thì backend kiểm luật rồi cho đi. Operator giữ đơn lại, chọn robot khác hoặc
tạm dừng được lúc nào cũng được. AI không tự ra lệnh cho robot.

**Bốn bước** (`ai-scheduler/planner.py`):

| Bước | Làm gì | Hàm |
|---|---|---|
| 1. Lọc | Bỏ robot dưới mức pin tối thiểu | `step1_filter` |
| 2. Chia nháp | Việc phải đi trước (khẩn, hoặc Operator đã chọn robot), rồi giờ hẹn sớm trước. Lần lượt đặt từng việc vào chỗ làm kế hoạch tốt nhất, hoặc để chờ lượt sau | `step2_greedy` |
| 3. Sửa dần | Thử **chuyển** một việc sang robot khác, **đổi chéo** hai việc, cho việc đang chờ **thay chỗ** một việc đã xếp. Tốt hơn thì giữ, không còn cách nào tốt hơn thì dừng | `step3_improve` |
| 4. Trả kết quả | Kế hoạch, lý do từng việc, điểm bản nháp so với bản đã sửa | `solve` |

Tên thuật toán: *greedy insertion* (bước 2) và *local search* (bước 3).

**Thế nào là "tốt hơn"?** So lần lượt ba mức, mức trên bằng nhau mới xét mức dưới:

1. Số việc **phải đi** (khẩn, hoặc Operator đã chọn robot) bị để lại: ít hơn là tốt hơn.
2. **Trễ** = Σ trọng số × số phút giao quá giờ hẹn (backend cho phép quá 5 phút).
3. **Tổng** = Σ trọng số × số phút tới lúc giao + 0,005 × số mét robot chạy.

**Đơn hẹn giờ:** hẹn 10:00 là khoa cần có hàng quanh 10:00. Robot tới từ 9:50 tới 10:05 là đúng hẹn; chưa tới lúc thì để chờ, robot làm đơn
khác nếu còn kịp quay về.

Trọng số: khẩn 6, thường 1. Backend gửi các số này theo màn Cấu hình; mặc định nằm ở `DEFAULTS` đầu file.

**Luật luôn giữ:** một chuyến chỉ lấy hàng ở một điểm (BR-10), không quá số ngăn của robot (BR-11), đúng loại robot (BR-13),
đủ pin cho cả chuyến đi lẫn về và còn dư. Chuyến tới 5 việc thì thử mọi thứ tự ghé khoa.

**Đặc điểm**
- Chỉ dùng thư viện có sẵn của Python. Không gọi Internet, không dùng mô hình đã huấn luyện.
- Cùng đầu vào thì ra cùng kế hoạch, nên kiểm lại được. Ngoại lệ: bài quá lớn, bước 3 chạm mức 1 giây.
- AI tắt, trả lỗi hoặc trả lời quá 5 giây thì backend tự chia theo luật dự phòng (BR-15): robot vẫn có việc, mỗi chuyến một việc.

## 2. Robot mô phỏng làm gì

Mọi robot dùng chung `simulator/controllers/rmms_robot/rmms_robot.py`: nghe lệnh, chạy qua từng điểm, báo vị trí và pin mỗi giây.
Mỗi ngăn có một cảm biến khoảng cách: có hộp hay không là do **đo được**, không phải do phần mềm đoán.
Việc đặt và lấy hộp do "y tá giả" làm (`rmms_nurse.py`); robot không được y tá báo gì.

World Webots sinh từ bản đồ đang phát hành trên backend (`simulator/tools/sync_map.py`). Bản đồ đổi thì chạy lại công cụ này.
**Không sửa tay** `simulator/map/*.json` và `simulator/worlds/*.wbt`. Chi tiết: [simulator/tools/README.md](simulator/tools/README.md).

## 3. Cần cài gì

| Phần | Cần | Đã chạy thử với |
|---|---|---|
| AI Scheduler | Python 3.9 trở lên, không cần gói nào thêm | 3.14.6 (Windows 11); CI chạy 3.9 và 3.13 (Ubuntu) |
| Robot | Webots R2023b trở lên, `pip install paho-mqtt pillow` | Webots R2025a và R2027a, paho-mqtt 2.2.0, Pillow 13.0.0 |
| Broker | Mosquitto, cổng 1883 | 2.1.4 |

Trên Windows, lệnh `python` phải là Python thật, không phải lối tắt Microsoft Store: Webots gọi `python` để chạy robot.

## 4. Cách chạy

Các lệnh dưới đây đứng ở thư mục gốc của repo này.

**Chỉ xem AI nghĩ** (không cần gì khác):
```
python ai-scheduler/xem_ai_nghi.py
```

**Bật AI cho backend gọi** (cổng 8000, thêm số để đổi cổng):
```
python ai-scheduler/server.py
```
Gọi thử từ cửa sổ khác (PowerShell gõ `curl.exe` thay cho `curl`):
```
curl http://127.0.0.1:8000/health
curl -H "Content-Type: application/json" --data-binary "@ai-scheduler/tests/fixtures/backend/2026-12-15_F2_busy-robots.json" http://127.0.0.1:8000/plan
```

**Đủ hệ thống** (web, backend, AI, robot): theo `docs/07-ban-giao-cho-nhom.md` của repo Frontend.

**AI + robot, không cần backend thật:**
1. Bật Mosquitto.
2. Webots → *File → Open World* → `simulator/worlds/rmms_F2.wbt` → bấm ▶.
3. `python ai-scheduler/server.py`
4. `python demo/mini_backend.py` (thêm `--offline --dry-run` để chỉ xem kế hoạch, không cần Mosquitto và Webots).

**Gửi lệnh tay cho một robot** (đứng ở thư mục `simulator`):
```
python tools/send_order.py watch                       # xem robot báo cáo
python tools/send_order.py MED-01 F2-PHARM F2-WARD-A   # gửi thử một chuyến
```

Broker có mật khẩu: đặt biến môi trường `MQTT_USER`, `MQTT_PASS` trước khi mở Webots và `send_order.py`.
`demo/mini_backend.py` chưa đăng nhập được, chỉ dùng với broker không mật khẩu.

## 5. Cách kiểm tra

```
python -m unittest discover -s ai-scheduler/tests -v
python -m unittest discover -s simulator/tests -v
python ai-scheduler/benchmark.py
python ai-scheduler/benchmark_day.py
python ai-scheduler/benchmark_best.py
```

| File | Kiểm gì |
|---|---|
| `ai-scheduler/tests/test_planner.py` | Từng luật và cách so điểm; việc khẩn luôn đi trước; đơn hẹn giờ không tới sớm; robot sắp về được xếp trước chuyến kế |
| `ai-scheduler/tests/test_tester.py` | 300 bộ ngẫu nhiên: không phạm luật, không tệ hơn bản nháp; chạy lại ra y hệt; dữ liệu sai; tốc độ; dịch vụ HTTP |
| `ai-scheduler/tests/test_backend_fixtures.py` | Yêu cầu thật do backend gửi, lưu ở `tests/fixtures/backend/` |
| `simulator/tests/test_rmms_robot.py` | Robot mất mạng thì gửi bù, tự sạc. Không cần Webots hay Mosquitto |
| `ai-scheduler/benchmark.py` | So AI với luật dự phòng và với bản nháp trên 200 kịch bản ngẫu nhiên, chạy lại ra đúng số cũ |
| `ai-scheduler/benchmark_day.py` | Cả ngày 7:00–17:00 với điều phối liên tục: đơn hẹn giờ có bị trễ không, đơn thường và đơn khẩn chờ bao lâu, so với ai đặt trước đi trước |
| `ai-scheduler/benchmark_best.py` | Kịch bản tới 9 việc thì thử hết mọi cách chia: AI ra đúng cách tốt nhất 117/122 lần (96%) |

GitHub Actions chạy hai bộ test đầu mỗi lần push lên `main` và mỗi pull request (`.github/workflows/ci.yml`).

## 6. Hợp đồng với backend

| File | Phiên bản | Nội dung |
|---|---|---|
| [contracts/ai-api.md](contracts/ai-api.md) | v0.4 (02/01/2027) | `POST /plan`, `GET /health`, cấu hình, cách chấm điểm |
| [contracts/mqtt.md](contracts/mqtt.md) | v1.4 (24/12/2026) | 5 kênh `order`, `command`, `state`, `event`, `connection`; bên nào đếm giờ; mất tin thì xử lý ra sao |

Đổi hợp đồng thì sửa cả code và file hợp đồng ở **cả hai repo** (Backend và repo này), rồi push cùng lúc.

## 7. Giới hạn đã biết

- Mỗi lần AI chỉ xếp cho một tầng, mỗi robot một chuyến. Việc chưa xếp được chờ lượt sau.
- Robot đã rời trạm thì không đổi chuyến: đơn khẩn tới sau đó chờ robot kế.
- Mỗi câu trả lời là phương án tốt tìm được trong 1 giây, không chứng minh là tốt nhất tuyệt đối.
- Robot chưa biết tránh nhau: hai robot tới cùng một điểm cùng lúc có thể chặn đường nhau.
- Robot không tự vẽ bản đồ và không đổi tầng: đường đi do backend tính trên bản đồ đã phát hành.
