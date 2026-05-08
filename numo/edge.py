#!/usr/bin/env python3
"""
NumoLabs.ai - Auto Voice Bot (Edge TTS)
========================================
Gộp auto-login + auto-submit voice campaigns. Dùng Edge TTS (free, không cần API key).

Cài đặt:
    pip install requests edge-tts

Cách dùng:
    python edge.py              # Auto-submit
    python edge.py --login      # Interactive login
    python edge.py --check      # Check token & info

Lưu ý:
    - File t.txt chứa NumoLabs token
    - File c.txt chứa SCTG captcha key
    - File voice.json tự động tạo để cache giọng
"""

import os
import sys
import json
import re
import time
import random
import tempfile
import subprocess
import hashlib
import logging
import asyncio
import argparse
import struct
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timezone

import requests


def _configure_console_encoding():
    """Avoid UnicodeEncodeError on Windows terminals using legacy encodings."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


_configure_console_encoding()

# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(level=logging.INFO, format="%(asctime)s │ %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("Numo")

# ============================================================
# CONSTANTS
# ============================================================

API_BASE = "https://api.numolabs.ai"
CONTRIBUTE_API_BASE = "https://contribute-api.psdn.app"
APP_BASE = "https://app.numolabs.ai"
TURNSTILE_SITEKEY = "0x4AAAAAADBlQzSE_OSkP4sh"
SCTG_SUBMIT_URL = "https://api.sctg.xyz/in.php"
SCTG_RESULT_URL = "https://api.sctg.xyz/res.php"
VOICE_FILE = "voice.json"

# ============================================================
# EDGE TTS VOICE MAPPING
# ============================================================

EDGE_TTS_VOICES = {
    "vi": {
        "female": "vi-VN-HoaiMyNeural",
        "male": "vi-VN-NamMinhNeural",
    },
    "en": {
        "female": "en-US-JennyNeural",
        "male": "en-US-GuyNeural",
    },
    "hi": {
        "female": "hi-IN-SwaraNeural",
        "male": "hi-IN-MadhurNeural",
    },
    "ta": {
        "female": "ta-IN-PallaviNeural",
        "male": "ta-IN-ValluvarNeural",
    },
    "te": {
        "female": "te-IN-ShrutiNeural",
        "male": "te-IN-MohanNeural",
    },
    "bn": {
        "female": "bn-IN-NabanitaNeural",
        "male": "bn-IN-PradeepNeural",
    },
}

FEMALE_KEYWORDS = [
    "thảo", "hương", "linh", "ngân", "trang", "ngọc", "anh", "hoa", "mai", "lan",
    "nhung", "tâm", "vy", "my", "phượng", "jenny", "aria", "sarah", "mary", "lisa",
    "emma", "sophia", "olivia", "pallavi", "shruti", "nabanita", "swara",
]
MALE_KEYWORDS = [
    "minh", "hùng", "đức", "tuấn", "nam", "hải", "phong", "long", "dũng", "kiên",
    "quang", "thắng", "guy", "christopher", "ryan", "david", "james", "john",
    "michael", "alex", "valluvar", "mohan", "pradeep", "madhur",
]


# ============================================================
# HELPERS - FILE I/O
# ============================================================


def read_file(name: str) -> str:
    try:
        with open(name, encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


def load_token() -> str:
    token = read_file("t.txt")
    if not token:
        log.error("❌ Không tìm thấy token. Tạo file t.txt và dán token vào.")
        log.error("   Hoặc chạy: python edge.py --login")
        sys.exit(1)
    if not token.startswith("Bearer "):
        token = f"Bearer {token}"
    return token


def save_token(token: str):
    clean = token.replace("Bearer ", "")
    with open("t.txt", "w", encoding="utf-8") as f:
        f.write(clean)
    log.info(f"✅ Token đã lưu vào t.txt")


def load_sctg_key() -> str:
    key = os.environ.get("SCTG_API_KEY", "").strip() or read_file("c.txt")
    if not key:
        log.error("❌ Không tìm thấy SCTG key. Tạo file c.txt hoặc set SCTG_API_KEY.")
        sys.exit(1)
    return key


# ============================================================
# GENDER DETECTION
# ============================================================


def detect_gender(profile: Dict) -> str:
    """Nhận diện giới tính: profile.gender → name → email hash."""
    gender = (profile.get("gender") or "").lower().strip()
    if gender in ("male", "m", "nam", "man"):
        return "male"
    if gender in ("female", "f", "nữ", "nu", "woman"):
        return "female"

    name = (profile.get("display_name") or profile.get("name") or "").lower()
    for kw in FEMALE_KEYWORDS:
        if kw in name:
            return "female"
    for kw in MALE_KEYWORDS:
        if kw in name:
            return "male"

    email = (profile.get("email") or "").lower()
    h = hashlib.sha256(email.encode()).hexdigest()
    return "male" if int(h[0], 16) % 2 == 0 else "female"


# ============================================================
# VOICE MANAGEMENT (Edge TTS)
# ============================================================


def _load_voice_file() -> Dict:
    try:
        with open(VOICE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_voice_file(data: Dict):
    with open(VOICE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def get_voice_for_campaign(
    user_id: str, email: str, campaign_id: str, lang: str,
) -> Tuple[str, str]:
    """
    Lấy (voice_name, edge_voice_id) cho user+campaign.
    Lưu vào voice.json để giữ qua các phiên.
    Trả về tuple (display_name, edge_voice_name).
    """
    key = f"{user_id}:{campaign_id}"
    saved = _load_voice_file()

    if key in saved:
        entry = saved[key]
        if isinstance(entry, dict):
            voice_name = entry.get("voice_name", "")
            edge_voice = entry.get("edge_voice", "")
            if edge_voice:
                log.info(f"   🔊 Giọng đã lưu: {voice_name} ({edge_voice})")
                return voice_name, edge_voice

    gender = detect_gender({"email": email})
    log.info(f"   👤 Giới tính: {gender} | Ngôn ngữ: {lang}")

    lang_voices = EDGE_TTS_VOICES.get(lang, EDGE_TTS_VOICES.get("en", {}))
    edge_voice = lang_voices.get(gender, lang_voices.get("female", "en-US-JennyNeural"))
    voice_name = f"{lang}-{gender}"

    saved[key] = {"voice_name": voice_name, "edge_voice": edge_voice, "gender": gender, "lang": lang}
    _save_voice_file(saved)
    log.info(f"   🔊 Giọng mới: {voice_name} ({edge_voice}) đã lưu")
    return voice_name, edge_voice


# ============================================================
# CAPTCHA SOLVER
# ============================================================


def solve_turnstile(api_key: str) -> Optional[str]:
    log.info("🔐 Giải Turnstile CAPTCHA...")
    try:
        r = requests.post(SCTG_SUBMIT_URL, data={
            "key": api_key, "method": "turnstile", "sitekey": TURNSTILE_SITEKEY,
            "pageurl": APP_BASE, "json": 1,
        }, timeout=30)
        data = r.json()
        if data.get("status") != 1:
            log.error(f"❌ SCTG submit: {data}")
            return None
        task_id = data["request"]
        for i in range(24):
            time.sleep(5)
            r = requests.get(SCTG_RESULT_URL, params={
                "key": api_key, "action": "get", "id": task_id, "json": 1,
            }, timeout=30)
            res = r.json()
            if res.get("status") == 1:
                token = res["request"]
                log.info(f"✅ CAPTCHA solved! (len={len(token)}, prefix={token[:20]}...)")
                return token
            if res.get("request") != "CAPCHA_NOT_READY":
                log.error(f"❌ SCTG error: {res}")
                return None
        log.error("❌ CAPTCHA timeout")
    except Exception as e:
        log.error(f"❌ CAPTCHA exception: {e}")
    return None


# ============================================================
# NUMO API CLIENT
# ============================================================


class NumoClient:
    """Client chính để tương tác với NumoLabs API"""

    def __init__(self, token: str, timeout: int = 30):
        self.token = token.replace("Bearer ", "")
        self.timeout = timeout
        self.user_info = None

    def _headers(self, turnstile_token: Optional[str] = None) -> Dict:
        h = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.token}",
            "Origin": APP_BASE, "Referer": f"{APP_BASE}/",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }
        if turnstile_token:
            h["CF-Turnstile-Token"] = turnstile_token
        return h

    def _get(self, path: str, params: Optional[Dict] = None) -> Any:
        r = requests.get(f"{API_BASE}{path}", headers=self._headers(), params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def _post(self, path: str, json_data: Any = None, turnstile_token: Optional[str] = None) -> Any:
        headers = self._headers(turnstile_token)
        body = json.dumps(json_data) if json_data is not None else "{}"
        r = requests.post(f"{API_BASE}{path}", headers=headers, data=body, timeout=self.timeout)
        if r.status_code >= 400:
            log.error(f"   API {r.status_code} POST {path}: {r.text[:500]}")
        r.raise_for_status()
        return r.json()

    def get_me(self) -> Dict:
        data = self._get("/v1/me")
        self.user_info = data.get("user", data)
        return data

    def get_rewards(self) -> Dict:
        return self._get("/v1/me/rewards")

    def print_user_info(self):
        if not self.user_info:
            self.get_me()
        if self.user_info:
            print("\n" + "=" * 50)
            print("📋 THÔNG TIN USER")
            print("=" * 50)
            print(f"  👤 Username: {self.user_info.get('username', 'N/A')}")
            print(f"  📧 Email: {self.user_info.get('email', 'N/A')}")
            print(f"  🆔 ID: {self.user_info.get('id', self.user_info.get('user_id', 'N/A'))}")
            for key, value in self.user_info.items():
                if key in ("username", "email", "id", "user_id"):
                    continue
                if isinstance(value, (str, int, float, bool)):
                    print(f"  {key}: {value}")
            print("=" * 50)

    def get_campaigns(self) -> List[Dict]:
        return self._get("/v1/campaigns").get("items", [])

    def get_campaign_access(self, cid: str) -> Dict:
        return self._get(f"/v1/campaigns/{cid}/access")

    def get_next_script(self, cid: str, lang: str) -> Tuple[Optional[str], Optional[str]]:
        try:
            r = requests.get(f"{API_BASE}/v1/scripts/next", headers=self._headers(),
                             params={"language_code": lang, "campaign_id": cid}, timeout=self.timeout)
            if r.status_code == 200:
                d = r.json()
                s = d.get("script", {})
                sid = s.get("id") if isinstance(s, dict) else None
                text = (s.get("content") or s.get("text")) if isinstance(s, dict) else None
                if not text:
                    text = d.get("text") or d.get("content")
                if text:
                    return str(text).strip(), sid
        except Exception as e:
            log.warning(f"⚠️ Script error: {e}")
        return None, None

    def initiate_upload(self, cid: str, fname: str, fsize: int, ts: str) -> Dict:
        return self._post("/v1/submissions/initiate-upload", json_data={
            "campaign_id": cid, "file_name": fname,
            "content_type": "audio/wav", "declared_size_bytes": fsize,
        }, turnstile_token=ts)

    def complete_submission(self, sub_id: str, ts: str) -> Dict:
        return self._post(f"/v1/submissions/{sub_id}/complete", json_data={
            "cf_turnstile_response": ts,
        }, turnstile_token=ts)

    def logout(self) -> bool:
        try:
            self._post("/v1/logout")
            log.info("✅ Đã đăng xuất")
            return True
        except Exception:
            return False


# ============================================================
# AUTO-LOGIN
# ============================================================


class NumoAuth:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": APP_BASE,
            "Referer": f"{APP_BASE}/",
        })

    def verify_token(self, token: str) -> Optional[Dict]:
        log.info("🔍 Kiểm tra token...")
        try:
            r = self.session.get(
                f"{API_BASE}/v1/me",
                headers={"Authorization": f"Bearer {token}"},
                timeout=30
            )
            if r.status_code == 200:
                data = r.json()
                user = data.get("user", data)
                log.info(f"✅ Token hợp lệ! User: {user.get('username', user.get('email', 'N/A'))}")
                return data
            else:
                log.warning(f"❌ Token không hợp lệ ({r.status_code})")
                return None
        except Exception as e:
            log.error(f"❌ Lỗi kiểm tra token: {e}")
            return None

    def request_otp(self, email: str) -> bool:
        log.error("❌ OTP trực tiếp trong CLI hiện không được hỗ trợ.")
        log.error("   Numo frontend dùng Turnkey signed request (X-Stamp); POST thẳng sẽ bị 404/502.")
        return False

    def verify_otp(self, email: str, otp_code: str) -> Optional[str]:
        log.error("❌ Xác thực OTP trực tiếp trong CLI hiện không được hỗ trợ.")
        return None

    def interactive_login(self) -> Optional[str]:
        print("""
╔══════════════════════════════════════════════════════════╗
║           HƯỚNG DẪN LẤY TOKEN                          ║
╠══════════════════════════════════════════════════════════╣
║  Bước 1: Mở https://app.numolabs.ai/ → login           ║
║  Bước 2: F12 → Console                                  ║
║  Bước 3: localStorage.getItem('numo:backend-token')     ║
║  Bước 4: Copy token → dán bên dưới                     ║
║                                                          ║
║  OTP email phải login trên browser rồi lấy token         ║
╚══════════════════════════════════════════════════════════╝
        """)

        choice = input("[?] Chọn: (1) Dán token / (2) Xem lại hướng dẫn browser token: ").strip()

        if choice == "2":
            print("\n[*] Mở https://app.numolabs.ai/ trên browser, login bằng email OTP ở đó.")
            print("[*] Sau khi login xong: F12 → Console → chạy:")
            print("    localStorage.getItem('numo:backend-token')")
            print("[*] Copy token trả về rồi dán vào prompt bên dưới.\n")

        print("\n[?] Dán token (không cần 'Bearer ' prefix):")
        token = input(">>> ").strip()
        if not token:
            return None

        user = self.verify_token(token)
        if user:
            save_token(token)
            return token
        else:
            retry = input("[?] Token không hợp lệ. Lưu anyway? (y/N): ").strip().lower()
            if retry == "y":
                save_token(token)
                return token
            return None


# ============================================================
# AUDIO: Edge TTS + WAV helpers
# ============================================================


def _has_ffmpeg() -> bool:
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, timeout=5)
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _find_ffmpeg() -> Optional[str]:
    if _has_ffmpeg():
        return "ffmpeg"
    for p in [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        os.path.expanduser(r"~\ffmpeg\bin\ffmpeg.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "ffmpeg", "bin", "ffmpeg.exe"),
    ]:
        if os.path.exists(p):
            return p
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.exists(p):
            return p
    except Exception:
        pass
    return None


FFMPEG_PATH = _find_ffmpeg()


def _mp3_to_wav(mp3_path: str, wav_path: str) -> bool:
    """Convert MP3 → WAV 16kHz mono."""
    if FFMPEG_PATH:
        try:
            subprocess.run(
                [FFMPEG_PATH, "-y", "-i", mp3_path, "-ar", "16000", "-ac", "1", wav_path],
                capture_output=True, check=True, timeout=60,
            )
            return os.path.exists(wav_path)
        except Exception as e:
            log.warning(f"   ⚠️ ffmpeg convert failed: {e}")
    try:
        from pydub import AudioSegment
        audio = AudioSegment.from_mp3(mp3_path)
        audio = audio.set_frame_rate(16000).set_channels(1)
        audio.export(wav_path, format="wav")
        return os.path.exists(wav_path)
    except ImportError:
        log.error("   ❌ Cần ffmpeg hoặc pydub để convert MP3 sang WAV")
    except Exception as e:
        log.error(f"   ❌ pydub convert failed: {e}")
    return False


def _wrap_wav_header(pcm_data: bytes, sample_rate: int = 16000, channels: int = 1, bits: int = 16) -> bytes:
    byte_rate = sample_rate * channels * bits // 8
    block_align = channels * bits // 8
    header = struct.pack(
        '<4sI4s4sIHHIIHH4sI',
        b'RIFF', 36 + len(pcm_data), b'WAVE',
        b'fmt ', 16, 1, channels, sample_rate, byte_rate, block_align, bits,
        b'data', len(pcm_data),
    )
    return header + pcm_data


def _split_sentences(text: str) -> List[str]:
    parts = re.split(r'(?<=[.!?\n])\s*', text)
    return [p.strip() for p in parts if p.strip()]


# ============================================================
# EDGE TTS CLIENT
# ============================================================


class EdgeTTS:
    """TTS bằng edge-tts (Microsoft Edge Neural voices). Free, không cần API key."""

    def __init__(self):
        try:
            import edge_tts
            self.available = True
        except ImportError:
            self.available = False
            log.error("❌ edge-tts chưa cài. Chạy: pip install edge-tts")

    def get_voice(self, lang: str = "vi", gender: str = "female") -> str:
        lang_voices = EDGE_TTS_VOICES.get(lang, EDGE_TTS_VOICES.get("en", {}))
        return lang_voices.get(gender, lang_voices.get("female", "en-US-JennyNeural"))

    def synthesize_to_file(self, text: str, output_path: str, lang: str = "vi", gender: str = "female", rate: str = "+0%") -> bool:
        if not self.available:
            return False
        voice = self.get_voice(lang, gender)
        mp3_path = tempfile.mktemp(suffix=".mp3")
        try:
            asyncio.run(self._generate(text, voice, mp3_path, rate))
            if not os.path.exists(mp3_path) or os.path.getsize(mp3_path) < 100:
                log.error("   ❌ Edge TTS: file rỗng")
                return False
            ok = _mp3_to_wav(mp3_path, output_path)
            if os.path.exists(mp3_path):
                os.remove(mp3_path)
            return ok
        except Exception as e:
            log.error(f"   ❌ Edge TTS exception: {e}")
            if os.path.exists(mp3_path):
                os.remove(mp3_path)
            return False

    async def _generate(self, text: str, voice: str, output_path: str, rate: str):
        import edge_tts
        communicate = edge_tts.Communicate(text, voice, rate=rate)
        await communicate.save(output_path)


# ============================================================
# AUDIO GENERATION
# ============================================================


def generate_audio(text: str, tts: EdgeTTS, lang: str = "vi", gender: str = "female") -> Optional[str]:
    """
    Tạo audio WAV từ text bằng Edge TTS.
    - Chia nhỏ theo câu (max ~400 chars mỗi chunk)
    - Thêm khoảng nghỉ tự nhiên (silence)
    - Rate ngẫu nhiên mỗi chunk
    - Trả về đường dẫn file WAV 16kHz mono
    """
    out_wav = tempfile.mktemp(suffix=".wav")

    sentences = _split_sentences(text)
    log.info(f"   📝 {len(text)} chars → {len(sentences)} câu")

    # Gộp câu thành chunks
    chunks = []
    current = ""
    for sent in sentences:
        if len(current) + len(sent) > 400 and current:
            chunks.append(current.strip())
            current = sent
        else:
            current = f"{current} {sent}".strip() if current else sent
    if current.strip():
        chunks.append(current.strip())

    # Thêm khoảng nghỉ
    final_chunks = []
    for i, chunk in enumerate(chunks):
        final_chunks.append(chunk)
        if i > 0 and i % random.randint(2, 4) == 0:
            final_chunks.append("PAUSE")

    if len(final_chunks) <= 1:
        # 1 chunk → tạo trực tiếp
        real_text = text if final_chunks[0] != "PAUSE" else "..."
        log.info(f"   🎙️ Edge TTS ({len(real_text)} chars, {lang}-{gender})")
        rate = random.choice(["-10%", "-5%", "+0%", "+5%", "+10%"])
        ok = tts.synthesize_to_file(text=real_text, output_path=out_wav, lang=lang, gender=gender, rate=rate)
        if not ok:
            log.error("❌ TTS thất bại")
            return None
    else:
        # Nhiều chunks → tạo từng phần rồi ghép
        log.info(f"   🎙️ Edge TTS {len(final_chunks)} chunks...")
        pcm_parts = []

        for i, chunk in enumerate(final_chunks):
            if chunk == "PAUSE":
                silence_dur = random.uniform(0.3, 0.8)
                silence_samples = int(16000 * silence_dur)
                pcm_parts.append(b'\x00' * (silence_samples * 2))
                continue

            part_wav = tempfile.mktemp(suffix=".wav")
            rate = random.choice(["-10%", "-5%", "+0%", "+5%", "+10%"])

            ok = tts.synthesize_to_file(text=chunk, output_path=part_wav, lang=lang, gender=gender, rate=rate)
            if ok:
                with open(part_wav, "rb") as f:
                    wav_data = f.read()
                if len(wav_data) > 44:
                    pcm_parts.append(wav_data[44:])
                else:
                    log.warning(f"   ⚠️ Chunk {i+1} WAV quá nhỏ")
                os.remove(part_wav)
            else:
                log.warning(f"   ⚠️ Chunk {i+1} failed")
            time.sleep(random.uniform(0.3, 1.0))

        if not pcm_parts:
            log.error("❌ Không chunk nào thành công")
            return None

        combined_pcm = b''.join(pcm_parts)
        wav_data = _wrap_wav_header(combined_pcm, sample_rate=16000, channels=1, bits=16)
        with open(out_wav, "wb") as f:
            f.write(wav_data)

    return out_wav if os.path.exists(out_wav) and os.path.getsize(out_wav) > 100 else None


# ============================================================
# MAIN FLOW - AUTO SUBMIT
# ============================================================


def run_auto():
    """
    Chạy tự động liên tục: duyệt TẤT CẢ campaigns → chạy cho đến khi hết lượt.
    Giọng Edge TTS giữ nguyên qua các phiên (voice.json).
    """
    token = load_token()
    sctg_key = load_sctg_key()
    client = NumoClient(token)

    tts = EdgeTTS()
    if not tts.available:
        log.error("❌ Edge TTS không khả dụng. Cài: pip install edge-tts")
        return

    print("=" * 60)
    print("🚀 NUMOLABS AUTO SUBMIT (EDGE TTS)")
    print("=" * 60)

    # ── User info ──
    me = client.get_me()
    user = me.get("user", me)
    user_id = user.get("id") or user.get("user_id") or "unknown"
    email = user.get("email") or ""
    print(f"\n👤 {user.get('username', 'N/A')} ({email})")

    # ── Rewards ──
    rewards = client.get_rewards()
    e = rewards.get("earnings", {})
    print(f"💰 Submitted: {e.get('submitted_count', 0)} | Pending: {e.get('pending_count', 0)}")

    # ── All campaigns ──
    campaigns = client.get_campaigns()
    if not campaigns:
        log.error("❌ Không có campaigns")
        return

    print(f"\n📋 {len(campaigns)} campaigns\n")

    total_ok = 0
    total_fail = 0

    while True:
        has_remaining = False

        for camp in campaigns:
            cid = camp["id"]
            name = camp.get("campaign_name", "?")
            ctype = camp.get("campaign_type", "?")
            langs = camp.get("supported_languages", ["vi"])
            lang = langs[0] if langs else "vi"

            print("─" * 60)
            print(f"📌 {name}")
            print(f"   Type: {ctype} | Lang: {lang}")

            if ctype != "voice":
                print("   ⏭️ Bỏ qua (không phải voice)")
                continue

            # Check access
            try:
                access = client.get_campaign_access(cid)
                remaining = access.get("remaining", 0)
                print(f"   Remaining: {remaining}/{access.get('cap', '?')}")
                if remaining <= 0:
                    print("   ⏭️ Hết task")
                    continue
                else:
                    has_remaining = True
            except Exception as ex:
                print(f"   ⚠️ Access error: {ex}")
                continue

            # Giọng nói Edge TTS (cố định qua các phiên)
            voice_name, edge_voice = get_voice_for_campaign(user_id, email, cid, lang)
            gender = detect_gender({"display_name": voice_name, "email": email})

            # Lấy script
            script_text, script_id = client.get_next_script(cid, lang)
            if not script_text:
                log.warning(f"   ⚠️ Không có script")
                continue
            print(f"   📝 Script: {script_text[:80]}...")

            # ── Tạo audio ──
            print(f"\n   🎙️ Tạo audio (Edge TTS: {edge_voice})...")
            chars_per_sec = random.uniform(40, 60)
            read_time = len(script_text) / chars_per_sec + random.uniform(2, 5)
            log.info(f"   ⏳ Đọc script ({read_time:.0f}s)...")
            time.sleep(read_time)

            wav_path = generate_audio(text=script_text, tts=tts, lang=lang, gender=gender)
            if not wav_path:
                log.error(f"   ❌ Tạo audio thất bại")
                total_fail += 1
                continue
            fsize = os.path.getsize(wav_path)
            audio_duration = fsize / 32000
            print(f"   ✅ WAV: {fsize:,} bytes ({audio_duration:.1f}s)")

            # Giả lập nghe lại
            listen_time = audio_duration * random.uniform(0.7, 1.0)
            log.info(f"   🎧 Review audio ({listen_time:.0f}s)...")
            time.sleep(listen_time)

            # ── CAPTCHA #1 → Initiate ──
            print(f"\n   🔐 [1/2] CAPTCHA...")
            ts1 = solve_turnstile(sctg_key)
            if not ts1:
                os.remove(wav_path)
                total_fail += 1
                continue

            time.sleep(random.uniform(1.5, 3.5))

            print(f"   📤 Initiate...")
            fname = f"rec_{int(time.time())}.wav"
            try:
                init = client.initiate_upload(cid, fname, fsize, ts1)
            except requests.HTTPError as ex:
                resp = ex.response
                body = resp.text[:500] if resp is not None else "no response"
                if resp and "turnstile" in body.lower():
                    log.warning(f"   ⚠️ Initiate turnstile fail, retry CAPTCHA...")
                    time.sleep(random.uniform(2, 5))
                    ts1b = solve_turnstile(sctg_key)
                    if ts1b:
                        time.sleep(random.uniform(1, 3))
                        try:
                            init = client.initiate_upload(cid, fname, fsize, ts1b)
                        except Exception as ex2:
                            log.error(f"   ❌ Initiate retry: {ex2}")
                            os.remove(wav_path)
                            total_fail += 1
                            continue
                    else:
                        os.remove(wav_path)
                        total_fail += 1
                        continue
                else:
                    log.error(f"   ❌ Initiate: {body}")
                    os.remove(wav_path)
                    total_fail += 1
                    continue
            except Exception as ex:
                log.error(f"   ❌ Initiate: {ex}")
                os.remove(wav_path)
                total_fail += 1
                continue

            sub_id = init.get("submission", {}).get("id")
            upload_url = init.get("upload", {}).get("url")
            upload_fields = init.get("upload", {}).get("fields", {})
            if not sub_id or not upload_url:
                log.error(f"   ❌ Initiate response thiếu submission/upload URL: {init}")
                os.remove(wav_path)
                total_fail += 1
                continue
            print(f"   ✅ Submission: {sub_id}")

            # ── Upload S3 ──
            print(f"   ☁️ S3 upload...")
            with open(wav_path, "rb") as f:
                audio = f.read()
            try:
                if upload_fields:
                    r = requests.post(upload_url, data=upload_fields,
                                      files={"file": (fname, audio, "audio/wav")}, timeout=120)
                else:
                    r = requests.put(upload_url, data=audio,
                                     headers={"Content-Type": "audio/wav"}, timeout=120)
                r.raise_for_status()
                print(f"   ✅ S3: {r.status_code}")
            except requests.HTTPError as ex:
                resp = ex.response
                body = resp.text[:500] if resp is not None else "no response"
                status = resp.status_code if resp is not None else "?"
                log.error(f"   ❌ S3 HTTP {status}: {body}")
                os.remove(wav_path)
                total_fail += 1
                continue
            except Exception as ex:
                log.error(f"   ❌ S3: {ex}")
                os.remove(wav_path)
                total_fail += 1
                continue

            time.sleep(random.uniform(2, 5))

            # ── CAPTCHA #2 → Complete ──
            print(f"\n   🔐 [2/2] CAPTCHA...")
            ts2 = solve_turnstile(sctg_key)
            if not ts2:
                os.remove(wav_path)
                total_fail += 1
                continue

            time.sleep(random.uniform(1, 3))

            print(f"   ✅ Complete...")
            try:
                result = client.complete_submission(sub_id, ts2)
                state = result.get("submission", {}).get("state", "?")
                print(f"   🎉 State: {state}")
                total_ok += 1
            except requests.HTTPError as ex:
                resp = ex.response
                body = resp.text[:500] if resp is not None else "no response"
                status = resp.status_code if resp else "?"
                if resp and "turnstile" in body.lower():
                    log.warning(f"   ⚠️ Turnstile fail ({status}), retry...")
                    time.sleep(random.uniform(2, 5))
                    ts3 = solve_turnstile(sctg_key)
                    if ts3:
                        time.sleep(random.uniform(1, 3))
                        try:
                            result = client.complete_submission(sub_id, ts3)
                            state = result.get("submission", {}).get("state", "?")
                            print(f"   🎉 State (retry): {state}")
                            total_ok += 1
                        except Exception as ex2:
                            log.error(f"   ❌ Complete retry failed: {ex2}")
                            total_fail += 1
                    else:
                        log.error(f"   ❌ Retry CAPTCHA cũng fail")
                        total_fail += 1
                else:
                    log.error(f"   ❌ Complete HTTP {status}: {body}")
                    total_fail += 1
            except Exception as ex:
                log.error(f"   ❌ Complete: {ex}")
                total_fail += 1

            os.remove(wav_path)

            rest = random.uniform(15, 45)
            log.info(f"   ⏸️ Nghỉ {rest:.0f}s trước campaign tiếp...")
            time.sleep(rest)

        if not has_remaining:
            print("\n" + "=" * 60)
            print("🏁 TẤT CẢ CAMPAIGNS ĐÃ HẾT LƯỢT!")
            print("=" * 60)
            break

        print("\n" + "=" * 60)
        print(f"🔄 VÒNG MỚI - Còn campaign có lượt, tiếp tục...")
        print("=" * 60)
        time.sleep(random.uniform(5, 10))

    print("\n" + "=" * 60)
    print(f"📊 TỔNG KẾT: ✅ {total_ok} | ❌ {total_fail}")
    print("=" * 60)

    rewards = client.get_rewards()
    e = rewards.get("earnings", {})
    print(f"💰 Submitted: {e.get('submitted_count', 0)} | Pending: {e.get('pending_count', 0)}")

    if total_ok > 0:
        print(f"\n{'🎉' * 20}")
        print(f"  DONE! {total_ok} submission(s)")
        print(f"{'🎉' * 20}")


# ============================================================
# CHECK MODE
# ============================================================


def run_check():
    token = load_token()
    client = NumoClient(token)

    print("=" * 60)
    print("🔍 NUMOLABS TOKEN CHECK")
    print("=" * 60)

    try:
        me = client.get_me()
        user = me.get("user", me)
        client.user_info = user
        client.print_user_info()

        rewards = client.get_rewards()
        e = rewards.get("earnings", {})
        print(f"\n💰 EARNINGS")
        print(f"   Submitted: {e.get('submitted_count', 0)}")
        print(f"   Pending: {e.get('pending_count', 0)}")
        print(f"   Total: ${e.get('total_usd', 0):.4f}")

        campaigns = client.get_campaigns()
        voice_camps = [c for c in campaigns if c.get("campaign_type") == "voice"]
        print(f"\n📋 CAMPAIGNS: {len(campaigns)} total, {len(voice_camps)} voice")
        for c in voice_camps:
            name = c.get("campaign_name", "?")
            langs = c.get("supported_languages", [])
            print(f"   📌 {name} [{', '.join(langs)}]")

    except Exception as e:
        log.error(f"❌ Token không hợp lệ: {e}")
        log.error("   Chạy: python edge.py --login")


# ============================================================
# ENTRY
# ============================================================


def main():
    parser = argparse.ArgumentParser(description="NumoLabs Auto Voice Bot (Edge TTS)")
    parser.add_argument("--login", action="store_true", help="Interactive login flow")
    parser.add_argument("--check", action="store_true", help="Check token & show info")
    parser.add_argument("--token", type=str, help="Pass token directly")
    args = parser.parse_args()

    print("""
╔══════════════════════════════════════════════╗
║     NumoLabs Auto Voice Bot (Edge TTS)      ║
║     https://app.numolabs.ai/                ║
╠══════════════════════════════════════════════╣
║  t.txt → NumoLabs token                     ║
║  c.txt → SCTG captcha key                   ║
║  edge-tts → Free TTS (pip install edge-tts) ║
╚══════════════════════════════════════════════╝
    """)

    if args.token:
        save_token(args.token)

    if args.login:
        auth = NumoAuth()
        token = auth.interactive_login()
        if not token:
            sys.exit(1)
        if not args.check:
            print("\n[*] Token đã lưu. Chạy lại để auto-submit:")
            print("    python edge.py")
            return

    if args.check:
        run_check()
        return

    run_auto()


if __name__ == "__main__":
    main()
