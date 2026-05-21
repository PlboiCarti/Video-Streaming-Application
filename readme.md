# 🎬 RTP Video Streaming — Hướng Dẫn Chạy Đồ Án

Đồ án mô phỏng hệ thống streaming video theo giao thức **RTSP/RTP** gồm hai thành phần: **Server** phát video và **Client** nhận + hiển thị.

---

## 📁 Cấu Trúc Project

```
rtp_video_streaming/
│
├── Server.py             # Điểm vào của Server — lắng nghe kết nối RTSP
├── ServerWorker.py       # Xử lý từng Client: RTSP state machine + gửi RTP
├── Client.py             # GUI Client: nhận RTP, reassemble frame, hiển thị
├── ClientLauncher.py     # Điểm vào của Client — parse args rồi tạo Client
├── RtpPacket.py          # Encode / decode gói tin RTP
├── VideoStream.py        # Đọc file MJPEG (hỗ trợ cả format cũ và chuẩn)
│
├── KOENIGSEGG_raw.mjpeg  # ← File video mẫu DUY NHẤT dùng để demo
│
├── testchatluong.py      # Tiện ích: kiểm tra độ phân giải file video
├── createRawMJPEG.py     # Tiện ích: trích xuất raw MJPEG từ file gốc
│
├── requirements.txt
└── .gitignore
```

---

## ⚙️ Yêu Cầu Hệ Thống

| Thứ | Yêu cầu |
|-----|---------|
| Python | **3.8+** |
| OS | Windows / macOS / Linux |
| tkinter | Có sẵn trong bản cài Python chính thức |

---

## 🚀 Cài Đặt (Chỉ Làm 1 Lần)

### Bước 1 — Clone / tải project về máy

```bash
git clone <repo-url>
cd rtp_video_streaming
```

### Bước 2 — Tạo môi trường ảo (khuyến nghị)

```bash
# Tạo venv
python -m venv venv

# Kích hoạt (Windows)
venv\Scripts\activate

# Kích hoạt (macOS / Linux)
source venv/bin/activate
```

### Bước 3 — Cài thư viện

```bash
pip install -r requirements.txt
```

---

## ▶️ Chạy Đồ Án (Mỗi Lần Demo)

> Cần mở **2 cửa sổ Terminal** riêng biệt.

### Terminal 1 — Khởi động Server

```bash
python Server.py 5540
```

- `5540` là cổng RTSP server lắng nghe (có thể đổi tùy ý, miễn không bị chiếm).

Kết quả thành công:
```
(Server đang chờ, không có output — đó là bình thường)
```

---

### Terminal 2 — Khởi động Client

```bash
python ClientLauncher.py 127.0.0.1 5540 5004 KOENIGSEGG_raw.mjpeg
```

| Tham số | Ý nghĩa | Ví dụ |
|---------|---------|-------|
| `127.0.0.1` | Địa chỉ IP của Server | `127.0.0.1` nếu chạy cùng máy |
| `5540` | Cổng RTSP (phải khớp với Server) | `5540` |
| `5004` | Cổng UDP để nhận gói RTP | `5004` |
| `KOENIGSEGG_raw.mjpeg` | Tên file video cần phát | `KOENIGSEGG_raw.mjpeg` |

---

## 🖥️ Sử Dụng Giao Diện Client

Sau khi cửa sổ GUI hiện ra, thực hiện theo thứ tự:

```
1. Nhấn [Setup]     → Kết nối với Server, bắt đầu pre-buffer 20 frame
2. Chờ thông báo    → "Buffer Ready (20). Press Play!"
3. Nhấn [Play]      → Bắt đầu phát video
4. Nhấn [Pause]     → Tạm dừng
5. Nhấn [Teardown]  → Kết thúc phiên, đóng ứng dụng
```

> **Lưu ý:** Nút **Play** sẽ bị mờ (disabled) cho đến khi pre-buffer đủ 20 frame — đây là hành vi có chủ ý để tránh giật.

---

## 🔧 Chạy Trên 2 Máy Khác Nhau (Mạng LAN)

1. Chạy `Server.py` trên **Máy A**, tìm IP của Máy A (ví dụ `192.168.1.10`):
   ```bash
   # Máy A
   python Server.py 5540
   ```

2. Chạy `ClientLauncher.py` trên **Máy B**, thay `127.0.0.1` bằng IP Máy A:
   ```bash
   # Máy B
   python ClientLauncher.py 192.168.1.10 5540 5004 KOENIGSEGG_raw.mjpeg
   ```

3. Đảm bảo **Firewall** trên Máy A cho phép cổng `5540` (TCP) và cổng `5004` (UDP).

---

## 🛠️ Các File Tiện Ích

### Kiểm tra độ phân giải video

```bash
python testchatluong.py
```

Sửa dòng `file_video = "..."` trong file để trỏ đến video cần kiểm tra.

### Trích xuất raw MJPEG từ file gốc

```bash
python createRawMJPEG.py
```

Sửa tên file đầu vào/đầu ra trong hàm `extract_raw_mjpeg(...)` trước khi chạy.

---

## ❓ Xử Lý Lỗi Thường Gặp

| Lỗi | Nguyên nhân | Cách sửa |
|-----|-------------|----------|
| `Connection to '...' failed` | Server chưa chạy hoặc sai IP/port | Kiểm tra Server đã bật, IP và port khớp |
| `Unable to bind PORT=5004` | Cổng UDP đang bị ứng dụng khác chiếm | Đổi RTP port, ví dụ `5006` |
| `404 NOT FOUND` | File `KOENIGSEGG_raw.mjpeg` không có trong thư mục Server | Copy file vào cùng thư mục với `Server.py` |
| `TypeError: RtpPacket.encode() missing 1 required positional argument: 'timestamp'` | Trong `ServerWorker.py` hàm `makeRtp` thiếu `()` khi tạo instance: `rtpPacket = RtpPacket` | Sửa thành `rtpPacket = RtpPacket()` |
| Màn hình đen / không có ảnh | File MJPEG sai format | Dùng `createRawMJPEG.py` để chuyển đổi lại |
| `ModuleNotFoundError: PIL` | Chưa cài Pillow | `pip install Pillow` |

---

## 📡 Kiến Trúc Giao Thức

```
CLIENT                              SERVER
  │                                   │
  │──── SETUP (RTSP/TCP) ────────────>│  Server mở file video
  │<─── 200 OK ──────────────────────│
  │                                   │
  │──── PLAY (RTSP/TCP) ─────────────>│  Server bắt đầu gửi RTP
  │<═══ RTP packets (UDP) ═══════════│  (video data, ~30fps)
  │                                   │
  │──── PAUSE (RTSP/TCP) ────────────>│  Server dừng gửi RTP
  │<─── 200 OK ──────────────────────│
  │                                   │
  │──── TEARDOWN (RTSP/TCP) ─────────>│  Đóng phiên
  │<─── 200 OK ──────────────────────│
```