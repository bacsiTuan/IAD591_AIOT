# Thực hiện kế hoạch nghiên cứu Smart Parking AIoT

**Kế hoạch chính:** [research-test-plan.md](research-test-plan.md), bản 2 ngày 13/12/2026. Công cụ A/B/C, S0–S4, p=0, hai tham chiếu và ma trận F0–F6 đã được bổ sung. Lệnh chạy và quy trình seal/reuse chi tiết: [backend/research/README.md](../backend/research/README.md). Ablation mặc định chỉ dry-run, không gọi API trả phí. Kết quả v1 giữ riêng; 6.400 lượt cũ không thay thế đối chứng p=0 mới.

Đã chốt với người thực hiện: **K = số lượt mất biển số liên tiếp được bỏ qua**. K=2 giữ phiên qua 2 lượt; lượt thứ 3 mới xác nhận kết thúc. Các lượt phải là phân tích thành công; lỗi mạng/API không tự trở thành một quan sát ô trống.

## 1. Những điểm phải sửa trong kế hoạch gốc

- Giờ ra tự động khi K>=1 là `last_seen_at`, không phải giờ gửi thông báo. Với chu kỳ 60 giây, thời điểm xe rời thực tế nằm giữa các quan sát. Vì vậy có sai số lấy mẫu, có thể làm lệch phí gần mốc 30/60 phút. Không được viết “luôn tính phí đúng”.
- Hai lượt bị che chỉ giữ được một phiên nếu đó là **mất đọc**, chưa vượt ngưỡng, và có lần đọc lại trước khi kết thúc. Chuỗi lỗi dài vẫn có thể tách phiên.
- Biển số đọc thành một biển khác là **lỗi thay thế**, khác với `plate=null`/không thấy xe. Hệ thống không tự ghép hai biển khác nhau; biển mới trong cùng ô là bằng chứng thay xe, đóng phiên cũ. Cần báo cáo riêng giới hạn này.
- K=0 trong công cụ là bản cũ: đóng ngay và lấy giờ lượt xác nhận. K=1,2,3 đều dùng lần thấy cuối. Đối chiếu bản cũ thay đổi cả cơ chế chờ lẫn cách ước lượng giờ ra; chỉ so K=1,2,3 mới giữ cố định cách ước lượng đó.
- L4 là **che khuất**, không phải mức sáng thứ tư. Giữ ánh sáng bình thường khi tạo nhóm L4, hoặc ghi thêm điều kiện sáng thực tế.
- Nhãn đúng và giờ vào/ra thật cần người quan sát/video xác nhận. Không dùng kết quả AI để tự tạo ground truth. Các token, độ trễ, sự kiện, phí và kết quả API Telegram được máy tự ghi.
- Ba lần chạy một ảnh không phải ba cảnh độc lập. Chỉ số chính và McNemar dùng lần chạy số 0 đã định trước; hai lần còn lại đo độ ổn định. Wilson tính trên số **ảnh**, không trên 3×số ảnh. Sáu so sánh cặp dùng hiệu chỉnh Holm.

## 2. Thư mục và lệnh

Mở PowerShell trong thư mục `IAD591_AIOT\backend`. Dùng `\.venv\Scripts\python.exe` (trong các lệnh dưới là `.\.venv\Scripts\python.exe`). Token camera được đọc từ `.env.camera` đang có; không đưa token hoặc API key vào lệnh, ảnh hay Git.

Thư mục mặc định nằm ngoài Git:

`E:\Anh Vu Nguyen\FSB_Master_MSA\IAD591\output\Group1_SmartParking_ResearchTests\dataset`

Kiểm tra trạng thái, chỉ đọc:

```powershell
.\.venv\Scripts\python.exe -m research.lab status
```

## 3. Test 1 — thu ảnh và ghi nhãn trước

1. Vào web → **Devices**, tắt **Automatic capture** trong lúc thu các cảnh độc lập. Nút chụp dưới đây chỉ lấy ảnh, không gọi AI hay cập nhật phiên.
2. Giữ cố định camera, đèn tương ứng và cấu hình 4 ô ID 1–4. Hiện dùng 4 ô mặc định, chưa lưu polygon riêng. Ghi độ cao, góc nghiêng, khoảng cách; chụp lại vị trí lắp. Nếu đổi camera/layout sau khi bắt đầu, tạo bộ dữ liệu khác.
3. `scenes.csv` có kế hoạch 120 cảnh: 30 mỗi nhóm L1–L4; 30 dev và 90 test. **120 là quy mô dự kiến, không phải yêu cầu bắt buộc của reviewer.** Thu pilot 8–12 cảnh dev trước; nếu đổi cỡ mẫu, chốt trước held-out và cập nhật công cụ đang cố định 120/90. Đã có cảnh 001 và 002 với nhãn người thực hiện xác nhận; không chụp lại/ghi đè. Bộ dev gồm 001–008, 031–038, 061–067, 091–097.
4. Mỗi cảnh phải sắp xếp lại mô hình thật, rồi chụp đúng một ảnh. Trộn ô trống, 1–4 xe, đổi thẻ biển số, hộp/vật cản, đỗ lệch. Không dùng liên tiếp nhiều khung cùng cách bố trí làm các cảnh độc lập.

```powershell
.\.venv\Scripts\python.exe -m research.lab capture scene_003
```

Ví dụ trên dùng sau khi đã sắp xếp và xác nhận cảnh 003. Ảnh JPEG gốc lưu theo scene ID trong `images`; metadata có request ID, SHA-256, kích thước ảnh và thời gian nhận. Không ghi đè ảnh đã có.

5. Mở ảnh vừa lưu và ghi nhãn **theo ID ô đã cấu hình**, không theo thứ tự xe. Ví dụ sau chỉ dùng khi cảnh thật đúng như vậy:

```powershell
.\.venv\Scripts\python.exe -m research.lab label scene_003 --slots 'empty|car:30A66666|empty|empty'
```

Các nhãn hợp lệ: `empty`, `car:BIENSO`, `car:?`, `blocker:mô tả`. Người ghi nhãn phải kiểm tra thẻ biển số ngoài đời. `car:?` dùng khi ảnh không đủ bằng chứng đọc biển. Có thể sửa lỗi gõ trong `labels.csv` **trước khi freeze**; ghi lại thay đổi và người kiểm tra.

6. Chạy dry-run không mất phí sau khi có ảnh dev:

```powershell
.\.venv\Scripts\python.exe -m research.benchmark --dataset '..\..\output\Group1_SmartParking_ResearchTests\dataset' --output '..\..\output\Group1_SmartParking_ResearchTests\Test1_Dev' --split dev
```

**Chưa tự chạy paid benchmark.** Khi đã xem ảnh và chốt ngân sách, thêm `--execute --max-calls N --max-usd X`. Giới hạn USD được kiểm tra **sau mỗi phản hồi**, không phải hạn mức cứng của nhà cung cấp; một lời gọi có thể vượt phần ngân sách còn lại. Một lần thất bại có usage không rõ sẽ dừng, không coi là miễn phí hoặc tự thử lại. Cần kiểm tra quyền truy cập model và giá trước đợt chạy.

Runner dùng cùng `analyze_image`, prompt, JSON schema, tiền xử lý và `normalize_slots` của sản phẩm; 4 model dùng **Responses API**, reasoning `medium`, tối đa 4096 output tokens, `detail=high`, không retry. Demo hiện vẫn mặc định Chat Completions; phải nêu khác biệt tham số/giao thức này trong bài. Nếu bị cắt output, đó là lượt lỗi, không bỏ khỏi mẫu. Giữ cùng cấu hình cho cả bốn model.

`gpt-5.2-pro` chỉ hỗ trợ Responses API theo [tài liệu chính thức](https://developers.openai.com/api/docs/models/gpt-5.2-pro). `gpt-5.4-nano` đang được đánh dấu deprecated trên [trang model](https://developers.openai.com/api/docs/models/gpt-5.4-nano); không tự thay bằng model khác nếu tài khoản không còn dùng được. Runner ghi giá Standard được kiểm tra ngày 2026-12-13 và URL nguồn trong `run.json`; giá tính từ usage không thay thế hóa đơn.

**Tiền xử lý thực tế:** với polygon đã cấu hình, `region_request` re-encode JPEG chất lượng 90 và gửi thêm ảnh có viền polygon. JPEG lưu để làm bằng chứng vẫn giữ nguyên bytes nhận từ camera. Không tuyên bố rằng đầu vào model không hề được xử lý, hoặc chỉ tính token cho một ảnh. Không tăng sáng/chuyển xám riêng cho từng model.

7. Sau khi chỉnh trên dev và chốt cấu hình, hoàn tất đủ 120 ảnh và nhãn, rồi:

```powershell
.\.venv\Scripts\python.exe -m research.lab freeze
```

Freeze lưu hash ảnh, nhãn, layout và code vision/prompt. Benchmark test từ chối khi các hash thay đổi. Chạy dry-run `--split test`: 90 ảnh × 4 model × 3 lần = **1.080 lời gọi**. Chỉ thực thi sau khi duyệt ngân sách. Một tập test chỉ được gắn với một thư mục chạy; nếu bị gián đoạn, tiếp tục đúng thư mục đó, không tạo một đợt test mới để chọn kết quả đẹp.

Đầu ra: `calls.jsonl` (raw response, normalized slots, usage, token/cache, độ trễ, lỗi); `metrics.json`; `ranking.csv`. Kết quả chưa đủ mọi lời gọi có `complete=false`, không dùng làm bảng kết quả cuối cùng. CER bỏ khoảng trắng/dấu phân cách và chuyển hoa; không tự sửa nhầm chữ/số. Nhãn vật cản chấm theo có/không, không so khớp nguyên văn mô tả.

## 4. Test 2 — mô phỏng tracker thật

Lệnh sau chạy protocol v2: S0 không chờ/giờ xác nhận; S1 không chờ/last_seen; S2 chờ 1/last_seen; S3 chờ 2/last_seen; S4 chờ 3/last_seen. Cùng tracker sản phẩm, estimator tường minh, mặc định production được giữ nguyên.

```powershell
.\.venv\Scripts\python.exe -m research.tracker_experiment_v2 --output '..\..\output\Group1_SmartParking_ResearchTests\Test2_v2_NewRun' --suite all --visits 100 --seeds 591 --quiet
```

Ma trận p>0 có 8.000 lượt/seed; p=0 riêng có 500 lượt/seed. `--suite all` chạy thêm F0–F6/vé tháng và case biên giây/pha đến, nên tổng lớn hơn 8.500. Oracle độc lập đối chiếu 38 case phí/vé tháng trước khi chạy. Từng lượt gọi `process_scan` và ghi snapshot/session bằng SQLAlchemy vào **SQLite memory riêng**. Không mở DB thật, không gọi AI, không gửi Telegram. “Thông báo giả” là nội dung sinh ra, chưa gửi thật.

Gilbert–Elliott có trạng thái tốt đọc đúng và trạng thái xấu xóa nhận diện; xác suất hồi phục 1/B, xác suất vào lỗi p/((1-p)B), khởi tạo dừng. Xe có thời lượng 20–180 phút kèm pha/giây, tối đa 4 xe song song; cùng truth/lỗi cho mọi policy. F3 chèn substitution, F4 rời sau hụt, F5 thay xe thật và F6 bỏ quan sát API là các case riêng. Đây là **mô hình giả định**, chưa fit từ OV3660, không phải đo camera thật.

`manifest.json` ghi seed, commit, working tree, hash/source, K và giới hạn. `visits.csv` có actual/expected và lỗi tiền/giờ theo **chuẩn quan sát lý tưởng lẫn chuẩn vật lý**; `trace-*.jsonl.gz` có truth/quan sát/sự kiện/counter; `summary.json` có tổng hợp/Wilson. Dữ liệu được flush từng thiết lập, giữ cả khi gate lỗi. p=0 yêu cầu S1–S4 khớp chuẩn quan sát, không bắt buộc khớp giờ vật lý 100%. Đợt phát triển không tự trở thành số liệu xác nhận cuối.

### 4B. Prompt A/B/C

```powershell
.\.venv\Scripts\python.exe -m research.ablation --dataset '..\..\output\Group1_SmartParking_ResearchTests\dataset' --output '..\..\output\Group1_SmartParking_ResearchTests\Test1B_Dev' --old-prompt research/prompts/oldest_archived.json
```

Đây là dry-run. A dùng prompt bundle chỉ định; B dùng prompt mới trước sửa quyết định; C dùng **chính raw response B** qua hậu xử lý thật, không gọi model lần nữa. Đầu ra có bảng corrected/introduced/remaining_wrong/unchanged_correct, response ID và các quy tắc thực sự chạy.

Git tìm được bản cũ nhất `42f6202` là cars-based, **chưa tìm thấy nguyên văn bản trả 4 ô được nhắc trong bài**. Bundle lưu commit/hash/giới hạn, không gọi nó là bản 4 ô gốc. A/B còn khác schema/khả năng nhận vật cản và thẻ biển, phải công khai khi viết bài. Công cụ nhận `format=slots` nếu sau này có prompt đó, hoặc nhận bản tái dựng có provenance ghi rõ.

Khi duyệt ngân sách, thêm `--execute --max-calls N --max-usd X`. `--reuse-new-run PATH --reuse-only` chấm B/C từ log xếp hạng, không gọi API; thiếu A thì `complete=false`. Resume đúng thư mục/cấu hình. Tái dùng bị từ chối khi khác ảnh/model/prompt/tham số/source hoặc dùng một response thành nhiều lần lặp. Ledger tiền chỉ tính API call chung B/C một lần.

Trước held-out: freeze đủ ảnh/nhãn, chạy ablation với `--split test --seal` **trước cả lời gọi held-out của bảng xếp hạng**. Seal không gọi API; sửa prompt/model/protocol sau đó bị từ chối. Mock/replay để kiểm tra công cụ không phải kết quả nhận diện OV3660.

## 5. Test 3 — chứng minh thật, chỉ bắt đầu khi đã chuẩn bị mô hình

1. Dọn trống 4 ô, bật lại auto **60 giây, Photo + AI**, đợi ít nhất **3 phân tích thành công** để kết thúc phiên cũ. Không chỉ đợi 3 phút khi camera/API đang lỗi. Kiểm tra 4 ô đều trống và không còn phiên cũ đang mở.
2. Bắt đầu recorder, điền đúng vị trí camera đã đo, không dùng nội dung ví dụ làm thông tin thực:

```powershell
.\.venv\Scripts\python.exe -m research.lab record-start --name 'Test3-development' --setup 'Điền độ cao, góc và khoảng cách camera thực tế' --max-scans 500
```

Lưu `id` trả về. Recorder mặc định tắt, chỉ chạy sau lệnh này và tự kết thúc khi đạt quota. Ảnh gốc làm tăng dung lượng DB; 500 ảnh là giới hạn lượt, không phải giới hạn byte. Cần dừng/xuất sau đợt test. Chưa tự bật recorder chính thức trước khi người thử sẵn sàng.

3. Dùng **`Test3_Trials_Review_v2.csv`**: vẫn 24 lượt, phân lại 6 đối chứng + 3 lỗi một lượt + 3 lỗi hai lượt + 3 lỗi ba lượt + 3 mục tiêu đọc nhầm biển + 3 rời sau đọc hụt + 3 che camera/tắt đèn. File `Test3_Trials.csv` cũ giữ làm lịch sử, không cộng thành 48 lượt. Mỗi lượt phải có biển số/thẻ riêng hoặc đối chiếu rõ giữa các đợt.
4. Quay video có đồng hồ hoặc ghi giờ UTC/Vietnam rõ ràng, đồng bộ với server. Ghi giờ đặt xe thật, lấy xe thật và thời điểm bắt đầu/kết thúc che biển. Dùng thời gian thật để tính phí kỳ vọng; thời lượng “gợi ý” chỉ là lịch dự kiến.
5. Gây lỗi sau khi hệ thống đã nhận diện xe ổn định. Đếm **lượt phân tích thực sự trả `plate=null`/không thấy xe**, không chỉ đếm phút che. Với nhóm phục hồi, bỏ che và đợi đọc lại trước khi lấy xe ra; với nhóm **rời sau hụt**, lấy xe ra sau 1/2 lượt mất đọc và không có lần đọc lại. Một ảnh AI đọc thành biển khác phải ghi là lỗi thay thế. Không đổi thẻ A thành B rồi gọi đó là lỗi OCR; nếu chưa gây được substitution thật, ghi nhận hạn chế và đối chiếu replay mô phỏng riêng.
6. Với K=2, kiểm tra một/hai lượt mất đọc có giữ một phiên; ba lượt thì có thể kết thúc/tách phiên. Khi xe rời, đợi xác nhận đến lượt mất đọc thứ ba. Không bấm “release” thủ công để thay cho sự kiện xe ra. Thông báo sẽ trễ khoảng 2 chu kỳ kể từ lượt đầu không thấy, có thêm thời gian AI/mạng; không gọi đó là giờ rời thật.
7. Dừng và tải log, thay ID thật:

```powershell
.\.venv\Scripts\python.exe -m research.lab record-stop RUN_ID
.\.venv\Scripts\python.exe -m research.lab export RUN_ID
```

`recordings\RUN_ID` có run config, từng JPEG và JSON gồm raw output/usage, trạng thái ô, snapshot ID, sự kiện/tiền tính và kết quả API Telegram (`true` nghĩa API đã chấp nhận, không chứng minh người nhận đã đọc). File `started`/`analyzed`/`committed` chưa đến `complete` là lượt chưa hoàn tất, không bỏ mất dấu vết. Lỗi provider không trả usage phải giữ là “không biết”, không ghi token=0.

Recorder ghi các **phân tích ảnh**, không coi nút photo-only là một phân tích. Một layout/model/K thay đổi giữa đợt phải ghi nhận và tách đợt, không trộn vào số liệu cố định. Ảnh/biển số/log giữ ở thư mục riêng, không commit lên Git.

## 6. Có thể kết luận gì ở giai đoạn này?

Có thể báo cáo bộ kiểm thử, kết quả mô phỏng và giới hạn đã đo. **Chưa có bảng xếp hạng model trên OV3660, chưa có kết quả 24 lượt gửi xe thật**, cho đến khi hoàn thành chụp/nhãn/ground truth và các đợt chạy tương ứng. Không điền trước các ô kết quả hoặc gọi kiểm thử phần mềm là độ chính xác ngoài thực tế.
