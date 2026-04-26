# server_google_speech_mp3_pygame_continuous.py
import socket
import os
import wave
import numpy as np
import requests
from gtts import gTTS
import pygame
import time
from flask import Flask, send_file, jsonify
import threading
import speech_recognition as sr
import uuid

# ====== CONFIG ======
UDP_IP = "0.0.0.0"
UDP_PORT = 12345
RAW_FILE = "voice.raw"
WAV_FILE = "voice.wav"
REPLY_DIR = "replies"  # โฟลเดอร์เก็บ mp3

GEMINI_API_KEY = "AIzaSyDzdaHQ9gwkx39UBpSv_eBqy8IOPrMwOnE"  # ใส่ API key ของคุณ
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"

# ====== สร้างโฟลเดอร์ mp3 ถ้าไม่มี ======
if not os.path.exists(REPLY_DIR):
    os.makedirs(REPLY_DIR)

# ====== Flask ======
app = Flask(__name__)

@app.route("/reply.mp3", methods=["GET"])
def get_reply_mp3():
    mp3_files = sorted([f for f in os.listdir(REPLY_DIR) if f.endswith(".mp3")])
    if not mp3_files:
        return jsonify({"error": "No reply available"}), 404
    latest_mp3 = os.path.join(REPLY_DIR, mp3_files[-1])
    return send_file(latest_mp3, mimetype="audio/mpeg")

@app.route("/last_text", methods=["GET"])
def get_last_text():
    if os.path.exists("last_transcript.txt"):
        return {"text": open("last_transcript.txt","r",encoding="utf-8").read()}
    return {"text": ""}

# ====== รับ UDP raw จาก ESP32 ======
def receive_udp_raw():
    print(f"🎧 Listening UDP on {UDP_IP}:{UDP_PORT} ... (waiting for chunks, send 'END')")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((UDP_IP, UDP_PORT))

    with open(RAW_FILE, "wb") as f:
        while True:
            data, addr = sock.recvfrom(8192)
            if data == b"END":
                print("🛑 Recording ended (received END)")
                break
            f.write(data)
    sock.close()
    print("✅ Saved raw:", RAW_FILE)

# ====== แปลง raw 32-bit LE เป็น WAV 16-bit ======
def convert_raw32_to_wav16(raw_path, wav_path, sample_rate=16000):
    print("🔀 Converting raw 32-bit -> wav 16-bit ...")
    with open(raw_path, "rb") as f:
        raw_bytes = f.read()
    int32 = np.frombuffer(raw_bytes, dtype=np.int32)
    int16 = (int32 >> 16).astype(np.int16)
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16.tobytes())
    print("🎵 Wrote WAV:", wav_path)

# ====== Google Speech Recognition ฟรี ======
def transcribe_google(wav_path):
    print("🧠 Transcribing with Google Speech Recognition ...")
    r = sr.Recognizer()
    with sr.AudioFile(wav_path) as source:
        audio_data = r.record(source)
    try:
        text = r.recognize_google(audio_data, language="th-TH")
        print("🗣️ Transcript:", text)
    except sr.UnknownValueError:
        print("⚠️ ไม่เข้าใจเสียง")
        text = ""
    except sr.RequestError as e:
        print("❌ ไม่สามารถติดต่อ Google:", e)
        text = ""
    with open("last_transcript.txt", "w", encoding="utf-8") as f:
        f.write(text)
    return text

# ====== ส่งข้อความไป Gemini ======
def ask_gemini(question):
    print("🤖 Sending to Gemini...")
    payload = {"contents":[{"parts":[{"text": question}]}]}
    headers = {"Content-Type":"application/json", "X-goog-api-key": GEMINI_API_KEY}
    try:
        res = requests.post(GEMINI_URL, json=payload, headers=headers, timeout=30)
        res.raise_for_status()
        res_json = res.json()
        reply = res_json["candidates"][0]["content"]["parts"][0]["text"]
        print("💬 Gemini replied:", reply)
    except Exception as e:
        print("❌ Gemini error:", e)
        reply = "ขอโทษ ฉันไม่สามารถติดต่อ Gemini ได้ในขณะนี้"
    return reply

# ====== สร้างไฟล์ mp3 และเล่นบน PC ด้วย pygame (auto สร้างชื่อใหม่ทุกครั้ง) ======
def text_to_speech_gtts(text, lang="th"):
    # สร้างชื่อไฟล์ mp3 ใหม่
    out_mp3 = os.path.join(REPLY_DIR, f"reply_{uuid.uuid4().hex[:8]}.mp3")
    try:
        # ปิด pygame ก่อนบันทึกไฟล์
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
            pygame.mixer.quit()

        tts = gTTS(text=text, lang=lang)
        tts.save(out_mp3)
        print("🔊 Saved reply mp3:", out_mp3)

        # เล่นเสียง
        pygame.mixer.init()
        pygame.mixer.music.load(out_mp3)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.1)
        pygame.mixer.quit()

    except Exception as e:
        print("❌ gTTS error:", e)
    return out_mp3

# ====== ลูปหลัก ======
def main_loop():
    while True:
        receive_udp_raw()
        convert_raw32_to_wav16(RAW_FILE, WAV_FILE)
        text = transcribe_google(WAV_FILE)
        if text.strip() == "":
            print("⚠️ ไม่มีข้อความที่ถอดได้. รอรอบใหม่.")
            time.sleep(1)
            continue
        answer = ask_gemini(text)
        text_to_speech_gtts(answer)
        print("--- Cycle complete. Latest reply available in /replies ---\n")

# ====== รัน Flask ใน thread ======
def run_flask():
    app.run(host="0.0.0.0", port=5000, debug=False)

if __name__ == "__main__":
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    main_loop() 