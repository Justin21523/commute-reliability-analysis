# Phase 3：Ingestion Cache Layer（BusRepository）（給初學者）

> 本章定位：  
> - Phase 1 你看過「控制台（Control Center）」怎麼啟動 background jobs、怎麼套用 runtime settings。  
> - Phase 2 你理解了 FastAPI app factory 與依賴注入（`app.state` / `deps.py`）。  
> - Phase 3 我們開始往資料工程的「底層」走：**ingestion 層的 cache-first 設計**。  
>
> 這一章的主角是 `BusRepository`：它決定「先讀 SQLite cache」還是「去打 TDX 抓新資料」，以及「沒有 TDX 憑證/離線時要怎麼退化運作」。

---

## 0) 本階段你會得到什麼（驗收標準）

完成本章後，你應該可以：

1) 清楚說出為什麼要有 repository（而不是 router 直接 call TDX client）  
2) 理解 cache-first + TTL 的運作方式（以及 `refresh=True` 的語意）  
3) 理解 offline mode（`client=None`）時的行為與限制  
4) 能跑 `scripts/smoke_bus_repository.py` 驗證核心行為（不需要網路）

---

## 1) 本階段目標（為什麼要做這個）

在資料工程與產品開發裡，你很快會遇到這些問題：

- **你不想每次打開 UI 都去打上游 API**（慢、可能被 rate limit、也不穩定）  
- **你想要分析結果可重現**  
  - 今天跑出來的路線/站牌/候選路徑，明天打 API 可能就變了（上游資料更新）  
  - 如果你要 debug 可靠度模型，你希望 reference data 先落地（SQLite）  
- **你想支援 offline demo**  
  - 沒有憑證、沒有網路也能跑 dashboard 看已有資料

這些需求的共同解法就是：**cache-first repository**。

---

## 2) 本階段改了哪些檔案？為什麼？

### A) `src/commute_reliability/ingestion/bus_repository.py`

我們沒有改動行為邏輯，主要是：

- 補齊「英文逐行/區塊註解」  
- 把 TTL、refresh、offline fallback 的設計意圖說清楚  

這能讓初學者理解「資料層為什麼要這樣設計」，也讓日後 refactor 更安全。

### B) `scripts/smoke_bus_repository.py`

新增一個離線 smoke test 腳本，用來驗收：

- 在沒有 TDX client 的情況下（`client=None`），repository 能否讀到 SQLite cache  
- `refresh=True` 會不會正確地「拒絕」離線模式（因為你要求它抓新資料）

這個腳本是「可驗收」交付的一部分：不需要開 uvicorn、不需要網路。

### C) `docs/03_phase3_ingestion_bus_repository.md`

本章教學文件（你正在看）。

---

## 3) 核心概念講解（重要術語中英對照）

### 3.1 Repository pattern（倉儲模式）

**Repository（倉儲）** 是一個常見的架構做法：  
它把「資料取得」的細節封裝起來，讓上層（API/router、analytics）只需要呼叫它就好。

在本專案中，repository 的責任是：

- 決定資料從哪裡來：SQLite cache vs TDX  
- 決定何時刷新：TTL / refresh flag  
- 封裝 persistence：寫入 SQLite 的細節不暴露給 router

### 3.2 Cache-first（快取優先）與 TTL（Time To Live）

**Cache-first** 的意思是：

- 先看本機 SQLite cache 有沒有資料  
- 有的話就先回（更快、也更穩）  
- 只有 cache 過期或明確要求 refresh，才去打 TDX

**TTL（Time To Live）** 是一個「允許快取存在多久」的秒數。  
例如 `routes_ttl_seconds = 86400` 代表：路線 cache 允許 24 小時內都當成有效。

### 3.3 refresh flag（強制刷新）

在 repository API 裡，我們通常會提供 `refresh: bool`：

- `refresh=False`：正常模式，優先讀 cache  
- `refresh=True`：強制模式，忽略 TTL，要求去抓最新資料  

這個參數非常重要，因為它把「決策權」交給上層：  
UI / ops job 可以自己決定「現在是探索」還是「我要確定拿最新的」。

### 3.4 Offline mode（離線模式）

本專案允許 `client=None`：  
也就是「TDX client 不可用」的狀態（缺憑證、無網路）。

離線模式的原則是：

- **能回 cache 就回 cache**（即使 cache 可能是舊的）  
- **如果你要求 refresh，但沒有 client，就必須失敗**  
  - 因為你要求「最新」，但現實上做不到

---

## 4) 程式碼分區塊引用 + 逐段解釋

> 提醒：程式碼內已經有大量英文註解，這裡用中文再帶你走一次「為什麼」。

---

### 4.1 `BusRepository`：初始化與依賴

檔案：`src/commute_reliability/ingestion/bus_repository.py`

重點片段：

```python
class BusRepository:
    def __init__(self, *, settings: Settings, store: SQLiteStore, client: TdxBusClient | None):
        self._settings = settings
        self._store = store
        self._client = client
```

解釋：

- `settings`：讓 repository 讀得到 TTL 與 default city（所有常數都應該在 config）  
- `store`：SQLite 的操作封裝在 `SQLiteStore`，repository 只要呼叫即可  
- `client`：可以是 `None`，用來支援 offline mode

你可以把這個組合想成一個公式：

> Repository = Settings（規則） + Store（落地） + Client（上游）

---

### 4.2 `_age_seconds`：用 UTC 計算快取年齡

```python
@staticmethod
def _age_seconds(updated_at: datetime) -> float:
    return (datetime.now(timezone.utc) - updated_at).total_seconds()
```

解釋：

- 我們用 UTC 計算，避免時區/DST 讓 TTL 判斷變得怪怪的  
- `updated_at` 是 SQLite 裡的時間戳，代表 cache 最後更新時間

常見坑：

- 如果你用本地時間混 UTC，TTL 判斷可能會變成「永遠過期/永遠不過期」

---

### 4.3 `list_routes`：cache-first + TTL + offline fallback

重點片段（省略註解）：

```python
def list_routes(self, *, city: str | None = None, refresh: bool = False) -> list[dict]:
    city = city or self._settings.tdx.default_city

    if not refresh:
        status = self._store.cache_status("bus_routes", "city = ?", (city,))
        if status.is_fresh and status.updated_at:
            if self._age_seconds(status.updated_at) <= self._settings.cache.routes_ttl_seconds:
                return self._store.list_routes(city)

    if self._client is None:
        cached = self._store.list_routes(city)
        if cached and not refresh:
            return cached
        raise RuntimeError("TDX client is unavailable (missing credentials or offline).")

    routes = self._client.list_routes(city=city)
    self._store.upsert_routes(city, routes)
    return self._store.list_routes(city)
```

逐段解釋：

1) 先決定 city  
   - 如果呼叫方沒給，就用 `settings.tdx.default_city`  

2) `refresh=False` 時才走 TTL  
   - `cache_status()` 會看 SQLite 裡這個 table 的 `MAX(updated_at)`  
   - 如果 `age <= ttl`，直接 `list_routes` 回 cache  

3) 如果 cache 不可用（過期/空），就看有沒有 client  
   - `client=None` → 只能靠 cache  
   - 如果 cache 還有資料且不是 refresh → 回傳（允許 stale data）  
   - 如果你強制 refresh 或 cache 是空 → 必須丟錯（做不到「最新」）

4) 有 client 就去抓新資料  
   - 抓完一定要寫回 SQLite，確保「之後可重現」

---

### 4.4 `list_route_stops`：每條路線的 stops cache（按 city + route_uid）

重點片段（省略註解）：

```python
def list_route_stops(self, *, route_uid: str, city: str | None = None, refresh: bool = False) -> list[dict]:
    city = city or self._settings.tdx.default_city

    if not refresh:
        status = self._store.cache_status("bus_route_stops", "city = ? AND route_uid = ?", (city, route_uid))
        if status.is_fresh and status.updated_at:
            if self._age_seconds(status.updated_at) <= self._settings.cache.route_stops_ttl_seconds:
                return self._store.list_route_stops(city, route_uid)

    if self._client is None:
        cached = self._store.list_route_stops(city, route_uid)
        if cached and not refresh:
            return cached
        raise RuntimeError("TDX client is unavailable (missing credentials or offline).")

    records = self._client.stop_of_route(route_uid=route_uid, city=city)
    for r in records:
        direction = int(r.get("Direction") or 0)
        stops = r.get("Stops") or []
        self._store.replace_route_stops(city, route_uid, direction, stops)
    return self._store.list_route_stops(city, route_uid)
```

你要注意這裡有幾個 domain 細節：

- stop-of-route 資料通常是「按方向分組」  
  - 所以我們要迴圈 `for r in records`  
  - 然後把每個 direction 的 stops 寫回 SQLite  
- SQLite 的主鍵包含 direction，所以我們用 `replace_route_stops` 做「整批替換」  
  - 這能避免「舊 stop 還留著」造成資料不一致

---

## 5) Smoke test：用腳本驗收 offline 行為

檔案：`scripts/smoke_bus_repository.py`

這個腳本做的事情很單純：

1) 建立一個臨時 SQLite 檔（在 `data/tmp/`，gitignored）  
2) 寫入一筆 dummy route + dummy stop  
3) 用 `client=None` 建 repository  
4) 驗證：
   - `refresh=False` 可以讀出 cache  
   - `refresh=True` 一定會失敗（因為離線）

重點片段：

```python
repo = BusRepository(settings=settings, store=store, client=None)

routes = repo.list_routes(city=city, refresh=False)
stops = repo.list_route_stops(route_uid=route_uid, city=city, refresh=False)

repo.list_routes(city=city, refresh=True)        # expected to raise RuntimeError
repo.list_route_stops(route_uid=route_uid, city=city, refresh=True)  # expected to raise RuntimeError
```

為什麼這個腳本重要？

- 它是「可驗收」的交付物：你不用開 server、也不用網路，就能確認 ingestion layer 沒壞  
- 它把「規格」寫成一個可以跑的例子（比口頭描述更可信）

---

## 6) 常見錯誤與排查（初學者必看）

### 6.1 `RuntimeError: TDX client is unavailable ...`

最常見原因：

- 你呼叫了 `refresh=True`，但目前沒有 TDX 憑證/沒有網路  

處理方式：

- 如果你只是想用 cache：把 `refresh` 改成 `False`  
- 如果你真的要抓最新：去填 `.env` 的 `TDX_CLIENT_ID/TDX_CLIENT_SECRET`

### 6.2 你以為 TTL 沒有效果

檢查點：

- TTL 值在 `configs/default.yaml` 的 `cache.*_ttl_seconds`  
- 你的 `updated_at` 是否是 UTC（本專案內部用 UTC）  
- 你是不是一直用 `refresh=True`（那 TTL 會被刻意忽略）

### 6.3 `route_id` vs `route_uid` 搞混

在本專案（與 TDX）中：

- `RouteUID`（我們程式常叫 `route_uid`）是比較穩定的主鍵  
- `RouteID` 比較像人類可讀的代碼（可能不是全域唯一）  

所以 SQLite cache 主要用 `route_uid` 當 key。

---

## 7) 本階段驗收方式（中文說明 + 英文命令）

### 7.1 靜態編譯檢查

```bash
PYTHONPATH=src python -m compileall -q src scripts
```

預期結果：

- 沒有任何輸出

### 7.2 Offline repository smoke test

```bash
PYTHONPATH=src python scripts/smoke_bus_repository.py
```

預期結果：

- 退出碼為 0  
- 你會看到 `OK: ...` 的輸出

---

## 8) 下一步（你確認後我們才進下一個 Phase）

如果你確認 Phase 3 沒問題，下一個 Phase 我建議接著做「ETA snapshot → SQLite → analytics」的最小資料流教學：

- ingestion：`collect_eta_snapshot` 寫入 `bus_eta_observations`  
- preprocessing：從快照推估到站事件（baseline）  
- analytics：用事件/誤差分佈做可靠度指標  
- API：把指標回傳給 dashboard（可解釋）
