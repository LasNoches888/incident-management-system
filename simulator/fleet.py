"""Модель «парка серверов» для демо-стенда.

Метрики каждого виртуального хоста плавно блуждают в «нормальном» диапазоне,
а время от времени у случайного хоста начинается *эпизод неисправности*
(CPU под 100 %, диск почти полон, хост недоступен ...). Эпизод длится
несколько минут, затем метрика возвращается в норму. Поэтому и Prometheus,
и Zabbix периодически получают реальные «проблемы», а потом их восстановление.

Модуль используется экспортёром метрик (Prometheus), наполнителем Zabbix
и заглушкой tools/mock_monitoring.py. Зависимостей нет — только стандартная библиотека.
"""
import math
import random
import threading
import time

PROM_HOSTS = ["srv-web-01", "srv-web-02", "srv-db-01", "srv-db-02", "srv-app-01",
              "srv-app-02", "srv-mail-01", "srv-files-01", "srv-proxy-01", "srv-backup-01"]

ZBX_HOSTS = ["zbx-web-01", "zbx-web-02", "zbx-db-01", "zbx-app-01",
             "zbx-mail-01", "zbx-files-01", "zbx-router-01", "zbx-dc-01"]

# метрика -> нормальный диапазон, диапазон значений во время эпизода, вес выбора
METRICS = {
    "cpu":     {"base": (18.0, 45.0),   "episode": (93.0, 99.5), "weight": 3},   # %
    "mem":     {"base": (40.0, 68.0),   "episode": (91.0, 98.0), "weight": 2},   # %
    "disk":    {"base": (45.0, 72.0),   "episode": (91.0, 98.0), "weight": 1},   # %
    "latency": {"base": (0.05, 0.35),   "episode": (1.2, 3.5),   "weight": 2},   # с, p95
    "errors":  {"base": (0.001, 0.02),  "episode": (0.06, 0.18), "weight": 2},   # доля 5xx
    "up":      {"base": (1.0, 1.0),     "episode": (0.0, 0.0),   "weight": 1},   # 1 = доступен
}

# правила для заглушки Prometheus (дублируют vm/prometheus/rules.yml):
# (alertname, метрика, оператор, порог, severity)
PROM_RULES = [
    ("HighCpuUsage",       "cpu",     ">",  90.0, "medium"),
    ("HighMemoryUsage",    "mem",     ">",  90.0, "medium"),
    ("DiskAlmostFull",     "disk",    ">",  90.0, "critical"),
    ("HighRequestLatency", "latency", ">",   1.0, "high"),
    ("HighErrorRate5xx",   "errors",  ">",  0.05, "high"),
    ("InstanceDown",       "up",      "==", 0.0,  "critical"),
]


class Fleet:
    def __init__(self, hosts=None, episode_every=90.0, episode_len=(120.0, 360.0), seed=None):
        self.rng = random.Random(seed)
        self.hosts = list(hosts or PROM_HOSTS)
        self.episode_every = max(5.0, float(episode_every))   # в среднем раз в N секунд новый эпизод
        self.episode_len = episode_len
        self.lock = threading.RLock()
        self.values = {h: {m: self._normal(m) for m in METRICS} for h in self.hosts}
        self.episodes = {}                                     # (host, metric) -> (до_какого_момента, целевое_значение)
        self._last = time.time()

    def _normal(self, metric):
        lo, hi = METRICS[metric]["base"]
        return self.rng.uniform(lo, hi)

    def _start_episode(self, now):
        free = [(h, m) for h in self.hosts for m in METRICS if (h, m) not in self.episodes]
        if not free:
            return
        weights = [METRICS[m]["weight"] for _, m in free]
        host, metric = self.rng.choices(free, weights=weights, k=1)[0]
        lo, hi = METRICS[metric]["episode"]
        until = now + self.rng.uniform(*self.episode_len)
        self.episodes[(host, metric)] = (until, self.rng.uniform(lo, hi))

    def step(self, now=None):
        """Продвинуть модель по времени (вызывать раз в 1–10 секунд)."""
        now = now or time.time()
        with self.lock:
            dt = max(0.0, now - self._last)
            self._last = now
            for key, (until, _) in list(self.episodes.items()):
                if now >= until:
                    del self.episodes[key]
            if self.rng.random() < 1 - math.exp(-dt / self.episode_every):
                self._start_episode(now)

            for host in self.hosts:
                for metric in METRICS:
                    cur = self.values[host][metric]
                    lo, hi = METRICS[metric]["base"]
                    ep = self.episodes.get((host, metric))
                    if metric == "up":
                        self.values[host][metric] = 0.0 if ep else 1.0
                        continue
                    if ep:
                        target, noise = ep[1], (hi - lo) * 0.01
                    else:
                        target, noise = (lo + hi) / 2, (hi - lo) * 0.06
                    new = cur + (target - cur) * 0.35 + self.rng.gauss(0, noise)
                    if ep:                                     # во время эпизода значение остаётся в «плохом» диапазоне
                        elo, ehi = METRICS[metric]["episode"]
                        new = min(max(new, elo), ehi)
                    else:
                        new = min(max(new, lo * 0.5), hi if metric != "latency" else hi * 1.5)
                    self.values[host][metric] = new

    def snapshot(self):
        with self.lock:
            return {h: dict(v) for h, v in self.values.items()}


def firing_prom_rules(snapshot):
    """Какие правила Prometheus сейчас «горят»: [(alertname, host, severity, value)]."""
    ops = {">": lambda a, b: a > b, "==": lambda a, b: a == b}
    out = []
    for host, metrics in snapshot.items():
        for name, metric, op, threshold, severity in PROM_RULES:
            if ops[op](metrics[metric], threshold):
                out.append((name, host, severity, metrics[metric]))
    return out
