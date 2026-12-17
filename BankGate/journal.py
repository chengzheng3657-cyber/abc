# 状态存储与事件同步
import json
import sqlite3
import time
from parameters import require, integer
from protocol import encode
RETENTION_MS = 180 * 86400000
class Journal:
    def __init__(self, path):
        self.conn = sqlite3.connect(path, check_same_thread=False, timeout=2)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self.conn.executescript("""
CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS person(uid TEXT PRIMARY KEY, level INTEGER NOT NULL, features TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, at_ms INTEGER NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL
);
""")
    def read(self, key, default=None):
        row = self.conn.execute("SELECT v FROM state WHERE k=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default
    def save(self, key, value):
        self.conn.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, encode(value)))
    def enroll(self, uid, level, template):
        self.conn.execute("INSERT OR REPLACE INTO person VALUES(?,?,?)", (uid, level, encode(template)))
    def revoke(self, uid):
        changed = self.conn.execute("DELETE FROM person WHERE uid=?", (uid,)).rowcount
        require(changed == 1, "人员不存在")
    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM person").fetchone()[0]
    def templates(self):
        for uid, level, data in self.conn.execute("SELECT * FROM person ORDER BY uid"):
            yield uid, level, json.loads(data)
    def level(self, uid):
        row = self.conn.execute("SELECT level FROM person WHERE uid=?", (uid,)).fetchone()
        return row[0] if row else 0
    def event(self, kind, **data):
        cursor = self.conn.execute("INSERT INTO events(at_ms,kind,payload) VALUES(?,?,?)",
                                   (time.time_ns() // 1000000, kind, encode(data)))
        return cursor.lastrowid
    def events(self, data):
        acknowledged = self.read("ack", 0)
        after = integer(data.get("after", acknowledged), "after")
        limit = integer(data.get("limit", 100), "limit", 1, 500)
        rows = self.conn.execute("SELECT * FROM events WHERE id>? ORDER BY id LIMIT ?", (after, limit))
        events = [{"id": key, "at_ms": stamp, "kind": kind, "data": json.loads(payload)}
                  for key, stamp, kind, payload in rows]
        # 跳页查询不能跨过尚未读取的流水
        delivered = self.read("delivered", acknowledged)
        if events and after <= delivered < events[-1]["id"]:
            self.save("delivered", events[-1]["id"])
        return events
    def ack(self, data):
        end = integer(data["through"], "through", 1)
        previous = self.read("ack", 0)
        require(previous <= end <= self.read("delivered", previous), "回执超出连续读取范围")
        if end != previous:
            require(self.conn.execute("SELECT 1 FROM events WHERE id=?", (end,)).fetchone(), "回执序号无效")
            self.save("ack", end)
            cutoff = time.time_ns() // 1000000 - RETENTION_MS
            self.conn.execute("DELETE FROM events WHERE id<? AND at_ms<?", (end, cutoff))
        return {"through": end}
    def check(self):
        return self.conn.execute("PRAGMA quick_check").fetchone()[0]
    def close(self):
        self.conn.close()
