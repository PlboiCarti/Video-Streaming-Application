import os

def extract_raw_mjpeg(input_file, output_file):
    print(f"Đang đọc file: {input_file} ...")
    
    try:
        with open(input_file, 'rb') as f:
            data = f.read()
    except FileNotFoundError:
        print("LỖI: Không tìm thấy file cortis.mjpeg. Hãy chắc chắn file nằm cùng thư mục với code.")
        return

    # Dấu hiệu nhận biết ảnh JPEG: Bắt đầu bằng FF D8, kết thúc bằng FF D9
    soi_marker = b'\xff\xd8'  # Start of Image
    eoi_marker = b'\xff\xd9'  # End of Image
    
    current_pos = 0
    frames_found = 0
    
    print("Đang quét tìm các frame JPEG...")
    
    with open(output_file, 'wb') as out_f:
        while True:
            # 1. Tìm điểm bắt đầu ảnh (FF D8)
            start = data.find(soi_marker, current_pos)
            if start == -1:
                break # Không còn ảnh nào nữa
            
            # 2. Tìm điểm kết thúc ảnh (FF D9)
            end = data.find(eoi_marker, start)
            if end == -1:
                break # File bị lỗi hoặc cắt dở
            
            # Cộng thêm 2 byte để lấy cả dấu FF D9
            end = end + 2
            
            # 3. Lấy dữ liệu frame đó
            frame_data = data[start:end]
            
            # 4. Ghi nối đuôi vào file mới
            out_f.write(frame_data)
            
            frames_found += 1
            current_pos = end # Di chuyển con trỏ để tìm ảnh tiếp theo

    if frames_found > 0:
        print(f"THÀNH CÔNG! Đã tìm thấy {frames_found} frame.")
        print(f"File kết quả: {output_file}")
        print("-> Bạn hãy dùng file này cho bài tập.")
    else:
        print("Không tìm thấy frame nào. Có thể file gốc không phải mã hóa MJPEG.")

# --- CHẠY ---
if __name__ == "__main__":
    # Đảm bảo tên file đầu vào đúng với file bạn có
    extract_raw_mjpeg("KOENIGSEGG.mjpeg", "KOENIGSEGG_raw.mjpeg")