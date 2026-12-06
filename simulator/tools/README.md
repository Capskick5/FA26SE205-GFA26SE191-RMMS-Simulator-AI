# tools — tạo world Webots từ bản đồ

Hai lệnh, chạy theo thứ tự, **đứng ở thư mục `simulator`** (không phải trong `tools`):

```
$env:FE_ENGINE = 'D:\RMMS\capstone-project\src\legacy\engine.js'   # đường dẫn engine.js của FE trên máy
python tools/fe_to_map.py        # B1: lấy bản đồ tầng F2 từ code FE  → map/F2.json
python tools/build_world.py      # B2: map/F2.json                    → worlds/rmms_F2.wbt
```

Tầng khác: thêm tên tầng vào cuối cả 2 lệnh. Hiện có F2 và F3: `python tools/fe_to_map.py F3` rồi `python tools/build_world.py F3`.

## Khi nào chạy lại?
Khi có người sửa bản đồ trong FE (`capstone-project/src/legacy/engine.js`: danh sách `LOCS` hoặc `addRobot`), hoặc sửa `build_world.py`.
Chạy lại cho **mọi tầng**. Chạy xong, trong Webots bấm **File → Reload World**.

## Mỗi file làm gì
| File | Vào | Ra |
|---|---|---|
| `fe_to_map.py` | `engine.js` của FE (10 px = 1 m) | `map/<tầng>.json` — phòng, điểm, đồ thị đường đi, robot (đơn vị mét) |
| `build_world.py` | `map/<tầng>.json` | `worlds/rmms_<tầng>.wbt` + biển tên phòng `worlds/textures/` |

## Chạy hai tầng cùng lúc
Mở mỗi world trong một cửa sổ Webots (hoặc `D:\RMMS\dev-up.ps1 -Webots F2,F3`). Client id MQTT không trùng:
robot là `webots-<mã robot>`, y tá giả là `webots-nurse-<tầng>`. Y tá nhận tầng qua `controllerArgs` (`--floor=F3`)
và chỉ đặt/lấy hàng cho robot có trong world của mình. Lệnh `send_order.py nurse ...` áp cho y tá mọi tầng.

## Thử robot không cần backend: `send_order.py`
Đóng vai backend: gửi lệnh vào `rmms/v1/<robot>/order` và xem robot báo cáo. Cần Mosquitto đang chạy.
```
python tools/send_order.py watch                               # cửa sổ 1: xem robot báo cáo mỗi giây
python tools/send_order.py MED-01 F2-PHARM F2-WARD-A           # cửa sổ 2: lệnh kiểu hiện tại (chỉ điểm dừng)
python tools/send_order.py SUP-01 F2-STORE F2-ICU --path       # lệnh kiểu đề xuất (có path x, y)
python tools/send_order.py MED-01 cancel                       # huỷ, robot đứng yên
```
Điểm đầu = điểm lấy hàng, các điểm sau = điểm giao. Robot dừng mỗi điểm 5 giây rồi đi tiếp, xong tự về trạm sạc.

## Lưu ý
- **Không sửa tay** file `.wbt` và `map/*.json` — lần chạy sau sẽ ghi đè.
- Sau này bản đồ lấy từ file JSON Admin import vào backend; khi đó chỉ thay B1, B2 giữ nguyên.
- Cần Python 3 + Pillow (vẽ biển tên phòng). Thiếu Pillow thì world vẫn tạo được, chỉ không có biển.
