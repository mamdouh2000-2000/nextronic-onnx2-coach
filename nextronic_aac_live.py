"""NEXTRONIC Headless Raspberry Pi 4 (8GB) Cerebral Palsy Eye-Gaze AAC & Biometric Safety Platform."""
import argparse
import asyncio
import signal
import time

import config as cfg
import memory_store
from aac_web_server import AACWebServer
from sensor_safety_engine import SensorSafetyEngine
from telegram_notifier import TelegramNotifier
from vision_gaze_engine import VisionGazeAACEngine
from voice_assistant import CollaborativeVoiceAssistant, LocalSpeechQueue


class NextronicAACApp:
    def __init__(self, args):
        self.args = args
        memory_store.init_db()
        self.gaze = VisionGazeAACEngine(enable_camera=not args.no_camera)
        self.sensors = SensorSafetyEngine(enable_sensors=not args.no_sensors)
        if args.no_max:
            self.sensors.has_max_sensor = False
        self.tts = LocalSpeechQueue()
        self.telegram = TelegramNotifier()
        self.voice = CollaborativeVoiceAssistant(self)
        self.web = AACWebServer(self, http_port=args.http_port, ws_port=args.ws_port)
        self.session_id = memory_store.start_session(self.gaze.ui_lang, self.gaze.mode)

        self.loop = None
        self.stop_event = asyncio.Event()
        self._last_sensor_tg = 0.0

    def broadcast_voice(self):
        if self.web:
            self.web.broadcast_threadsafe({"type": "voice_status", "voice": self.voice.get_status()})

    def _on_aac_selection(self, payload: dict):
        # 1) Speak immediately via offline low-latency Bluetooth/default speaker
        spoken = payload["spoken_text"]
        self.tts.say(spoken, lang=payload["ui_lang"], priority=1 if payload["urgent"] else 5)

        # 2) Dispatch Telegram alert if urgent/emergency OR send_all_messages is enabled
        tg_st = self.telegram.get_status()
        should_tg = tg_st["configured"] and (payload["urgent"] or tg_st["send_all_messages"])
        if should_tg:
            prefix = "🚨 <b>URGENT PATIENT REQUEST</b>" if payload["urgent"] else "💬 <b>Patient AAC Message</b>"
            msg = f"{prefix}\n{payload['emoji']} <b>{payload['item_en']}</b> ({payload['item_ar']})\n🗣 \"{payload['speech_en']}\"\n🌐 {payload['speech_ar']}"
            self.telegram.send_message_async(msg, event_type="urgent_aac" if payload["urgent"] else "aac_msg")

        # 3) Save to persistent SQLite log & update web UI
        memory_store.log_communication(
            self.session_id, payload["category_en"], payload["item_en"], payload["item_ar"],
            spoken, payload["ui_lang"], payload["trigger_mode"], payload["urgent"], should_tg,
        )
        self.web.broadcast_threadsafe({
            "type": "spoken",
            "payload": payload,
            "history": memory_store.get_full_history_state(),
        })

    def _on_calibration_done(self, cal_dict: dict):
        self.tts.say("Eye gaze calibration complete.", lang="en", priority=4)
        self.web.broadcast_threadsafe({
            "type": "calibration_done",
            "calibration": cal_dict,
            "history": memory_store.get_full_history_state(),
        })

    def _on_safety_alert(self, snap: dict, source: str):
        now = time.monotonic()
        tg_sent = False
        if snap["alert_level"] >= 2 and self.telegram.get_status()["configured"] and (now - self._last_sensor_tg) >= 20.0:
            self._last_sensor_tg = now
            bpm_line = f"\n❤️ Pulse: {snap['bpm']} BPM | SpO2: {snap['spo2_pct']}%" if snap.get("has_max_sensor") else ""
            msg = (
                f"⚠️ <b>NEXTRONIC SAFETY ALERT ({source})</b>\n"
                f"State: <b>{snap['display_name']}</b> ({snap['confidence']*100:.1f}%)\n"
                f"MPU Gyro: {snap['gyro_rms_dps']} dps | Accel: {snap['dyn_accel_rms_g']} g{bpm_line}\n"
                f"Advice: {snap['advice']}"
            )
            self.telegram.send_message_async(msg, event_type="sensor_alert")
            tg_sent = True
        if snap["alert_level"] >= 2:
            self.tts.say(f"Attention. {snap['display_name']} detected.", lang="en", priority=1)
        memory_store.log_sensor_event(self.session_id, snap, source=source, telegram_sent=tg_sent)
        self.web.broadcast_threadsafe({"type": "history_update", "history": memory_store.get_full_history_state()})

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self.gaze.on_speak_selection = self._on_aac_selection
        self.gaze.on_calibration_done = self._on_calibration_done
        self.sensors.on_safety_alert = self._on_safety_alert

        self.sensors.start()
        self.gaze.start()
        self.web.start_http()

        tasks = [
            asyncio.create_task(self.web.run_ws_and_broadcaster(self.stop_event)),
            asyncio.create_task(self.voice.run_loop(self.stop_event)),
        ]
        try:
            await self.stop_event.wait()
        finally:
            for t in tasks: t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.web.stop_http()
            self.gaze.stop()
            self.sensors.stop()
            self.tts.stop()
            memory_store.finish_session(self.session_id)


def main():
    p = argparse.ArgumentParser(description="NEXTRONIC Headless Pi 4 Eye-Gaze AAC & Biometric Safety Platform")
    p.add_argument("--voice-mode", choices=["wake", "live", "off"], default="wake")
    p.add_argument("--mic", default=None)
    p.add_argument("--speaker", default=None)
    p.add_argument("--no-camera", action="store_true")
    p.add_argument("--no-sensors", action="store_true")
    p.add_argument("--no-max", action="store_true", help="Start in MPU-Only mode (MAX30100/102 hidden)")
    p.add_argument("--http-port", type=int, default=cfg.HTTP_PORT)
    p.add_argument("--ws-port", type=int, default=cfg.WS_PORT)
    args = p.parse_args()

    app = NextronicAACApp(args)
    def _sig(s, f):
        if app.loop: app.loop.call_soon_threadsafe(app.stop_event.set)
    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)
    asyncio.run(app.run())


if __name__ == "__main__":
    main()
