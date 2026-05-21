import cv2

def kiem_tra_do_phan_giai(file_path):
    # Mở video
    video = cv2.VideoCapture(file_path)
    
    if not video.isOpened():
        return "Không thể mở file video"

    # Lấy thông số chiều rộng và chiều cao
    width = int(video.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(video.get(cv2.CAP_PROP_FRAME_HEIGHT))
    
    video.release() # Giải phóng bộ nhớ

    # Phân loại độ phân giải dựa trên chiều cao (chuẩn phổ biến)
    chat_luong = "Không xác định"
    if height <= 480:
        chat_luong = "SD (480p)"
    elif height <= 720:
        chat_luong = "HD (720p)"
    elif height <= 1080:
        chat_luong = "Full HD (1080p)"
    elif height <= 1440:
        chat_luong = "2K (1440p)"
    elif height <= 2160:
        chat_luong = "4K (2160p)"
    else:
        chat_luong = "8K hoặc cao hơn"

    return f"Kích thước: {width}x{height} - Chất lượng: {chat_luong}"

# --- Chạy thử ---
file_video = "KOENIGSEGG.mp4" # Thay đường dẫn file của bạn vào đây
ket_qua = kiem_tra_do_phan_giai(file_video)
print(ket_qua)