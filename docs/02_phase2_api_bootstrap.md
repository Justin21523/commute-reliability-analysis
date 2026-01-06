# Phase 2：FastAPI App Bootstrap 與 Dependency Injection（給初學者）

> 本章定位：  
> 你已經在 Phase 1 看過 Control Center 的兩個核心 router（`/settings` 與 `/ops`）。  
> Phase 2 要把鏡頭「往外拉」，帶你看整個 FastAPI app 是怎麼被組裝起來的（bootstrap），以及 router 為什麼能在任何地方拿到同一份設定/同一個 SQLite/同一個 HTTP client（dependency injection / DI）。

---

## 0) 本階段你會得到什麼（驗收標準）

完成本章後，你應該可以：

1) 清楚說出 `create_app()` 做了哪些事、為什麼要用 app factory  
2) 理解 `app.state` 的用途與限制（per-process、不是全域共享）  
3) 理解 `deps.py` 這種 DI helper 的設計：  
   - `get_deps()`：拿到 Settings + SQLiteStore  
   - `get_tdx_client()` / `get_metro_client()`：懶建立（lazy init）+ 連線池重用  
4) 會用一個「不啟動 uvicorn」的方式做 API smoke test：`scripts/smoke_api.py`

---

## 1) 本階段目標（為什麼要做這個）

在產品/資料工程專案裡，**app 的啟動方式**與**依賴管理**會直接影響：

- 可維護性：你能不能「改一個地方」就全站生效，而不是到處散落  
- 可測試性：你能不能不啟 server、就用 in-process 方式測 endpoint  
- 效能與穩定性：HTTP client 能不能重用連線池，避免每個 request 都重新握手  
- 可除錯性：log 是否在初始化早期就準備好，出錯時能不能有足夠資訊

所以 Phase 2 我們聚焦在兩個檔案：

- `src/commute_reliability/api/main.py`：**app 組裝與生命週期（lifecycle）**  
- `src/commute_reliability/api/deps.py`：**依賴注入（Dependency Injection）helper**

---

## 2) 這個 Phase 改了哪些檔案？為什麼要這樣拆？

### A) `src/commute_reliability/api/main.py`

**用途**：集中處理「啟動時要做的事情」。  
把下列責任放在一起，會讓你更容易掌控 app 的行為：

- 讀 `.env` / 載入 Settings  
- 設定 logging（避免初始化出錯時「沒 log」）  
- 初始化 SQLite store（確保 tables 存在）  
- 設定 `app.state.deps`（讓 routers 可以拿到 Settings + store）  
- 掛載靜態網站（dashboard）  
- 註冊 shutdown cleanup（關閉 background jobs、close HTTP clients）  
- include 各個 routers

### B) `src/commute_reliability/api/deps.py`

**用途**：集中管理「router 需要的依賴怎麼拿」。  
如果你把 `Settings()`、`SQLiteStore()`、`TdxBusClient()` 到處散落在 routers 內部：

- 很容易重複建立 client（慢、還可能吃掉連線/檔案描述符）  
- 設定更新（`/settings/apply`）時很難一致更新  
- router 會變得又長又難測

因此 `deps.py` 的精神是：  
**router 只負責呼叫依賴，不負責創造依賴**。

### C) `scripts/smoke_api.py`

**用途**：提供一個「可驗收」的最小測試：  
不用跑 `uvicorn`，用 `httpx.ASGITransport` 把 request 直接打進 app（in-process）。

這樣做有三個實務好處：

1) 跑得快：不用開 server、不用佔 port  
2) 比較穩：避免某些環境下 `fastapi.testclient.TestClient` 可能卡住的問題  
3) 更像真正的 HTTP：仍然走 ASGI pipeline（middleware/router/DI）

### D) `docs/00_overview.md`

**用途**：更新文件閱讀順序，讓新加入的人知道 Phase 2 在講什麼。

---

## 3) 核心概念講解（重要術語中英對照）

### 3.1 App factory（應用工廠）是什麼？為什麼不用「全域 app」直接寫死？

**App factory（app factory pattern）** 指的是：  
用一個函式 `create_app()` 來「組裝」並回傳 FastAPI app，而不是在 import 時就把所有事情做完。

好處：

- **可測試性（testability）**：你可以在測試中建立「一個乾淨的新 app」，互不干擾  
- **可控副作用（side effects）**：避免 import 時就開始做 I/O（讀檔、連 DB、打 API）  
- **可維護性（maintainability）**：所有啟動邏輯集中在同一個地方

在我們的專案中：

- `uvicorn commute_reliability.api.main:app` 需要一個 module-level 的 `app`  
  所以我們仍提供 `app = create_app()`  
- 但真正的「組裝流程」都寫在 `create_app()` 內，方便理解與測試

### 3.2 `app.state` 是什麼？（以及它不是什麼）

FastAPI/Starlette 提供 `app.state` 作為一個「**放 app 級別共享物件**」的地方。

你可以把它理解成：

- 每個 FastAPI app instance 都有一個 `state`（像一個小型的 namespace）  
- 你可以塞任何東西進去：`deps`、client、manager、cache…  

但你必須知道它的限制：

- **per-process**：如果你用 `uvicorn --workers 4`，會有 4 個 process，每個都有自己的 `app.state`  
- **不是 distributed cache**：它不會幫你跨機同步  
- **型別檢查不友好**：因為它是動態掛屬性，所以程式碼常需要 `getattr` 或 `type: ignore`

### 3.3 Dependency Injection（依賴注入）在 FastAPI 的語意

FastAPI 的 DI 常見寫法是 `Depends(...)`，例如：

- `store: SQLiteStore = Depends(get_store)`  

你可以把 `Depends(get_store)` 想成：

- 每一次 request 進來時，FastAPI 都會先呼叫 `get_store(request)`  
- 把回傳值（`SQLiteStore`）塞進你的 endpoint function 參數  
- 你的 endpoint 就不用自己去「找 store」或「初始化 store」

在本專案，我們刻意把依賴分成兩種：

1) **app-level（長生命週期）**：放在 `app.state`  
   - `Settings`、`SQLiteStore`、`TdxBusClient`、`TdxMetroClient`  
2) **request-level（短生命週期）**：每個 request 都可以新建、很便宜  
   - `BusRepository`、`MetroRepository`（它們只是把 settings/store/client 包起來）

### 3.4 Lazy initialization（懶建立）與 connection pooling（連線池）為什麼重要？

我們的 TDX client（底層是 `httpx`）通常會維護 **connection pool（連線池）**。  
你可以把它理解成：

- 第一次打 API 需要 TCP/TLS 握手（比較慢）  
- 後續 request 可以重用已建立好的連線（快很多）  

因此如果你「每個 request 都 new 一個 client」：

- 效能會變差（每次都握手）  
- 可能造成資源浪費（socket/FD 太多）  
- 更難控管（timeout、重試策略、關閉時機）

所以我們採用：

- **第一次用到時才建立（lazy init）**  
- **建立後放在 `app.state` 重用**  
- **在 shutdown 時 close**（避免 resource leak）

### 3.5 Shutdown cleanup（關機清理）為什麼要做？

在 Control Center（Phase 1）裡，我們有 background threads（daemon threads）在做：

- cache reference data（routes/stops/metro stations）  
- polling ETA snapshots（寫入 SQLite 觀測值）

這類背景工作如果你不處理 shutdown：

- 程式可能在退出時留下未釋放資源（例如 HTTP connections）  
- 更難 debug：「為什麼我 Ctrl+C 了但還在跑？」  

因此 `main.py` 會註冊 `@app.on_event("shutdown")`：

- best-effort 地請 ops manager 停止工作（cooperative cancellation）  
- close HTTP clients（釋放連線池）

---

## 4) 逐段拆解：`src/commute_reliability/api/main.py`

下面我們用「分區塊」方式引用程式碼，並逐段用中文解釋。  
（提醒：程式碼本身已加入大量英文註解，你可以同步對照。）

### 4.1 `create_app()`：初始化順序非常重要

重點片段如下：

```python
def create_app() -> FastAPI:
    # Load environment variables from `.env` *before* reading Settings so local dev "just works".
    load_dotenv()
    # Load typed settings; this is the single source of truth for timeouts, TTLs, weights, etc.
    settings = load_settings()
    # Configure logging early so any subsequent initialization errors are visible in the console.
    configure_logging(settings)
    # Create a module-specific logger (namespaced by module path) for better log filtering.
    logger = logging.getLogger(__name__)

    # Initialize the SQLite store and create tables if missing (safe to call repeatedly).
    store = SQLiteStore(settings.storage.sqlite_path)

    # Create the FastAPI application; `title` is used by OpenAPI docs and the Swagger UI header.
    app = FastAPI(title=settings.app.name)
    # Store dependencies on `app.state` so request handlers can access them via `Request`.
    app.state.deps = AppDeps(settings=settings, store=store)
```

逐段解釋：

- `load_dotenv()`  
  - **做什麼**：把 `.env` 裡的環境變數載進來  
  - **為什麼**：初學者最常見的問題就是「我有填 `.env` 但程式讀不到」  
    你必須在 `load_settings()` 之前載入，Settings 才讀得到 `TDX_CLIENT_ID` 等值

- `settings = load_settings()`  
  - **做什麼**：讀 config（檔案/環境）並驗證成 `Settings` 物件  
  - **為什麼**：我們希望「任何參數（權重、時間窗、容忍度）」都集中在 Settings，而不是散落在程式裡

- `configure_logging(settings)`  
  - **做什麼**：根據 Settings 設定 log level/format  
  - **為什麼**：很多初始化錯誤都發生在 app 啟動早期，你要先讓 logging ready 才能 debug

- `store = SQLiteStore(...)`  
  - **做什麼**：建立 SQLite 檔案、確保 tables 存在  
  - **為什麼**：MVP 要求可重現與可落地（SQLite 直接放在本機就能跑）

- `app.state.deps = AppDeps(...)`  
  - **做什麼**：把 Settings + store 放進 app.state  
  - **為什麼**：後續每個 request 都能透過 `Request.app.state` 拿到同一份依賴

### 4.2 掛載靜態 dashboard：讓 FastAPI 同時 serve Web + API

重點片段如下：

```python
    web_root = Path("web")
    static_dir = web_root / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard():
        index = web_root / "index.html"
        if not index.exists():
            return {"status": "ok", "message": "Dashboard not found. Expected web/index.html."}
        return FileResponse(index)
```

逐段解釋：

- `app.mount("/static", ...)`  
  - **做什麼**：把 `web/static/` 掛到 `/static` URL  
  - **為什麼**：`index.html` 會引用 JS/CSS，如果沒有 mount，瀏覽器會載不到

- `@app.get("/", include_in_schema=False)`  
  - **做什麼**：讓 `/` 回傳 dashboard HTML  
  - **為什麼**：我們希望一個 port 就能同時跑 UI 與 API（初學者最容易操作）
  - `include_in_schema=False` 的意思是：OpenAPI docs 不要把它當成 API endpoint 顯示

常見坑：

- 你如果「不在 repo root」執行 `uvicorn`（例如在別的資料夾），`Path("web")` 可能找不到  
  - 解法：請在 repo 根目錄啟動（或未來改成用 package resource path）

### 4.3 shutdown cleanup：讓 background jobs 與 clients 正確收尾

重點片段如下：

```python
    @app.on_event("shutdown")
    def _shutdown():
        ops = getattr(app.state, "ops_manager", None)
        if ops is not None:
            try:
                ops.stop_all()
            except Exception:  # pragma: no cover
                logger.exception("Failed to stop ops manager")

        bus_client = getattr(app.state, "tdx_client", None)
        if bus_client is not None:
            try:
                bus_client.close()
            except Exception:  # pragma: no cover
                logger.exception("Failed to close TDX client")
        metro_client = getattr(app.state, "tdx_metro_client", None)
        if metro_client is not None:
            try:
                metro_client.close()
            except Exception:  # pragma: no cover
                logger.exception("Failed to close TDX metro client")
```

你要掌握兩個重點：

1) **best-effort**：shutdown 不應該因為清理失敗而 crash  
   - 所以我們用 `try/except` + `logger.exception(...)`  
2) **close client**：http client 如果不 close，可能會留下 socket / connection pool  
   - 本專案同時有 bus 與 metro client，所以要各自關閉

### 4.4 include routers：把「域」拆成多個 router，而不是一個大檔

重點片段如下：

```python
    app.include_router(bus_router)
    app.include_router(cache_router)
    app.include_router(commute_router)
    app.include_router(eta_router)
    app.include_router(metro_router)
    app.include_router(ops_router)
    app.include_router(ranking_router)
    app.include_router(settings_router)
    app.include_router(transfer_router)
    return app
```

為什麼要拆 router？

- 讓每個檔案只關心自己的一小塊領域（bus/eta/ops…）  
- 你要找 endpoint 時更快（不必在 1000 行檔案裡翻）  
- 方便逐 phase 教學（每一份 docs 對應一個 router 或一個系統層）

### 4.5 module-level `app`：支援 `uvicorn ...:app`

最後一段是：

```python
app = create_app()
```

這一行的目的純粹是為了讓 Uvicorn 有一個固定入口：  
`uvicorn commute_reliability.api.main:app --reload`

你仍然應該把大部分初始化邏輯放在 `create_app()`，而不是放在 module top-level。

---

## 5) 逐段拆解：`src/commute_reliability/api/deps.py`

### 5.1 `AppDeps`：把 Settings 與 Store 綁在一起

```python
@dataclass(frozen=True)
class AppDeps:
    # Settings are loaded once at app startup and can be swapped at runtime via `/settings/apply`.
    settings: Settings
    # Store is initialized once and reused; it creates tables and provides DB helper methods.
    store: SQLiteStore
```

解釋：

- 為什麼要用 `dataclass`？  
  - 初學者好讀：它只是「有兩個欄位的容器」  
  - 不想讓人隨便改：`frozen=True` 讓它變成 immutable（避免 hidden mutation）

- 為什麼 `settings` 與 `store` 要放一起？  
  - 因為 router 幾乎總是同時需要兩者  
  - 你只要拿到 `deps`，就能一路往下組合出 repo/client

### 5.2 `get_deps(request)`：從 `app.state` 取出依賴

```python
def get_deps(request: Request) -> AppDeps:
    return request.app.state.deps  # type: ignore[attr-defined]
```

解釋：

- 為什麼需要 `Request`？  
  - 因為 request 知道「它屬於哪個 app」：`request.app`  
  - 所以你可以從 `request.app.state` 取到 app-level 物件

- 為什麼要 `type: ignore`？  
  - `app.state` 是動態掛屬性的 namespace，型別檢查工具無法保證 `.deps` 一定存在  
  - 但我們在 `create_app()` 內確保一定會設定，所以這裡可接受

### 5.3 `get_tdx_client`：懶建立 + cache 在 `app.state`

```python
def get_tdx_client(request: Request) -> TdxBusClient:
    client = getattr(request.app.state, "tdx_client", None)
    if client is not None:
        return client
    deps = get_deps(request)
    try:
        client = TdxBusClient(deps.settings)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    request.app.state.tdx_client = client
    return client
```

解釋（你要抓的重點）：

1) `getattr(..., None)`  
   - **做什麼**：安全地從 `app.state` 取 `tdx_client`，沒有就回 None  
   - **為什麼**：`app.state` 不保證一定有這個屬性（lazy init）

2) 有 client 就直接回傳  
   - **為什麼**：重用 connection pool（效能/資源）

3) 建 client 時用 `deps.settings`  
   - **為什麼**：client 的 base URL、timeout、credentials 都來自 Settings

4) 捕捉 `RuntimeError` → 回 503  
   - **為什麼**：缺少 TDX 憑證是一種「服務依賴不可用」，不是使用者輸入錯誤  
   - UI 看到 503 就知道要去填 `.env`

5) 成功後把 client 塞回 `app.state`  
   - **為什麼**：下一個 request 就不用再建立

### 5.4 `get_bus_repo`：在「有/沒有 TDX」兩種狀態下都能工作

```python
def get_bus_repo(request: Request) -> BusRepository:
    deps = get_deps(request)
    try:
        client = get_tdx_client(request)
    except HTTPException:
        client = None
    return BusRepository(settings=deps.settings, store=deps.store, client=client)
```

解釋：

- 我們故意在這裡 catch `HTTPException`，讓 repo 可以在「沒有 TDX」時仍可建立  
  - 這樣 dashboard 至少可以顯示 SQLite 裡已有的 cache/資料  
  - 對教學也更友善：你不一定一開始就有憑證

同樣邏輯也用在 metro：

- `get_metro_client` / `get_metro_repo`

### 5.5 `get_store`：最簡單的 DI

```python
def get_store(request: Request) -> SQLiteStore:
    return get_deps(request).store
```

解釋：

- 這就是 FastAPI DI 的一個典型：  
  router 想要 store → `Depends(get_store)` → FastAPI 會幫你把 store 塞進參數

---

## 6) In-process API smoke test：`scripts/smoke_api.py`

這個腳本的目標是：**在不啟動 uvicorn 的情況下**，確認 API 能正常回應（至少不會卡住或爆例外）。

它的做法是：

- `create_app()` 建一個 app instance  
- `httpx.ASGITransport(app=app)` 把 request 直接打到 app 內部  
- 用 `asyncio.wait_for` 設 timeout（避免 hang）

這個 smoke test 目前會做三件事：

1) 打 `GET /settings`（驗證 app.state.deps + router 基本可用）  
2) 打 `GET /ops/status`（驗證 router 註冊 + in-memory state 可用）  
3) 直接對 `SQLiteStore` 做 `SELECT 1`（驗證 DB 檔案可讀、schema 已初始化）

備註：  
在某些環境下，in-process ASGI 測試遇到「檔案 I/O 與 threadpool」可能會不穩定，  
所以腳本刻意**不**去打 `GET /`（FileResponse）或 `GET /cache/status`（較多 DB I/O）。  
真正的 dashboard 與 cache status 仍然建議用 `uvicorn ... --reload` 做手動驗收（見 8.3）。

下一章你會在控制台上做更多操作，但在那之前，先確保最小的 API pipeline 是通的。

---

## 7) 常見錯誤與排查（初學者必看）

### 7.1 `ModuleNotFoundError: No module named 'commute_reliability'`

原因：你還沒安裝套件，或你沒有設定 `PYTHONPATH`。  

解法（二選一）：

1) 安裝 editable package（推薦）

```bash
pip install -e .
```

2) 直接用 `PYTHONPATH=src`（快速但不如安裝穩）

```bash
PYTHONPATH=src python scripts/smoke_api.py
```

### 7.2 `/` 打開顯示「Dashboard not found」

原因：你不是在 repo root 啟動 uvicorn，導致 `Path("web")` 找不到。  

解法：

- 確認你的工作目錄是 repo 根目錄（跟 `pyproject.toml` 同層）  
- 再執行：

```bash
uvicorn commute_reliability.api.main:app --reload
```

### 7.3 你以為 `app.state` 是全域共享，但其實不是

如果你跑：

```bash
uvicorn commute_reliability.api.main:app --workers 4
```

你會得到 4 個 process，每個都有自己的 `app.state`。  
所以：

- memory cache / cached clients 不共享  
- background jobs 也會「每個 worker 都可能有一份」  

MVP 教學階段建議先用單 worker，等你確定需求再改。

---

## 8) 本階段驗收方式（中文說明 + 英文命令）

### 8.1 靜態檢查：Python 能成功編譯

```bash
PYTHONPATH=src python -m compileall -q src
```

預期結果：

- 沒有任何輸出（代表 compile 成功）

### 8.2 In-process smoke test（不開 server）

```bash
PYTHONPATH=src python scripts/smoke_api.py
```

預期結果：

- 退出碼為 0  
- 你會看到類似 `OK: GET /settings -> 200` 與 `OK: SQLiteStore connect + SELECT 1` 的輸出

### 8.3 手動驗收（開 server + 看 UI）

```bash
uvicorn commute_reliability.api.main:app --reload
```

打開：

- Dashboard：`http://127.0.0.1:8000/`  
- OpenAPI：`http://127.0.0.1:8000/docs`

---

## 9) 下一步（你確認後我們才進下一個 Phase）

如果你確認 Phase 2 沒問題，下一個 Phase 我建議從「資料流」方向開始教：

- 以一條最小的 ETA pipeline 為例：  
  `ops polling → SQLite write → analytics query → API return → dashboard render`

這樣你會真正把「全端資料流」連起來，而不是只理解單點的 endpoint。
