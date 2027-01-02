# demo-data — file mẫu để chạy thử và demo RMMS

Bộ file này kiểm lần cuối ngày 02/01/2027 (nhiệm vụ, mẫu Excel v4) và 18/12/2026 (bản đồ). Mỗi file ghi trong tên kết quả phải ra:
**DUNG** = được nhận, **CO-LOI** = có dòng đúng và dòng sai, **SAI** = bị từ chối.

## 1. Tầng 2–3: có sẵn trên mọi máy
Không cần file nào. Dựng database bằng script của repo Backend rồi chạy `Seeder --apply`:
có đủ tầng F2, F3, robot, khoa, danh mục hàng, tài khoản `Operator1` (F2), `Operator2` (F3), `Supervisor1`, `Admin12345`.

## 2. Thêm tầng 4–5
World Webots đã có sẵn: `simulator/worlds/rmms_F4.wbt`, `rmms_F5.wbt` (bản đồ `simulator/map/F4.json`, `F5.json`).
Tầng 4 chép bố cục tầng 2; tầng 5 chép bố cục tầng 3. **Mã robot phải đúng như bảng dưới**, nếu không robot trong Webots không khớp.

| Tầng | Tên | Chép từ | Robot (loại · trạm nhà) |
|---|---|---|---|
| F4 | Tầng 4 · Khoa Nhi | F2 | MED-04 · F4-CS-PH, SUP-03 · F4-CS-ST, WASTE-03 · F4-CS-WS, CLEAN-03 · F4-CLEAN |
| F5 | Tầng 5 · Khối Ngoại 2 | F3 | MED-07 · F5-CS-PH, SUP-04 · F5-CS-ST, WASTE-04 · F5-CS-WS, CLEAN-04 · F5-CLEAN |

**Cách A — làm trên web (dùng khi demo trước hội đồng), đăng nhập Admin12345:**
1. *Tầng & bản đồ* → thêm tầng `F4`, chọn **chép từ tầng F2** (bản đồ + 27 vị trí được chép, mã đổi thành F4-…).
2. *Robot* → *Đăng ký robot* 4 lần theo bảng trên.
3. Robot: mở sẵn `simulator/worlds/rmms_F4.wbt` (và `rmms_F5.wbt`) trong Webots TỪ TRƯỚC. Robot chưa đăng ký thì backend bỏ qua; đăng ký xong ở bước 2 là robot tự kết nối, hiện "Sẵn sàng".
4. Muốn giao thử ở tầng 4: *Người dùng & vai trò* → tạo một Operator cho tầng F4 (đăng nhập lần đầu đổi mật khẩu tạm).
5. Lặp lại cho F5 (chép từ F3).

**Cách B — một lệnh (dựng máy nhanh cho cả nhóm):** backend đang chạy, đứng ở thư mục repo:
```
python demo-data/tools/nap_tang_4_5.py        # hỏi mật khẩu Admin12345; tạo 2 tầng + 8 robot (không tạo Operator)
```

## 3. File nhiệm vụ — `nhiem-vu/` (Operator, màn *Tạo nhiệm vụ* → Import)
| File | Đăng nhập | Kết quả đã kiểm |
|---|---|---|
| T2_01_DUNG_3-dong | Operator1 | 3/3 đúng |
| T2_02_CO-LOI_3-dung-7-sai | Operator1 | 3 đúng; 7 sai: khoa không có, mã hàng không có, số lượng 0, quá 600, khoa tầng 3, đơn Khẩn không ghi ai yêu cầu, mức Cao đã bỏ |
| T2_03_SAI_quen-xoa-dong-vi-du | Operator1 | dòng ví dụ bị báo lỗi, dòng thật vẫn đi |
| T2_04_SAI_mau-xet-nghiem-toi-khoa-dieu-tri | Operator1 | bị từ chối: mẫu xét nghiệm chỉ giao tới Phòng xét nghiệm (D-14b đã sửa) |
| T2_05_DUNG_mau-xet-nghiem-toi-phong-xet-nghiem | Operator1 | 1/1 đúng: Phòng lấy máu → Phòng xét nghiệm |
| T3_01_DUNG_2-dong | Operator2 | 2/2 đúng |
| T4_01_DUNG_3-dong | Operator tầng 4 (Admin tạo) | 3/3 đúng |
| T4_02_CO-LOI_2-dung-3-sai | Operator tầng 4 | 2 đúng; 3 sai: khoa không có, khoa tầng 2, số lượng âm |
| T5_01_DUNG_2-dong | Operator tầng 5 (Admin tạo) | 2/2 đúng |
| T5_02_CO-LOI_1-dung-2-sai | Operator tầng 5 | 1 đúng; 2 sai: ưu tiên lạ, khoa tầng 3 |

## 4. File bản đồ — `ban-do/` (Admin12345, màn *Tầng & bản đồ* → tải bản đồ mới)
| File | Kết quả đã kiểm |
|---|---|
| F4_01 / F5_01 _DUNG_ban-do-hien-tai | tạo bản nháp (giống bản đang chạy, publish cũng không làm robot lệch) |
| _02_SAI_doan-noi-toi-diem-khong-co | 400, chỉ rõ đoạn `…-PHARM → KHONG-CO` |
| _03_SAI_doi-cho-Phong-thuoc_publish-bi-chan | tải lên được (nháp) nhưng **Publish → 409**: điểm lệch khỏi world Webots, bản đồ đang chạy giữ nguyên |
| _04_SAI_mat-diem-Kho-vat-tu_bi-tu-choi-khi-tai | 400: trạm sạc kho bị tách rời khỏi đường đi |
| F4_05_SAI_khong-phai-json | 400: không đọc được nội dung JSON |

## 5. Sinh lại bộ file
Khi danh mục hoặc bản đồ đổi: backend đang chạy, tầng F4/F5 đã có, rồi
`python demo-data/tools/tao_file_mau.py` (cần `pip install openpyxl`; chỉ sinh file Excel thì thêm `--chi-nhiem-vu`). Bản đồ Webots sinh lại bằng `python simulator/tools/sync_map.py F4 F5`.
