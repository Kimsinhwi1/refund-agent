"""하루 API 비용 한도. 앱을 다시 켜도 이어지도록 파일에 적는다."""
import json
import threading
from datetime import date
from pathlib import Path


class DailyBudget:
    def __init__(self, path, limit):
        self.path, self.limit, self.lock = Path(path), limit, threading.Lock()

    def _spent(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return 0.0
        return data["spent"] if data["day"] == date.today().isoformat() else 0.0

    def left(self):
        with self.lock:
            return self._spent() < self.limit

    def add(self, amount):
        with self.lock:
            spent = self._spent() + amount
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(json.dumps({"day": date.today().isoformat(), "spent": spent}), encoding="utf-8")
