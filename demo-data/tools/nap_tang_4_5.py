"""Nạp nhanh tầng 4 và 5 vào backend đang chạy — làm đúng các bước README hướng dẫn làm tay trên web.

    python demo-data/tools/nap_tang_4_5.py                 # hỏi mật khẩu Admin12345 (biến RMMS_PASSWORD cũng được)

Tạo: tầng F4 (chép bố cục F2), F5 (chép F3) · 8 robot khớp worlds/rmms_F4.wbt, rmms_F5.wbt.
Không tạo tài khoản Operator: khi demo, Admin tự tạo trên màn "Người dùng & vai trò".
Chạy lại không sao: cái đã có thì bỏ qua.
"""
import getpass, json, os, sys, urllib.error, urllib.request
API = (sys.argv[sys.argv.index("--api") + 1] if "--api" in sys.argv else "http://localhost:5224") + "/api/v1"
PW = os.environ.get("RMMS_PASSWORD") or getpass.getpass("Mật khẩu Admin12345: ")
def req(method, path, body=None, tok=None):
    h = {"Content-Type": "application/json"}
    if tok: h["Authorization"] = "Bearer " + tok
    try:
        r = urllib.request.urlopen(urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h))
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
st, b = req("POST", "/auth/login", {"username": "Admin12345", "password": PW}); tok = b["accessToken"]
FLOORS = [("F4", "Tầng 4 · Khoa Nhi", "F2", [("MED-04", "MED_CART", "CS-PH"), ("SUP-03", "SUPPLY_CART", "CS-ST"), ("WASTE-03", "WASTE_CART", "CS-WS"), ("CLEAN-03", "CLEAN_BOT", "CLEAN")]),
          ("F5", "Tầng 5 · Khối Ngoại 2", "F3", [("MED-07", "MED_CART", "CS-PH"), ("SUP-04", "SUPPLY_CART", "CS-ST"), ("WASTE-04", "WASTE_CART", "CS-WS"), ("CLEAN-04", "CLEAN_BOT", "CLEAN")])]
for code, name, src, robots in FLOORS:
    st, b = req("POST", "/floors", {"code": code, "name": name, "description": f"Chép bố cục {src}", "copyFrom": src}, tok)
    print(code, "tạo tầng:", st, b.get("copied", b.get("detail", "")))
    for rid, typ, home in robots:
        st, b = req("POST", "/robots", {"id": rid, "type": typ, "floor": code, "home": f"{code}-{home}", "note": "robot tầng mới"}, tok)
        print("  robot", rid, st, "" if st == 201 else b.get("detail", ""))
