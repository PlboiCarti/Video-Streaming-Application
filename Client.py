from tkinter import *
from tkinter import messagebox as tkMessageBox
from PIL import Image, ImageTk
from PIL import UnidentifiedImageError
import socket, threading, sys, traceback, os
import queue
import time
import random
import io 

from RtpPacket import RtpPacket

class Client:
    INIT = 0
    READY = 1
    PLAYING = 2
    state = INIT
    
    SETUP = 0
    PLAY = 1
    PAUSE = 2
    TEARDOWN = 3
    
    # Initiation..
    def __init__(self, master, serveraddr, serverport, rtpport, filename):
        self.master = master
        self.master.protocol("WM_DELETE_WINDOW", self.handler)
        self.createWidgets()
        self.serverAddr = serveraddr
        self.serverPort = int(serverport)
        self.rtpPort = int(rtpport)
        self.fileName = filename
        self.rtspSeq = 0
        self.sessionId = 0
        self.requestSent = -1
        self.teardownAcked = 0
        self.connectToServer()
        self.frameNbr = 0
        
        # --- CẤU HÌNH BUFFER ---
        self.PRE_BUFFER_TARGET = 20  # Số frame cần nạp trước khi nút Play sáng

        # Tạo hàng đợi để lưu trữ frame nhận được từ server
        self.frameQueue = queue.Queue(maxsize=1000) 

        # Thêm biến đếm packet loss
        self.isFirstPacket = True
        self.packetLossCount = 0
        self.packetReceivedCount = 0
        self.expectedSeqNum = 0 

        # BUFFER CHO VIỆC GOM MẢNH
        self.currentFrameData = b'' 
        self.isFrameCorrupted = False 

        self.pending_image = None 
        self.start_gui_update_loop() 

        self.isFirstPlay = True
        
        # Sự kiện kiểm soát luồng
        self.playEvent = threading.Event()
        self.playEvent.set()
        
        self.rtpThread = None
        self.playThread = None

        self.lastTimestamp = None
        
    # def reset_receive_state(self):
    #     """Reset trạng thái reassembly."""
    #     self.isFirstPacket = True
    #     self.expectedSeqNum = 0
    #     self.currentFrameData = b''
    #     self.isFrameCorrupted = False

    # def drainRtpSocket(self, max_packets=300):
    #     """Xả buffer socket cũ."""
    #     if not hasattr(self, "rtpSocket") or self.rtpSocket is None:
    #         return
    #     try:
    #         self.rtpSocket.setblocking(False)
    #         for _ in range(max_packets):
    #             try:
    #                 self.rtpSocket.recv(40960)
    #             except BlockingIOError:
    #                 break
    #             except Exception:
    #                 break
    #     finally:
    #         try:
    #             self.rtpSocket.setblocking(True)
    #         except:
    #             pass

    def start_gui_update_loop(self):
        """Cập nhật GUI trên Main Thread."""
        if hasattr(self, 'pending_pil_image') and self.pending_pil_image:
            try:
                self.pending_image = ImageTk.PhotoImage(self.pending_pil_image)
                self.label.configure(image=self.pending_image, height=0)
                self.label.image = self.pending_image 
                self.pending_pil_image = None 
            except:
                pass
        self.master.after(20, self.start_gui_update_loop)

    def createWidgets(self):
        """Build GUI."""
        self.setup = Button(self.master, width=20, padx=3, pady=3)
        self.setup["text"] = "Setup"
        self.setup["command"] = self.setupMovie
        self.setup.grid(row=1, column=0, padx=2, pady=2)
        
        self.start = Button(self.master, width=20, padx=3, pady=3)
        self.start["text"] = "Play"
        self.start["command"] = self.playMovie
        self.start["state"] = "disabled"
        self.start.grid(row=1, column=1, padx=2, pady=2)
        
        self.pause = Button(self.master, width=20, padx=3, pady=3)
        self.pause["text"] = "Pause"
        self.pause["command"] = self.pauseMovie
        self.pause["state"] = "disabled"
        self.pause.grid(row=1, column=2, padx=2, pady=2)
        
        self.teardown = Button(self.master, width=20, padx=3, pady=3)
        self.teardown["text"] = "Teardown"
        self.teardown["command"] =  self.exitClient
        self.teardown["state"] = "disabled"
        self.teardown.grid(row=1, column=3, padx=2, pady=2)
        
        self.label = Label(self.master, text="Click Setup to load video...", font=("Helvetica", 14))
        self.label.grid(row=0, column=0, columnspan=4, sticky=W+E+N+S, padx=5, pady=5) 
    
    def setupMovie(self):
        """Setup button handler."""
        if self.state == self.INIT:
            self.sendRtspRequest(self.SETUP)
        
        self.setup["state"] = "disabled"
        self.teardown["state"] = "normal"
    
    def exitClient(self):
        """Teardown button handler."""
        self.sendRtspRequest(self.TEARDOWN)		
        self.master.destroy()

    def pauseMovie(self):
        """Pause button handler."""
        if self.state == self.PLAYING:
            self.playEvent.set()

            if self.rtpThread and self.rtpThread.is_alive():
                # Để tránh tình trạng bạn bấm Pause xong mà thread vẫn đang chạy thêm một chút (vẫn recv, vẫn lấy queue, v.v.)
                # đợi self.rtpThread chạy xong rồi mới chạy dòng sau
                self.rtpThread.join(timeout=0.8)
            if self.playThread and self.playThread.is_alive():
                self.playThread.join(timeout=0.8)

            self.sendRtspRequest(self.PAUSE)

        self.pause["state"] = "disabled"
        self.start["state"] = "normal"

    
    def playMovie(self):
        """Play button handler."""
        # Khi User ấn Play sau khi đã Pre-buffer xong,
        # Server đang ở trạng thái READY (do ta đã Auto-Pause),
        # nên ta BẮT BUỘC phải gửi lệnh PLAY để Server tiếp tục gửi dữ liệu (từ frame 21 trở đi).
        
        self.playEvent.clear() # Cho phép thread chạy

        # Không reset buffer ở đây vì ta đang muốn giữ 20 frame quý giá
        # self.drainRtpSocket() -> Không gọi cái này để tránh mất dữ liệu sót lại

        if (self.rtpThread is None) or (not self.rtpThread.is_alive()):
            self.rtpThread = threading.Thread(target=self.listenRtp, daemon=True)
            self.rtpThread.start()

        if (self.playThread is None) or (not self.playThread.is_alive()):
            self.playThread = threading.Thread(target=self.displayLoop, daemon=True)
            self.playThread.start()

        # Gửi lệnh PLAY để Server tiếp tục stream
        self.sendRtspRequest(self.PLAY)

        self.start["state"] = "disabled"
        self.pause["state"] = "normal"
        
        if hasattr(self, 'pending_pil_image') and self.pending_pil_image is None:
             self.label.configure(text="")

    # def listenRtp(self):		
    #     """Listen for RTP packets."""
        
    #     self.rtpBuffer = {} 
    #     MAX_BUFFER_SIZE = 200

    #     while not self.playEvent.is_set():
    #         if self.playEvent.is_set(): 
    #             break
    #         try:
    #             data = self.rtpSocket.recv(40960)
    #             if data:
    #                 # ==========================================================
    #                 # [SIMULATION] GIẢ LẬP MẤT GÓI TIN TẦN SUẤT SIÊU NHỎ
    #                 # ==========================================================
    #                 # random.random() trả về số thực từ 0.0 -> 1.0
    #                 # < 0.01  tức là 1%
    #                 # < 0.005 tức là 0.5% (200 gói mất 1)
    #                 # < 0.001 tức là 0.1% (1000 gói mất 1)
    #                 # ==========================================================
    #                 LOSS_RATE = 0.001
    #                 if random.random() < LOSS_RATE:
    #                     print("!!! Simulated Packet Loss !!!")
    #                     self.packetLossCount += 1
    #                     continue

    #                 self.packetReceivedCount += 1
    #                 rtpPacket = RtpPacket()
    #                 rtpPacket.decode(data)
                    
    #                 currSeqNum = rtpPacket.seqNum()
                    
    #                 # 1. Logic khởi tạo
    #                 if self.isFirstPacket:
    #                     self.expectedSeqNum = currSeqNum
    #                     self.isFirstPacket = False

    #                 # 2. Đưa gói tin vào Buffer (Kho tạm) thay vì xử lý ngay
    #                 self.rtpBuffer[currSeqNum] = rtpPacket

    #                 # 3. VÒNG LẶP XỬ LÝ: Kiểm tra gói cần tìm (expected) có chưa?
    #                 while len(self.rtpBuffer) > 0:
                        
    #                     # TRƯỜNG HỢP A: Có đúng gói đang đợi (Happy Case)
    #                     if self.expectedSeqNum in self.rtpBuffer:
    #                         packet = self.rtpBuffer.pop(self.expectedSeqNum)
    #                         self.processRtpPacket(packet) # Gọi hàm xử lý
                            
    #                         self.expectedSeqNum += 1
    #                         if self.expectedSeqNum > 65535: self.expectedSeqNum = 0
                        
    #                     # TRƯỜNG HỢP B: Buffer quá đầy (Gói đợi mãi không tới -> Mất thật)
    #                     elif len(self.rtpBuffer) > MAX_BUFFER_SIZE:
    #                         sorted_keys = sorted(self.rtpBuffer.keys())
    #                         next_available_seq = sorted_keys[0]
                            
    #                         lost = next_available_seq - self.expectedSeqNum
    #                         if lost < 0: lost += 65536 
                            
    #                         print(f"!!! LOST {lost} FRAGMENTS (Exp: {self.expectedSeqNum}, Got: {next_available_seq})")
    #                         self.packetLossCount += lost
                            
    #                         # Reset lại frame hiện tại vì thiếu mảnh
    #                         self.isFrameCorrupted = True
    #                         self.currentFrameData = b''
                            
    #                         # Nhảy cóc tới gói có sẵn
    #                         self.expectedSeqNum = next_available_seq
                        
    #                     # TRƯỜNG HỢP C: Chưa có gói cần tìm, buffer chưa đầy -> Đợi tiếp
    #                     else:
    #                         break
                        
    #         except socket.timeout:
    #             continue
    #         except Exception:
    #             if self.playEvent.is_set() or self.teardownAcked == 1:
    #                 break
    #             traceback.print_exc()
    #             continue

    # def processRtpPacket(self, rtpPacket):
    #     """Hàm xử lý gói tin (Sau khi đã được sắp xếp)."""
    #     currSeqNum = rtpPacket.seqNum()
    #     marker = rtpPacket.getMarker()
    #     timestamp = rtpPacket.timestamp()

    #     print(f"Current Seq Num: {currSeqNum} | Marker: {marker}")

    #     MAX_FRAME_SIZE = 250000 # Giới hạn 250KB (Tùy chỉnh theo Resolution)

    #     # Nếu timestamp đổi mà frame trước chưa kết thúc (chưa gặp marker)
    #     if self.lastTimestamp is not None and timestamp != self.lastTimestamp and self.currentFrameData:
    #         print("!!! Timestamp changed without marker -> Frame corrupted, reset !!!")
    #         self.isFrameCorrupted = True
    #         self.currentFrameData = b''

    #     self.lastTimestamp = timestamp

    #     if not self.isFrameCorrupted:
    #         # Giải quyết vấn đề: Khi mất gói tin chứa Marker (gói cuối), vòng lặp cứ ghép mãi các byte của frame sau vào frame trước
    #         if len(self.currentFrameData) + len(rtpPacket.getPayload()) > MAX_FRAME_SIZE:
    #             print("!!! Frame Buffer Overflow -> Cleared !!!")
    #             self.isFrameCorrupted = True
    #             self.currentFrameData = b'' # Xả bộ nhớ ngay lập tức
    #             return # Dừng xử lý gói này
            
    #         self.currentFrameData += rtpPacket.getPayload()
        
    #     if marker == 1:
    #         framePayload = self.currentFrameData
    #         if not self.isFrameCorrupted:
    #             if framePayload.startswith(b'\xff\xd8'):
    #                 imageFile = self.writeFrame(framePayload, currSeqNum)
    #                 try:
    #                     self.frameQueue.put((imageFile, timestamp), timeout=0.5) 
    #                 except queue.Full:
    #                     pass
            
    #         self.currentFrameData = b''
    #         self.isFrameCorrupted = False

    def listenRtp(self):
        """Listen for RTP packets (reorder buffer + loss simulation + timestamp jump)."""

        # ====== SETTINGS (easy to tweak) ======
        MAX_BUFFER_SIZE = 50          # reorder/jitter buffer (packets)
        LOSS_RATE = 0.001             # keep simulation (0.1%). Set 0 to disable.
        WAIT_TIMEOUT = 0.08           # seconds: if stuck waiting too long -> drop/jump
        JUMP_MIN_PKTS = 2             # need >=2 packets of a new timestamp to jump (avoid false jump)

        # ====== INIT ======
        self.rtpBuffer = {}           # seq -> RtpPacket
        waitStart = None              # when we started waiting for expectedSeqNum

        while not self.playEvent.is_set():
            try:
                data = self.rtpSocket.recv(40960)
                if not data:
                    continue

                # ============================
                # [SIMULATION] Packet Loss
                # ============================
                # if LOSS_RATE > 0 and random.random() < LOSS_RATE:
                #     print("!!! Simulated Packet Loss !!!")
                #     self.packetLossCount += 1
                #     continue

                self.packetReceivedCount += 1

                rtpPacket = RtpPacket()
                rtpPacket.decode(data)

                currSeqNum = rtpPacket.seqNum()

                # 1) First packet -> init expected
                if self.isFirstPacket:
                    self.expectedSeqNum = currSeqNum
                    self.isFirstPacket = False
                    waitStart = None

                # 2) Put into reorder buffer
                self.rtpBuffer[currSeqNum] = rtpPacket

                # 3) Drain buffer in-order
                while len(self.rtpBuffer) > 0:

                    # A) Have expected packet -> process it
                    if self.expectedSeqNum in self.rtpBuffer:
                        packet = self.rtpBuffer.pop(self.expectedSeqNum)
                        self.processRtpPacket(packet)

                        self.expectedSeqNum += 1
                        if self.expectedSeqNum > 65535:
                            self.expectedSeqNum = 0

                        waitStart = None
                        continue

                    # B/C) Missing expected -> decide wait vs drop
                    if waitStart is None:
                        waitStart = time.time()

                    stuckTooLong = (time.time() - waitStart) >= WAIT_TIMEOUT
                    bufferTooFull = len(self.rtpBuffer) > MAX_BUFFER_SIZE

                    # ---- TIMESTAMP JUMP DETECTION (early escape) ----
                    # If we're stuck and we see packets of a NEW timestamp in buffer,
                    # drop current partial frame and jump expectedSeqNum to that new frame.
                    if (stuckTooLong or bufferTooFull) and self.lastTimestamp is not None:
                        # Count timestamps in buffer
                        tsCount = {}
                        for seq, pkt in self.rtpBuffer.items():
                            ts = pkt.timestamp()
                            tsCount[ts] = tsCount.get(ts, 0) + 1

                        # Find a "new timestamp" with enough packets
                        candidateTs = None
                        for ts, cnt in tsCount.items():
                            if ts != self.lastTimestamp and cnt >= JUMP_MIN_PKTS:
                                if candidateTs is None or ts < candidateTs:
                                    candidateTs = ts

                        if candidateTs is not None:
                            jumpSeq = min(seq for seq, pkt in self.rtpBuffer.items() if pkt.timestamp() == candidateTs)

                            # estimate lost packets (wrap-around safe)
                            lost = jumpSeq - self.expectedSeqNum
                            if lost < 0:
                                lost += 65536

                            print(f"!!! Timestamp jump (lost ~{lost}) Exp:{self.expectedSeqNum} -> Jump:{jumpSeq} (lastTS:{self.lastTimestamp}, newTS:{candidateTs})")
                            self.packetLossCount += max(0, lost)

                            # drop old partial frame
                            self.isFrameCorrupted = True
                            self.currentFrameData = b''

                            # jump to new frame
                            self.expectedSeqNum = jumpSeq
                            waitStart = None
                            continue

                    # ---- NORMAL DROP (timeout or buffer overflow) ----
                    if stuckTooLong or bufferTooFull:
                        # pick seq that is "closest ahead" of expected (wrap-around safe)
                        bestSeq = None
                        bestDist = None
                        for s in self.rtpBuffer.keys():
                            d = s - self.expectedSeqNum
                            if d < 0:
                                d += 65536
                            if bestDist is None or d < bestDist:
                                bestDist = d
                                bestSeq = s

                        if bestSeq is not None and bestDist is not None and bestDist > 0:
                            print(f"!!! LOST {bestDist} PACKETS (Exp:{self.expectedSeqNum}, Got:{bestSeq})")
                            self.packetLossCount += bestDist

                            self.isFrameCorrupted = True
                            self.currentFrameData = b''

                            self.expectedSeqNum = bestSeq
                            waitStart = None
                            continue

                    # still waiting
                    break

            except socket.timeout:
                continue
            except Exception:
                if self.playEvent.is_set() or self.teardownAcked == 1:
                    break
                traceback.print_exc()
                continue


    def processRtpPacket(self, rtpPacket):
        """Process RTP packet after reorder: assemble frame by timestamp + marker."""
        currSeqNum = rtpPacket.seqNum()
        marker = rtpPacket.getMarker()
        timestamp = rtpPacket.timestamp()
        payload = rtpPacket.getPayload()

        print(f"Current Seq Num: {currSeqNum} | Marker: {marker} | Timestamp: {timestamp}")

        MAX_FRAME_SIZE = 250000  # 250KB (tune)

        # If timestamp changes but previous frame hasn't ended (marker missing)
        if (not self.isFrameCorrupted) and self.lastTimestamp is not None and timestamp != self.lastTimestamp and self.currentFrameData:
            self.isFrameCorrupted = True
            self.currentFrameData = b''

        self.lastTimestamp = timestamp

        # Append payload if not corrupted
        if not self.isFrameCorrupted:
            # avoid infinite growth if marker lost
            if len(self.currentFrameData) + len(payload) > MAX_FRAME_SIZE:
                print("!!! Frame Buffer Overflow -> Cleared !!!")
                self.isFrameCorrupted = True
                self.currentFrameData = b''
                return

            self.currentFrameData += payload

        # Marker == 1 => end of frame
        if marker == 1:
            # print("frame size:", len(self.currentFrameData))
            framePayload = self.currentFrameData

            if not self.isFrameCorrupted:
                if framePayload.startswith(b'\xff\xd8'):
                    imageFile = self.writeFrame(framePayload, currSeqNum)
                    try:
                        self.frameQueue.put((imageFile, timestamp), timeout=0.5)
                    except queue.Full:
                        pass

            # reset for next frame
            self.currentFrameData = b''
            self.isFrameCorrupted = False


    def monitor_buffering(self):
        """Hàm chạy nền: Theo dõi Buffer sau khi Setup."""
        if self.isFirstPlay:
            current_size = self.frameQueue.qsize()
            
            # Nếu chưa đủ 20 frame thì đợi tiếp
            if current_size < self.PRE_BUFFER_TARGET:
                msg = f"Buffering: {current_size}/{self.PRE_BUFFER_TARGET} frames..."
                self.label.configure(text=msg)
                self.master.after(100, self.monitor_buffering)
            else:
                # === [LOGIC MỚI] ===
                # Đủ 20 frame rồi -> Gửi lệnh PAUSE ngay để Server dừng bắn
                print(f"--- Buffer Full ({current_size}). Sending Auto-PAUSE to Server ---")
                self.sendRtspRequest(self.PAUSE)
                
                # Cập nhật giao diện báo Ready
                self.label.configure(text=f"Buffer Ready ({current_size}). Press Play!")
                self.start["state"] = "normal"
                
                # Đánh dấu đã xong giai đoạn nạp đầu
                self.isFirstPlay = False 

    def displayLoop(self):
        """Hiển thị video với logic HYBRID (Timestamp + Buffer Control)."""
        CLOCK_RATE = 90000 

        # adaptive playback
        TARGET_BUFFER = 20 # Mục tiêu giữ buffer ở mức 20 frames
        
        # Startup Buffer = 1 vì đã có sẵn frame trong kho từ lúc Pre-buffer
        STARTUP_BUFFER = 1
        
        startTime = time.time()
        while not self.playEvent.is_set():
            if self.frameQueue.qsize() >= STARTUP_BUFFER:
                break
            if time.time() - startTime > 10.0:
                break
            time.sleep(0.005)

        # --- PLAYOUT LOOP ---
        last_frame_timestamp = None
        last_wall_time = time.time() # Mốc thời gian thực tế
        
        while not self.playEvent.is_set():
            try:
                # Lấy dữ liệu dạng Tuple (ảnh, timestamp)
                imageFile, current_timestamp = self.frameQueue.get(timeout=0.05)
            except queue.Empty:
                continue

            wait_duration = 0

            if last_frame_timestamp is not None:
                # 1. Tính khoảng cách thời gian lý thuyết giữa 2 frame (dựa trên Timestamp)
                timestamp_diff = current_timestamp - last_frame_timestamp

                # Xử lý trường hợp timestamp bị tràn hoặc reset
                if timestamp_diff < 0:
                    timestamp_diff = 3000 # Giá trị mặc định ~33ms

                # Đổi sang giây: ví dụ 3000 / 90000 = 0.0333s
                theoretical_duration = timestamp_diff / CLOCK_RATE

                # 2. --- [HYBRID] BƯỚC ĐIỀU CHỈNH DỰA TRÊN BUFFER ---
                current_buffer_size = self.frameQueue.qsize()
                speed_factor = 1.0 # Mặc định là tốc độ chuẩn

                if current_buffer_size > TARGET_BUFFER + 30: 
                    # Buffer quá đầy (>50) -> Cần xả bớt -> Chạy nhanh hơn 10%
                    speed_factor = 0.9 
                elif current_buffer_size < TARGET_BUFFER - 10:
                    # Buffer sắp cạn (<10) -> Cần tích trữ -> Chạy chậm lại 10%
                    speed_factor = 1.1 

                # Áp dụng hệ số vào thời gian lý thuyết
                adjusted_duration = theoretical_duration * speed_factor

                # 3. Tính thời gian thực tế đã trôi qua kể từ frame trước (để trừ hao)
                now = time.time()
                processing_time = now - last_wall_time

                # 4. Thời gian cần ngủ bù = Thời gian đã điều chỉnh - Thời gian đã xử lý
                wait_duration = adjusted_duration - processing_time

                # Nếu xử lý quá lâu (âm), thì hiển thị ngay lập tức
                if wait_duration < 0:
                    wait_duration = 0

            # --- THỰC HIỆN NGỦ ---
            if wait_duration > 0:
                time.sleep(wait_duration)

            # --- HIỂN THỊ ẢNH ---
            self.updateMovie(imageFile)
            
            # --- CẬP NHẬT TRẠNG THÁI CHO VÒNG SAU ---
            last_frame_timestamp = current_timestamp
            last_wall_time = time.time() # Cập nhật lại mốc thời gian thực

    def writeFrame(self, data, seqNum):
        return data
    
    def updateMovie(self, imageFile):
        """Update the image in the GUI."""
        try:
            stream = io.BytesIO(imageFile)
            img = Image.open(stream)

            desired_height = 500
            w, h = img.size
            new_width = int((desired_height / h) * w)
            img.thumbnail((new_width, desired_height), Image.Resampling.BILINEAR)

            self.pending_pil_image = img.copy()
        except Exception as e:
            print(f"Error processing frame: {e}")
        
    def connectToServer(self):
        self.rtspSocket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.rtspSocket.connect((self.serverAddr, self.serverPort))
        except:
            tkMessageBox.showwarning('Connection Failed', 'Connection to \'%s\' failed.' %self.serverAddr)
    
    def sendRtspRequest(self, requestCode):
        """Send RTSP request to the server."""	
        
        if requestCode == self.SETUP and self.state == self.INIT:
            threading.Thread(target=self.recvRtspReply).start()
            self.rtspSeq += 1
            request = "SETUP " + str(self.fileName) + " RTSP/1.0\nCSeq: " + str(self.rtspSeq) + "\nTransport: RTP/UDP; client_port= " + str(self.rtpPort)
            self.requestSent = self.SETUP
        
        elif requestCode == self.PLAY and self.state == self.READY:
            self.rtspSeq += 1
            request = "PLAY " + str(self.fileName) + " RTSP/1.0\nCSeq: " + str(self.rtspSeq) + "\nSession: " + str(self.sessionId)
            self.requestSent = self.PLAY
        
        elif requestCode == self.PAUSE and self.state == self.PLAYING:
            self.rtspSeq += 1
            request = "PAUSE " + str(self.fileName) + " RTSP/1.0\nCSeq: " + str(self.rtspSeq) + "\nSession: " + str(self.sessionId)
            self.requestSent = self.PAUSE
            
        elif requestCode == self.TEARDOWN and not self.state == self.INIT:
            self.rtspSeq += 1
            totalPackets = self.packetLossCount + self.packetReceivedCount
            lossRate = (self.packetLossCount / totalPackets) * 100 if totalPackets > 0 else 0
            request = "TEARDOWN " + str(self.fileName) + " RTSP/1.0\nCSeq: " + str(self.rtspSeq) + "\nSession: " + str(self.sessionId) + "\n[*]RTP Packet Loss Rate: " + f"{lossRate:.2f}%"
            self.requestSent = self.TEARDOWN
        else:
            return
        
        self.rtspSocket.send(request.encode())
        print('\nData sent:\n' + request)
    
    def recvRtspReply(self):
        """Receive RTSP reply from the server."""
        while True:
            try:
                reply = self.rtspSocket.recv(1024)
                if reply: 
                    self.parseRtspReply(reply.decode("utf-8"))
                
                if self.requestSent == self.TEARDOWN:
                    self.rtspSocket.shutdown(socket.SHUT_RDWR)
                    self.rtspSocket.close()
                    break
            except:
                break
    
    def parseRtspReply(self, data):
        """Parse the RTSP reply from the server."""
        lines = data.split('\n')
        try:
            seqNum = int(lines[1].split(' ')[1])
        except:
            return

        if seqNum == self.rtspSeq:
            try:
                session = int(lines[2].split(' ')[1])
            except:
                session = self.sessionId

            if self.sessionId == 0:
                self.sessionId = session

            if self.sessionId == session:
                if int(lines[0].split(' ')[1]) == 200:
                    
                    if self.requestSent == self.SETUP:
                        self.state = self.READY
                        self.openRtpPort()
                        self.playEvent.clear() 
                        if (self.rtpThread is None) or (not self.rtpThread.is_alive()):
                            self.rtpThread = threading.Thread(target=self.listenRtp, daemon=True)
                            self.rtpThread.start()
                        
                        print("--- Auto-starting stream for pre-buffering ---")
                        self.sendRtspRequest(self.PLAY)
                        self.master.after(100, self.monitor_buffering)

                    elif self.requestSent == self.PLAY:
                        self.state = self.PLAYING

                    elif self.requestSent == self.PAUSE:
                        self.state = self.READY

                    elif self.requestSent == self.TEARDOWN:
                        self.state = self.INIT
                        self.teardownAcked = 1
    
    def openRtpPort(self):
        self.rtpSocket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.rtpSocket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1048576)
        except:
            pass
        self.rtpSocket.settimeout(0.5)
        try:
            self.rtpSocket.bind(('', self.rtpPort))
        except:
            tkMessageBox.showwarning('Unable to Bind', 'Unable to bind PORT=%d' %self.rtpPort)

    def handler(self):
        self.pauseMovie()
        if tkMessageBox.askokcancel("Quit?", "Are you sure you want to quit?"):
            self.exitClient()
        else: 
            self.playMovie()