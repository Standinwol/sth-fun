# NumoLabs Auto Voice Bot (Edge TTS)

Script Python tự động tạo audio bằng Microsoft Edge TTS và gửi voice submission lên NumoLabs. Project này dùng `edge-tts` để tạo giọng đọc miễn phí, `imageio-ffmpeg`/`pydub` để chuyển audio sang WAV 16 kHz mono, và `requests` để gọi API.

> Chỉ sử dụng với tài khoản, campaign và workflow mà bạn có quyền tham gia. Không commit token, CAPTCHA key hoặc cache cá nhân lên repository.

## Tính năng chính

- Đăng nhập/lưu token NumoLabs bằng token lấy từ trình duyệt.
- Kiểm tra token, thông tin user, reward và campaign voice hiện có.
- Lấy script tiếp theo từ campaign voice.
- Tạo file WAV bằng Edge TTS theo ngôn ngữ campaign.
- Cache lựa chọn giọng theo user + campaign trong `voice.json`.
- Upload audio lên URL được API trả về và hoàn tất submission.
- Hỗ trợ CAPTCHA key từ file `c.txt` hoặc biến môi trường `SCTG_API_KEY`.

## Cấu trúc file

```text
.
├── edge.py              # Script chính
├── requirements.txt     # Danh sách Python dependencies
├── .gitignore           # Ignore token/key/cache/audio sinh ra
├── t.txt.example        # Mẫu file token NumoLabs
└── c.txt.example        # Mẫu file SCTG CAPTCHA key
```

Các file được tạo hoặc dùng cục bộ:

- `t.txt`: chứa NumoLabs token thật.
- `c.txt`: chứa SCTG CAPTCHA key thật.
- `voice.json`: cache giọng đọc theo campaign, tự sinh khi chạy.
- `*.wav`, `*.mp3`: file audio tạm hoặc output, không nên commit.

## Yêu cầu môi trường

- Windows, macOS hoặc Linux.
- Python 3.11+.
- Kết nối mạng để gọi NumoLabs, Edge TTS và dịch vụ CAPTCHA.
- Token NumoLabs hợp lệ.
- SCTG CAPTCHA key hợp lệ nếu chạy auto-submit.

Project đã thêm `imageio-ffmpeg`, nên thường không cần cài `ffmpeg` system riêng. Nếu máy đã có `ffmpeg` trong PATH, script sẽ ưu tiên dùng bản đó.

## Cài đặt

Mở terminal tại thư mục project:

```powershell
cd "E:\Node - Dymension\numo"
```

Cài dependencies:

```powershell
python -m pip install -r requirements.txt
```

Nếu máy không nhận lệnh `python`, dùng đúng đường dẫn Python đang có trên máy. Ví dụ trên máy hiện tại:

```powershell
C:\Users\Admin\AppData\Local\Programs\Python\Python314\python.exe -m pip install -r requirements.txt
```

Kiểm tra dependency:

```powershell
python -m pip check
python -c "import requests, edge_tts, pydub, imageio_ffmpeg, audioop; print('imports ok')"
```

## Cấu hình token và CAPTCHA key

### 1. NumoLabs token

Cách nhanh nhất là tạo file `t.txt`:

```powershell
Copy-Item t.txt.example t.txt
notepad t.txt
```

Dán token NumoLabs vào `t.txt`. Token có thể có hoặc không có prefix `Bearer`; script sẽ tự xử lý.

Bạn cũng có thể lưu token bằng CLI:

```powershell
python edge.py --token "PASTE_TOKEN_HERE"
```

Hoặc chạy flow login:

```powershell
python edge.py --login
```

Flow `--login` hỗ trợ:

- Dán token lấy từ trình duyệt.
- Hiển thị lại hướng dẫn lấy token sau khi login OTP trên browser.

### 2. SCTG CAPTCHA key

Tạo file `c.txt`:

```powershell
Copy-Item c.txt.example c.txt
notepad c.txt
```

Dán SCTG key vào `c.txt`.

Hoặc dùng biến môi trường PowerShell cho phiên terminal hiện tại:

```powershell
$env:SCTG_API_KEY = "PASTE_SCTG_KEY_HERE"
```

Nếu thiếu cả `c.txt` và `SCTG_API_KEY`, script sẽ dừng và báo lỗi. Script không còn dùng CAPTCHA key mặc định trong source.

## Cách chạy

Xem help:

```powershell
python edge.py --help
```

Kiểm tra token, user, reward và danh sách voice campaign:

```powershell
python edge.py --check
```

Chạy auto-submit:

```powershell
python edge.py
```

Login/lưu token:

```powershell
python edge.py --login
```

Lưu token rồi kiểm tra ngay:

```powershell
python edge.py --token "PASTE_TOKEN_HERE" --check
```

## Luồng hoạt động của auto-submit

Khi chạy `python edge.py`, script sẽ:

1. Đọc token từ `t.txt`.
2. Đọc SCTG key từ `SCTG_API_KEY` hoặc `c.txt`.
3. Kiểm tra user và reward hiện tại.
4. Lấy danh sách campaign.
5. Bỏ qua campaign không phải `voice`.
6. Kiểm tra số lượt còn lại của từng campaign.
7. Chọn giọng Edge TTS theo language + gender và lưu vào `voice.json`.
8. Lấy script tiếp theo.
9. Tạo audio WAV 16 kHz mono.
10. Giải CAPTCHA lần 1 để initiate upload.
11. Upload WAV lên URL được API trả về.
12. Kiểm tra HTTP status của upload.
13. Giải CAPTCHA lần 2 để complete submission.
14. Nghỉ ngẫu nhiên trước khi xử lý campaign tiếp theo.

## Audio và giọng đọc

Mapping giọng hiện có trong `edge.py`:

- `vi`: `vi-VN-HoaiMyNeural`, `vi-VN-NamMinhNeural`
- `en`: `en-US-JennyNeural`, `en-US-GuyNeural`
- `hi`: `hi-IN-SwaraNeural`, `hi-IN-MadhurNeural`
- `ta`: `ta-IN-PallaviNeural`, `ta-IN-ValluvarNeural`
- `te`: `te-IN-ShrutiNeural`, `te-IN-MohanNeural`
- `bn`: `bn-IN-NabanitaNeural`, `bn-IN-PradeepNeural`

File WAV được tạo ở định dạng:

- Sample rate: `16000`
- Channel: mono
- Bit depth: 16-bit PCM
- Content-Type khi upload: `audio/wav`

Script ưu tiên convert bằng:

1. `ffmpeg` trong PATH.
2. Các đường dẫn ffmpeg phổ biến trên Windows.
3. `imageio-ffmpeg` bundled trong Python package.
4. `pydub` nếu có backend phù hợp.

Nếu không convert được MP3 sang WAV thật, script sẽ báo lỗi thay vì copy MP3 thành file `.wav`.

## Kiểm tra sau khi cài

Chạy các lệnh sau để xác nhận môi trường ổn:

```powershell
python -m pip check
python edge.py --help
python -c "import edge; print(edge.FFMPEG_PATH)"
```

Kết quả mong đợi:

- `pip check`: `No broken requirements found.`
- `edge.py --help`: hiện danh sách option.
- `edge.FFMPEG_PATH`: in ra `ffmpeg` hoặc đường dẫn tới ffmpeg executable.

## Lỗi thường gặp

### `ModuleNotFoundError: No module named 'edge_tts'`

Chưa cài dependencies:

```powershell
python -m pip install -r requirements.txt
```

### `ModuleNotFoundError: No module named 'audioop'`

Thường gặp trên Python 3.13+ nếu thiếu compatibility package. Project đã khai báo:

```text
audioop-lts>=0.2.1; python_version >= "3.13"
```

Cài lại dependencies:

```powershell
python -m pip install -r requirements.txt
```

### `Không tìm thấy token`

Tạo `t.txt` và dán token:

```powershell
Copy-Item t.txt.example t.txt
notepad t.txt
```

Hoặc chạy:

```powershell
python edge.py --login
```

### `Không tìm thấy SCTG key`

Tạo `c.txt` và dán key:

```powershell
Copy-Item c.txt.example c.txt
notepad c.txt
```

Hoặc set env:

```powershell
$env:SCTG_API_KEY = "PASTE_SCTG_KEY_HERE"
```

### Không gửi OTP trực tiếp được trong CLI

Numo frontend hiện dùng Turnkey public submit API. Các request OTP từ browser được ký bằng header `X-Stamp`; POST trực tiếp từ CLI không có signer/session này nên có thể trả `404 Not Found` hoặc `502 Bad Gateway`.

Vì vậy `edge.py --login` không gửi OTP trực tiếp nữa. Cách ổn định là:

1. Mở `https://app.numolabs.ai/` trên browser.
2. Login bằng email OTP trên web.
3. Mở DevTools Console.
4. Chạy:

```javascript
localStorage.getItem('numo:backend-token')
```

5. Copy token trả về và dán vào `edge.py --login`.

### Upload S3 lỗi 400/403

Script hiện đã gọi `raise_for_status()` sau upload, nên lỗi HTTP sẽ được log rõ. Các nguyên nhân thường gặp:

- Upload URL hết hạn.
- CAPTCHA token không hợp lệ hoặc hết hạn.
- File audio sai định dạng hoặc sai size.
- Network/proxy chặn request.

### Edge TTS tạo file rỗng hoặc timeout

Kiểm tra mạng và thử chạy lại. Nếu lỗi lặp lại:

```powershell
python -c "import edge_tts; print('edge_tts ok')"
```

### `UnicodeEncodeError: 'charmap' codec can't encode characters`

Lỗi này thường xảy ra trên Windows khi terminal đang dùng encoding cũ như `cp1252`, trong khi script in tiếng Việt, ký tự khung và emoji. `edge.py` đã tự cấu hình stdout/stderr sang UTF-8 khi chạy.

Nếu vẫn gặp lỗi do terminal override encoding, chạy tạm bằng một trong các cách sau:

Git Bash:

```bash
PYTHONUTF8=1 python edge.py --login
```

PowerShell:

```powershell
$env:PYTHONUTF8 = "1"
python edge.py --login
```

Hoặc:

```powershell
python -X utf8 edge.py --login
```

## Bảo mật

- Không commit `t.txt`, `c.txt`, `voice.json`.
- Không hard-code token/key vào `edge.py`.
- Nếu lỡ lộ token hoặc CAPTCHA key, revoke/rotate ngay.
- Nên dùng biến môi trường `SCTG_API_KEY` nếu chạy trên máy dùng chung.
- Kiểm tra `.gitignore` trước khi đưa project lên Git.

## Ghi chú phát triển

Repo hiện là một script Python đơn file, chưa có test suite. Khi chỉnh code, nên kiểm tra tối thiểu:

```powershell
python -m pip check
python edge.py --help
python edge.py --check
```

Không nên chạy auto-submit khi chưa xác nhận token/key và campaign đang đúng.
