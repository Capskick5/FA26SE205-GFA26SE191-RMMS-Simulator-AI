# Hợp đồng API — Backend ↔ AI Scheduler (v0.4, 02/01/2027)

AI Scheduler là dịch vụ HTTP chạy cạnh backend (demo: `http://127.0.0.1:8000`, cấu hình backend `Ai:BaseUrl`).
AI **không** đọc DB, **không** biết Webots/MQTT: chỉ nhận dữ liệu → trả lời robot nào đi chuyến nào. Backend giữ toàn quyền quyết định.
Cách tính chuyến và luật ghép (BR-10, 11, 13) theo `optimize`, `evaluate`, `bestSeq`, `fits` của `src/legacy/engine.js` (frontend).

**v0.4 (02/01/2027, điều phối liên tục):** không còn bước lập kế hoạch rồi phát lệnh. Đơn nằm chung một hàng chờ; robot nào đi được hoặc
sắp về thì backend hỏi AI chuyến kế cho robot đó, robot sẵn sàng là đi.
- `robots[]` có cả robot **sắp về**: thêm `availableAt` (lúc đi được; không có = đi được ngay). AI giao việc cho chúng như robot rảnh.
- `tasks[].earliest`: việc hẹn giờ, không được giao trước lúc này. `tasks[].robotId`: robot Operator đã chọn.
- Chỉ còn hai mức ưu tiên `NORMAL`, `URGENT`.
- Mục tiêu tầng 0 đếm **việc phải đi** bị để lại: việc khẩn và việc Operator đã chọn robot.
- Việc để lại cũng tính quãng đường: xe rảnh không đứng không khi còn việc chở được.
- Cấu hình mới `askAgainSeconds` (15).

**v0.3 (22/12):** AI làm **nhiều hơn** engine.js ba việc, nên kế hoạch có thể khác bản web mô phỏng: việc khẩn luôn đi trước (mục 4,
tầng 0), kiểm pin cho cả chuyến đi lẫn về (mục 3), và bước sửa dần có thêm "thay chỗ". Backend gửi thêm `batteryPerMeter`,
`reserveBattery`, và `deadline` cho cả việc không ghi hạn. Trường mới trong `score`: `draftUrgentWaiting`, `urgentWaiting`.

| Gọi | Để làm gì |
|---|---|
| `GET /health` | kiểm tra AI còn sống → `{"status":"ok"}` (chỉ để hiển thị) |
| `POST /plan` | gửi việc chờ + robot rảnh + robot bận + khoảng cách của **một tầng** → nhận kế hoạch |

**Backend gọi khi** tầng có việc chờ và có robot đi được hoặc sắp về, mỗi lần có gì đổi: đơn mới, đơn sửa hay huỷ, đơn bị trả về hàng chờ,
robot đổi trạng thái, Operator giữ đơn hoặc chọn robot; không có gì đổi thì 15 giây hỏi lại một lần. Câu trả lời chỉ là **dự định**: robot
đi được mới đi, tới lúc đó backend kiểm lại mọi luật rồi mới gửi lệnh. Việc chưa tới lượt thì cứ trả ở `unassigned`, lần hỏi sau xét lại.
**AI lỗi, tắt, trả 4xx/5xx, JSON sai, quá `Ai:TimeoutSeconds` (5 giây), hoặc kế hoạch phạm BR-10/11/13 hay robot không đủ pin cho cả
chuyến (BR-12) → backend dùng thuật toán dự phòng BR-15** (việc khẩn trước, rồi điểm ưu tiên cao trước; mỗi robot rảnh 1 chuyến 1 việc),
ghi nguồn `FALLBACK` và mở **một** sự cố `AI_DOWN`.
Lần sau AI trả kế hoạch dùng được thì backend tự đóng sự cố đó (dòng thời gian "AI dispatcher phản hồi lại, tự đóng sự cố").
`aiDown` của `/dev/state` (môi trường Development) giả lập AI tắt: backend không gọi HTTP.

## 1. Yêu cầu `POST /plan`

```json
{
  "now": "2026-12-05T08:00:00Z",
  "config": { "priorityWeight": { "NORMAL": 1, "URGENT": 6 }, "graceSeconds": 300, "beta": 0.005,
              "serviceSeconds": 60, "minBattery": 20, "batteryPerMeter": 0.15, "reserveBattery": 15 },
  "robots": [
    { "robotId": "MED-01", "type": "MED_CART", "node": "F2-CS-PH", "battery": 95, "speed": 1.0, "slots": 4 },
    { "robotId": "MED-02", "type": "MED_CART", "node": "F2-CS-PH", "battery": 88, "speed": 1.0, "slots": 4,
      "availableAt": "2026-12-05T08:01:20Z" }
  ],
  "busyRobots": [
    { "robotId": "MED-06", "type": "MED_CART", "node": "F2-CS-PH", "speed": 1.0, "slots": 4,
      "availableAt": "2026-12-05T08:06:30Z" }
  ],
  "tasks": [
    { "taskId": "NV-0101", "priority": "URGENT", "robotType": "MED_CART",
      "pickup": "F2-PHARM", "dropoff": "F2-WARD-B", "slots": 1, "deadline": "2026-12-05T08:15:00Z" },
    { "taskId": "NV-0102", "priority": "NORMAL", "robotType": "MED_CART",
      "pickup": "F2-PHARM", "dropoff": "F2-PEDS", "slots": 1, "deadline": "2026-12-05T09:00:00Z",
      "earliest": "2026-12-05T08:50:00Z", "robotId": "MED-02" }
  ],
  "distances": { "F2-CS-PH": { "F2-PHARM": 7.2, "F2-WARD-B": 39.6 }, "F2-PHARM": { "F2-WARD-B": 32.4 } }
}
```

| Trường | Ý nghĩa | Backend lấy từ đâu |
|---|---|---|
| `robots[]` | robot **được giao chuyến kế**: đi được ngay, hoặc đang về trạm, đang sạc; đang kết nối, không tạm ngưng, pin ≥ `Battery.MinDispatchPercent` | `PlanningContext.Next` |
| `robots[].availableAt` | lúc robot đi được. Bỏ trống = đi được ngay | ước theo chuyến đang chạy và thời gian sạc |
| `robots[].node` | **nhà** của robot (trạm sạc gốc): robot xuất phát và quay về đây | trạm sạc gốc → `MapNodeCode` |
| `robots[].battery` | % pin lúc đi được; robot chỉ nhận chuyến khi đủ đi hết và còn dư (mục 3) | `Robots.Battery` |
| `robots[].speed` | m/s | `RobotTypes.SpeedMs` |
| `robots[].slots` | số ngăn (BR-11) | loại robot |
| `busyRobots[]` | (tuỳ chọn) robot cùng tầng còn đang giao hàng, sẽ rảnh lúc `availableAt`; **chỉ dùng để ước giờ giao cho việc phải chờ**, AI không giao việc cho chúng | `PlanningContext.Robots` có `AvailableAt` |
| `tasks[]` | nhiệm vụ PENDING/RESCHEDULED của tầng | bảng Missions |
| `tasks[].priority` | `NORMAL` / `URGENT` (chuỗi khác → trọng số 1) | |
| `tasks[].robotType` | loại robot chở được (BR-13) | loại nhiệm vụ → loại robot |
| `tasks[].pickup` | điểm lấy hàng; mọi việc trong một chuyến phải cùng điểm lấy (BR-10) | quy tắc điểm lấy hàng |
| `tasks[].deadline` | giờ hẹn; bỏ trống/null → AI coi là việc không có hạn, không bao giờ tính trễ | giờ hẹn của đơn; đơn không hẹn giờ → giờ tạo + 15 phút (khẩn), 60 phút (thường), `Scheduler.*DueMinutes`. Chỉ để xếp lịch: web và báo cáo vẫn coi là không hẹn giờ |
| `tasks[].earliest` | (tuỳ chọn) không được giao trước lúc này | giờ hẹn − `Scheduler.EarlyMinutes` (10 phút); đơn không hẹn giờ thì không gửi. Đơn Operator đã chọn robot cũng không gửi: người đã muốn nó đi |
| `tasks[].robotId` | (tuỳ chọn) chỉ robot này được chở. Robot không có trong yêu cầu (hỏng, nghỉ) thì AI bỏ qua dòng này | `Missions.PinnedRobotId` |
| `distances` | mét giữa mọi cặp điểm có trong yêu cầu (nhà, điểm lấy, khoa; một chiều là đủ). Thiếu cặp = không có đường | **Dijkstra** trên bản đồ tầng đã xuất bản (bỏ cạnh bị chặn) |
| `config` | (tuỳ chọn) đè cấu hình mặc định, xem mục 3 | `SystemSettings` (trọng số, GRACE, β, thời gian dừng, ngưỡng pin, pin mỗi mét, pin dự trữ) |

**Giờ** (`now`, `availableAt`, `deadline`, `earliest`): ISO-8601, có `Z` hoặc độ lệch múi giờ (không có thì AI coi là UTC). Phần lẻ của giây bao nhiêu chữ số cũng được (.NET gửi 7, ví dụ `2026-12-15T13:44:18.6393954Z`); AI chỉ giữ tới micro giây (6 chữ số).

**BR-12:** robot không đổi tầng → mỗi lần gọi chỉ gửi **một tầng**; backend gọi riêng cho từng tầng.

## 2. Trả về

```json
{
  "plans": [
    { "robotId": "MED-01", "taskIds": ["NV-0101", "NV-0102"],
      "stops": [
        { "seq": 1, "nodeId": "F2-PHARM",  "action": "PICKUP",  "taskIds": ["NV-0101", "NV-0102"] },
        { "seq": 2, "nodeId": "F2-WARD-B", "action": "DELIVER", "taskIds": ["NV-0101"] },
        { "seq": 3, "nodeId": "F2-PEDS",   "action": "DELIVER", "taskIds": ["NV-0102"] }
      ],
      "distanceM": 98.4, "finishInSec": 334, "queueWaitSec": 0, "cost": { "late": 0, "sum": 9.65 } }
  ],
  "unassigned":    [ { "taskId": "NV-0105", "reason": "chưa tới giờ hẹn: đi bây giờ thì giao quá sớm" } ],
  "skippedRobots": [ { "robotId": "MED-02", "reason": "pin 15% < 20%" } ],
  "explain": [ { "taskId": "NV-0101", "robotId": "MED-01", "priority": "URGENT", "etaSec": 137, "deadlineInSec": 600, "lateSec": 0,
                 "text": "NV-0101 (khẩn) → MED-01, gom chung với NV-0102; giao sau ~2.3 phút, hạn còn 10.0 phút → kịp" } ],
  "score": { "draft": { "late": 0, "sum": 9.65 }, "final": { "late": 0, "sum": 9.65 }, "improvementPct": 0.0,
             "draftUrgentWaiting": 0, "urgentWaiting": 0,
             "draftLateTasks": 0, "lateTasks": 0, "draftDistanceM": 98.4, "finalDistanceM": 98.4,
             "draftFinishSec": 334, "finalFinishSec": 334, "draftQueueWaitSec": 0, "finalQueueWaitSec": 0 },
  "meta":  { "algorithm": "greedy-insertion + local-search (relocate, swap, replace)", "elapsedMs": 1.8, "rounds": 2 }
}
```

- `plans[].stops`: một PICKUP rồi các DELIVER theo thứ tự giao (cùng dạng `stops` của lệnh MQTT, `contracts/mqtt.md`).
  Backend đọc `robotId` và thứ tự `taskIds` trong các DELIVER, kiểm lại BR-10/11/13 rồi tự dựng chuyến, điểm dừng, ngăn.
- `distanceM`: kể cả đoạn về nhà. `finishInSec`: lúc robot về tới nhà (giây tính từ `now`, kể cả thời gian chờ robot sắp về).
- `unassigned`: việc để lượt sau (chưa tới giờ hẹn, chờ robot Operator đã chọn, hết ngăn, khác điểm lấy, không có robot cùng loại, robot
  cùng loại không đủ pin cho cả chuyến, hoặc giao lượt sau tốt hơn).
  `explain` có cả việc chờ (`robotId: null`) với giờ giao **ước tính** theo lượt rảnh của robot cùng loại.
- `lateSec`: giây trễ tính từ hạn, chỉ khi giao muộn hơn hạn + `graceSeconds`; việc không có hạn → `deadlineInSec: null`, `lateSec: 0`.
- `score`: `draft` = bản nháp (bước 2), `final` = sau khi AI sửa dần. `draftUrgentWaiting`, `urgentWaiting` (v0.3): số việc khẩn phải
  chờ lượt sau của hai bản đó. Backend tự chấm lại và so với cách "ai đặt trước đi trước" trên cùng hàng chờ; mỗi lần robot rời trạm ghi
  một dòng `DispatchPlans` (`AverageDeliverySec`, `BaselineAverageDeliverySec`, `LateMinutes`, `BaselineLateMinutes`).
- `trace`: nhật ký từng bước AI nghĩ (để xem), backend bỏ qua.

## 3. Cấu hình

| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `priorityWeight` | `{"NORMAL": 1, "URGENT": 6}` | 1 phút trễ việc khẩn nặng bằng 6 phút trễ việc thường |
| `graceSeconds` | 60 | giao trong vòng từng này giây sau giờ hẹn vẫn là kịp (GRACE). Backend gửi 300 (`Scheduler.GraceSeconds`) |
| `beta` | 0.005 | β: hệ số quãng đường (mét) trong tầng 2 |
| `serviceSeconds` | 60 | đứng ở mỗi điểm dừng (điểm lấy và mỗi khoa) |
| `speedFactor` | 1.0 | tốc độ thực / tốc độ danh nghĩa |
| `onePickupPerTrip` | `true` | BR-10: một chuyến lấy hàng ở một điểm, lấy hết rồi mới giao |
| `pickupOneAtATime` | `false` | (tuỳ chọn, frontend không có) điểm lấy hàng phục vụ 1 robot một lúc |
| `minBattery` | 20 | dưới % này robot không nhận việc |
| `batteryPerMeter` / `reserveBattery` | 0 / 10 | kiểm pin cho **cả chuyến, kể cả đường về nhà**: pin ≥ mét × `batteryPerMeter` + `reserveBattery`; `batteryPerMeter` 0 = không kiểm. Backend gửi 0.15 và 15 (`Battery.TripPercentPerMeter`, `Battery.TripReservePercent`): robot tốn 0,15% mỗi mét và báo pin yếu ở 15% |
| `nextRoundSeconds` | 600 | robot rảnh mà không được giao: việc chờ phải đợi lượt sau |
| `askAgainSeconds` | 15 | việc hẹn giờ để lại cho robot rảnh thì sớm nhất cũng đi ở lần hỏi kế tiếp: khung giờ đã mở mà còn chần chừ thì bị tính điểm |
| `noRobotSeconds` | 7200 | không robot nào chở được: coi như giao sau 2 giờ |
| `timeLimitSeconds` / `maxRounds` | 1.0 / 30 | giới hạn bước "sửa dần" |

## 4. Cách chấm và luật

**Mục tiêu 3 tầng**, tầng trên bằng nhau mới xét tầng dưới (tầng 1, 2 như `better()` của engine.js, sai số 1e-6):

0. **số việc phải đi mà bị để lại** — ít hơn là tốt hơn: việc khẩn (BR-09) và việc Operator đã chọn robot (v0.4);
1. **trễ** = Σ trọng số × max(0, giờ giao − (hạn + GRACE)) ÷ 60 — nhỏ hơn là tốt hơn;
2. **tổng** = Σ trọng số × (giờ giao − now) ÷ 60 + β × tổng mét.

Tính trên **mọi** việc của tầng: việc có robot lấy giờ giao của chuyến; việc chờ lấy giờ giao ước tính
(robot cùng loại rảnh sớm nhất trong: robot bận theo `availableAt`, robot rảnh không được giao sau `nextRoundSeconds`,
robot có chuyến sau khi về nhà; mỗi lượt đi nhà → điểm lấy → khoa, cộng 2 lần dừng). Việc hẹn giờ giữ sẵn một chỗ đúng khung giờ của nó,
việc khác chen vào khoảng trống trước đó. Việc chờ cũng tính mét vào tầng 2, vì rồi cũng phải có xe chở.

**Chuyến** (runTrip): nhà → điểm lấy (dừng) → các khoa theo thứ tự (hai việc liền nhau cùng khoa dùng chung một lần dừng) → về nhà.
Thứ tự giao: chuyến tới 5 việc thử **mọi** thứ tự (bestSeq), nhiều hơn thì theo hạn rồi trọng số.

| Luật | AI làm gì |
|---|---|
| BR-10 | mọi việc trong một chuyến cùng điểm lấy hàng (`onePickupPerTrip`) |
| BR-11 | tổng `slots` của việc trong chuyến ≤ số ngăn của robot |
| BR-09 | việc khẩn không bị để lại khi còn cách xếp được (mục tiêu tầng 0) |
| BR-14 | việc Operator đã chọn robot chỉ đi bằng robot đó, và không bị để lại khi robot đó còn chỗ |
| BR-08 | việc hẹn giờ không giao trước `earliest`; trễ tính từ giờ hẹn + `graceSeconds` |
| BR-12 | mỗi yêu cầu một tầng (backend tách); robot đủ pin cho cả chuyến đi lẫn về mới nhận |
| BR-13 | việc chỉ giao cho robot đúng `robotType` |

**Thuật toán:** lọc robot (pin) → chia nháp (việc phải đi trước, rồi hạn sớm trước, trọng số cao trước; nhét vào robot làm kế hoạch tốt
nhất hoặc để chờ) → sửa dần (chuyển một việc sang robot khác hoặc về hàng chờ, đổi chéo hai việc, việc đang chờ **thay chỗ** một việc đã
xếp; tối đa 30 vòng).

## 5. Lỗi
- `400 {"error": ...}`: JSON sai, thiếu trường bắt buộc, dữ liệu sai định dạng, trùng `taskId`/`robotId`, `speed`/`speedFactor` ≤ 0.
- `500 {"error": ...}`: lỗi bất ngờ. Backend coi mọi lỗi là AI không phản hồi → dự phòng BR-15.

## 6. Còn để sau
1. Robot đã rời trạm thì **không chia lại** (bản 1): đơn khẩn tới sau chờ robot kế. Chèn việc gấp vào chuyến đang chạy: bản 2.
2. Tránh va chạm giữa robot (Webots chưa có): chưa đưa vào cách chấm.
