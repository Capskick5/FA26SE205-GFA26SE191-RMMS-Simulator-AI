# Hợp đồng MQTT — Backend ↔ Robot (bản nháp v1.4, 24/12/2026)

Robot (Webots hôm nay, robot thật sau này) và Backend chỉ nói chuyện qua Mosquitto bằng các topic dưới đây.
Hai bên làm đúng file này thì không cần biết code của nhau. **Đổi gì ở đây phải báo cả hai bên.**

**v0.2 (22/11):** thêm cảm biến ngăn hàng — trường `compartments`, `wait` trong `state`; topic `event`;
lệnh `CONFIRM`, `EXTEND`; `stops[].timeoutSec`, `graceSec`. Mọi trường v0.1 giữ nguyên tên và ý nghĩa.

**v0.3 (24/11):** sự cố cho WF-04 — `state.error`; event `BATTERY_LOW`, `BATTERY_CRITICAL`, `RECOVERED`; lệnh `RECOVER`;
lệnh giả lập `FAULT` (chỉ để test/demo). **Lưu ý backend (Hải, 23/11):** `RobotStateSubscriberWorker.Valid` đang từ chối
`status = RETURNING` → robot đang về trạm bị coi là tin hỏng. Cần thêm `RETURNING` vào danh sách hợp lệ. **Đã thêm ở backend nhánh `minhtri/integration` (30/11/2026), cần script 021.**

**v0.4 (25/11):** khớp code Hải (commit a9ac67d) — topic `rmms/v1/{robotId}/command` cho `STOP`/`RESUME` khẩn
(payload `{commandId, command, issuedAt}`). Robot trả event `COMMAND_DONE` có `commandId`; `commandId` trùng thì bỏ qua
(outbox gửi "ít nhất 1 lần"). STOP → `status: ERROR`, `error: OPERATOR_STOP`, giữ lệnh đang dở; RESUME → chạy tiếp lệnh đó.

**v0.5 (30/11):** lệnh `INIT` và trường `state.synced` (trạng thái đầu, mục 2c); `state.atNodeId`, `wait.timeoutSec`;
mọi `event` có `orderId`; điểm dừng không có ngăn cũng gửi `STOP_DONE` (`by: TIMER`); `state` gửi theo giờ thật và gửi
ngay khi đổi trạng thái. Backend đã nghe `event` và `connection` (mục 2d, 3).

**v0.6 (02/12):** `order` có thêm `issuedAt` và `compartments[].expectedKg` (kg của ngăn); robot không bắt buộc đọc.
`orderId` của backend có dạng `CH-100`. Chuyến định kỳ (gom rác, lau) gửi cùng dạng `order`, mọi điểm là `ROUTE_POINT`.

**v0.7 (02/12):** backend gửi `CANCEL`, `CONFIRM`, `EXTEND`, `FAULT` trên topic `command` (kèm `commandId`, `issuedAt`, `robotId`) để
chống lặp; robot vẫn nhận các lệnh này trên `order` như cũ. `CANCEL` xoá luôn lỗi (`OPERATOR_STOP`, `BATTERY_CRITICAL`): robot đứng
yên ở `IDLE`. Dùng cho xử lý sự cố, xem bảng "Lệnh điều khiển".

**v0.8 (06/12, phiên 6b):** bảng **bên nào đếm giờ** (mục 1d). `stops[].departSec` và lệnh `BUTTON`: điểm giao có nút bấm, quên
bấm thì robot tự đi sau `departSec` (A2), bước chờ mới `DEPARTING`, `STOP_DONE` thêm `button`. Điểm `PICKUP` không còn `graceSec`:
hết giờ thì chờ Operator mãi (A5), `PICKUP_FAILED` chỉ còn để tương thích. Điểm `RETURN` (A10) thêm vào chuyến đang chạy bằng lệnh
`RETURN` có `addStop`. Lệnh giả lập `FAULT OBSTACLE`. Robot tự sạc thì backend theo (mục 4). Backend tự tạo sự cố từ event (mục 2d).

**v0.9 (06/12, phiên 6c):** **mọi** lệnh có `commandId` đều trả `COMMAND_DONE`, kể cả `order` (thêm `commandId`, trả `command: "ORDER"`).
Gặp lại `commandId` đã làm thì không làm lại, chỉ gửi lại `COMMAND_DONE`; `order` trùng `orderId` đang chạy thì không chạy lại từ đầu.
Backend đánh dấu outbox đã giao theo `COMMAND_DONE` và gửi lại khi quá hạn (mục 2e). Lệnh mới `CHARGE` (về trạm sạc) và `SKIP`
(bỏ điểm giao của chuyến đang chạy).

**v1.0 (06/12, phiên 7a):** `path` trong `order` là **chính thức**: backend tính đường trên bản đồ đã phát hành, bỏ các đoạn đang
khoá. Thêm `returnPath` (đường từ điểm dừng cuối về trạm nhà). Lệnh `RETURN` có thể kèm `path`/`returnPath` (đường từ điểm dừng cuối
tới điểm mới). Bản đồ phát hành mới không được dời hay bỏ điểm đang có (backend từ chối `MAP_WORLD_MISMATCH`), nên toạ độ trong `path`
luôn khớp world Webots.

**v1.1 (06/12, phiên 7b):** lệnh `SUSPEND`, `ACTIVATE`, `MAINTENANCE` trên topic `command` cho nút Tạm ngưng / Kích hoạt lại (SC-05,
SC-14) và Gửi bảo trì / Đưa về hoạt động (SC-14). `INIT` thêm `mode` (`ACTIVE`, `SUSPENDED`, `MAINTENANCE`) để robot khởi động lại
vẫn biết mình đang tạm ngưng hay bảo trì. Robot thêm hay xoá ở SC-05 mà không có trong world Webots thì chỉ hiện "Chờ kết nối".

**v1.2 (06/12, phiên 7d):** chỉ đổi hành vi, không đổi tin. Robot về trạm theo `CHARGE` thì sạc tới 100% và ở `CHARGING` ít nhất
5 giây, kể cả khi pin đã đầy, rồi mới `IDLE`. Trước đây robot pin ≥ 95% chỉ `CHARGING` đúng một bước nên backend không thấy và web
hiện "Sẵn sàng" ngay. Backend đóng phiên QUEUED khi robot báo `IDLE` sau `COMMAND_DONE` của `CHARGE`.

**v1.3 (22/12):** không đổi dạng tin, đổi cách xử lý khi **mất tin**. Robot giữ `event` xảy ra lúc mất mạng rồi gửi bù (mục 2b). Backend:
nhận robot về trạm từ bất kỳ trạng thái nào, có lưới an toàn cho chuyến bị thiếu tin, xử lý tin của chuyến đã đóng (mục 2d), và đổi luật
gửi lại lệnh (mục 2e). Robot rảnh ở trạm mà pin dưới 70% thì tự sạc (mục 4).

**v1.4 (24/12):** dừng khẩn. `STOP`, `RESUME` có thêm `by: "OPERATOR"` khi **người** ra lệnh (nút Dừng khẩn / Chạy tiếp, hoặc Operator cho
chạy tiếp ở màn Sự cố). Người đã bấm dừng thì chỉ người mới cho chạy lại: robot bỏ qua `RESUME` do hệ thống tự gửi (vd vừa vượt xong vật
cản). Nhận `order` mới trong lúc dừng khẩn thì robot giữ lệnh và vẫn đứng yên. Không có `by` thì xử lý như trước. Bấm dừng khẩn khi đang
có vật cản: hết vật cản thì robot vẫn gửi `RECOVERED {error: OBSTACLE}` nhưng đứng chờ người; cho chạy tiếp mà vật cản còn đó thì robot
quay lại `OBSTACLE`. `state` có thêm `stoppedBy`.

Cùng bản này, chỉ đổi hành vi: hàng cũ trong ngăn không tính là đã lấy hàng (mục 1b); robot kẹt lần hai ở đúng một chỗ thì chờ người
(mục 1c); `ACTIVATE` thì robot đang đứng giữa đường luôn về trạm; robot có mạng lại, không còn lệnh mà trong ngăn còn hàng thì backend mở
sự cố (mục 2d).

| Topic | Chiều | Khi nào | QoS / retain |
|---|---|---|---|
| `rmms/v1/{robotId}/order` | Backend → Robot | khi giao chuyến, huỷ, xác nhận, chờ thêm | 1 / không |
| `rmms/v1/{robotId}/command` | Backend → Robot | Operator bấm dừng khẩn / cho chạy lại (`STOP`, `RESUME`); trạng thái đầu (`INIT`); xử lý sự cố (`CANCEL`, `CONFIRM`, `EXTEND`, `FAULT`, v0.7); thêm điểm `RETURN` (v0.8); về sạc `CHARGE`, bỏ điểm `SKIP` (v0.9); tạm ngưng, bảo trì `SUSPEND`, `MAINTENANCE`, `ACTIVATE` (v1.1). Y tá giả bấm nút `BUTTON` (v0.8) | 1 / không |
| `rmms/v1/{robotId}/state` | Robot → Backend | mỗi 1 giây (giờ thật) và ngay khi đổi trạng thái | 0 / không |
| `rmms/v1/{robotId}/event` | Robot → Backend | khi có chuyện xảy ra một lần (cảm biến ngăn đổi, hết giờ chờ...) | 1 / không |
| `rmms/v1/{robotId}/connection` | Robot → Backend | khi kết nối; mất điện thì Mosquitto tự gửi (last will) | 1 / **có** |

`robotId` = mã robot trong hệ thống, ví dụ `MED-01`, `SUP-01`.
Toạ độ: mét, `x` hướng đông, `y` hướng bắc, gốc theo bản đồ tầng (xem `simulator/map/F2.json`).

## 1. `order` — giao chuyến

```json
{
  "orderId": "T-0012",
  "commandId": "8c1d…",
  "robotId": "MED-01",
  "mapVersionId": "…",
  "stops": [
    { "seq": 1, "nodeId": "F2-PHARM",  "action": "PICKUP",  "taskIds": ["NV-0101"] },
    { "seq": 2, "nodeId": "F2-WARD-A", "action": "DELIVER", "taskIds": ["NV-0101"] }
  ],
  "path": [
    { "nodeId": "F2-CS-PH",    "x": 11.0, "y": 33.0 },
    { "nodeId": "F2-PHARM",    "x": 11.0, "y": 25.8, "stopSeq": 1 },
    { "nodeId": "J:F2-PHARM",  "x": 11.0, "y": 22.0 },
    { "nodeId": "J:F2-WARD-A", "x": 27.0, "y": 22.0 },
    { "nodeId": "F2-WARD-A",   "x": 27.0, "y": 25.8, "stopSeq": 2 }
  ],
  "returnPath": [
    { "nodeId": "F2-WARD-A",   "x": 27.0, "y": 25.8 },
    { "nodeId": "J:F2-WARD-A", "x": 27.0, "y": 22.0 },
    { "nodeId": "J:F2-PHARM",  "x": 11.0, "y": 22.0 },
    { "nodeId": "F2-PHARM",    "x": 11.0, "y": 25.8 },
    { "nodeId": "F2-CS-PH",    "x": 11.0, "y": 33.0 }
  ],
  "compartments": [ { "slot": 1, "taskId": "NV-0101", "item": "TH-PARA", "qty": 20, "expectedKg": 0.2 } ],
  "issuedAt": "2026-12-02T03:00:00+00:00"
}
```

- `stops`, `compartments`: **đã có** trong code backend (Hải, 20/11).
- `commandId` (v0.9): mã dòng outbox; robot trả `COMMAND_DONE {command: "ORDER", commandId}` khi nhận. Gửi lại cùng `commandId`
  hoặc cùng `orderId` với chuyến đang chạy thì robot không chạy lại, chỉ trả lại `COMMAND_DONE`.
- `path` (v1.0, chính thức): mọi điểm robot đi qua theo đường ngắn nhất backend tính trên bản đồ đã phát hành, **không đi qua
  đoạn đang khoá**; bắt đầu ở trạm nhà. Robot đang đứng xa trạm (vừa được đưa về hoạt động giữa hành lang) thì bắt đầu ở một đầu của
  đoạn hành lang nó đang đứng (02/01/2027). Điểm dừng có `stopSeq` khớp `stops.seq`. Toạ độ theo mét, như `map/<tầng>.json`.
- `returnPath` (v1.0): đường từ điểm dừng cuối về trạm nhà. Robot dùng khi xong điểm cuối mà đang đứng ở điểm đầu của `returnPath`
  (sai lệch < 0,5 m); nếu không (vd sau `SKIP`) thì tự tìm đường về.
- Không có `path` (backend không tìm được đường, hoặc lệnh cũ): robot tự tìm đường trên `map/<tầng>.json`. Backend không phát chuyến
  khi có điểm dừng không tới được (`MAP_NO_ROUTE`), nên trường hợp này chỉ còn ở lệnh giao lại B1 và `RETURN`.

- `stops[].action`: `PICKUP` lấy, `DELIVER` giao, `ROUTE_POINT` điểm tuyến. Backend gửi `DELIVER`; `DROP` là tên cũ (tên trong
  database), hai bên vẫn nhận nếu gặp và hiểu là `DELIVER`. Robot coi mọi giá trị không bắt đầu bằng `PICK` là không phải điểm lấy.
  `RETURN` (v0.8): mang hàng giao hụt về điểm lấy, chỉ tới bằng lệnh `RETURN` (bảng dưới), không có trong `order` ban đầu.
- `stops[].timeoutSec` (tuỳ chọn): chờ cảm biến tối đa bao lâu ở điểm này. Backend luôn gửi: `PICKUP` = setting
  `Pickup.LoadingSeconds` (60 s); `DELIVER` = `WaitTimeoutSec` lớn nhất của loại nhiệm vụ ở điểm; `RETURN` = 60 s.
  Bỏ trống → robot tính theo loại hàng (mã bắt đầu `TH` 180 s, `VT` 300 s, `MAU` 120 s — Prototype v8.2), `RETURN` 60 s.
- `stops[].graceSec` (chỉ `DELIVER`): hết giờ rồi, chờ Operator thêm bao lâu trước khi robot tự đi (A1_GRACE, mặc định 120 s).
  `PICKUP` không có `graceSec` (v0.8): hết giờ thì robot chờ Operator tới khi có `CONFIRM` hoặc `EXTEND` (A5).
- `stops[].departSec` (chỉ `DELIVER`, v0.8): ngăn đã trống mà không ai bấm nút thì robot tự đi sau bấy nhiêu giây (A2, mặc định 15).

**Lệnh điều khiển** (cùng topic `order`, có trường `command`):

| Lệnh | Khi nào (nút trên màn Operator) | Robot làm gì |
|---|---|---|
| `{ "command": "STOP", "by": "OPERATOR" }` | "Dừng khẩn" (v1.4); không có `by`: backend dừng robot vì sự cố | đứng yên ngay, `status: ERROR`, `error: OPERATOR_STOP`, giữ lệnh đang dở; đang chờ ở điểm dừng thì đồng hồ chờ cũng dừng |
| `{ "command": "RESUME", "by": "OPERATOR" }` | "Chạy tiếp"; sự cố: cho robot chạy tiếp (v1.4) | chạy tiếp lệnh đang dở. Đang dừng khẩn do người bấm mà `RESUME` không có `by` thì vẫn đứng yên, chỉ trả `COMMAND_DONE` |
| `{ "command": "CANCEL", "robotId": "MED-01" }` | Huỷ chuyến; sự cố: giao lại cho robot khác, về hàng chờ, giao tay xong, bảo trì, sạc | dừng tại chỗ, về `IDLE`, xoá lỗi (v0.7) |
| `{ "command": "CONFIRM", "robotId": "MED-01" }` | "Đã lấy hàng" / "Cho đi tiếp" | thôi chờ cảm biến, đi tiếp (`STOP_DONE` với `by: OPERATOR`) |
| `{ "command": "EXTEND", "robotId": "MED-01", "seconds": 120 }` | "Chờ thêm" (sau khi hết giờ) | chờ cảm biến thêm `seconds` giây |
| `{ "command": "RECOVER", "robotId": "MED-01" }` | "Đã xử lý sự cố" (người tới thay/sạc pin tại chỗ) | hết `ERROR`, pin ≥ 60%, chạy tiếp lệnh đang dở |
| `{ "command": "FAULT", "fault": "BATTERY", "value": 12 }` | **chỉ để test/demo** | pin tụt còn `value`% |
| `{ "command": "FAULT", "fault": "OFFLINE", "seconds": 25 }` | **chỉ để test/demo** | rớt mạng `seconds` giây, robot vẫn chạy lệnh đang có |
| `{ "command": "FAULT", "fault": "OBSTACLE", "seconds": 12 }` | **chỉ để test/demo** (v0.8) | đứng yên, `status: ERROR`, `error: OBSTACLE`. `seconds > 0`: tự vượt sau bấy nhiêu giây, gửi `RECOVERED {error: OBSTACLE}` rồi chạy tiếp; `0`: chờ `RESUME`, `RECOVER` hoặc `CANCEL` |
| `{ "command": "BUTTON", "robotId": "MED-01" }` | y tá bấm nút trên robot (v0.8; y tá giả gửi) | điểm giao, ngăn đã trống: đi ngay (`STOP_DONE` có `button: true`) |
| `{ "command": "RETURN", "orderId": "CH-100", "addStop": { "seq": 3, "nodeId": "F2-PHARM", "action": "RETURN", "taskIds": ["NV-0101"], "timeoutSec": 60 } }` | backend, khi điểm giao cuối xong mà còn hàng giao hụt trên robot (v0.8) | xem dưới |
| `{ "command": "CHARGE", "robotId": "MED-01" }` | Operator bấm "Sạc"; sự cố: "Giao tay xong, robot về sạc", "Sạc" (v0.9) | bỏ lệnh đang có, xoá lỗi, `RETURNING` về trạm (không dừng vì pin thấp trên đường), tới trạm thì luôn `CHARGING`, sạc tới 100% và ít nhất 5 s rồi `IDLE` (v1.2) |
| `{ "command": "SUSPEND", "robotId": "MED-01" }` | "Tạm ngưng" (v1.1) | làm nốt chuyến đang có rồi về trạm như thường; không nhận `order` mới (bỏ qua, vẫn trả `COMMAND_DONE`) |
| `{ "command": "MAINTENANCE", "robotId": "MED-01" }` | "Gửi bảo trì" (v1.1; backend chỉ gửi khi robot không có chuyến) | bỏ lệnh đang có, thôi sạc, đứng yên tại chỗ `IDLE`, xoá lỗi; không nhận `order` mới |
| `{ "command": "ACTIVATE", "robotId": "MED-01" }` | "Kích hoạt lại", "Đưa về hoạt động" (v1.1) | nhận `order` như thường; đang `ERROR` thì bỏ lệnh dở, về `IDLE`, xoá lỗi; đang đứng ngoài trạm thì về trạm, không đứng chắn lối (v1.4), pin dưới 70% thì sạc (v1.3) |
| `{ "command": "SKIP", "orderId": "CH-100", "stopSeqs": [3, 4] }` | backend, khi bỏ điểm giao của chuyến đang chạy ("Đi với phần đã có", v0.9) | không ghé các điểm đó, tìm lại đường qua các điểm còn lại; hết điểm thì về trạm. `orderId` khác chuyến đang chạy thì bỏ qua |

**`addStop` (lệnh `RETURN`, v0.8).** Robot nhận khi `orderId` trùng lệnh đang chạy, kể cả khi đã xong điểm cuối và đang `RETURNING`:
- đang ở điểm dừng cuối hoặc đang tới đó: nối đường tới `nodeId` sau điểm cuối;
- đang `RETURNING`: bỏ đường về trạm, `status: MOVING`, đi tới `nodeId` trước;
- lệnh có `path` (v1.0, từ điểm dừng cuối tới `nodeId`): đi đúng theo `path`, rồi về trạm theo `returnPath` kèm theo; không có `path`
  thì robot tự tìm đường trên bản đồ; điểm `seq` đã có thì bỏ qua (lệnh lặp);
- `orderId` khác lệnh đang chạy (robot đã về trạm) thì bỏ qua; backend coi điểm `RETURN` là bỏ qua khi chuyến xong.

Ở điểm `RETURN` robot chờ các ngăn trong `taskIds` **trống** tối đa `timeoutSec`; không có `NOT_RECEIVED`, không có nút bấm.
Trống → `STOP_DONE by: SENSOR`; hết giờ → `STOP_DONE by: TIMER` (hàng vẫn trên robot). Cả hai có `action: "RETURN"`. Rồi về trạm.

Backend gửi các lệnh trên trên topic `command` với `commandId` (v0.7); robot xử lý giống trên `order`. Sự cố dùng: A1 "Cho robot đi tiếp"
và A5 "Đi với phần đã có" → `CONFIRM`; A1 "Chờ thêm 2 phút" → `EXTEND 120`; A5 "Chờ thêm" → `EXTEND 60`; `/dev/scenarios` B5 →
`FAULT OFFLINE 60`, B6 → `FAULT BATTERY 15`, B6 pin 8% → `FAULT BATTERY 8`. Robot báo lỗi, không còn đường → `STOP`; cho chạy tiếp → `RESUME`.
Vật cản: robot đã tự đứng nên backend không gửi `STOP`; Operator bấm "Đường đã thông" → `RESUME` `by: OPERATOR` (robot xoá `OBSTACLE`).
Robot đang chờ người gỡ vật cản mà bị dừng khẩn: một `RESUME` của Operator gỡ cả hai, robot gửi `RECOVERED {error: OBSTACLE}` rồi chạy tiếp.

## 1d. Bên nào đếm giờ (v0.8)

| Bộ đếm | Bên đếm (chuẩn) | Bên kia |
|---|---|---|
| A1: hết giờ chờ khoa lấy hàng (`timeoutSec` của `DELIVER`) | **Robot** | Backend gửi số giây, tạo sự cố khi nhận `NOT_RECEIVED` |
| A1_GRACE: chờ Operator 2 phút rồi tự đi (`graceSec`) | **Robot** | Backend đóng sự cố khi nhận `DELIVERY_FAILED` |
| A2: tự đi sau 15 giây khi không ai bấm nút (`departSec`) | **Robot** | Backend ghi thông báo khi `STOP_DONE` có `button: false` |
| A5: hết giờ xếp hàng ở điểm lấy (`timeoutSec` của `PICKUP`) | **Robot** | Backend tạo sự cố khi nhận `PICKUP_SHORT`; không có hạn chờ Operator |
| `RETURN`: chờ dỡ hàng 60 giây | **Robot** | — |
| Mất kết nối 4 giây (B5, setting `Robot.HeartbeatTimeoutSeconds`) | **Backend**, theo giờ nhận `state` | Mosquitto last will chỉ báo sớm `OFFLINE`; sự cố vẫn chờ đủ 4 giây |
| Mất broker (`BROKER_DOWN`) | **Backend** | Một sự cố cho cả hệ thống, không tạo `DISCONNECTED` từng robot |

Backend không đếm lại các bộ đếm của robot: robot mất kết nối thì sự cố B5 tự lo; hết giờ ở điểm dừng chỉ tính khi robot báo.

## 1c. Sự cố (WF-04)

| Sự cố | Robot làm gì | Backend thấy gì |
|---|---|---|
| **Pin ≤ 15%** khi đang làm việc | chạy tiếp | event `BATTERY_LOW` (1 lần) |
| **Pin ≤ 10%** khi đang làm việc (hết pin giữa đường) | **dừng tại chỗ**, giữ hàng trong ngăn, chờ người | `status: ERROR`, `error: BATTERY_CRITICAL`; event `BATTERY_CRITICAL` có `x, y, cargo[{slot, taskId}]` |
| **Mất mạng** | vẫn chạy lệnh đang có (robot tự hành), không báo về được; giữ lại mọi `event` (v1.3) | hết `state` → >4 s coi mất kết nối; ~15 s sau Mosquitto gửi `connection: OFFLINE`; có mạng lại → `ONLINE`, các `event` đã giữ, rồi `state` như bình thường |
| **Bị chắn đường** | 60 giây không tiến thêm được 0,5 m về điểm kế thì dừng; 20 giây sau tự thử lại **một lần**, vẫn kẹt ở đúng chỗ đó thì đứng chờ người (v1.4) | `status: ERROR`, `error: OBSTACLE`; thử lại thì event `RECOVERED {error: OBSTACLE}`; chờ người thì cần `RESUME`, `RECOVER` hoặc `CANCEL` |

Gợi ý backend: `BATTERY_CRITICAL` → tạo sự cố, Operator chọn **cứu tại chỗ** (gửi `RECOVER`) hoặc **chuyển việc cho robot khác**
(huỷ chuyến này, tạo chuyến mới từ vị trí `x, y` của robot hỏng — hàng trong `cargo`).

## 1b. Robot chờ ở điểm dừng — CẢM BIẾN NGĂN HÀNG

Mỗi ngăn có 1 cảm biến: **có hộp hàng / trống**. Robot biết việc nào ở ngăn nào nhờ `compartments` trong lệnh.

| Điểm dừng | Robot chờ tới khi | Hết `timeoutSec` | Hết thêm `graceSec` mà Operator im lặng |
|---|---|---|---|
| `PICKUP` | các ngăn của việc ở điểm này **CÓ HÀNG** | event `PICKUP_SHORT`, đèn đỏ | event `PICKUP_FAILED`, robot đi tiếp |
| `DELIVER` | các ngăn của việc ở điểm này **TRỐNG** | event `NOT_RECEIVED`, đèn đỏ | event `DELIVERY_FAILED`, robot đi tiếp, **hàng mang về** |

Cảm biến xác nhận đủ → event `STOP_DONE` (`by: SENSOR`) → chờ 1,5 s (đóng ngăn) → robot rời điểm dừng.
Lệnh **không có** `compartments` (vd gửi tay) → robot đứng cứng 5 giây như v0.1.

**Hàng cũ (v1.4).** Ngăn đang có hàng lúc nhận `order` mới thì đó là hàng của chuyến trước chưa ai lấy ra: `state.compartments[].taskId` vẫn
ghi việc cũ, và ở điểm `PICKUP` ngăn đó **chưa tính là có hàng**. Người ở điểm lấy bỏ hàng cũ ra (cảm biến thấy trống) rồi đặt hàng mới vào
thì robot mới đi. Riêng đúng việc đó ở đúng ngăn đó thì tính là đã có hàng.

**Ý nghĩa cho backend:** rời `AT_STOP` ở điểm `PICKUP` = đã lấy đủ hàng; rời `AT_STOP` ở điểm `DELIVER` = ngăn đã
trống — nay là do **cảm biến đo thật**, không còn là đoán theo thời gian. Muốn biết chính xác thì nghe event `STOP_DONE`.

## 2. `state` — robot báo cáo mỗi giây

```json
{
  "robotId": "MED-01", "ts": "2026-11-21T03:15:03Z", "floor": "F2",
  "x": 19.4, "y": 22.0, "theta": 0.0,
  "battery": 82, "speed": 0.95,
  "status": "MOVING", "orderId": "T-0012",
  "nextNodeId": "J:F2-WARD-A", "atStopSeq": null, "atNodeId": null, "synced": true, "error": null, "stoppedBy": null,
  "compartments": [ { "slot": 1, "occupied": true, "taskId": "NV-0101" }, { "slot": 2, "occupied": false, "taskId": null } ],
  "wait": null
}
```
Khi đang chờ ở điểm dừng: `"wait": { "stopSeq": 1, "expect": "LOAD", "slots": [1], "phase": "WAITING", "leftSec": 172, "timeoutSec": 180 }`
(`expect`: `LOAD` chờ đặt hàng vào / `UNLOAD` chờ lấy hàng ra; `phase`: `WAITING` → `TIMEOUT` → `CLOSING`; điểm giao có thêm
`DEPARTING` giữa ngăn trống và `CLOSING`, `leftSec` là số giây còn lại trước khi tự đi, v0.8).

| Trường | Ý nghĩa |
|---|---|
| `status` | `IDLE` rảnh · `MOVING` đang đi · `AT_STOP` đang ở điểm dừng · `RETURNING` đang về trạm · `CHARGING` đang sạc · `ERROR` lỗi |
| `atStopSeq` | đang đứng ở điểm dừng số mấy (khi `AT_STOP`), còn lại `null` |
| `atNodeId` | mã điểm đang dừng (khi `AT_STOP`), còn lại `null` |
| `synced` | `false` = vừa khởi động, chưa có trạng thái đầu (mục 2c); robot không gửi trường này được coi là `true` |
| `error` | mã sự cố khi `status = ERROR`: `BATTERY_CRITICAL`, `OPERATOR_STOP`, `OBSTACLE` (v0.8) hoặc mã lỗi khác; còn lại `null` |
| `stoppedBy` | `"OPERATOR"` khi robot đang dừng khẩn do người bấm (v1.4); còn lại `null` |
| `theta` | hướng mặt robot (radian): 0 = đông, π/2 = bắc |
| `battery` | % pin (số nguyên) |

Backend giữ tin mới nhất trong bộ nhớ và đẩy SignalR ngay. Database: một dòng `TelemetrySnapshots` khi `status` đổi, tối đa
một dòng mỗi 30 giây mỗi robot, giữ 7 ngày; bảng `Robots` ghi khi đổi trạng thái hoặc kết nối, còn lại tối đa 30 giây một lần.
Heartbeat tính theo giờ backend **nhận** tin. Tin có `ts` cũ hơn tin trước thì bỏ.
**Quá 4 giây không nhận được `state` → coi robot mất kết nối.** Cộng thêm tối đa 1 giây tới lần kiểm kế tiếp, web báo trong 5 giây (NFR-02).

**Toạ độ trên web:** `x_px = x × 10`, `y_px = (chiều cao bản đồ − y) × 10` (F2: cao 44 m). Ví dụ `F2-PHARM` (11,0; 25,8) → (110; 182).
Chỉ backend đổi; robot luôn dùng mét.

## 2c. Trạng thái đầu giữa database và robot

1. Robot (simulator) khởi động thì gửi `state` với `synced: false`. Pin và `status` trong tin này là giá trị mặc định: backend
   **không** dùng và không ghi; vị trí và heartbeat vẫn dùng.
2. Backend thấy `synced: false` thì gửi trên topic `command`, lặp lại sau 5 giây nếu robot chưa nhận:

   ```json
   { "commandId": "uuid", "command": "INIT", "issuedAt": "2026-11-30T03:00:00Z", "battery": 86, "status": "IDLE", "mode": "ACTIVE" }
   ```

   `battery` là pin trong database; `status` là `CHARGING` nếu database ghi CHARGING, còn lại `IDLE`. `mode` (v1.1): `MAINTENANCE`
   nếu database ghi bảo trì, `SUSPENDED` nếu đang tạm ngưng hoặc chờ tạm ngưng, còn lại `ACTIVE`; thiếu thì coi là `ACTIVE`.
3. Robot nhận `INIT` **một lần** mỗi lần khởi động và chỉ khi chưa nhận `order`; sau đó gửi `synced: true` và `COMMAND_DONE`.
   `INIT` tới muộn thì không đổi gì, chỉ trả `COMMAND_DONE`. Nhận `order` trước thì robot tự thành `synced: true`.
4. Từ lúc `synced: true`, **robot là chuẩn** cho vị trí, pin, trạng thái đang làm và cảm biến ngăn. **Database là chuẩn** cho
   chuyến, nhiệm vụ, tạm ngưng và bảo trì.
5. Backend khởi động lại khi robot đang chạy: robot vẫn `synced: true` nên không có `INIT`, pin không bị đặt lại.
6. Database còn chuyến đang chạy mà robot vừa khởi động (không có lệnh): backend **không** tự gửi lại `order` và không tự huỷ.
   Backend mở **một** sự cố `FAULT` (xử lý như robot hỏng, B1/B2) cho chuyến đó ngay khi nhận `state` đầu tiên có `synced: false`;
   robot chuyển `ERROR`, Operator chọn trên màn Sự cố: cử người giao tay, giao lại robot khác hoặc đưa về hàng đợi. Chuyến cũ kết thúc
   (`ABORTED`), robot hết giữ chuyến. Robot không có chuyến khởi động lại thì không mở sự cố. (Từ 12/12/2026; trước đó chuyến treo mãi.)
   Đã giao hết, trên xe không còn hàng, chỉ còn đường về trạm: chuyến kết thúc luôn (`COMPLETED`), không mở sự cố (24/12/2026).

## 2b. `event` — chuyện xảy ra một lần

```json
{ "robotId": "MED-01", "ts": "2026-11-22T02:04:31Z", "type": "SLOT", "slot": 1, "occupied": true, "distanceM": 0.01, "taskId": "NV-0101" }
```

| `type` | Thêm trường | Nghĩa |
|---|---|---|
| *(mọi loại)* | `orderId` | chuyến đang làm, `null` nếu không có |
| `SLOT` | `slot, occupied, distanceM, taskId` | cảm biến ngăn đổi trạng thái (đã chống nhiễu) |
| `STOP_DONE` | `stopSeq, by (SENSOR/OPERATOR/TIMER), action (PICKUP/DELIVER/RETURN), taskIds`; điểm giao `by: SENSOR` có `button` (v0.8) | xong điểm dừng, robot sắp đi |
| `PICKUP_SHORT` / `NOT_RECEIVED` | `stopSeq, taskIds` | hết giờ chờ → hiện cảnh báo cho Operator |
| `DELIVERY_FAILED` | `stopSeq, taskIds` | hết `graceSec`, Operator không xử lý → robot tự đi tiếp, hàng mang về |
| `PICKUP_FAILED` | `stopSeq, taskIds` | chỉ robot cũ có `graceSec` ở điểm lấy gửi; backend xử lý như "Đi với phần đã có" |
| `BATTERY_LOW` | `battery, orderId` | pin ≤ 15% khi đang làm việc |
| `BATTERY_CRITICAL` | `battery, orderId, x, y, cargo[{slot, taskId}]` | pin ≤ 10% → robot dừng tại chỗ chờ người |
| `RECOVERED` | `error` | người đã xử lý (lệnh `RECOVER`), hoặc robot tự vượt vật cản (`error: OBSTACLE`), robot chạy tiếp |
| `COMMAND_DONE` | `command, commandId` | robot đã nhận và làm phần tức thời của lệnh có `commandId` (mọi lệnh, `order` là `command: "ORDER"`, v0.9). Lệnh trùng → gửi lại |

**Mất mạng thì không bỏ `event` (v1.3).** Robot giữ lại theo thứ tự, `ts` là giờ chuyện **xảy ra**; có mạng lại thì gửi hết trước `state`
đầu tiên, nên backend biết "đã giao xong" trước khi thấy "đang rảnh ở trạm". `state` thì không gửi bù, chỉ cần tin mới nhất.

## 2d. Backend xử lý sự kiện

`orderId` phải là chuyến đang chạy của đúng robot; lệnh gửi tay (không có chuyến) chỉ cập nhật ngăn. Ngoại lệ là chuyến đã đóng, xem cuối mục.

| Nhận | Backend làm |
|---|---|
| `state` chuyển sang `AT_STOP` | ARRIVED: điểm dừng đã tới, chuyến bắt đầu |
| `SLOT` | ghi `RobotCompartments`; ngăn trống tại đúng điểm giao → nhiệm vụ COMPLETED |
| `STOP_DONE` ở điểm lấy | nhiệm vụ IN_PROGRESS, điểm dừng DONE; đóng sự cố A5 đang mở |
| `STOP_DONE` ở điểm giao | nhiệm vụ COMPLETED, điểm dừng DONE; nếu `by: OPERATOR` thì ngăn còn hàng tính là DELIVERY_FAILED. Đóng sự cố A1 đang mở; `button: false` → thông báo A2. Điểm giao cuối xong mà còn hàng hụt → thêm điểm `RETURN`, gửi lệnh `RETURN` |
| `STOP_DONE` ở điểm `RETURN` | hàng hụt đã về điểm lấy (`ReturnedAt`), nhiệm vụ vẫn DELIVERY_FAILED; Operator giao lại hoặc huỷ |
| `NOT_RECEIVED` | sự cố A1 (đề xuất "Cho đi tiếp"), một sự cố mỗi robot |
| `DELIVERY_FAILED` | đóng sự cố A1; nhiệm vụ DELIVERY_FAILED, hàng còn trên robot |
| `PICKUP_SHORT` | sự cố A5 (đề xuất "Chờ thêm") |
| `PICKUP_FAILED` | đóng A5 như "Đi với phần đã có": nhiệm vụ thiếu về RESCHEDULED |
| `BATTERY_LOW` | khi có chuyến và robot chưa có sự cố mở: cảnh báo B6 |
| `BATTERY_CRITICAL` | sự cố hỏng B6C, robot ERROR; đóng cảnh báo B6 nếu có |
| `state` sang `ERROR` với `error: OBSTACLE` | sự cố vật cản, robot tự thử 3 lần; `RECOVERED {error: OBSTACLE}` → lần thử kế thành công; đã hết 3 lần mà chưa cử ai thì sự cố tự đóng, robot chạy tiếp; cử người rồi thì `STOP` giữ robot lại (v1.4) |
| `state` sang `ERROR` với mã khác (không phải `OPERATOR_STOP`, `BATTERY_CRITICAL`) | sự cố hỏng `FAULT` |
| quá 4 giây không có `state` | sự cố `DISCONNECTED` (B5); tự đóng khi robot báo lại. Operator "Coi như robot hỏng" thì phải trả lời hàng đang ở đâu, vì tin cuối của robot có thể đã cũ (v1.3) |
| `COMMAND_DONE` | dòng outbox `commandId` của đúng robot → `DELIVERED` (mục 2e) |
| `state` sang `IDLE`/`CHARGING` từ trạng thái khác (không riêng `RETURNING`: robot về tới trạm trong lúc mất mạng, v1.3) | chuyến COMPLETED nếu mọi điểm dừng đã xong; chỉ còn điểm `RETURN` chưa làm thì điểm đó SKIPPED. Sang `CHARGING` thì xem mục 4 |
| robot báo rảnh (`IDLE`/`CHARGING`, `orderId: null`) quá 15 giây mà chuyến của nó còn mở (v1.3) | thiếu tin: đóng chuyến nếu mọi điểm dừng đã xong; không thì sự cố `FAULT`, Operator xem hàng còn trong ngăn rồi mới chọn cách xử lý. Chuyến mà `order` còn đang gửi thì chờ mục 2e |
| `state` `CHARGING` khi robot rảnh | mở phiên sạc của hệ thống, robot CHARGING (mục 4) |

Backend giữ phiên MQTT 1 giờ nên không mất `event` khi khởi động lại; nó nối broker **sau khi** đã nạp danh sách robot, nếu không thì
`event` broker trả ngay lúc nối sẽ bị bỏ (v1.3). Sự kiện lặp không đổi gì thêm.

**Tin của chuyến đã đóng (v1.3).** Robot mất mạng bị coi như hỏng, chuyến bị cắt, rồi robot có mạng lại:

- `STOP_DONE by: SENSOR` ở điểm giao: khoa đã lấy hàng thật → nhiệm vụ COMPLETED và rời hàng chờ. Nếu nhiệm vụ đã giao cho robot khác thì
  mở cảnh báo để Operator kiểm tra, tránh giao hai lần.
- Robot vẫn đang chạy lệnh của chuyến đó → gửi `CANCEL` mới. Nhiệm vụ còn trong ngăn mà đã về hàng chờ thì lấy ra khỏi hàng chờ và mở sự cố
  `FAULT` đề xuất cử người giao tay (hàng không xuất kho lần 2).
- Robot không còn lệnh nào (vừa có mạng đã nhận `CANCEL` broker giữ hộ) nhưng trong ngăn còn hàng (v1.4) → xử lý như dòng trên, không cần
  `CANCEL`. Nhiệm vụ đang chạy trên robot khác, đã giao xong hoặc đã huỷ thì mở cảnh báo để lấy hàng ra trả về kho.
- Chuyến còn mở nhưng đang "coi như hỏng": gửi `STOP` mới, tính lại hàng theo những gì robot vừa báo.

## 2e. Giao lệnh chắc chắn (v0.9)

- Outbox `SENT` chỉ nghĩa là broker đã nhận. Robot trả `COMMAND_DONE` → `DELIVERED`.
- `SENT` quá 15 giây chưa có `COMMAND_DONE` mà robot đang kết nối → gửi lại cùng `commandId` (tối đa 3 lần). Robot mất kết nối thì
  không gửi lại và không đếm: sự cố `DISCONNECTED` lo phần đó.
- **Mất broker (v1.3):** không gửi và không đếm lần nào; `BROKER_DOWN` báo Operator, broker chạy lại thì gửi tiếp theo đúng thứ tự.
- `order` gửi lại chừng nào chuyến còn chờ robot nhận (`DISPATCHED`), không giới hạn giờ (v1.3). Lệnh khác gửi quá 10 phút thì thôi, vì
  robot có thể đã ở chỗ khác.
- Hết 3 lần, hoặc broker từ chối quá `Mqtt:MaxAttempts` lần: dòng `FAILED`. Lệnh làm robot đổi việc (`order`, `STOP`, `CANCEL`, `CHARGE`,
  `SKIP`) → sự cố `FAULT` để Operator xử lý trên màn Sự cố (v1.3; không còn cảnh báo riêng `MQTT_DISPATCH_FAILED`); lệnh khác chỉ ghi nhật
  ký. `INIT` không qua outbox, đã có cơ chế gửi lại riêng (mục 2c).

## 3. `connection`

```json
{ "robotId": "MED-01", "connection": "ONLINE", "ts": "2026-11-21T03:10:00Z" }
```
Retain = có, nên backend khởi động sau vẫn biết ngay robot nào đang online. Robot mất điện đột ngột → Mosquitto tự gửi `"connection": "OFFLINE"`.

Backend: `OFFLINE` → robot mất kết nối ngay; `ONLINE` một mình chưa đủ, robot chỉ được coi là kết nối từ tin `state` kế tiếp.

## 4. Sạc pin (v0.8)

Robot xong chuyến thì tự về trạm; pin dưới 95% thì tự sạc (`CHARGING`), tới 95% thì `IDLE`. Về trạm theo `CHARGE` thì sạc tới 100%
và ít nhất 5 giây (v1.2). Robot rảnh ở trạm mà pin dưới 70% cũng tự sạc tới 95% (v1.3), để luôn đủ pin cho chuyến dài nhất và tuyến định
kỳ. **Robot là chuẩn**, backend theo.
Muốn robot về sạc ngay (đang đứng giữa hành lang, pin thấp) thì backend gửi `CHARGE` (v0.9); phiên sạc QUEUED, robot `CHARGING`
trong database suốt đường về, `RETURNING` hay `IDLE` trước khi tới trạm không đóng phiên:
- robot báo `CHARGING` khi database ghi robot rảnh → backend mở phiên sạc của hệ thống (không có người tạo), robot `CHARGING`, không
  đi chuyến mới cho tới khi sạc xong, nhưng hệ thống đã chọn sẵn chuyến kế cho nó. Chuyến vừa xong mà robot về thẳng `CHARGING` thì phiên
  mở cùng lúc;
- robot báo `IDLE` → phiên sạc COMPLETED, robot `AVAILABLE`, backend gửi `order` cho chuyến kế nếu còn việc chờ.

## 5. Còn phải chốt với backend

1. ~~Robot giao xong thì tự về trạm sạc hay chờ backend ra lệnh về?~~ → **v0.8:** robot tự về và tự sạc, backend theo (mục 4);
   **v0.9:** thêm `CHARGE` cho lúc người dùng gửi robot về sạc.
2. ~~Ở điểm dừng robot chờ tín hiệu gì?~~ → **ĐỀ XUẤT v0.2:** cảm biến ngăn + nút Operator `CONFIRM`/`EXTEND`,
   hết giờ theo v8.2 (mục 1b). Webots đã làm xong, cần Hải đồng ý + làm phía backend (nghe `event`, nút trên FE).
3. ~~Backend có thêm `path` vào `order` không?~~ → **v1.0:** có, kèm `returnPath`; `RETURN` cũng có `path` (mục `order`).
   `SKIP` vẫn để robot tự tìm lại đường.
