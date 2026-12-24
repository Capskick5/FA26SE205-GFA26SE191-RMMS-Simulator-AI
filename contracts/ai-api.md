# Hợp đồng API — Backend ↔ AI Scheduler (v0.3, 22/12/2026)

AI Scheduler là dịch vụ HTTP chạy cạnh backend (demo: `http://127.0.0.1:8000`, cấu hình backend `Ai:BaseUrl`).
AI **không** đọc DB, **không** biết Webots/MQTT: chỉ nhận dữ liệu → trả kế hoạch. Backend giữ toàn quyền quyết định.
Cách tính chuyến và luật ghép (BR-10, 11, 13) theo `optimize`, `evaluate`, `bestSeq`, `fits` của `src/legacy/engine.js` (frontend).

**v0.3 (22/12):** AI làm **nhiều hơn** engine.js ba việc, nên kế hoạch có thể khác bản web mô phỏng: việc khẩn luôn đi trước (mục 4,
tầng 0), kiểm pin cho cả chuyến đi lẫn về (mục 3), và bước sửa dần có thêm "thay chỗ". Backend gửi thêm `batteryPerMeter`,
`reserveBattery`, và `deadline` cho cả việc không ghi hạn. Trường mới trong `score`: `draftUrgentWaiting`, `urgentWaiting`.

| Gọi | Để làm gì |
|---|---|
| `GET /health` | kiểm tra AI còn sống → `{"status":"ok"}` (chỉ để hiển thị) |
| `POST /plan` | gửi việc chờ + robot rảnh + robot bận + khoảng cách của **một tầng** → nhận kế hoạch |

**Backend gọi khi:** Operator bấm "Lập kế hoạch" (`POST /api/v1/plans`), khi hệ thống tự soạn kế hoạch (robot vừa rảnh,
nhiệm vụ vừa sửa/huỷ, đơn bị trả về hàng chờ, lập lại khi phát lệnh mà robot đổi trạng thái).
**AI lỗi, tắt, trả 4xx/5xx, JSON sai, quá `Ai:TimeoutSeconds` (5 giây), hoặc kế hoạch phạm BR-10/11/13 hay robot không đủ pin cho cả
chuyến (BR-12) → backend dùng thuật toán dự phòng BR-15** (việc khẩn trước, rồi điểm ưu tiên cao trước; mỗi robot rảnh 1 chuyến 1 việc),
ghi nguồn `FALLBACK` và mở **một** sự cố `AI_DOWN`.
Lần sau AI trả kế hoạch dùng được thì backend tự đóng sự cố đó (dòng thời gian "AI dispatcher phản hồi lại, tự đóng sự cố").
`aiDown` của `/dev/state` (môi trường Development) giả lập AI tắt: backend không gọi HTTP.

## 1. Yêu cầu `POST /plan`

```json
{
  "now": "2026-12-05T08:00:00Z",
  "config": { "priorityWeight": { "NORMAL": 1, "HIGH": 3, "URGENT": 6 }, "graceSeconds": 60, "beta": 0.005,
              "serviceSeconds": 60, "minBattery": 20, "batteryPerMeter": 0.15, "reserveBattery": 15 },
  "robots": [
    { "robotId": "MED-01", "type": "MED_CART", "node": "F2-CS-PH", "battery": 95, "speed": 1.0, "slots": 4 }
  ],
  "busyRobots": [
    { "robotId": "MED-02", "type": "MED_CART", "node": "F2-CS-PH", "speed": 1.0, "slots": 4,
      "availableAt": "2026-12-05T08:06:30Z" }
  ],
  "tasks": [
    { "taskId": "NV-0101", "priority": "URGENT", "robotType": "MED_CART",
      "pickup": "F2-PHARM", "dropoff": "F2-WARD-B", "slots": 1,
      "createdAt": "2026-12-05T07:58:00Z", "deadline": "2026-12-05T08:10:00Z" }
  ],
  "distances": { "F2-CS-PH": { "F2-PHARM": 7.2, "F2-WARD-B": 39.6 }, "F2-PHARM": { "F2-WARD-B": 32.4 } }
}
```

| Trường | Ý nghĩa | Backend lấy từ đâu |
|---|---|---|
| `robots[]` | robot **sẵn sàng nhận việc** của tầng: rảnh, đang kết nối, không tạm dừng, pin ≥ `Battery.MinDispatchPercent` | `PlanningContext.Ready` |
| `robots[].node` | **nhà** của robot (trạm sạc gốc): robot xuất phát và quay về đây | trạm sạc gốc → `MapNodeCode` |
| `robots[].battery` | % pin lúc này; robot chỉ nhận chuyến khi đủ đi hết và còn dư (mục 3) | `Robots.Battery` |
| `robots[].speed` | m/s | `RobotTypes.SpeedMs` |
| `robots[].slots` | số ngăn (BR-11) | loại robot |
| `busyRobots[]` | (tuỳ chọn) robot cùng tầng chưa nhận việc được nhưng sẽ rảnh lúc `availableAt`; **chỉ dùng để ước giờ giao cho việc phải chờ**, AI không giao việc cho chúng | `PlanningContext.Robots` có `AvailableAt` |
| `tasks[]` | nhiệm vụ PENDING/RESCHEDULED của tầng | bảng Missions |
| `tasks[].priority` | `NORMAL` / `HIGH` / `URGENT` (chuỗi khác → trọng số 1) | |
| `tasks[].robotType` | loại robot chở được (BR-13) | loại nhiệm vụ → loại robot |
| `tasks[].pickup` | điểm lấy hàng; mọi việc trong một chuyến phải cùng điểm lấy (BR-10) | quy tắc điểm lấy hàng |
| `tasks[].deadline` | hạn chót; bỏ trống/null → AI coi là việc không có hạn, không bao giờ tính trễ | hạn của đơn; đơn không ghi hạn → giờ tạo + 15 phút (khẩn), 60 phút (cao), 180 phút (thường), `Scheduler.*DueMinutes`. Chỉ để xếp lịch: web và báo cáo đúng giờ vẫn coi là không có hạn |
| `distances` | mét giữa mọi cặp điểm có trong yêu cầu (nhà, điểm lấy, khoa; một chiều là đủ). Thiếu cặp = không có đường | **Dijkstra** trên bản đồ tầng đã xuất bản (bỏ cạnh bị chặn) |
| `config` | (tuỳ chọn) đè cấu hình mặc định, xem mục 3 | `SystemSettings` (trọng số, GRACE, β, thời gian dừng, ngưỡng pin, pin mỗi mét, pin dự trữ) |

**Giờ** (`now`, `availableAt`, `deadline`, `createdAt`): ISO-8601, có `Z` hoặc độ lệch múi giờ (không có thì AI coi là UTC). Phần lẻ của giây bao nhiêu chữ số cũng được (.NET gửi 7, ví dụ `2026-12-15T13:44:18.6393954Z`); AI chỉ giữ tới micro giây (6 chữ số).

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
  "unassigned":    [ { "taskId": "NV-0105", "reason": "không xếp được vào chuyến nào: hết ngăn, khác điểm lấy hàng (BR-10) hoặc không có đường" } ],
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
- `distanceM`: kể cả đoạn về nhà. `finishInSec`: lúc robot về tới nhà (giây tính từ `now`).
- `unassigned`: việc để lượt sau (hết ngăn, khác điểm lấy, không có robot cùng loại, robot cùng loại không đủ pin cho cả chuyến, hoặc
  giao lượt sau tốt hơn).
  `explain` có cả việc chờ (`robotId: null`) với giờ giao **ước tính** theo lượt rảnh của robot cùng loại.
- `lateSec`: giây trễ tính từ hạn, chỉ khi giao muộn hơn hạn + `graceSeconds`; việc không có hạn → `deadlineInSec: null`, `lateSec: 0`.
- `score`: `draft` = bản nháp (bước 2), `final` = sau khi AI sửa dần. `draftUrgentWaiting`, `urgentWaiting` (v0.3): số việc khẩn phải
  chờ lượt sau của hai bản đó. Backend lưu điểm của kế hoạch nó ghi
  (`DispatchPlans.LateMinutes`, `Score`, `EstimatedDistanceM`) và ghi `elapsedMs` vào log ứng dụng (không vào `ActivityLogs`).
- `trace`: nhật ký từng bước AI nghĩ (để xem), backend bỏ qua.

## 3. Cấu hình

| Khoá | Mặc định | Ý nghĩa |
|---|---|---|
| `priorityWeight` | `{"NORMAL": 1, "HIGH": 3, "URGENT": 6}` | 1 phút trễ việc khẩn nặng bằng 6 phút trễ việc thường |
| `graceSeconds` | 60 | giao trong vòng 60 s sau hạn vẫn là kịp (GRACE) |
| `beta` | 0.005 | β: hệ số quãng đường (mét) trong tầng 2 |
| `serviceSeconds` | 60 | đứng ở mỗi điểm dừng (điểm lấy và mỗi khoa) |
| `speedFactor` | 1.0 | tốc độ thực / tốc độ danh nghĩa |
| `onePickupPerTrip` | `true` | BR-10: một chuyến lấy hàng ở một điểm, lấy hết rồi mới giao |
| `pickupOneAtATime` | `false` | (tuỳ chọn, frontend không có) điểm lấy hàng phục vụ 1 robot một lúc |
| `minBattery` | 20 | dưới % này robot không nhận việc |
| `batteryPerMeter` / `reserveBattery` | 0 / 10 | kiểm pin cho **cả chuyến, kể cả đường về nhà**: pin ≥ mét × `batteryPerMeter` + `reserveBattery`; `batteryPerMeter` 0 = không kiểm. Backend gửi 0.15 và 15 (`Battery.TripPercentPerMeter`, `Battery.TripReservePercent`): robot tốn 0,15% mỗi mét và báo pin yếu ở 15% |
| `nextRoundSeconds` | 600 | robot rảnh mà không được giao: việc chờ phải đợi lượt điều phối sau |
| `noRobotSeconds` | 7200 | không robot nào chở được: coi như giao sau 2 giờ |
| `timeLimitSeconds` / `maxRounds` | 1.0 / 30 | giới hạn bước "sửa dần" |

## 4. Cách chấm và luật

**Mục tiêu 3 tầng**, tầng trên bằng nhau mới xét tầng dưới (tầng 1, 2 như `better()` của engine.js, sai số 1e-6):

0. **số việc khẩn phải chờ lượt sau** — ít hơn là tốt hơn (BR-09: việc khẩn luôn đi trước, v0.3);
1. **trễ** = Σ trọng số × max(0, giờ giao − (hạn + GRACE)) ÷ 60 — nhỏ hơn là tốt hơn;
2. **tổng** = Σ trọng số × (giờ giao − now) ÷ 60 + β × tổng mét.

Tính trên **mọi** việc của tầng: việc có robot lấy giờ giao của chuyến; việc chờ lấy giờ giao ước tính
(robot cùng loại rảnh sớm nhất trong: robot bận theo `availableAt`, robot rảnh không được giao sau `nextRoundSeconds`,
robot có chuyến sau khi về nhà; mỗi lượt đi nhà → điểm lấy → khoa, cộng 2 lần dừng).

**Chuyến** (runTrip): nhà → điểm lấy (dừng) → các khoa theo thứ tự (hai việc liền nhau cùng khoa dùng chung một lần dừng) → về nhà.
Thứ tự giao: chuyến tới 5 việc thử **mọi** thứ tự (bestSeq), nhiều hơn thì theo hạn rồi trọng số.

| Luật | AI làm gì |
|---|---|
| BR-10 | mọi việc trong một chuyến cùng điểm lấy hàng (`onePickupPerTrip`) |
| BR-11 | tổng `slots` của việc trong chuyến ≤ số ngăn của robot |
| BR-09 | việc khẩn không bị để lại khi còn cách xếp được (mục tiêu tầng 0) |
| BR-12 | mỗi yêu cầu một tầng (backend tách); robot đủ pin cho cả chuyến đi lẫn về mới nhận |
| BR-13 | việc chỉ giao cho robot đúng `robotType` |

**Thuật toán:** lọc robot (pin) → chia nháp (việc khẩn trước, rồi hạn sớm trước, trọng số cao trước; nhét vào robot làm kế hoạch tốt
nhất hoặc để chờ) → sửa dần (chuyển một việc sang robot khác hoặc về hàng chờ, đổi chéo hai việc, việc đang chờ **thay chỗ** một việc đã
xếp; tối đa 30 vòng).

## 5. Lỗi
- `400 {"error": ...}`: JSON sai, thiếu trường bắt buộc, dữ liệu sai định dạng, trùng `taskId`/`robotId`, `speed`/`speedFactor` ≤ 0.
- `500 {"error": ...}`: lỗi bất ngờ. Backend coi mọi lỗi là AI không phản hồi → dự phòng BR-15.

## 6. Còn để sau
1. Kế hoạch đã phát lệnh thì **không chia lại** (bản 1). Chèn việc gấp vào chuyến đang chạy: bản 2.
2. Tránh va chạm giữa robot (Webots chưa có): chưa đưa vào cách chấm.
