class VideoStream:
	def __init__(self, filename):
		self.filename = filename
		try:
			self.file = open(filename, 'rb')
		except:
			raise IOError
		self.frameNum = 0
		
	def nextFrame(self):
		"""Get next frame."""
		# Lưu vị trí hiện tại của con trỏ file
		start_pos = self.file.tell()

		# Thử đọc 5 byte đầu tiên (giả sử là header độ dài theo format cũ)
		data = self.file.read(5)

		if not data:
			return None
		
		try:
			# TRƯỜNG HỢP 1: Format cũ (movie.Mjpeg gốc)
			# Cố gắng ép kiểu 5 byte này sang số nguyên
			framelength = int(data)

			# Nếu ép kiểu thành công, đọc tiếp đúng số byte đó
			data = self.file.read(framelength)
			self.frameNum += 1
			return data
		
		except ValueError:
			# TRƯỜNG HỢP 2: Format chuẩn (File HD tải từ mạng)
			# Lỗi xảy ra do 5 byte đầu là dữ liệu ảnh (\xff\xd8...), không phải số.

			# Quay lùi con trỏ file về vị trí đầu frame để đọc lại từ đầu
			self.file.seek(start_pos)

			# Đọc từng chunk (khối) dữ liệu để tìm điểm kết thúc ảnh (FF D9)
			# Cách này chậm hơn header nhưng hoạt động với mọi file MJPEG chuẩn
			full_data = bytearray()
			while True:
				# Đọc 1 lượng nhỏ (ví dụ 4KB) để quét
				chunk = self.file.read(1024)
				if not chunk:
					break # Hết file
				
				full_data.extend(chunk)
				# Tìm dấu hiệu kết thúc ảnh JPEG: \xff\xd9
				end_pos = full_data.find(b'\xff\xd9')

				if end_pos != -1:
					# Đã tìm thấy điểm kết thúc
					# Cắt lấy đúng frame ảnh (cộng thêm 2 byte của marker \xff\xd9)
					frame_data = bytes(full_data[:end_pos+2])

					# Quan trọng: Cần đặt lại con trỏ file về đúng vị trí bắt đầu frame tiếp theo
					# Vị trí tiếp theo = Vị trí bắt đầu frame này + độ dài frame này
					self.file.seek(start_pos + len(frame_data))
					self.frameNum += 1
					return frame_data
			return None

		
	def frameNbr(self):
		"""Get frame number."""
		return self.frameNum
	
	