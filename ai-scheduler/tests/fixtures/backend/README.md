# Request mẫu do BACKEND THẬT gửi sang `POST /plan`

Mỗi file `.json` ở đây là một yêu cầu backend .NET đã thật sự gửi cho AI Scheduler (không tự viết tay).
`test_backend_fixtures.py` chạy AI trên từng file: AI phải đọc được và trả kế hoạch hợp lệ.

Vì sao cần: test khác tự viết dữ liệu "đẹp" (giờ tròn giây), nên không bắt được lỗi lệch định dạng giữa hai bên.
Ví dụ 15/12/2026: backend gửi `availableAt` 7 chữ số lẻ giây (`…13:44:18.6393954Z`), Python < 3.11 không đọc được
→ AI trả 400 → backend rơi về thuật toán dự phòng dù AI vẫn chạy.

| File | Lấy lúc | Có gì đặc biệt |
|---|---|---|
| `2026-12-15_F2_busy-robots.json` | demo full 5 WF, tầng F2, đợt điều phối thứ 2 | có `busyRobots`; giờ 6 và 7 chữ số lẻ; việc không có hạn |
| `2027-01-02_F2_appointment-chosen-robot.json` | điều phối liên tục, tầng F2, MED-02 đang trên đường về | robot có `availableAt`; việc hẹn giờ có `earliest`; việc Operator đã chọn robot có `robotId` |

Thêm mẫu mới: bắt request backend gửi (log ở AI hoặc backend), lưu nguyên vào đây, thêm 1 dòng vào bảng.
Không lưu dữ liệu thật của bệnh viện/người dùng — chỉ dữ liệu demo (mã robot, mã điểm, mã nhiệm vụ).
