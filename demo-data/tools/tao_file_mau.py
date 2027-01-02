"""Sinh lại bộ file mẫu trong demo-data/ (bản đồ JSON + file nhiệm vụ Excel) từ backend đang chạy.

    python demo-data/tools/tao_file_mau.py                 # backend ở http://localhost:5224, hỏi mật khẩu Admin12345
    python demo-data/tools/tao_file_mau.py --api http://<máy>:5224
    python demo-data/tools/tao_file_mau.py --chi-nhiem-vu      # chỉ file Excel, không cần tầng F4, F5

Cần: tầng F4, F5 đã có (chạy nap_tang_4_5.py hoặc làm tay theo README), Python có openpyxl.
Mật khẩu lấy từ biến RMMS_PASSWORD; không có thì hỏi khi chạy. Không ghi mật khẩu vào file nào.
"""
import copy, getpass, io, json, os, sys, urllib.request
import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); SIM = os.path.join(ROOT, "..", "simulator")
API = (sys.argv[sys.argv.index("--api") + 1] if "--api" in sys.argv else "http://localhost:5224") + "/api/v1"
PW = os.environ.get("RMMS_PASSWORD") or getpass.getpass("Mật khẩu Admin12345 / Operator: ")

def req(method, path, body=None, tok=None, raw=False):
    h = {"Content-Type": "application/json"} if body is not None else {}
    if tok: h["Authorization"] = "Bearer " + tok
    r = urllib.request.urlopen(urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h))
    b = r.read(); return b if raw else json.loads(b or b"{}")
def login(u): return req("POST", "/auth/login", {"username": u, "password": PW})["accessToken"]
ad, op = login("Admin12345"), login("Operator1")

# ---------- bản đồ (định dạng tải lên màn "Tầng & bản đồ") ----------
B = os.path.join(ROOT, "ban-do"); os.makedirs(B, exist_ok=True)
def package(floor):
    m = req("GET", f"/floors/{floor}/map", tok=ad)
    w, h = json.load(open(os.path.join(SIM, "map", f"{floor}.json"), encoding="utf-8"))["size"]
    return {"widthM": w, "heightM": h,
            "nodes": [{"code": n["code"], "nodeType": n["type"], "x": round(n["x"] / 10, 2), "y": round((440 - n["y"]) / 10, 2)} for n in m["nodes"]],
            "edges": [{"from": e["from"], "to": e["to"], "distanceMeters": max(0.1, e["length"])} for e in m["edges"]]}
def save(name, data): json.dump(data, open(os.path.join(B, name), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for fl in () if "--chi-nhiem-vu" in sys.argv else ("F4", "F5"):
    p = package(fl); save(f"{fl}_01_DUNG_ban-do-hien-tai.json", p)
    bad = copy.deepcopy(p); bad["edges"].append({"from": f"{fl}-PHARM", "to": "KHONG-CO", "distanceMeters": 3})
    save(f"{fl}_02_SAI_doan-noi-toi-diem-khong-co.json", bad)
    moved = copy.deepcopy(p); [n.update(x=n["x"] + 6) for n in moved["nodes"] if n["code"] == f"{fl}-PHARM"]
    save(f"{fl}_03_SAI_doi-cho-Phong-thuoc_publish-bi-chan.json", moved)
    gone = copy.deepcopy(p); lost = f"{fl}-STORE"
    gone["nodes"] = [n for n in gone["nodes"] if n["code"] != lost]; gone["edges"] = [e for e in gone["edges"] if lost not in (e["from"], e["to"])]
    save(f"{fl}_04_SAI_mat-diem-Kho-vat-tu_bi-tu-choi-khi-tai.json", gone)
open(os.path.join(B, "F4_05_SAI_khong-phai-json.json"), "w").write("{ day khong phai json")

# ---------- nhiệm vụ (Excel đúng mẫu backend: màn "Tạo nhiệm vụ" → Import) ----------
X = os.path.join(ROOT, "nhiem-vu"); os.makedirs(X, exist_ok=True)
tpl = req("GET", "/imports/template", tok=op, raw=True)
def book(name, rows, keep_example=False):
    wb = openpyxl.load_workbook(io.BytesIO(tpl)); ws = wb["YeuCau"]
    if not keep_example: ws.delete_rows(2)
    start = ws.max_row + 1 if keep_example else 2
    for i, r in enumerate(rows):
        for j, v in enumerate(r): ws.cell(start + i, j + 1, v)
    wb.save(os.path.join(X, name))
book("T2_01_DUNG_3-dong.xlsx", [["YC-T2-1", "F2-ICU", "TH-NORA", 5, "Khẩn", "", "BS trực ICU yêu cầu: bệnh nhân tụt huyết áp"], ["YC-T2-2", "F2-WARD-A", "TH-PARA", 20, "Thường", "", ""], ["YC-T2-3", "F2-PEDS", "TH-NACL", 12, "Thường", "", ""]])
book("T2_02_CO-LOI_3-dung-7-sai.xlsx", [["", "F2-ICU", "TH-NORA", 4, "Khẩn", "", "dòng đúng: BS trực ICU yêu cầu"], ["", "F2-WARD-B", "TH-PARA", 10, "Thường", "", "dòng đúng"],
    ["", "F2-SURG", "VT-GANG-M", 10, "Thường", "", "dòng đúng"], ["", "F2-WARD-Z", "TH-PARA", 5, "Thường", "", "SAI: khoa không có"],
    ["", "F2-ICU", "XX-KHONG-CO", 5, "Thường", "", "SAI: mã hàng không có"], ["", "F2-ICU", "TH-PARA", 0, "Thường", "", "SAI: số lượng 0"],
    ["", "F2-ICU", "TH-PARA", 700, "Thường", "", "SAI: quá 600 một dòng"], ["", "F3-OBS", "TH-PARA", 5, "Thường", "", "SAI: khoa tầng 3"],
    ["", "F2-ICU", "TH-NORA", 5, "Khẩn", "", ""], ["", "F2-ICU", "TH-PARA", 5, "Cao", "", "SAI: chỉ còn Thường và Khẩn"]])      # dòng Khẩn: sai vì không ghi ai yêu cầu
book("T2_03_SAI_quen-xoa-dong-vi-du.xlsx", [["", "F2-WARD-B", "TH-PARA", 10, "Thường", "", "dòng thật"]], keep_example=True)
book("T2_04_SAI_mau-xet-nghiem-toi-khoa-dieu-tri.xlsx", [["", "F2-WARD-A", "XN-MAU", 2, "Thường", "", "Mẫu máu đi khoa điều trị"]])
book("T2_05_DUNG_mau-xet-nghiem-toi-phong-xet-nghiem.xlsx", [["", "F2-LAB", "XN-MAU", 2, "Thường", "", "Mẫu máu tới Phòng xét nghiệm"]])
book("T3_01_DUNG_2-dong.xlsx", [["", "F3-OBS", "TH-PARA", 8, "Thường", "", ""], ["", "F3-SURG-A", "TH-PARA", 6, "Thường", "", ""]])
book("T4_01_DUNG_3-dong.xlsx", [["", "F4-PEDS", "TH-PARA", 10, "Thường", "", "Nhi tầng 4"], ["", "F4-ICU", "TH-NORA", 5, "Khẩn", "", "BS trực ICU yêu cầu: bệnh nhân tụt huyết áp"], ["", "F4-SURG", "VT-GANG-M", 10, "Thường", "", ""]])
book("T4_02_CO-LOI_2-dung-3-sai.xlsx", [["", "F4-PEDS", "TH-PARA", 6, "Thường", "", "dòng đúng"], ["", "F4-WARD-A", "TH-NACL", 8, "Thường", "", "dòng đúng"],
    ["", "F4-KHONG-CO", "TH-PARA", 5, "Thường", "", "SAI: khoa không có"], ["", "F2-ICU", "TH-PARA", 5, "Thường", "", "SAI: khoa tầng 2"], ["", "F4-ICU", "TH-PARA", -3, "Thường", "", "SAI: số lượng âm"]])
book("T5_01_DUNG_2-dong.xlsx", [["", "F5-OBS", "TH-PARA", 8, "Thường", "", ""], ["", "F5-ORTHO", "VT-GANG-M", 10, "Thường", "", ""]])
book("T5_02_CO-LOI_1-dung-2-sai.xlsx", [["", "F5-OBS", "TH-PARA", 4, "Thường", "", "dòng đúng"], ["", "F5-OBS", "TH-PARA", 4, "Gấp lắm", "", "SAI: ưu tiên lạ"], ["", "F3-OBS", "TH-PARA", 4, "Thường", "", "SAI: khoa tầng 3"]])
print("xong:", ROOT)
