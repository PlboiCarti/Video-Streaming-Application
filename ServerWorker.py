from random import randint
import sys, traceback, threading, socket

from VideoStream import VideoStream
from RtpPacket import RtpPacket
import time

class ServerWorker:
    SETUP = 'SETUP'
    PLAY = 'PLAY'
    PAUSE = 'PAUSE'
    TEARDOWN = 'TEARDOWN'
    
    INIT = 0
    READY = 1
    PLAYING = 2
    state = INIT

    OK_200 = 0
    FILE_NOT_FOUND_404 = 1
    CON_ERR_500 = 2
    
    clientInfo = {}
    
    def __init__(self, clientInfo):
        self.clientInfo = clientInfo
        self.clientInfo['seqNum'] = 0
        self.stop_recv = False  # ← Thêm flag để dừng recv thread
        
        # --- CẤU HÌNH RTP TIME ---
        self.CLOCK_RATE = 90000
        self.FPS = 30
        self.TS_STEP = self.CLOCK_RATE // self.FPS
        self.ts_base = randint(0, 0xFFFFFFFF) # Tạo base ngay từ đầu
        
    def run(self):
        threading.Thread(target=self.recvRtspRequest).start()
    
    def recvRtspRequest(self):
        """Receive RTSP request from the client."""
        connSocket = self.clientInfo['rtspSocket'][0]
        while True:
            try:   
                data = connSocket.recv(256)
                if data:
                    print("Data received:\n" + data.decode("utf-8"))
                    self.processRtspRequest(data.decode("utf-8"))
                else:
                    print("Client closed connection gracefully")
                    break
            except ConnectionResetError:
                # Xảy ra khi Client bị tắt đột ngột mà không kịp báo đóng kết nối tử tế.
                print("Client reset connection")
                break
            except BrokenPipeError:
                # Thường xảy ra khi Server cố gửi dữ liệu vào một kết nối mà Client đã đóng rồi.
                print("Broken pipe - client disconnected")
                break
            except OSError as e:
                # Lỗi hệ thống chung
                if e.winerror == 10038:
                    # Nếu gặp lỗi 10038 (Socket đóng), ta thoát vòng lặp recvRtspRequest
                    print("Socket closed by another thread (TEARDOWN)")
                    break
                else:
                    print(f"OSError: {e}")
                    break
            except socket.timeout: 
                print("Socket timeout - no data received")
                continue
            except Exception as e:
                print(f"Socket error: {type(e).__name__}: {e}")
                break

    
    def processRtspRequest(self, data):
        """Process RTSP request sent from the client."""
        # Get the request type
        request = data.split('\n')
        line1 = request[0].split(' ')
        requestType = line1[0]
        
        # Get the media file name
        filename = line1[1]
        
        # Get the RTSP sequence number 
        seq = request[1].split(' ')
        
        # Process SETUP request
        if requestType == self.SETUP:
            if self.state == self.INIT:
                # Update state
                print("processing SETUP\n")
                
                try:
                    self.clientInfo['videoStream'] = VideoStream(filename)
                    self.state = self.READY
                except IOError:
                    self.replyRtsp(self.FILE_NOT_FOUND_404, seq[1])
                    return
                
                # Generate a randomized RTSP session ID
                self.clientInfo['session'] = randint(100000, 999999)
                
                # Send RTSP reply
                self.replyRtsp(self.OK_200, seq[1])
                
                # Get the RTP/UDP port from the last line
                self.clientInfo['rtpPort'] = request[2].split(' ')[3]
        
        # Process PLAY request 		
        elif requestType == self.PLAY:
            if self.state == self.READY:
                print("processing PLAY\n")
                self.state = self.PLAYING
                
                # Create a new socket for RTP/UDP
                self.clientInfo["rtpSocket"] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                
                self.replyRtsp(self.OK_200, seq[1])
                
                # Create a new thread and start sending RTP packets
                self.clientInfo['event'] = threading.Event() #enable/disable RTP sending stream -> Báo tắt cho luồng gửi RTP
                self.clientInfo['worker']= threading.Thread(target=self.sendRtp) #thread to send RTP packets (PLAY)
                self.clientInfo['worker'].start()
        
        # Process PAUSE request
        elif requestType == self.PAUSE:
            if self.state == self.PLAYING:
                print("processing PAUSE\n")
                self.state = self.READY
                
                self.clientInfo['event'].set() #send signal to stop sending RTP packets (tức là báo cho các thread đang chờ là đã xảy ra)
            
                self.replyRtsp(self.OK_200, seq[1])
        
        # Process TEARDOWN request
        elif requestType == self.TEARDOWN:
            print("processing TEARDOWN\n")

            if 'event' in self.clientInfo:
                self.clientInfo['event'].set()
            
            self.replyRtsp(self.OK_200, seq[1])
            
            # Close the RTP/UDP socket
            try:
                if 'rtpSocket' in self.clientInfo:
                    self.clientInfo['rtpSocket'].close()
            except:
                pass

            # Close the RTSP/TCP socket
            try:	
                connSocket = self.clientInfo['rtspSocket'][0]
                connSocket.close()
                print("[TEARDOWN] TCP socket closed")
            except Exception as e:
                print(f"[TEARDOWN] Error closing socket: {e}")
                pass
            
            # ← Thoát recvRtspRequest bằng cách return
            return  # ← QUAN TRỌNG: thoát hàm processRtspRequest
        
    def sendRtp(self):
        """Send RTP packets over UDP."""
        MAX_RTP_PAYLOAD = 1400 # Kích thước tối đa mỗi mảnh (bytes)
        
        while True:
            self.clientInfo['event'].wait(0.033) # Frame rate ~30fps
            
            # Stop sending if request is PAUSE or TEARDOWN
            if self.clientInfo['event'].isSet(): #check if the event is set or not
                break 
                
            data = self.clientInfo['videoStream'].nextFrame()

            if data: 
                frameNumber = self.clientInfo['videoStream'].frameNbr()
                try:
                    address = self.clientInfo['rtspSocket'][1][0] #client address (ip)
                    port = int(self.clientInfo['rtpPort']) #client's RTP port (where the RTP packets are received)

                    # --- LOGIC PHÂN MẢNH (FRAGMENTATION) ---
                    data_len = len(data)
                    idx = 0

                    packet_count = 0

                    while idx < data_len:
                        if self.clientInfo['event'].isSet():
                            break

                        # Lấy một chunk dữ liệu
                        chunk = data[idx : idx + MAX_RTP_PAYLOAD]
                        idx += MAX_RTP_PAYLOAD

                        # Kiểm tra xem đây có phải mảnh cuối cùng của frame không?
                        if idx >= data_len:
                            marker = 1  # Mảnh cuối cùng
                        else:
                            marker = 0  # Chưa phải mảnh cuối cùng

                        self.clientInfo['seqNum'] += 1

                        packet = self.makeRtp(chunk, self.clientInfo['seqNum'], marker, frameNumber)

                        if self.state == self.PLAYING:
                            try:
                                self.clientInfo['rtpSocket'].sendto(packet,(address,port)) #send to client address and port
                                
                                # --- [FIX CORRUPT VIDEO] ---
                                # Kỹ thuật "Batch Sleep":
                                # Thay vì sleep mỗi gói (quá chậm), ta gửi 1 chùm 20 gói rồi mới nghỉ cực ngắn.
                                
                                packet_count += 1
                                if packet_count % 20 == 0:
                                    time.sleep(0.002)
                            except OSError as e:
                                #Nếu gặp lỗi 10038 (Socket đóng), ta lờ đi và coi như dừng gửi
                                if e.winerror == 10038:
                                    print("Connection closed. Stopping RTP send.")
                                else:
                                    print(f"Error sending RTP: {e}")
                except:
                    print("Connection Error")
                    print('-'*60)
                    traceback.print_exc(file=sys.stdout)
                    print('-'*60)

    def makeRtp(self, payload, seqNumber, marker, frameNumber):
        """RTP-packetize the video data."""
        version = 2
        padding = 0
        extension = 0
        cc = 0
        pt = 26  # MJPEG type
        seqnum = seqNumber
        ssrc = 0

        timestamp = (self.ts_base + frameNumber * self.TS_STEP) & 0xFFFFFFFF

        rtpPacket = RtpPacket()
        rtpPacket.encode(version, padding, extension, cc,
                         seqnum, marker, pt, ssrc,
                         payload, timestamp)

        return rtpPacket.getPacket()

        
    def replyRtsp(self, code, seq):
        """Send RTSP reply to the client."""
        try:
            connSocket = self.clientInfo['rtspSocket'][0]
            if code == self.OK_200:
                print("200 OK")
                reply = 'RTSP/1.0 200 OK\nCSeq: ' + seq + '\nSession: ' + str(self.clientInfo['session'])
                connSocket.send(reply.encode())
        
            # Error messages
            elif code == self.FILE_NOT_FOUND_404:
                print("404 NOT FOUND")
                reply = 'RTSP/1.0 404 NOT FOUND\nCSeq: ' + seq + '\nSession: ' + str(self.clientInfo['session'])
                connSocket.send(reply.encode())
            elif code == self.CON_ERR_500:
                print("500 CONNECTION ERROR")
                reply = 'RTSP/1.0 500 CONNECTION ERROR\nCSeq: ' + seq + '\nSession: ' + str(self.clientInfo['session'])
                connSocket.send(reply.encode())
        except:
            print("Connection Error")
            print('-'*60)
            traceback.print_exc(file=sys.stdout)
            print('-'*60)

