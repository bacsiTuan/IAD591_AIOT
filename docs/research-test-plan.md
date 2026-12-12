# Kế hoạch test nghiên cứu Smart Parking AIoT — bản 2 theo phiếu phản biện

**Nhóm 1 · IAD591 · cập nhật 13/12/2026**

Bài: *Parking Slot, Plate and Session Monitoring with an ESP32-S3 Camera and a Vision-Language Model*.

Mục tiêu là đo hiệu quả và giới hạn của hệ thống, không đặt trước kết quả phải đạt. Phân biệt kiểm thử phần mềm, mô phỏng và thực nghiệm trên sản phẩm. Những kết quả chưa thu được để trống.

## 1. Đối chiếu trực tiếp với phản biện

| Ý kiến phản biện | Thí nghiệm đáp ứng | Bằng chứng phải có |
|---|---|---|
| Ảnh biến đổi từ 4 ảnh gốc chưa chứng minh khả năng xử lý cảnh mới | Test 1A: cảnh độc lập từ OV3660 | JPEG gốc, nhãn người quan sát, chia dev/test, chỉ số riêng ô/biển/vật cản/độ trễ |
| Chưa biết tác dụng của prompt và hậu xử lý; hai tín hiệu vị trí cùng do VLM sinh ra | Test 1B: A prompt cũ, B prompt mới, C prompt mới + hậu xử lý | Cùng cảnh/model/tham số; B/C dùng cùng raw response; đếm lỗi được sửa và lỗi phát sinh |
| Grace mới mô phỏng bên ngoài; chưa thử burst, đọc nhầm, rời sau đọc hụt | Test 2 và Test 3 | Tracker thật, các loại lỗi tách riêng, trace/session/hoá đơn/thông báo, giờ thật |
| Mức lỗi 0% vẫn chỉ đúng phí 93% | Test 0B và Test 2A | Oracle phí độc lập; đối chứng p=0; tách sửa giờ ra khỏi thêm grace; hai chuẩn thời gian |
| Thiếu cỡ ảnh, version model, tham số và cách tính chi phí | Hồ sơ cấu hình cho mọi đợt | Kích thước JPEG thực, hash/code, model snapshot, schema/prompt, token/cache, độ trễ và đơn giá |

## 2. Quy ước phải chốt trước khi chạy

- **K là số lượt mất đọc liên tiếp được chịu đựng**. K=2 giữ qua 2 lượt và xác nhận kết thúc ở lượt thứ 3. Lần nhận diện đúng tiếp theo đặt bộ đếm về 0.
- Tách `erasure` (xe có nhưng plate=null hoặc không phát hiện xe) khỏi `substitution` (A bị đọc thành B). Không coi B là A chỉ vì cùng ô. Việc A thật rời và B thật vào là một đối chứng khác.
- API lỗi, timeout hoặc camera offline không phải bằng chứng ô trống và không được tự tăng bộ đếm mất đọc. Đánh dấu quan sát thiếu và độ cũ của trạng thái.
- Giữ rõ **giờ ra ước lượng**, **giờ xác nhận phiên đóng** và **giờ thông báo**. Chúng không phải cùng một mốc.
- Cấu hình đang triển khai: K=2, đóng tự động theo `last_seen_at`; trường hợp biển khác trong cùng ô được coi là thay xe. Giải phóng thủ công là thao tác riêng, không dùng để thay sự kiện xe rời trong thực nghiệm.
- Bảo toàn ảnh gốc; không tăng sáng/chuyển xám phần mềm để tạo thêm “cảnh độc lập”. Tiền xử lý cố định của pipeline phải được ghi lại và áp dụng giống nhau giữa các model.

## 3. Bước 0 — kiểm tra và đóng băng cấu hình

### 3.1. Dữ liệu tự ghi

Mỗi lượt phải lưu ảnh JPEG gốc và SHA-256; scene/trial ID; request/response ID; model yêu cầu và model snapshot trả về; prompt/schema/hash; tham số API; raw response; usage input/output/cached/reasoning nếu có; normalized slots; sự kiện phiên và số tiền; nội dung thông báo và kết quả API Telegram.

Ghi riêng thời gian nhận ảnh, bắt đầu/kết thúc gọi model, thời điểm áp dụng tracker, xác nhận gửi Telegram. Thời điểm chụp thật chỉ được ghi khi có nguồn xác nhận; nếu chỉ có giờ server nhận/xử lý ảnh thì đặt tên đúng, không gọi đó là giờ chụp. Lưu retry, timeout, refusal, output bị cắt và lỗi JSON. Usage không rõ phải ghi `unknown`, không ghi 0 hay bỏ lượt đó.

Log cấu hình của đợt: commit + hash source chạy thực; phiên bản SDK; độ phân giải JPEG thực; JPEG quality/XCLK/flip và nguồn xác minh; vị trí/độ cao/góc camera kèm ảnh lắp; layout/phiên bản polygon hoặc cấu hình 4 ô mặc định; chu kỳ; K; cách ước lượng giờ vào/ra; bảng phí; model snapshot; API mode; reasoning effort; output limit; image detail; seed; số lượt lặp; đơn giá/nguồn/ngày kiểm tra.

Nhãn cảnh và giờ vào/ra thật do người quan sát hoặc video xác nhận. Đây là **ground truth**, không lấy từ model cần đánh giá. Nếu ảnh không cho phép xác minh biển, ghi cờ không đọc được và giữ bằng chứng; không đoán nhãn theo output của AI.

### 3.2. Đối chứng logic và bảng phí — Test 0B

- Kiểm tra unit/integration trên DB tạm, không gửi Telegram thật. Oracle phí phải được thực hiện/kiểm tra độc lập từ đặc tả và các bảng giá trị kỳ vọng, không dùng chính `calculate_fee` của sản phẩm làm nguồn “đúng”.
- Chốt rõ xử lý giây và làm tròn. Code hiện lấy số phút nguyên bằng floor trước khi áp dụng phí: vì vậy 5 phút 59 giây vẫn thành 5 phút. Nếu sửa đặc tả, sửa oracle và code trước khi đóng băng; không đổi sau khi xem kết quả test.
- Kiểm tra quanh 5, 30, 60, 90, 120 phút: ngay dưới, đúng mốc và ngay trên; thêm 0 phút, 4, 6, 29, 31, 59, 61, 89, 91, 119, 121 phút; vé tháng hợp lệ/hết hạn và ranh giới ngày UTC/Vietnam.
- Theo đặc tả hiện tại với **phút nguyên**: <=5 → 0 USD; 6–29 → 0,50; 30–60 → 1,00; 61–89 → 1,50; 90–120 → 2,00. Lưu expected/actual, không chỉ trạng thái pass.
- Khi timestamps đầu vào giống nhau, phép tính phí phải khớp oracle 100%. Nếu chưa đạt, sửa lỗi trước khi dùng kết quả để kết luận về OCR hoặc grace.

## 4. Test 1A — xếp hạng model trên cảnh OV3660 độc lập

### 4.1. Thu cảnh và chia tập

Quy mô dự kiến **120 cảnh = 30 dev + 90 test**, không phải con số bắt buộc trong phiếu phản biện. Thu pilot 8–12 cảnh dev để kiểm tra chất lượng ảnh/nhãn và ước lượng chi phí trước. Nếu điều chỉnh cỡ mẫu, chốt số lượng, phân bố và lý do **trước khi đánh giá tập test**, đồng thời sửa cấu hình công cụ đang cố định 120/90. Không tự giảm tập sau khi đã xem kết quả.

Mỗi cảnh là một lần sắp xếp lại thật và lấy một JPEG từ camera. Ba lần gọi model dùng lại JPEG đó; không cần chụp thêm. Nếu cùng một bố trí được chụp nhiều lần/đổi sáng, gắn chung group ID và không chia group sang cả dev lẫn test. Mẫu liên quan không được tính như các cảnh độc lập mới.

| Nhóm kịch bản | Điều kiện | Số cảnh dự kiến | Dev / test |
|---|---|---:|---:|
| L1 | Đèn phòng bình thường | 30 | 8 / 22 |
| L2 | Thiếu sáng thực tế | 30 | 8 / 22 |
| L3 | Đèn chiếu lệch/lóa thực tế | 30 | 7 / 23 |
| L4 | Che khuất một phần, giữ ánh sáng bình thường | 30 | 7 / 23 |

L4 là nhóm che khuất, **không phải mức sáng thứ tư**. Ghi thêm lighting/occlusion riêng khi cần; không gọi phân bố này là thiết kế factorial ánh sáng × che khuất đầy đủ.

Trong bộ ảnh phải có 0/1/2/3/4 xe, xe đơn ở từng P1–P4, thay đổi vị trí/biển giữa các xe, nhiều loại vật cản, thẻ biển ở ô trống, xe lệch vạch và các trường hợp dễ nhầm. Giữ camera/layout cố định trong cohort; đổi bố trí camera phải tạo cohort khác và báo cáo riêng. Phạm vi kết luận là mô hình và điều kiện đã thử, chưa suy rộng sang bãi xe thật.

`labels.csv` giữ các cột `image,s1,s2,s3,s4,lighting,split`; mỗi ô là `empty`, `car:BIENSO`, `car:?` hoặc `blocker:mô tả`. Lưu người xác nhận, thời điểm, group ID và trường hợp không chắc trong metadata riêng. Không ghi ví dụ nhãn thành dữ liệu thật. Nếu nhãn không chắc, đối chiếu video/người thực hiện trước khi chấm.

Hiện đã thu và xác nhận `scene_001` (4 ô trống), `scene_002` (30A66666 ở P1), đều là dev. Giữ nguyên hai ảnh và nhãn; bước tiếp theo là cảnh 003. Khu vực hiện dùng 4 ô mặc định, chưa lưu polygon riêng; thay hiệu chuẩn giữa chừng cần cohort khác.

### 4.2. Chạy và chỉ số

- So sánh các model dự kiến của bài: gpt-5.2-pro, gpt-5.4, gpt-5.4-mini, gpt-5.4-nano. Kiểm tra quyền truy cập trước đợt chạy; ghi snapshot ID thực. Model không truy cập được ghi `unavailable`, không đổi tên model hay âm thầm thay thế.
- Cùng JPEG, prompt mới đã chốt, schema, tiền xử lý, hậu xử lý, API mode và tham số. Cố định/ghi reasoning effort, image detail, output limit, timeout, retry; xáo trộn thứ tự gọi bằng seed để giảm ảnh hưởng thứ tự/cache. Ba lượt mỗi ảnh/model.
- Độ chính xác chính dùng **lượt lặp 0 đã định trước**, mỗi ảnh một quan sát. Lặp 1–2 dùng đo ổn định và phân tích phụ; không chọn lượt tốt nhất, không tính 270 lượt của 90 ảnh thành 270 cảnh độc lập.
- Tách accuracy khỏi yêu cầu độ trễ: nếu cần chỉ số “đúng và <=6 giây”, báo cáo như một chỉ số hệ thống bổ sung. Không dùng nó thay cho độ chính xác thị giác riêng.

| Nhóm | Chỉ số phải báo cáo |
|---|---|
| Toàn cảnh | Tất cả trạng thái ô và biển có nhãn xác minh đều đúng; Wilson 95% trên số cảnh độc lập |
| Ô đỗ | Phân loại empty/car/blocker, confusion matrix, accuracy; phân tích sai ô/bỏ sót/nhầm xe ở ô trống |
| Biển số | Exact match và CER trên biển có ground truth; tỉ lệ không đọc được và đọc thành biển khác |
| Vật cản | Precision/recall, FP/FN và false positives trên số ô không có vật cản; không đòi mô tả văn bản giống hệt |
| Hiệu năng | Median/P90 thời gian gọi API và thời gian toàn pipeline, tách thời gian hậu xử lý; tỉ lệ timeout/refusal/lỗi schema |
| Chi phí | Token input/output/cache thực × giá đúng tier tại ngày chạy; trung bình/lượt, chi phí/lượt đúng, dự phóng 1.440 lượt/ngày |
| Ổn định | Tỉ lệ ảnh có cùng trạng thái/biển/vật cản trong cả 3 lượt; định nghĩa rõ không so confidence float |

Chuẩn hoá biển để chấm chỉ bỏ dấu phân cách/khoảng trắng và chuyển hoa; không sửa O/0 hay thêm ký tự bằng nhãn đúng. `car:?` không tham gia exact/CER khi không có nhãn biển đáng tin; vẫn tham gia chấm hiện diện xe. Trong chấm toàn cảnh của runner hiện tại, nhãn `car:?` yêu cầu trả plate=null thay vì tự gán identity không xác minh được; quy ước này phải ghi trong bài. Báo số mẫu ở từng mẫu số. Lượt API thất bại là thất bại end-to-end, không loại để tăng tỷ lệ; chỉ số điều kiện trên các response hợp lệ là phân tích phụ có ghi rõ.

Wilson trên toàn cảnh không thay thế đánh giá chuyển miền. Nếu tính khoảng tin cậy theo ô hoặc pooling các lượt lặp, dùng resampling theo ảnh/group để giữ phụ thuộc, không giả định mọi ô/lượt đều độc lập. McNemar giữa model trên cùng kết quả lượt 0, hiệu chỉnh Holm cho 6 cặp; báo hiệu quả chênh lệch và CI cùng p-value. Phân tích theo L1–L4 và loại lỗi, cùng đồ thị chi phí–độ chính xác/Pareto.

## 5. Test 1B — prompt cũ, prompt mới và hậu xử lý

Đây là thí nghiệm riêng, bắt buộc để trả lời nhận xét 2. Dùng **cùng tập ảnh độc lập của Test 1A**, ưu tiên một model chính đã chốt trên dev (dự kiến model đang triển khai); giữ snapshot và mọi tham số giống nhau giữa các nhánh.

| ID | Prompt | Xử lý sau response | Mục đích |
|---|---|---|---|
| A | Prompt cũ | Adapter tối thiểu để đọc/chấm output, không sửa quyết định ô/biển | Mốc trước thay đổi prompt |
| B | Prompt mới | Adapter tối thiểu giống nguyên tắc A; chưa fallback/chuyển ô/dedupe | Đo tác dụng thay prompt |
| C | Prompt mới | Hậu xử lý sản phẩm đầy đủ | Đo tác dụng thêm hậu xử lý |

- Lấy prompt cũ từ commit/tệp gốc và lưu nguyên văn + hash + schema. Nếu không tìm được, ghi rõ bản tái dựng và hạn chế; không gọi bản tự viết lại là đúng prompt đã dùng trong bài.
- Cố định image bytes, tham số model và các bước tiền xử lý ảnh giữa A/B/C. Nếu schema phải khác để tái hiện output cũ, lưu hai schema, mô tả adapter và nêu đây là so sánh cấu hình prompt+output format; không che giấu thay đổi đó.
- **B và C dùng đúng cùng một raw response của prompt mới**, rồi phân nhánh trước hậu xử lý. Không gọi model lại cho C. Các adapter chỉ chuẩn hoá biểu diễn/kiểu dữ liệu, không dùng ground truth để chọn ô, xoá xe hay sửa biển.
- Tín hiệu slot và tọa độ đều do VLM tạo; sự đồng ý của hai tín hiệu không phải bằng chứng độc lập. Đếm cả trường hợp cả hai cùng sai và hậu xử lý sửa sai/không sửa được.
- Nếu có polygon, cố định cùng hình học cho tất cả nhánh và lưu cấu hình; không đổi hệ quy chiếu giữa A/B/C. Đếm trường hợp không phân giải được thay vì ép một đáp án đúng.

**Bảng chuyển lỗi bắt buộc của B → C**, ở cấp ô và bổ sung cấp toàn cảnh:

| B trước hậu xử lý | C sau hậu xử lý | Cách ghi |
|---|---|---|
| Sai | Đúng | `corrected` — lỗi được sửa |
| Đúng | Sai | `introduced` — lỗi mới phát sinh |
| Sai | Sai | `remaining_wrong` — còn sai, kèm loại lỗi trước/sau |
| Đúng | Đúng | `unchanged_correct` |

Báo số lượng và tỷ lệ có mẫu số rõ: corrected / số lỗi ban đầu; introduced / số đúng ban đầu; cải thiện ròng trên tổng số ô/cảnh. Lưu các case minh họa cùng ảnh/raw JSON/quy tắc đã kích hoạt. Ngoài bảng chuyển lỗi, báo các chỉ số Test 1A cho A/B/C, độ trễ CPU hậu xử lý và McNemar ghép cặp (Holm cho 3 cặp trong family ablation).

Chi phí C là chi phí gọi tạo B cộng thời gian/tài nguyên CPU, **không tính thêm một lần gọi model giả định**. Với 90 ảnh × 3 lượt: bảng xếp hạng 4 model là 1.080 lời gọi; A trên một model thêm 270 lời gọi. Có thể tái dùng raw response mới của model chính từ Test 1A cho B/C **chỉ khi** ảnh, model snapshot, prompt/schema/hash, tiền xử lý và tham số trùng hoàn toàn. Khi đó tổng dự kiến held-out là 1.350 lời gọi, chưa gồm dev/pilot/lượt lỗi. Nếu không trùng, lập lại dự toán và ghi lý do.

## 6. Test 2 — tracker thật, lỗi 0% và lỗi liên tiếp

### 6.1. Tách mốc thời gian và tác dụng từng thành phần

Mọi nhánh gọi chính tracker sản phẩm bằng tham số/chính sách được ghi lại, dùng DB tạm. Không viết một tracker thay thế để tạo kết quả đẹp; nếu cần thêm tuỳ chọn để ablation, kiểm thử nó trước. Replay cùng chuỗi truth, thời lượng và lỗi cho mọi nhánh.

| Chính sách | Số lượt mất đọc chịu được | Giờ ra để tính phí | So sánh có ý nghĩa |
|---|---:|---|---|
| S0 — bản cũ | 0 | Lượt đầu không thấy | Baseline lịch sử |
| S1 — chỉ sửa mốc giờ | 0 | Lần nhận diện cuối | S0 → S1 đo sửa mốc giờ |
| S2 — thêm grace 1 | 1 | Lần nhận diện cuối | S1 → S2 đo thêm grace |
| S3 — thêm grace 2 | 2 | Lần nhận diện cuối | S1 → S3; cấu hình đang triển khai |
| S4 — thêm grace 3 | 3 | Lần nhận diện cuối | S2/S3/S4 đo trade-off của K |

Không diễn giải chênh lệch S0→S3 là toàn bộ tác dụng của K vì hai thành phần thay đổi. S1 được gọi trên chính tracker bằng `grace_misses=0, exit_estimator='last_seen'`; mặc định sản phẩm giữ nguyên. Runner v2 có các policy riêng, không dùng tracker thay thế.

Hai tham chiếu được tính và lưu riêng cho mỗi lượt:

1. **Tham chiếu quan sát lý tưởng:** giờ đầu/cuối xe xuất hiện trên lịch quét **không bị chèn lỗi** của cùng lượt gửi xe. Giữ nguyên tham chiếu này khi chèn lỗi; không lấy lần thấy cuối đã bị lỗi làm “ground truth” mới. Ở p=0, S1–S4 phải khớp phí quan sát 100% sau khi Test 0B đạt.
2. **Tham chiếu vật lý:** giờ xe vào/ra thật trong mô phỏng hoặc từ video khi thử thật. Thay đổi pha đến/rời so với lịch quét để đo sai số lấy mẫu. Ngay ở p=0, phí theo giờ quét có thể khác phí theo giờ thật gần mốc; báo riêng, không quy lỗi đó cho OCR.

### 6.2. Đối chứng p=0 và các mốc phí

- Chạy **p=0 riêng, một lần mỗi policy/seed**, không lặp bốn bản giống nhau theo burst. 100 lượt ngẫu nhiên 20–180 phút mỗi policy/seed, cùng lượt/seed giữa policy.
- Chạy thêm bảng case biên Test 0B và nhiều pha đến/rời (ví dụ 0/15/30/45 giây trong chu kỳ 60 giây), lưu kết quả theo cả hai tham chiếu.
- Nếu S1–S4 chưa khớp oracle quan sát ở p=0, dừng kết luận hiệu quả grace và tìm nguyên nhân: mốc đóng, floor phút, timezone, subscription hoặc code oracle.
- Không giữ số 93% của bảng cũ như kết quả mới. Chỉ cập nhật bài bằng log tái chạy; giải thích rõ lỗi mốc thời gian của bản cũ và sai số lấy mẫu còn lại của bản mới.

### 6.3. Ma trận lỗi ngẫu nhiên có chuỗi

| Tham số | Thiết kế dự kiến |
|---|---|
| Tỷ lệ lỗi dừng p | 2%, 5%, 10%, 20%, cộng đối chứng 0% riêng |
| Burst trung bình B | 1, 2, 3, 5 lượt thành công liên tiếp bị mất đọc |
| Chính sách | S0–S4 |
| Cỡ mỗi thiết lập | 100 lượt gửi xe; cùng thời lượng 20–180 phút và lỗi giữa policy |
| Seed | Chốt ít nhất một seed; dự kiến 3 seed độc lập nếu thời gian cho phép; không chọn seed theo kết quả |
| Lịch quét | 60 giây; tách pha đến/rời thật và timestamp xử lý |

Gilbert–Elliott hai trạng thái: tốt đọc đúng, xấu mất đọc; xác suất hồi phục 1/B, vào lỗi p/((1-p)B), khởi tạo dừng. Ghi cả tỷ lệ lỗi/burst quan sát được; đây là mô hình lỗi giả định, chưa được fit từ camera.

Với 5 policy, 16 thiết lập p>0/B, 100 lượt mỗi thiết lập và p=0 riêng: **8.500 lượt thực thi/seed**, chưa gồm case biên và lỗi có kịch bản; ba seed là 25.500. Đây là cỡ thiết kế; trạng thái chạy phải căn cứ từng `summary.json` có `complete=true`, không điền số dự kiến thành kết quả. Các lần replay policy là mẫu ghép cặp, không phải các lượt ngoài đời độc lập.

### 6.4. Lỗi có kịch bản phải kiểm tra riêng

| ID | Lịch sự kiện và lỗi | Cần kiểm tra |
|---|---|---|
| F0 | Đọc đúng suốt lượt; rời thật | Đối chứng giờ/phiên/phí |
| F1 | Xe còn ở ô, plate=null trong 1/2/3/5 lượt rồi đọc lại | Bộ đếm K, reset, tách phiên, phí |
| F2 | Bỏ sót cả xe trong 1/2/3/5 lượt rồi phát hiện lại | Khác biệt so với chỉ mất biển |
| F3 | Xe A vẫn ở đó, output bị chèn thành B rồi A; 1/2/3 lượt | Phiên giả, thông báo giả; không giả định grace sửa được substitution |
| F4 | Một hoặc hai lượt mất đọc, sau đó A rời thật và không bao giờ đọc lại | Không dùng quan sát tương lai để nối phiên; mốc giờ ra, undercharge và độ trễ |
| F5 | A thật rời, B thật vào cùng ô; có và không có lượt ô trống ở giữa | Không ghép nhầm hai xe thật; đóng/mở đúng identity |
| F6 | API/camera lỗi hoặc thiếu quan sát nhiều lượt | Không tự coi là empty, trạng thái stale, phục hồi khi có quan sát mới |

Đưa F1–F4 gần mốc 5/30/60 phút, cả trường hợp ở giữa lượt lẫn ngay cuối lượt; không chỉ gây lỗi khi xe còn đỗ rất lâu. Các chuỗi mô phỏng được tạo/lưu trước và phát qua tracker thật trong DB tạm; không thay ảnh vật lý rồi gọi đó là lỗi OCR thật.

### 6.5. Đầu ra và tiêu chí

Mỗi lượt ghi expected/actual fee theo **cả hai tham chiếu**, sai số tiền có dấu và MAE, exact fee rate, số phiên, sai số giờ vào/ra có dấu và MAE, thời điểm xác nhận đóng, độ trễ thông báo, số thông báo vào/ra giả, identity switch/phiên giả và tỷ lệ lỗi thực đạt. Báo per-stratum/seed cùng khoảng tin cậy; không chỉ báo một trung bình gộp.

Tiêu chí kiểm tra thiết kế: với K=2, chuỗi erasure <=2 ở giữa lượt và có đọc lại giữ một phiên; vượt ngưỡng có thể tách phiên; substitution là giới hạn phải đo. Không đặt yêu cầu mọi tình huống đều đúng phí 100%; mức 100% bắt buộc dành cho oracle phần mềm và đối chứng p=0 theo tham chiếu quan sát.

## 7. Test 3 — 24 lượt thật trên sản phẩm

Giữ quy mô **24 lượt**, phân lại để phủ đủ nhận xét, không tự nâng thành hàng chục lượt bổ sung. Chạy tối đa 4 xe song song; biểu mẫu mới là `Test3_Trials_Review_v2.csv`. Phiếu 24 lượt cũ giữ làm bản lịch sử, không cộng cả hai thành 48 lượt.

| Nhóm | Số lượt | Thực hiện và điều cần quan sát |
|---|---:|---|
| Đối chứng không cố ý gây lỗi | 6 | Phủ dừng ngắn, trước/đúng/sau mốc phí; vẫn ghi lỗi AI tự xảy ra, không gọi nhóm này là p=0 tuyệt đối |
| Mất đọc 1 lượt, phục hồi | 3 | Giữ xe/thẻ thật; đọc lại trước khi xe rời |
| Mất đọc 2 lượt, phục hồi | 3 | Kiểm tra K=2 giữ phiên; xác nhận số scan thật bị lỗi |
| Mất đọc 3 lượt, phục hồi | 3 | Đo ngưỡng thiết kế và tách phiên |
| Mục tiêu gây đọc nhầm biển | 3 | Dùng che/lóa thực tế trong khi identity thật không đổi; ghi substitution nếu thực sự xảy ra |
| Rời sau lần đọc hụt | 3 | Sau 1 hoặc 2 lượt mất đọc, lấy xe ra khi còn bị che; không có lần đọc lại |
| Che camera/thiếu sáng thực tế | 3 | Ghi loại lỗi thực đạt, khả năng phục hồi và trạng thái stale |
| **Tổng** | **24** | Không bỏ các lượt thất bại hoặc gây lỗi không thành công |

- Trước đợt: cố định camera/layout/model/K/chu kỳ; ghi cấu hình và đồng bộ đồng hồ. Dọn trống, chờ >=3 phân tích thành công để đóng phiên cũ; chỉ bắt đầu recorder/cohort khi trạng thái sạch đã được xác nhận.
- Quay video có mốc giờ hoặc dùng thao tác ghi giờ đã đồng bộ; ghi độ lệch/độ phân giải đồng hồ và độ trễ thao tác. Lưu UTC và múi giờ hiển thị; không suy giờ vào/ra thật từ sự kiện AI.
- Thời lượng gợi ý cho 6 đối chứng: 4, 6, 29, 30, 60, 61 phút. Các nhóm gây lỗi dùng thêm 15–25, 35–55, 65–75 phút và tình huống gây lỗi gần mốc; đối chiếu bằng thời lượng thật chứ không dùng lịch dự kiến làm kết quả.
- Đếm scan từ raw response/snapshot ID, không đếm số phút che. Ghi riêng kế hoạch gây lỗi và cơ chế lỗi thực đạt. Gây không thành công vẫn là một lượt, không âm thầm thay bằng lượt tốt hơn.
- Với nhóm đọc nhầm, **không đổi thẻ A thành B rồi gọi đó là AI đọc sai A**. Nếu chỉ gây được plate=null, báo là erasure. Nếu không thu được substitution thật, ghi hạn chế và dùng F3 replay mô phỏng làm bằng chứng bổ sung, không gọi replay là thử camera thật.
- K=2 có độ trễ xác nhận khoảng 2 chu kỳ kể từ lượt đầu vắng mặt; ghi số đo thực gồm độ trễ AI/mạng. Không gán giờ thông báo thành giờ xe rời.
- Không dùng manual release để tạo kết quả xe ra. Recorder lưu bằng chứng và kết quả API Telegram; `accepted=true` không chứng minh người nhận đã đọc tin.

Đối chiếu log từng lượt với video/phiếu, báo số phiên và lỗi identity, phí đúng theo hai tham chiếu, sai số giờ/tiền, độ trễ và thông báo giả. Báo theo nhóm dự kiến và loại lỗi thực đạt. Đây là bằng chứng sản phẩm quy mô nhỏ, không thay thế thử nghiệm bãi xe thật.

## 8. Thứ tự thực hiện và điểm dừng

1. Hoàn thiện logger và Test 0B; xác nhận các mốc phí/timezone trước khi chạy so sánh.
2. Thu pilot 8–12 cảnh dev; kiểm tra ảnh/nhãn, bố trí, prompt cũ và dự toán số lời gọi. Hiện có 2 cảnh dev, không cần chụp lại chúng nếu giữ cùng cấu hình.
3. Dùng công cụ A/B/C và S0–S4/p=0/F0–F6 đã bổ sung; chạy dev và mô phỏng để kiểm tra cách chấm, không kết luận trước. Git chỉ tìm được prompt cũ cars-based; nếu dùng nó thay bản 4 ô bị thiếu, nêu rõ giới hạn và khác biệt schema/capability.
4. Chốt cỡ mẫu, seed, model/price, protocol và bảng phí; hoàn tất nhãn, freeze dữ liệu/config và khai báo mọi thay đổi.
5. Chạy Test 1A/1B trên held-out thành một đợt logic; khi gián đoạn chỉ resume đợt đó, không chọn lượt/seed/model thuận lợi để báo cáo.
6. Chạy Test 2 xác nhận với protocol đã chốt và Test 3 thật; có thể chuẩn bị/luyện tập riêng, không trộn lượt luyện tập vào tập xác nhận.
7. Lập bảng/đồ thị, phân tích lỗi và viết phản hồi từng ý reviewer bằng số liệu/link bằng chứng. Không sửa bản thảo bằng số dự kiến.

## 9. Trạng thái và giới hạn công cụ hiện tại

| Hạng mục | Trạng thái xác minh được |
|---|---|
| K=2 tích hợp, counter lưu DB, đóng theo last_seen | Đã có, backend commit `df40535` |
| Ảnh OV3660 gốc + nhãn | Đã có 2 cảnh dev 2048×1536; chưa có held-out |
| Ghi ảnh/raw usage/event/Telegram API và export | Đã kiểm tra một lượt readiness trên server; không phải kết quả benchmark |
| Mô phỏng cũ của đợt phát triển | Đã chạy 6.400 lượt; p=2/5/10/20%, K=0/1/2/3, erasure |
| So sánh model chung | Có runner dùng prompt mới + hậu xử lý; chưa chạy benchmark 4 model trả phí |
| Nhánh A/B/C, thống kê corrected/introduced | Đã có `research.ablation`, kiểm tra mock/replay; **chưa có kết quả AI trên bộ OV3660 cho bài báo** |
| Prompt cũ từ Git | Đã archive `42f6202` cars-based và audit 3 version; **chưa tìm được nguyên văn prompt trả 4 ô**, không giả mạo nguồn |
| Policy S1, p=0 đủ hai tham chiếu và oracle độc lập | Đã có `research.tracker_experiment_v2`, 38 case oracle và đối chứng p=0; kết quả cụ thể lấy từ log v2, không dùng 6.400 lượt cũ thay thế |
| F3 substitution, F4 rời sau hụt, F5/F6 và case biên đầy đủ | Đã có các suite v2 và kiểm thử; số liệu xác nhận lấy từ đợt chạy riêng theo protocol đã chốt |
| 24 lượt thật có video/ground truth | **Chưa thực hiện** |

Kế hoạch v2 là đặc tả thí nghiệm. Công cụ đã được bổ sung nhưng kiểm thử phần mềm/mô phỏng không thay cho kết quả OV3660 và 24 lượt thật. Giữ nguyên log/cảnh đã thu. Không tự chạy AI trả phí, thay trạng thái camera hay thay firmware để thử công cụ.

## 10. Hồ sơ để sửa bài và trả lời reviewer

- Ảnh gốc, nhãn/metadata/group/split, ảnh lắp camera, file freeze và lịch sử thay đổi.
- Test 1A: bảng accuracy/CI/plate/CER/obstacle/latency/cost/stability từng model; đồ thị Pareto; McNemar/Holm.
- Test 1B: bảng A/B/C, bảng chuyển lỗi corrected/introduced/remaining/unchanged, các case raw JSON trước/sau, prompt/schema/adapter/hash.
- Test 0B/2: bảng phí độc lập, p=0, S0–S4, hai tham chiếu, burst/substitution/depart-after-miss, trace + từng session/fee/notification và cấu hình tái lập.
- Test 3: phiếu/video 24 lượt + log ghép theo ID, cơ chế lỗi thực đạt và các lượt không đạt kỳ vọng.
- Bảng thông tin tái lập: resolution/JPEG quality, model snapshot, API mode/detail/effort/output limit, cách đo latency/token/cost, retry/failure policy.
- Bảng phản hồi reviewer: yêu cầu → thay đổi → bảng/hình/mục sửa → dữ liệu nguồn; kết luận và hạn chế tương ứng, không cam kết chấp nhận hay lập chỉ mục từ kết quả demo.
