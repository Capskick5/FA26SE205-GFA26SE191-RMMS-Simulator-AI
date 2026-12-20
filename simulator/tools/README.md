# tools — tạo world Webots từ bản đồ

## Cách chuẩn: lấy bản đồ từ backend (một nguồn duy nhất)

Bản đồ thật nằm ở **backend** (bản đồ đã publish trong database). Webots phải khớp với nó,
vì backend gửi cho robot đường đi theo đúng toạ độ đó. Đứng ở thư mục `simulator`:

```
$env:RMMS_PASSWORD = '<mật khẩu Admin12345>'     # không có thì script hỏi khi chạy
python tools/sync_map.py F2 F3                      # → map/F2.json, map/F3.json → worlds/rmms_F2.wbt, rmms_F3.wbt
```

Cần backend đang chạy (`D:\RMMS\dev-up.ps1`). Tầng mới Admin vừa nhập trên web cũng làm y hệt: `python tools/sync_map.py F4`.
Backend ở máy khác: `--api http://<máy>:5224`. Không gọi được backend: tải `GET /api/v1/floors/F2/map` về file rồi
`python tools/sync_map.py F2 --file map_F2.json`.

### Khi nào chạy lại?
Mỗi khi bản đồ trên backend đổi: sửa Seeder (`ReferenceCatalog.cs`) rồi chạy `Seeder --apply`, hoặc Admin nhập/publish bản đồ mới.
Chạy xong: commit `map/*.json`, `worlds/*.wbt`, `worlds/textures/*` lên repo này → cả nhóm `git pull` là có world mới.
Trong Webots bấm **File → Reload World**.

### Script tự suy ra 2 thứ backend không lưu
| Thứ | Cách suy |
|---|---|
| Cửa phòng | Chỗ đoạn nối "điểm dừng trong phòng (ngay sau cửa) → điểm `J:` ngoài hành lang" cắt tường phòng (cửa rộng 2 m) |
| Hành lang (tô sàn) | Các đoạn nối giữa hai điểm WAYPOINT, nới ra hai bên tới sát tường phòng, tối đa 2 m mỗi bên |

Tường chỉ dựng quanh phòng (chừa cửa) và quanh tầng; hành lang là khoảng trống giữa các phòng.
Robot trong world = robot đã đăng ký trên web cho tầng đó + robot đặt sẵn trong file cũ (vd tầng mới, chưa đăng ký).

## Mỗi file làm gì
| File | Vào | Ra |
|---|---|---|
| `sync_map.py` | API backend `GET /api/v1/floors/<tầng>/map`, `/robots`, `/robot-types` | `map/<tầng>.json`, rồi tự chạy `build_world.py` |
| `build_world.py` | `map/<tầng>.json` | `worlds/rmms_<tầng>.wbt` + biển tên phòng `worlds/textures/` |
| `fe_to_map.py` | `engine.js` của FE (bản mock) | **Cũ, chỉ dùng cho bản mock.** Bản đồ thật lấy bằng `sync_map.py` |
| `send_order.py` | — | Gửi lệnh thử cho robot không cần backend (xem dưới) |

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
- Cần Python 3 + Pillow (vẽ biển tên phòng). Thiếu Pillow thì world vẫn tạo được, chỉ không có biển.
