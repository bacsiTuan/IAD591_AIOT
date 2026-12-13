# Demo đầy đủ trên PCB ESP32-S3-CAM v2.1.1

## Cảnh báo Telegram, không dùng còi/LCD

Cấu hình hiện tại đặt `LOCAL_BUZZER_ENABLED=false` và `LOCAL_LCD_ENABLED=false`
trong `BoardHardware.h`. Rút module còi và LCD khỏi mạch; firmware không chạy task
LCD, không khởi tạo bus LCD và để GPIO40 làm input, không phát tín hiệu điều khiển còi.
MQ-2, DS18B20, nước GPIO42, servo và camera vẫn hoạt động theo logic đã cấu hình.

Cháy: MQ-2 vượt ngưỡng sau warm-up hoặc DS18B20 vượt ngưỡng, có hold/hysteresis.
Ngập: tín hiệu GPIO42 khớp cực tính ướt và qua debounce. Thiết bị gửi telemetry qua
WSS; backend gửi Telegram một lần cho mỗi alarm_id, chống lặp qua reconnect và
thử gửi lại sau ít nhất 30 giây nếu Telegram lỗi trong khi cảnh báo còn hoạt động.
Mất Wi-Fi/backend thì không gửi được Telegram; không có còi dự phòng trong cấu hình này.

Trang Devices có `Test fire · Telegram` và `Test flood · Telegram + gate` khi backend
và firmware xác nhận các cờ output đã tắt. Hai tin thử ghi rõ FIRE/FLOOD simulated,
không giả làm sự kiện cảm biến thật. Thử ngập vẫn ra lệnh nâng servo; trạng thái cửa
chỉ là ước tính theo thời gian, không có công tắc hành trình. Sự kiện hết cảnh báo
được lưu trong lịch sử/web; luồng hiện tại không gửi thêm tin Telegram xác nhận an toàn.

Backend thêm `supports_output_flags` vào ready để firmware biết có thể gửi các
trường `lcd_enabled`/`buzzer_enabled`. Firmware vẫn dùng được với backend cũ, nhưng
chỉ backend mới mới hiển thị chính xác hai output bị tắt. Không thay token hay Wi-Fi.

## Cập nhật thử cảm biến nước đỏ, 13/12/2026

Thiết bị hiện nạp `WATER_RED_DIRECT_DEMO=true` trong `BoardHardware.h`: cảm biến đỏ
S/+/- cấp 3,3V, S vào GPIO42, GND chung. GPIO42 dùng `INPUT` không kéo lên nội bộ;
đã đặt `float_wet_level=1` trên backend và thiết bị đã xác nhận cấu hình. Tên trường
`float_*` và hardware profile được giữ để tương thích API v2; web hiển thị Water input.
Đây là phép thử digital, không phải đọc ADC hoặc đo số centimet nước.

Kết quả thử thật có người xác nhận: **khô = 0; nhúng nửa phần vạch đồng = 0**.
Không có chuyển trạng thái Wet, báo ngập hoặc lệnh nâng cửa trong lượt ướt.
Đầu nối S→42, +→3,3V, −→GND đã được người thực hiện xác nhận.
Vì vậy **chưa đạt kiểm tra cảm biến ngập tự động**. Không dùng lượt nạp thành công
hoặc Dry trên giao diện để khẳng định cảm biến đã hoạt động đúng khi nhúng nước.
Muốn giữ GPIO42 cần bộ so sánh ngưỡng với đầu ra digital tương thích 3,3V, hoặc dùng
lại phao tiếp điểm. Bo LV/HV của LCD chỉ chuyển mức điện áp.

Khi quay về phao hai dây: đặt `WATER_RED_DIRECT_DEMO=false`, biên dịch/nạp lại để bật
`INPUT_PULLUP`, rồi đặt cực tính ngập trên web theo chiều đóng/mở của phao và test lại.
Các mục hướng dẫn phao ở dưới áp dụng cho cấu hình phao/comparator, không chứng minh
cảm biến đỏ nối trực tiếp đã đạt.

Firmware: [ParkingCameraWS.ino](../firmware/esp32_camera/ParkingCameraWS/ParkingCameraWS.ino).
Giữ tất cả file `.h` cùng thư mục sketch, nhất là `BoardHardware.h`, `DemoSafety.h`,
`SafetyLogic.h`, `MultiWifi.h`, `MultiWifiPolicy.h`, `WifiProfiles.h` và `config.h` riêng đang dùng. Không đưa token, mật khẩu hoặc firmware
binary có chứa token lên Git. Pin camera và kết nối WSS vẫn giữ như bản đã chạy.

## Pin đúng theo PCB đã hàn

Đối chiếu [PDF PCB gốc](Mach_In_Thu_Cong_ESP32_S3_v2_1_1.pdf), trang 2.
Đây là cấu hình hiện tại, thay thế sơ đồ demo MQ-2/MQ-135 và còi GPIO21 trước đây.
`demo-wiring.svg/png` cũ chỉ là tài liệu của cấu hình cũ, không dùng để đấu bản này.

| Phần cứng | GPIO / kết nối | Nguồn / lưu ý |
|---|---|---|
| LCD1602 I2C | SDA21, SCL47 qua level shifter có sẵn | LCD 5V; LV của shifter 3,3V, HV 5V |
| DS18B20 | DATA41 | 3,3V; R3 4,7kΩ kéo DATA lên 3,3V đã có vị trí trên PCB |
| MQ-2 | AO qua cầu chia áp trên PCB tới GPIO1 | Module/heater 5V; không nối DO; giá trị web là mV tại GPIO |
| Servo cửa chống ngập | Signal14, đầu Servo GND/5V/14 | Nguồn 5V đủ dòng; không lấy nguồn từ GPIO/3V3 |
| Phao tiếp điểm khô hai dây | Một dây GPIO42, một dây GND tại đầu Ngập | Để trống chân 3,3V; hai dây không phân cực |
| Còi TMB12A05 | GPIO40 qua mạch NPN ngoài | Còi 5V, không cấp trực tiếp từ GPIO |
| Camera OV3660 | Giữ toàn bộ pin trong config.h | 2048x1536 (OV3660 max), JPEG Q14, XCLK 10MHz, H0/V1 |

Không dùng MQ-135 trong firmware PCB này. GPIO21 đã trả về LCD; phải tháo dây
điều khiển còi cũ khỏi GPIO21 trước khi nạp. GPIO40 cần lấy được ở chân/header ESP32
bằng dây ngoài; PDF PCB chưa có đầu nối còi. Không thay đổi đường đồng của PCB.

Phao ngang gắn qua thành bên khay ở độ cao muốn báo, cho phần nổi lên/xuống tự do.
Không nối phao với 5V/220V: trong mô hình nó chỉ đóng/ngắt giữa GPIO42 và GND.
Mặc định `float_wet_level=0`: tiếp điểm đóng khi nước cao. Nếu phao mở khi nước cao,
đổi thành HIGH trên web. Kiểm tra bằng tay trước khi lắp. Với kiểu đóng khi khô,
mở khi ướt (HIGH báo ngập), dây đứt cũng có thể tạo cảnh báo. Kiểu LOW không phân biệt
được dây đứt với khô. Phao chỉ phát hiện một mức, không đo được số centimet nước.

### Còi ngoài, không sửa PCB

```text
GPIO40 -- R 1k -- B transistor PN2222A / 2N2222
                    C -------- Còi (-)
GND ---------------- E
+5V -------------------------- Còi (+)
B -- R 10k -- GND
Diode 1N4148 song song còi: cathode có vạch về +5V, anode về C/còi (-).
```

Xác định B/C/E theo transistor thực tế. Nguồn các phần chung GND với ESP32.
PCB theo thiết kế dùng nguồn ổn áp 5V/3A, tụ 1000uF và diode/công tắc nhánh ESP32.
Kiểm tra nguồn dưới tải khi servo quay và camera chụp; không cấp qua 3V3.
Khi nạp USB, tắt công tắc nhánh cấp 5V ngoài vào ESP32 để tránh ghép nguồn không
kiểm soát; phần ngoại vi vẫn có thể dùng 5V ngoài và chung GND theo mạch thực tế.
Đo điện áp tại GPIO1 trước khi dùng: không đưa AO 5V trực tiếp vào GPIO.

## Logic báo cháy và chống ngập

- Báo cháy khi **MQ-2 vượt ngưỡng sau warm-up HOẶC DS18B20 vượt ngưỡng nhiệt độ**,
  giữ đủ 3 giây (chỉnh được). Nhiệt độ hoạt động ngay khi có mẫu hợp lệ, không đợi MQ.
- Mặc định MQ-2: 1500mV tại ADC, hysteresis 150mV; nhiệt độ: 60°C, hysteresis 5°C.
  Chỉ xóa báo khi MQ đã warm-up, cả hai thấp dưới ngưỡng reset đủ 10 giây.
  Nếu DS18B20 mất/rút dây: LCD/web báo lỗi; mẫu sai không biến thành 0°C,
  và không được dùng để xóa một báo cháy đang có. Không tự suy ra có cháy chỉ vì rút dây.
- **Cháy không nâng cửa chống ngập.** Còi cháy luôn ưu tiên, không tắt khi cửa nâng xong.
- Phao ổn định ở mức ướt 1000ms: báo ngập, nâng servo, còi ngập kêu ngắt quãng.
  Sau thời gian nâng mặc định 2000ms: tắt riêng âm báo ngập, vẫn giữ cảnh báo và cửa nâng.
  Nếu driver PWM báo lỗi, không coi nâng thành công và vẫn cho phép âm cảnh báo.
- Không có cảm biến hành trình. `raised_assumed` / `closed_assumed` chỉ là vị trí ước tính
  theo lệnh/góc và thời gian. Kẹt cơ khí hoặc servo không cấp nguồn không được tự phát hiện.
- Khi phao khô đủ debounce + dry hold mặc định 3000ms, có thể bấm **Lower gate · dry only**.
  Cửa không tự hạ khi nước rút. ESP32 kiểm tra lại phao và từ chối reset khi còn ướt,
  chưa ổn định, đang mô phỏng ngập hoặc đang chờ hết báo. Nước trở lại sẽ nâng lại.
- Mỗi lần boot, đợi mẫu phao ổn định trước khi phát lệnh vị trí servo. Boot khi đang ướt
  sẽ nâng, không phát lệnh đóng trước. Sau boot khi khô, firmware đặt vị trí đóng đã cài;
  trạng thái chốt cửa không được lưu xuyên mất nguồn.
- Task giám sát độc lập Wi-Fi/AI. DS18B20 chuyển đổi không chờ chặn 750ms; LCD có task riêng.
  LCD dùng bộ I2C khác camera SCCB, servo dùng LEDC timer1/channel2 khác camera timer0/channel0.

Đây là mô hình demo, không phải hệ báo cháy/chống ngập được chứng nhận. MQ-2 cần
conditioning theo nhà sản xuất; warm-up mặc định 120 giây không thay thời gian này.
Ngưỡng mV cần chỉnh theo nền không khí sạch; không coi mV là ppm.

## Nạp và cấu hình

1. Deploy backend mới trước khi nạp: hỗ trợ `safety_version=2`, giữ tương thích firmware v1.
   Không thay token, DB hoặc API AI. Backend vẫn một worker/replica như trước.
2. Arduino IDE: **ESP32S3 Dev Module**, Flash **16MB**, **OPI PSRAM**, **USB CDC enabled**,
   partition APP ít nhất **3MB**. Chọn đúng COM đang xuất hiện.
3. Library Manager: **WebSockets** (Markus Sattler), **ArduinoJson 7**, **WiFiManager**.
   OneWire và DallasTemperature được kèm trong `ParkingCameraWS/src/`; giữ nguyên thư mục
   này khi sao chép sketch. Bản OneWire kèm theo đã sửa giới hạn xuất GPIO của ESP32 cổ điển
   để DS18B20 hoạt động trên GPIO41 của ESP32-S3. Không thay bằng OneWire 2.3.8 chưa vá.
   PlatformIO đã ghim phiên bản. Không dùng `ESP32Servo` hoặc `LiquidCrystal_I2C` trong sketch này:
   driver PWM và LCD PCF8574 đã nằm trong `BoardHardware.h`.
4. Giữ `config.h` riêng đã có token/CA và pin camera; nạp sketch từ đúng thư mục.
   Tắt Serial Monitor đang giữ COM. Mã không xóa Wi-Fi NVS đã lưu.
5. Nếu dùng PlatformIO: `pio run -e esp32s3_camera`; nạp bằng
   `pio run -e esp32s3_camera -t upload --upload-port COMx`.
6. Serial 115200: xem dòng `PCB v2.1.1 ... monitoring started`, `DS18B20 GPIO41: 1 device(s)`, LCD online,
   camera PID/QXGA, Wi-Fi connected và Server ready. LCD không phát hiện vẫn chạy các phần khác.
   LCD driver dành cho backpack PCF8574 phổ biến: RS=P0, RW=P1, EN=P2, BL=P3, D4..7=P4..7.
   Driver dò 0x27/0x3f trước rồi toàn bộ dải PCF8574/PCF8574A (0x20–0x27,
   0x38–0x3f), thử cả hai thứ tự SDA/SCL để chẩn đoán giắc ngoài bị đảo, ở 50kHz.
   Log online ghi hai GPIO thực tế. Nếu chỉ nhận khi SDA47/SCL21 thì cần đối chiếu lại
   dây SDA/SCL ngoài. `no PCF8574 ACK with either SDA/SCL order` không phải xác nhận LCD hỏng:
   kiểm tra nguồn LV/HV, GND, kênh chuyển mức, dây và backpack trước.
   Nếu pin backpack khác sơ đồ PCF8574 trên, cần sửa driver theo module thực tế.
7. Wi-Fi nhiều mạng: AP `ParkingCam-Setup-XXXXXX`, mật khẩu `parking123`, trang
   `http://192.168.4.1`. Giữ BOOT 3 giây khi đang chạy để thêm/đổi mạng. **Configure WiFi**
   thêm một mạng, không xóa mạng khác; cùng SSID thì cập nhật mật khẩu. Tối đa 5 mạng.
   Mạng SDK cũ được nhập lại vào danh sách lúc nâng cấp. Tên mạng hiện trên trang chủ Setup.
   Khi mất mạng, thử trực tiếp lần lượt mạng đã lưu, tối đa 15 giây mỗi lượt,
   không chờ quét Wi-Fi nền (đã quan sát timeout trên bo camera lúc khởi động lại).
   Ưu tiên mạng kết nối thành công gần nhất, nếu mất/không kết nối được sẽ thử mạng khác.
   Không chuyển qua lại khi mạng hiện tại vẫn kết nối tốt. Chỉ Wi-Fi 2,4GHz thông thường;
   không hỗ trợ SSID ẩn, đăng nhập enterprise hoặc chuyển mạng chỉ vì mất Internet.
   Khi offline khoảng 30 giây và đã hết lượt thử, mở Setup. Setup mở bằng BOOT giữ nguyên
   tới Save/Exit. Setup tự động không có máy nối vào sẽ đóng sau 90 giây, thử mạng lại.
   Khi có người đang cấu hình, tạm dừng thử mạng để tránh lỗi STA busy.
   Nhập đủ mật khẩu mỗi lần Save; để trống nghĩa là mạng mở, không giữ mật khẩu cũ.
8. Mở web local, tab **Devices** (`/devices`). Kiểm tra ADC/nhiệt độ, phao, LCD và gate.
   Mở **Sensor thresholds & warm-up** để chỉnh ngưỡng, chiều phao, góc và thời gian servo.
   Cấu hình lưu backend và NVS; chờ config version được ACK. Firmware cũ chưa nhận được
   các chức năng phao/gate cho tới khi nạp bản mới.
9. Đầu tiên tháo liên kết cơ khí servo để chỉnh góc: mặc định đóng 10°, nâng 100°,
   xung 500–2500us/50Hz. Góc tăng không nhất thiết là nâng với cơ cấu của anh; có thể đổi ngược.
   Thay góc có thể quay servo ngay. Lắp lại sau khi kiểm tra không chạm hành trình/cản cơ khí.

### Lưu P305 và iphonetun

Bản nạp local có preset iphonetun trong `wifi-private.h` được Git bỏ qua. Header này
không có trong gói ZIP public. NVS giữ mạng đã thêm, kể cả khi nạp lại firmware mà
không xóa toàn bộ flash. Để thêm P305 mà giữ iphonetun:

1. Giữ BOOT 3 giây khi ESP đang chạy.
2. Nối `ParkingCam-Setup-XXXXXX`, mở `http://192.168.4.1`.
3. Configure WiFi, chọn đúng **P305 (2,4GHz)**, nhập mật khẩu và Save.
4. Kiểm tra kết nối/Server ready; lần sau khi chỉ có iphonetun, ESP tự thử mạng đã lưu.
5. Không bật Erase All Flash khi nạp nếu muốn giữ danh sách NVS. File preset riêng không
   ghi đè mật khẩu cùng SSID đã được anh cập nhật qua Setup.

LCD16x2 dùng chữ không dấu: PARKING MONITOR, MQ2 WARMUP, TEMP SENSOR ERR,
FIRE ALERT, FLOOD ALERT, FIRE + FLOOD và TEST. Dòng dưới luân phiên nhiệt độ/MQ-2
với trạng thái cửa khi đang báo. `GATE UP*` là ước tính, không có phản hồi vị trí.

## Camera và web giữ nguyên

Chụp thủ công **Test camera**, ảnh gần nhất, **Analyze AI**, các ô đỗ/biển số/thời gian,
mô hình 3D và khảo sát curbside vẫn dùng luồng hiện có. Sensor chỉ cập nhật telemetry,
không tự ghi trạng thái ô đỗ hoặc phiên tính phí.

Automatic capture mặc định tắt, chu kỳ mặc định **60 giây**, chỉnh 15–3600 giây.
Photo only hoặc Photo + AI + parking update. Lịch do backend điều khiển, ESP32 không
có vòng tự chụp mỗi phút riêng. Save/bật lịch đợi đủ một chu kỳ; bận thì bỏ qua, không chụp bù.
Giữ cấu hình tự động sẵn có trong DB khi nâng cấp. Tắt lịch khi kết thúc demo để dừng gọi AI.

| API sau base backend | Công dụng |
|---|---|
| GET/PUT `/api/cameras/garage-1/control` | Đọc/lưu cấu hình, telemetry, event, ACK |
| POST `/api/cameras/garage-1/command` | `test_alarm`, `silence`, `resume`, `test_flood`, `reset_gate` |

`test_alarm`: còi cháy giả lập 10s, không quay servo. `test_flood`: mô phỏng ngập 10s,
**có nâng cửa**, sau đó vẫn giữ cửa nâng tới reset khi khô. `silence`: im còi 60s,
không xóa báo hoặc hạ cửa. `resume`: hết im tạm. Test hết không xóa tín hiệu thật.
HTTP202 là đã gửi; `applied` chỉ xác nhận firmware đã áp dụng lệnh, không xác nhận
cơ cấu tới vị trí. `rejected` kèm lý do khi firmware chặn hạ cửa. Thiết bị firmware v1 không nhận
lệnh mới cho tới khi nạp và thông báo v2.

API cần X-Camera-Token; web proxy thêm server-side, không đưa token vào bundle.
Telemetry mỗi 5 giây và khi báo/cửa đổi trạng thái; offline hoặc quá 15s coi là stale.
Telegram phân biệt cháy/nhiệt, ngập và TEST; deduplicate theo episode, cháy mới khi
đang ngập vẫn tạo thông báo riêng. Có retry tối đa mỗi 30s khi báo còn active;
lỗi mạng mơ hồ vẫn có thể gửi trùng. Không có hàng đợi báo đã hết trong lúc offline.

## Trình tự test phần cứng

| Bước | Thử | Kết quả cần quan sát |
|---|---|---|
| 1 | Bật khi khô, DS18B20 đã nối | LCD có số nhiệt, MQ warm-up; servo đóng sau debounce |
| 2 | Nâng phao bằng tay, chưa đổ nước | Raw level đổi, chỉnh đúng LOW/HIGH báo ướt |
| 3 | Giữ phao ướt | Sau debounce cửa nâng; hết travel còi ngập im, cảnh báo vẫn còn |
| 4 | Bấm Lower gate khi ướt qua API | Firmware rejected, cửa giữ nâng |
| 5 | Hạ phao, chờ khô/clear rồi Lower gate | Hạ cửa; không tự hạ trước lệnh |
| 6 | Test alarm, Silence, Resume | Không nâng cửa; còi test đúng 10s, im tạm không xóa báo |
| 7 | Test flood | Ghi rõ TEST, nâng cửa, giữ nâng sau hết test tới reset |
| 8 | Nhiệt vượt ngưỡng tạm thấp ở môi trường an toàn | Báo sau hold; không nâng cửa; đặt lại ngưỡng sau test |
| 9 | MQ ADC qua ngưỡng đã hiệu chỉnh | Báo sau hold; không dùng lửa/khí nguy hiểm để demo |
| 10 | Rút DS18B20 | TEMP SENSOR ERR, giá trị unavailable, không xóa báo cháy đang có |
| 11 | Cháy và ngập đồng thời | Cửa nâng do ngập, còi cháy tiếp tục sau hết travel |
| 12 | Tắt Wi-Fi | LCD/còi/phao/servo vẫn chạy, web stale; reconnect gửi trạng thái hiện tại |
| 13 | Test camera + Analyze AI rồi lịch 60s | Ảnh mới/AI/3D hoạt động; camera không làm đứng sensor |
| 14 | Reset khi phao ướt | Không phát lệnh đóng trước khi nâng; ngưỡng/Wi-Fi còn lưu |

Chưa thực hiện những bước phần cứng này trên mạch đã lắp. Tới lúc có phao cần ghi
kết quả thực tế, không coi build/test giả lập là chứng minh servo hay cảm biến đã hoạt động.

## Kiểm tra Wi-Fi và khởi động lại ngày 13/12/2026

Đã quan sát trên ESP32-S3 COM9: NVS lưu đủ iphonetun và P305, reset vẫn còn hai mạng.
Bản sửa thử trực tiếp SSID đã lưu tự nối P305 (192.168.2.106), WebSocket ready khoảng
7 giây sau reset. Chụp một ảnh photo-only thành công, JPEG gốc 1600x1200, 54355 byte;
config version được ACK, không chạy AI/không kích còi trong kiểm tra này.
Lượt quét nền ở bản trước đã timeout trên bo nên đã thay bằng thử tuần tự các profile.
Chưa kiểm tra chuyển thật sang hotspot iphonetun trong lượt này; danh sách và chính
sách chọn mạng đã kiểm tra. Tại thời điểm kiểm tra, LCD/DS18B20 chưa được nhận diện;
phần cứng các sensor/servo vẫn cần kiểm tra riêng theo bảng demo.

## Kiểm tra camera trước đây

### Ảnh xuất hiện mảng xanh/đen ở cuối khung hình

Đã quan sát lỗi ngay trong JPEG gốc lưu trên backend, không chỉ ảnh render của web.
File có đủ kích thước metadata và marker JPEG đầu/cuối; marker hợp lệ không đảm bảo
mọi pixel bên trong đều đúng. Sau cắm lại nguồn, hai ảnh baseline đã bình thường:
lỗi gián đoạn, chưa cô lập được nguồn/cáp/sensor hay timing là nguyên nhân duy nhất.

Profile camera hiện tại chụp 2048x1536 (QXGA), XCLK 10 MHz, JPEG quality
14 và một framebuffer `CAMERA_GRAB_WHEN_EMPTY`. Firmware in sensor PID/PSRAM lúc
khởi động, kiểm tra marker đầu/cuối JPEG và in CRC32 trước khi gửi để đối chiếu
với ảnh tải xuống khi cần. CRC và marker không thay thế kiểm tra chất lượng ảnh.

Ở lượt kiểm tra profile 800x600 trước đó, ba ảnh nhận thành công không có mảng xanh/đen; có một lượt ngắt WS
trong quá trình thử rồi tự reconnect. Đây là kiểm tra bench ngắn, chưa chứng minh
hết lỗi dài hạn. Giữ nguồn USB ổn định; nếu lỗi trở lại, tắt nguồn trước khi kiểm tra
cáp FFC/đầu nối và thử lại nguồn/cáp. Ảnh mờ hoặc rung cần xử lý vị trí camera/lấy nét,
không coi việc sửa màu là đã đạt chất lượng đọc biển số.

Tham khảo: [Espressif camera driver, framebuffer và PSRAM](https://github.com/espressif/esp32-camera#important-to-remember).

Ở lượt tăng độ phân giải trước, firmware đã dùng `FRAMESIZE_UXGA` (1600x1200),
vẫn một framebuffer PSRAM, XCLK 10 MHz và JPEG quality 14. Đã kiểm tra kích thước
JPEG nhận trên backend là 1600x1200 và ảnh vẫn đúng chiều. Đây là tăng số pixel,
không làm góc nhìn ống kính rộng hơn. Nếu chưa thấy đủ các ô theo chiều ngang,
lùi/nâng camera hoặc dùng ống kính có góc phù hợp; không chuyển sang 16:9 chỉ để
cắt bớt trên/dưới. Cố định vị trí và lấy lại ảnh tham chiếu/vẽ ô sau khi di chuyển camera.

### Độ phân giải tối đa OV3660: 2048x1536

Bản hiện tại dùng `FRAMESIZE_QXGA` (2048x1536, khoảng 3,15MP), mức tối đa của OV3660
trong [bảng cảm biến Espressif](https://github.com/espressif/esp32-camera/blob/master/driver/sensor.c).
Vẫn JPEG Q14, XCLK 10MHz, một framebuffer PSRAM WHEN_EMPTY và H0/V1. Log khởi động
in kích thước thực tế từ trạng thái driver thay vì chuỗi kích thước ghi cố định.

Đã build/nạp COM9 và kiểm tra JPEG gốc nhận qua WebSocket ngày 13/12/2026:
2048x1536, 80034 byte, ảnh giải mã được, backend connected và config ACK.
Ảnh lúc thử đang hướng đèn/trần, chưa kiểm tra chất lượng đọc biển số ở 3MP.
Không chạy AI, không kích còi. Đây là thử một ảnh, chưa chứng minh độ ổn định lâu dài.
Giữ ảnh gốc; không resize/phóng lớn phần mềm để coi là độ phân giải sensor cao hơn.
Tăng số pixel không mở rộng góc nhìn và không thay việc chỉnh vị trí/lấy nét ống kính.

### Ảnh ngược hoặc biển số bị lật gương

Firmware đặt OV3660 theo vị trí gắn hiện tại: `hmirror=0`, `vflip=1`.
Thực hiện ở sensor trước khi chụp JPEG,
vì vậy ảnh lưu, ảnh web và dữ liệu gửi AI cùng chiều; không dùng CSS để chỉ lật giao diện.
Log khởi động có `Camera orientation: driver H=... V=... -> H=0 V=1`.
Sau khi nạp, chụp ảnh mới để thay ảnh cũ đã lưu. Đặt một tờ chữ bất đối xứng/biển số
trước camera và kiểm tra đọc từ trái sang phải.

Nếu đã vẽ ô đỗ hoặc dải curb theo ảnh bị lật trước đây, lấy ảnh tham chiếu mới và
vẽ/lưu lại vùng tương ứng trong Parking area trước khi chạy AI/tự động phân tích.
Thay đổi hướng ảnh không tự thay tọa độ các vùng đã lưu. Chỉnh hướng không sửa mất nét.

## Kiểm tra phần mềm của bản PCB

- PlatformIO ESP32-S3 Arduino core 2.0.17: biên dịch firmware đầy đủ.
- 11 assertion chính sách Wi-Fi: chọn mạng đã lưu, thử mạng khác sau lỗi, không thử AP lạ,
  bảo vệ Setup manual/client/Save, tự thử lại khi Setup fallback hết 90s và timer rollover.
- 8 nhóm assertion C++: warm-up/OR/hysteresis, lỗi nhiệt, phao/debounce, startup ướt,
  báo đồng thời, chốt cửa/reset, test/mute, rollover và lỗi PWM/calibration.
- Backend: 127 test với SQLite tạm và AI/Telegram giả lập.
- Frontend: production build, 15 unit test và 27 test Edge với API giả lập gồm cấu hình
  phao/góc/nhiệt, ngập, trạng thái ước tính, lệnh reset bị từ chối và dữ liệu stale.

Nguồn driver: [DallasTemperature](https://github.com/milesburton/Arduino-Temperature-Control-Library),
[OneWire](https://github.com/PaulStoffregen/OneWire),
[Espressif LEDC](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32s3/api-reference/peripherals/ledc.html).
