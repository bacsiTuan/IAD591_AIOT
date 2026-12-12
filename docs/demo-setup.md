# Demo tích hợp camera, cảm biến và web

Firmware: `firmware/esp32_camera/ParkingCameraWS/ParkingCameraWS.ino`.
Giữ nguyên `config.h` riêng, token, CA và pin camera đang chạy được. Hai file mới
`DemoSafety.h`, `SafetyLogic.h` phải nằm cùng thư mục với file `.ino`.

## Chức năng đã ghép

- Chụp thủ công **Test camera**, hiển thị ảnh mới nhất; **Analyze AI** xử lý đúng ảnh đang xem.
- Bãi có ô cố định: vẽ ô ngang/dọc/chéo, trạng thái, biển số đọc được, phiên đỗ,
  thời gian, phí, vé tháng, giải phóng thủ công và mô hình 3D theo cấu hình.
- Bãi dọc lề đường: vẽ dải đường, hiệu chuẩn chiều dài, phát hiện khoảng trống,
  vùng bị che và mô hình 3D. Chế độ này không tạo phiên tính phí.
- **Automatic capture**: mặc định tắt, chu kỳ mặc định **60 giây**; đổi được
  15–3600 giây. Chọn **Photo only** hoặc **Photo + AI + parking update**.
  Lưu trên backend; tiếp tục khi đóng tab web. Đợi đủ một chu kỳ sau bật/lưu/restart.
  Khi thiết bị bận, backend bỏ qua lượt đó, không xếp hàng chụp bù.
- MQ-2, MQ-135 và còi chạy bằng task riêng tại ESP32, không phụ thuộc tốc độ AI/mạng.
  Vượt ngưỡng một trong hai cảm biến liên tục 3 giây thì báo; chỉ hết báo khi cả hai
  xuống dưới ngưỡng trừ hysteresis liên tục 10 giây. Các thời gian/ngưỡng chỉnh trên web.
- Web hiển thị mV tại ADC, warm-up, báo khói/khí, trạng thái Telegram và lịch sử chuyển trạng thái.
- **Test alarm · 10 s**: còi và sự kiện mô phỏng; Telegram ghi rõ TEST. Không cần đốt gì.
  **Silence · 60 s** chỉ im còi tạm thời, không xóa báo; tự kêu lại nếu vẫn còn báo.
  **Resume buzzer** bật lại ngay. Test kết thúc không xóa báo từ cảm biến thật.
- Mất mạng vẫn báo tại chỗ; web đánh dấu dữ liệu cũ, không coi offline là an toàn.
  Cấu hình ngưỡng được lưu NVS và dùng lại sau reset.

Không có cảm biến/ngăn cửa chống ngập trong bản demo này. MQ-135 là cảm biến
chất lượng không khí, MQ-2 nhạy với khói/khí cháy: đây là **cảnh báo khói/khí
của mô hình**, không phải kết luận chắc chắn có cháy hay một hệ báo cháy được chứng nhận.

## Đấu dây

![Wiring](demo-wiring.svg)

| Thiết bị | Nối vào |
|---|---|
| MQ-2 VCC / GND | Nguồn ngoài ổn áp 5 V / GND chung |
| MQ-2 AO | Điện trở 10 kΩ → nút ADC → GPIO1; thêm 10 kΩ từ nút ADC xuống GND |
| MQ-135 VCC / GND | Nguồn ngoài ổn áp 5 V / GND chung |
| MQ-135 AO | Điện trở 10 kΩ → nút ADC → GPIO2; thêm 10 kΩ từ nút ADC xuống GND |
| Hai chân DO | Không nối |
| GPIO21 | Qua điện trở 1 kΩ tới B transistor PN2222A / 2N2222 |
| B transistor | Thêm điện trở 10 kΩ xuống GND để còi tắt khi khởi động |
| E transistor | GND chung |
| C transistor | Chân âm còi TMB12A05 |
| Chân dương còi | +5 V nguồn ngoài |
| Diode 1N4148 | Mắc song song còi: cathode có vạch vào +5 V; anode vào C/âm còi |
| ESP32 | Cấp USB; nối GND ESP32 với GND nguồn ngoài |

Chuẩn bị: 4 điện trở 10 kΩ cho 2 cầu chia áp; 1 điện trở 10 kΩ kéo B xuống GND;
1 điện trở 1 kΩ; 1 transistor; 1 diode; dây/breadboard; nguồn ngoài 5 V / 2 A.
Có thể thêm 100 nF từ mỗi chân ADC xuống GND và tụ 100 µF trên nguồn ngoài gần module.
Không lấy nguồn heater MQ từ GPIO/3V3. Không nối AO 5 V trực tiếp vào ESP32.
Hai nguồn chỉ nối chung GND; không chập +5 V nguồn ngoài vào VBUS/5V của ESP32 khi đang cấp USB.
Kiểm tra đúng chân B/C/E theo linh kiện thực tế, không suy ra từ hướng vỏ transistor.

Các pin này trống theo pin camera hiện tại của dự án. Firmware có kiểm tra xung đột
với toàn bộ pin camera lúc biên dịch. Nếu board không đưa GPIO1/2/21 ra chân cắm,
phải chọn lại theo sơ đồ board trước khi đấu. Ngắt nguồn trước khi cắm dây.

## Nạp Arduino IDE

1. Cài **esp32 by Espressif Systems**. Chọn **ESP32S3 Dev Module**, Flash **16 MB**,
   PSRAM **OPI PSRAM**, **USB CDC On Boot: Enabled**, partition APP ít nhất **3 MB**.
   Chọn đúng cổng COM hiện xuất hiện của board; không mặc định COM9 nếu Windows đổi số.
2. Thư viện: **WebSockets** (Markus Sattler / Links2004), **ArduinoJson 7**, **WiFiManager**.
   `Preferences`, `esp_camera` đi theo core; không cần ESP32Servo hoặc LiquidCrystal_I2C cho sketch này.
3. Mở `.ino` trong đúng thư mục, giữ `config.h` hiện có. Nạp khi không mở Serial Monitor khác
   đang giữ cổng. Nếu cần download mode: giữ BOOT, nhấn RESET, thả BOOT rồi chọn lại cổng.
4. Serial Monitor 115200. Dòng khởi động phải có `MQ sensors and local buzzer started`;
   sau Wi-Fi/NTP phải có `Server ready`.
5. Cấu hình Wi-Fi như trước: AP `ParkingCam-Setup-XXXXXX`, mật khẩu `parking123`,
   mở `http://192.168.4.1`; Wi-Fi 2.4 GHz. Giữ BOOT 3 giây **khi đang chạy** để đổi mạng.

Nếu log báo `sta is connecting, cannot set config`, nạp bản sửa Wi-Fi mới:
firmware dừng lượt kết nối cũ trước khi áp dụng mật khẩu mới và không gọi reconnect
định kỳ khi trang Setup đang mở. Khi mất Wi-Fi, driver thử khôi phục trước; sau
30 giây mở Setup ổn định. Khi Setup đã mở, Save lại mạng hoặc reset để thử mạng đã lưu.

## Backend và web

Deploy backend mới trước khi nạp firmware mới. `ensure_schema()` tự tạo bảng mới
`camera_controls`, `device_events`; không xóa dữ liệu phiên cũ. Giữ nguyên biến môi trường
DB, OpenAI, Telegram và `CAMERA_WS_TOKEN`; không đưa token vào frontend bundle.
Vẫn dùng **một worker / một replica**. Backend có task scheduler trong lifespan,
không cần thêm cron bên ngoài. Đảm bảo host không sleep khi muốn chụp liên tục.

Frontend chạy `npm install` nếu chưa có dependencies, rồi `npm run dev`.
Mở `http://127.0.0.1:5173`. Tab **Overview** hiển thị ảnh và mô hình bãi đỗ;
tab **Devices** (`/devices`) chứa cảm biến, còi và lịch chụp tự động.
Proxy Vite lấy token server-side từ `backend/.env.camera`
như trước; backend đích vẫn là `https://iota-api-ctxt6.ondigitalocean.app/ai-iot`.
Điều khiển qua các route được cho phép, yêu cầu same-origin và action header.

| Route mới, sau base backend | Chức năng |
|---|---|
| `GET /api/cameras/garage-1/control` | Cấu hình, telemetry, log báo và ack lệnh |
| `PUT /api/cameras/garage-1/control` | Lưu toàn bộ cấu hình đã validate |
| `POST /api/cameras/garage-1/command` | `{"action":"test_alarm"}`, `silence`, `resume` |

Các route trên cần `X-Camera-Token` nếu gọi bằng Postman; web local proxy tự thêm.
HTTP 202 nghĩa là đã gửi lệnh; chỉ khi `last_command.status=applied` mới có ack của ESP32.
`telemetry.config_version` khớp `version` thì cấu hình sensor đã được firmware nhận.
Telemetry gửi mỗi 5 giây và khi đổi báo; báo tại ESP32 không đợi Telegram.
Telegram lỗi được thử lại tối đa mỗi 30 giây khi sự kiện vẫn đang hoạt động.
Backend ghi nhớ episode đã gửi thành công; lỗi mạng với kết quả gửi không rõ vẫn có thể
tạo tin trùng khi retry. Nếu báo xảy ra rồi hết hoàn toàn trong lúc mất mạng, không có
hàng đợi sự kiện offline trên ESP32 để gửi lại sau đó.

## Chuẩn bị và demo

1. Kiểm tra sơ đồ, bật nguồn, cho sensor ổn định trong không khí sạch. Mặc định code
   bỏ qua ngưỡng trong 120 giây đầu, nhưng đây chỉ là thời gian đợi khởi động.
   Datasheet MQ-2/MQ135 yêu cầu conditioning ban đầu **hơn 48 giờ** ở điều kiện test;
   120 giây không thay thế bước này. Quan sát mV nền và chỉnh ngưỡng cao hơn nền ổn định.
   Cầu chia áp làm mV hiển thị xấp xỉ bằng nửa AO; không coi mV là ppm.
2. **Test camera** → thấy ảnh mới → **Analyze AI** → xem trạng thái, biển số đọc được và 3D.
3. Bật **Automatic capture**, 60 giây, Photo + AI, Save. Đổi vị trí xe trước lượt tiếp theo;
   xác nhận ảnh mới và trạng thái đổi. Tắt chế độ tự động khi kết thúc demo để dừng gọi AI.
4. **Test alarm · 10 s** → kiểm tra còi, TEST ALARM trên web và tin Telegram TEST.
   Bấm Silence → báo vẫn còn nhưng im còi; Resume → kêu lại. Nút này không kiểm tra
   độ nhạy MQ; muốn kiểm tra đường ADC không dùng lửa: rút AO, dùng biến trở 10 kΩ
   giữa 3V3/GND, chân giữa qua chính cầu chia áp đã vẽ, xoay qua ngưỡng tạm thấp phù hợp.
   Đo điện áp và không vượt 3.3 V tại GPIO; trả lại ngưỡng/đấu dây sau thử.
5. Kiểm tra ngưỡng OR: từng kênh riêng có thể kích hoạt; lên cao đủ 3 giây mới báo,
   xuống thấp đủ 10 giây mới hết. Silence hết 60 giây phải tự kêu lại nếu tín hiệu còn cao.
6. Tắt Wi-Fi khi tín hiệu ADC đang cao: còi vẫn chạy; web stale. Bật lại Wi-Fi:
   WS tự reconnect, gửi trạng thái hiện tại, không phát lại ảnh cũ.
7. Sau reset: Wi-Fi và ngưỡng còn lưu; warm-up chạy lại. Scheduler còn cấu hình trong DB.

Chưa thể kết luận độ nhạy hoặc độ chính xác trên phần cứng chỉ từ test phần mềm.
Hệ thống hiện theo dõi phiên bằng biển số đọc được; một lần đọc mất biển số có thể chia
phiên đỗ. Không trình bày cơ chế grace trong bài báo như tính năng đã triển khai.
Các API nghiệp vụ cũ chưa có hệ thống đăng nhập hoàn chỉnh: dùng trong phạm vi demo đã giới hạn.

## Bằng chứng kiểm tra phần mềm

### Ảnh xuất hiện mảng xanh/đen ở cuối khung hình

Đã quan sát lỗi ngay trong JPEG gốc lưu trên backend, không chỉ ảnh render của web.
File có đủ kích thước metadata và marker JPEG đầu/cuối; marker hợp lệ không đảm bảo
mọi pixel bên trong đều đúng. Sau cắm lại nguồn, hai ảnh baseline đã bình thường:
lỗi gián đoạn, chưa cô lập được nguồn/cáp/sensor hay timing là nguyên nhân duy nhất.

Profile camera hiện tại chụp 1600x1200 (UXGA), XCLK 10 MHz, JPEG quality
14 và một framebuffer `CAMERA_GRAB_WHEN_EMPTY`. Firmware in sensor PID/PSRAM lúc
khởi động, kiểm tra marker đầu/cuối JPEG và in CRC32 trước khi gửi để đối chiếu
với ảnh tải xuống khi cần. CRC và marker không thay thế kiểm tra chất lượng ảnh.

Ở lượt kiểm tra profile 800x600 trước đó, ba ảnh nhận thành công không có mảng xanh/đen; có một lượt ngắt WS
trong quá trình thử rồi tự reconnect. Đây là kiểm tra bench ngắn, chưa chứng minh
hết lỗi dài hạn. Giữ nguồn USB ổn định; nếu lỗi trở lại, tắt nguồn trước khi kiểm tra
cáp FFC/đầu nối và thử lại nguồn/cáp. Ảnh mờ hoặc rung cần xử lý vị trí camera/lấy nét,
không coi việc sửa màu là đã đạt chất lượng đọc biển số.

Tham khảo: [Espressif camera driver, framebuffer và PSRAM](https://github.com/espressif/esp32-camera#important-to-remember).

Theo yêu cầu tăng độ phân giải, firmware hiện dùng `FRAMESIZE_UXGA` (1600x1200),
vẫn một framebuffer PSRAM, XCLK 10 MHz và JPEG quality 14. Đã kiểm tra kích thước
JPEG nhận trên backend là 1600x1200 và ảnh vẫn đúng chiều. Đây là tăng số pixel,
không làm góc nhìn ống kính rộng hơn. Nếu chưa thấy đủ các ô theo chiều ngang,
lùi/nâng camera hoặc dùng ống kính có góc phù hợp; không chuyển sang 16:9 chỉ để
cắt bớt trên/dưới. Cố định vị trí và lấy lại ảnh tham chiếu/vẽ ô sau khi di chuyển camera.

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

Bản tích hợp được kiểm tra bằng 116 test backend, 15 test frontend unit và 23 test
trình duyệt Edge với API/AI/Telegram giả lập. Firmware PlatformIO đã biên dịch thành công
với Arduino ESP32 2.0.17 (platform espressif32 6.12.0) và các dependency đã ghim phiên bản.
`firmware/esp32_camera/tests/safety_logic.cpp` có bốn nhóm assertion lúc biên dịch:
warm-up/hold/hysteresis, từng kênh cảm biến và debounce, độc lập test/silence/báo thật,
và tràn bộ đếm thời gian. Đây không thay thế kiểm tra ADC/còi trên mạch đã đấu.

## Nguồn thông số linh kiện

- [Winsen MQ-2: 5 V heater, preheat >48 h](https://www.winsen-sensor.com/sensors/combustible-sensor/mq2.html).
- [Winsen MQ135 manual](https://www.winsen-sensor.com/manual/mq135.html).
- [TMB12A05 active 5 V buzzer, 30 mA](https://www.lcsc.com/product-detail/Buzzers_YUEXIN_C781860.html).
- [Espressif Arduino ADC API](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/adc.html).
