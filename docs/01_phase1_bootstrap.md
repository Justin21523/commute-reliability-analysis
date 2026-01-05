# Phase 1：Control Center 後端入門（Settings / Ops）

本文件的目標是：用「初學者也能理解」的方式，帶你讀懂並驗收 **Control Center 後端**的兩個核心模組：

- `src/commute_reliability/api/routers/settings.py`：**Runtime settings**（不重啟也能調參數）
- `src/commute_reliability/api/routers/ops.py`：**Ops background jobs**（用 API 啟動快取/輪詢背景工作）

> 注意：  
> - 程式碼與註解是英文（English）是刻意設計，因為它是工程團隊協作的共同語言。  
> - 這份教學文件會用中文把每個概念拆開講清楚，並貼出對應的程式碼區塊。

---

## 1) 本階段目標（你會得到什麼）

完成 Phase 1 後，你應該能：

1. 理解「為什麼要做 Control Center」  
2. 理解 `Settings` 的 deep-merge patch 是什麼、為什麼要 validate  
3. 理解背景 job 在 MVP 先用 thread 的理由與限制  
4. 能夠用 dashboard 或 curl：
   - 查看目前 settings (`GET /settings`)
   - 套用 runtime patch (`POST /settings/apply`)
   - 看 ops 狀態 (`GET /ops/status`)
   - 啟動/停止 cache 與 polling (`POST /ops/...`)

---

## 2) 這個 Phase 改了哪些檔案？為什麼要這樣拆？

### 主要模組（功能本體）

1) `src/commute_reliability/api/routers/settings.py`  
負責：**把 runtime settings 變成一個「安全的」可調面板**  
關鍵需求：
- 允許局部 patch（例如只改某個權重、半徑、時間窗）
- 必須能被 Pydantic validate（避免 typo 或錯型態造成系統進入「半壞狀態」）
- 若設定變了，可能必須重建 HTTP client（避免使用舊 timeout / base_url）

2) `src/commute_reliability/api/routers/ops.py`  
負責：**把「會跑很久」或「要一直跑」的工作，從 HTTP request thread 中移開**  
例如：
- cache 一整個城市的 routes/stops
- cache metro stations
- 多 route ETA polling loop（持續寫入 SQLite）

### 教學文件（讓你能自學）

- `docs/00_overview.md`：總覽與操作入口  
- `docs/01_phase1_bootstrap.md`：本文件（聚焦 settings/ops 的「為什麼」與「怎麼驗收」）

---

## 3) 核心概念講解（中文，含術語中英對照）

### 3.1 什麼是 Runtime Settings？

**Runtime settings** 指的是：
> 程式在跑的時候，臨時更新設定值，立即生效，不用重啟。

用途非常實際：
- 你在調候選路線 radius、權重、時間窗時，如果每次都要重啟，會非常慢
- UI 需要能「像控制台一樣」快速試參數

但是要小心：
- runtime settings **預設不會寫回檔案** → 你重啟就會回到預設設定  
因此我們提供 `persist_path` 讓你選擇性寫回 YAML。

術語對照：
- Settings model：設定的型別模型（Pydantic `Settings`）
- Patch：只提供你想改的部分（partial update）
- Deep merge：遞迴合併 dict（只覆蓋你 patch 的那部分）

---

### 3.2 為什麼要 deep-merge + validate？

這裡要抓住兩個重點：

1) **Patch 只應該改你要改的那一小塊，不應該要求你把整份設定檔重打一次**  
如果沒有 deep-merge，你很可能會遇到這種情況：
- 你只想改 `candidates.bus_direct.origin_radius_meters`
- 但你不得不把整份 `Settings` JSON 全部送一次
- 這會造成很多問題：很難寫、很難 review、也很容易漏掉某些欄位

2) **Validate 是「保險絲」**  
因為 patch 是自由格式的 dict，如果你不 validate，就會發生：
- 你把數字欄位誤填成字串（例如 `"600"` 而不是 `600`）
- 或欄位打錯字（例如 `origin_radius_meter` 少了一個 `s`）
- 系統可能「看似接受」但其實處於不一致狀態 → 這種 bug 最難查

因此流程會是：
1. 把目前 settings dump 成 dict  
2. deep-merge patch  
3. 用 Pydantic 把合併後的 dict validate 成 `Settings`  

這就像你在玩遊戲調參數：你可以快速改，但系統會幫你守住「型別/範圍」的底線。

---

### 3.3 為什麼套用 settings 後，要「重建 HTTP client」？

在這個專案裡，TDX client 通常會持有一些「建立時就固定的狀態」，例如：
- request timeout
- base URL
- retry/backoff
- token / session（底層 HTTP 連線池）

如果你只更新 settings，但 client 不重建，就可能：
- 新 timeout 不會生效  
- token/session 仍維持舊狀態（甚至產生連線資源 leak）

所以我們的策略是：
> settings 更新後，把 cached client 關掉並設成 `None`，下次用到時再重新建立。

這是初學者很容易忽略、但在可維護系統中非常重要的一點。

---

### 3.4 為什麼 Ops job 用「背景 thread」，不用 Celery？

你可以把需求分成兩種：

1) **短時間、單次的作業**：例如 cache 某城市 routes/stops  
2) **長時間、持續的作業**：例如每分鐘輪詢 ETA 寫入 SQLite

在 MVP 階段，我們要優先做到：
- 能跑起來
- 可重現
- 好教、好 debug

所以先用 thread 的原因是：
- 不需要 Redis/RabbitMQ 這些外部服務
- 不需要部署額外 worker
- 初學者只要懂「一個 Python 程式 + 一個資料庫」就能理解整套系統

但 thread 也有缺點（你要記住）：
- thread 跟 web server 同一個 process → 可能互相影響
- process 掛了就全停
- 不是針對大規模 production 設計

這也是為什麼我們在程式裡有寫「Beginner-friendly warnings」：讓你一開始就知道這是 MVP trade-off。

---

### 3.5 Stop flag（threading.Event）是什麼？為什麼不直接殺 thread？

Python 的 thread **不能安全地被外部強制殺掉**。  
正確且可控的方式是「合作式取消（cooperative cancellation）」：

- 主執行緒（API handler）設定一個 stop flag  
- 背景 worker 在 loop 的各個點檢查 stop flag  
- 一旦 stop flag 被設定，就自己乾淨地離開（關閉 client、寫入 finished_at）

這樣做的好處是：
- 不會中途把資料寫一半
- 不會留下沒關的 socket / file descriptor

---

## 4) 程式碼導讀：`settings.py`

### 4.1 Router 與 deep-merge

下面是 `settings.py` 的核心結構：先定義 router，再提供 deep-merge，最後提供 `/settings` 與 `/settings/apply`。

```python
from __future__ import annotations

"""
Settings router (Control Center).

Why this exists:
- A beginner-friendly dashboard often needs to tune config values quickly.
- Restarting a backend on every tweak is slow and error-prone during exploration.
- This router provides a *validated* way to patch Settings at runtime, while still
  keeping "source of truth" in YAML when the user chooses to persist.

Important pitfalls to understand (even for beginners):
- Runtime settings do not survive process restart unless you persist them to a file.
- Changing settings may require rebuilding HTTP clients (e.g., timeouts, base URLs),
  otherwise the app might keep using stale configuration.
"""

# Import the logging module so we can emit operational logs for debugging in production-like runs.
import logging
# Import Path to safely create directories and write YAML when the user chooses to persist settings.
from pathlib import Path
# Import Any because settings patches are JSON/YAML-like dictionaries with mixed value types.
from typing import Any

# Import YAML support to persist merged settings to disk in a human-editable format.
import yaml
# Import FastAPI primitives for defining endpoints and returning structured HTTP errors.
from fastapi import APIRouter, HTTPException, Request
# Import Pydantic models to validate request bodies and to validate the merged Settings.
from pydantic import BaseModel, Field

# Import dependency container to replace runtime settings without restarting the process.
from commute_reliability.api.deps import AppDeps, get_deps
# Import the strongly-typed Settings model so patches are validated (not "best-effort").
from commute_reliability.config import Settings
# Import logging configuration helper so log level/format can update when settings change.
from commute_reliability.logging_setup import configure_logging

# Create a router with a stable prefix so the dashboard can call it without guessing URLs.
router = APIRouter(prefix="/settings", tags=["settings"])

# Create a module-level logger (standard practice) so we can log exceptions with context.
logger = logging.getLogger(__name__)


def _deep_merge(base: Any, patch: Any) -> Any:
    # If both values are dict-like, we recursively merge keys so the user can patch just a subset.
    if isinstance(base, dict) and isinstance(patch, dict):
        # Copy the base dict so we never mutate the existing Settings dump (avoid spooky side effects).
        out = dict(base)
        # Apply every key in the patch onto the copied base dict.
        for k, v in patch.items():
            # If the key already exists, we merge nested dictionaries recursively.
            if k in out:
                out[k] = _deep_merge(out[k], v)
            # If the key does not exist, we simply add it (Pydantic will validate later).
            else:
                out[k] = v
        # Return the fully merged dictionary that we will validate into a Settings object.
        return out
    # If patch is not a dict (or base is not a dict), patch replaces base (standard patch semantics).
    return patch
```

逐段解釋（初學者版）：

1) **為什麼要 router？**  
FastAPI 用 router 把一組相關 endpoint 放一起，避免 `main.py` 變成一個超巨大檔案。

2) **為什麼要 `_deep_merge`？**  
因為 patch 是 partial，你要的是「只改某一塊」而不是「重打整份設定」。

3) **這樣 merge 有什麼行為？**  
- base 是 dict、patch 也是 dict → 遞迴合併
- 只要其中一個不是 dict → patch 直接覆蓋 base

4) **可能的坑**  
如果你允許 patch 改動「任何路徑」，就可能被寫入奇怪值。  
所以下一段一定要做 validate（Pydantic）。

---

### 4.2 `ApplySettingsRequest`：為什麼要用 Pydantic model 包 request body？

```python

class ApplySettingsRequest(BaseModel):
    # The patch is a partial JSON object; we deep-merge it into the current Settings dump.
    patch: dict[str, Any] = Field(
        default_factory=dict,
        description="Partial Settings patch to apply (deep-merged into current settings).",
    )
    # Persist path is optional because runtime tuning is useful even if you do not want to save yet.
    persist_path: str | None = Field(
        default=None,
        description="Optional: write the full merged config to this YAML path for reuse on restart.",
    )
```

你可以把它當成「API 的輸入規格書」：
- `patch`：你要改的那一小段
- `persist_path`：要不要把合併後結果寫回 YAML

好處：
- UI 送錯格式（例如把 list 送成 string）會直接被擋掉
- OpenAPI `/docs` 會自動產生說明（對新手很友善）

---

### 4.3 `POST /settings/apply`：核心流程

```python
@router.get("")
def get_settings(request: Request):
    # Read the current dependency container from the app state (our single source of truth at runtime).
    deps = get_deps(request)
    # Return a JSON-serializable dict so the dashboard can populate its settings panel.
    return deps.settings.model_dump()


@router.post("/apply")
def apply_settings(request: Request, body: ApplySettingsRequest):
    # Load current settings (typed) from the app dependency container.
    deps = get_deps(request)
    # Convert Settings -> dict so we can apply a deep patch in plain Python.
    current = deps.settings.model_dump()
    # Apply the patch; this creates a merged dict with the user's changes applied.
    merged = _deep_merge(current, body.patch or {})

    try:
        # Validate the merged dict into a Settings model (this catches typos and invalid types early).
        new_settings = Settings.model_validate(merged)
    except Exception as e:  # noqa: BLE001 - return validation errors as HTTP 400 for the dashboard
        # Surface a friendly validation message so users can fix the patch quickly.
        raise HTTPException(status_code=400, detail=f"Invalid settings patch: {e}") from e

    # If the user provided a persist path, write the merged config to YAML for reuse after restart.
    if body.persist_path:
        # Turn the string into a Path object so we can create directories safely.
        path = Path(body.persist_path)
        try:
            # Ensure parent folders exist; otherwise the write will fail.
            path.parent.mkdir(parents=True, exist_ok=True)
            # Write YAML using UTF-8 so Chinese route/stop names remain readable.
            with path.open("w", encoding="utf-8") as f:
                # Keep keys in a stable order and allow Unicode for a nicer diff/reading experience.
                yaml.safe_dump(merged, f, allow_unicode=True, sort_keys=False)
        except OSError as e:
            # Return server error because this is an I/O failure, not a user validation problem.
            raise HTTPException(status_code=500, detail=str(e)) from e

    # Swap deps atomically so future requests see the updated settings without restarting the app.
    request.app.state.deps = AppDeps(settings=new_settings, store=deps.store)  # type: ignore[attr-defined]

    # Reset HTTP clients so they pick up updated settings (timeouts, base URL, credentials behavior, etc.).
    bus_client = getattr(request.app.state, "tdx_client", None)
    # We only close/reset if the app had already created the client.
    if bus_client is not None:
        try:
            # Closing releases underlying HTTP connections (avoids leaks and stale config usage).
            bus_client.close()
        except Exception:  # pragma: no cover
            # If close fails, we still proceed; the next request will recreate a fresh client.
            logger.exception("Failed to close TDX client")
        # Force recreation on next use by clearing the cached client reference.
        request.app.state.tdx_client = None

    # Do the same client reset for the metro client (separate base URL + auth scope).
    metro_client = getattr(request.app.state, "tdx_metro_client", None)
    if metro_client is not None:
        try:
            # Closing is important to avoid holding open sockets when settings change frequently.
            metro_client.close()
        except Exception:  # pragma: no cover
            # Log and continue; this is best-effort cleanup.
            logger.exception("Failed to close TDX metro client")
        # Clearing the reference ensures a clean client is built on next request.
        request.app.state.tdx_metro_client = None

    # Reconfigure logging so log level/format/file path changes take effect immediately.
    configure_logging(new_settings)

    # Return a small response for UI confirmation and a "how to persist across restarts" hint.
    return {
        "applied": True,
        "persist_path": str(Path(body.persist_path)) if body.persist_path else None,
        "note": (
            f"To reuse on restart, set COMMUTE_REL_CONFIG={body.persist_path}"
            if body.persist_path
            else None
        ),
    }
```

逐段解釋（你要能背起來的流程）：

1) **取得目前 settings**：`deps.settings.model_dump()`  
把目前的 `Settings`（Pydantic model）轉成一般 dict，才方便做 deep-merge。

2) **合併 patch**：`merged = _deep_merge(...)`  
得到「套用 patch 之後」的設定 dict。

3) **Validate**：`Settings.model_validate(merged)`  
這一步最關鍵，確保合併後仍然符合 `Settings` 的 schema。

4) **選擇性 persist**  
如果使用者提供 `persist_path`，就把整份 merged settings 寫成 YAML。  
特別注意：
- `allow_unicode=True` 讓中文站名不會變成 escape 亂碼
- `sort_keys=False` 讓 YAML key 盡量保持原來順序（比較好讀）

5) **Swap runtime deps（更新 app.state）**  
`request.app.state.deps = AppDeps(settings=new_settings, store=deps.store)`  
這是「讓新設定真的生效」的關鍵：之後所有 request 都會拿到新 settings。

6) **Reset clients**  
避免舊 client 繼續用舊設定（timeout / base_url / token）。

7) **Return note**  
把「如何讓重啟後也使用同一份設定」的提示回傳給 UI。

---

## 5) 程式碼導讀：`ops.py`

### 5.1 為什麼 `_Job` 要有 `public_dict()`？

因為你不能直接把 `threading.Thread` 或 `threading.Event` JSON 化：  
- FastAPI 回傳 JSON 時會失敗（不是基本型別）

所以做法是：  
- `_Job` 裡保留 thread/event 供內部使用  
- 回傳給 UI 的時候用 `public_dict()` 把它轉成純 JSON 可序列化內容

對應程式碼（節錄）：

```python
@dataclass
class _Job:
    # A stable job ID helps the UI show "this is the same job" and helps logs correlate events.
    id: str
    # A short label for the job type; the UI can show different kinds without parsing logic.
    kind: str
    # A small state machine for UI; keep values simple so beginners can reason about them.
    status: str = "idle"  # idle|running|done|stopped|error
    # Track start/end time so users can tell if a job is stuck or just slow.
    started_at: str | None = None
    finished_at: str | None = None
    # progress is a JSON-like bag for counters and last-seen identifiers.
    progress: dict[str, Any] = field(default_factory=dict)
    # Store a short error message (best-effort) for UI display when status == "error".
    error: str | None = None
    # stop is a cooperative cancellation flag; workers check it and exit cleanly when set.
    stop: threading.Event = field(default_factory=threading.Event, repr=False)
    # thread is stored only for observability; it is not JSON-serializable.
    thread: threading.Thread | None = field(default=None, repr=False)

    def public_dict(self) -> dict[str, Any]:
        # Convert internal job state into JSON-serializable primitives (no Thread/Event objects).
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": self.progress,
            "error": self.error,
            # Expose stop state so the UI can show "stopping..." while the worker is exiting.
            "stop_requested": bool(self.stop.is_set()),
            # Expose liveness to help diagnose "job says running but thread died" situations.
            "thread_alive": bool(self.thread and self.thread.is_alive()),
        }
```

你要注意 `stop_requested` / `thread_alive` 這兩個欄位：
- `stop_requested`：代表 UI 已經按了 stop，但 worker 可能還在收尾
- `thread_alive`：幫你判斷「UI 顯示 running，但 thread 是否真的還活著」

---

### 5.2 `start_poll_eta_multi`：輪詢 loop 的標準寫法

這段是 Control Center 的核心：它會以固定週期，輪詢多條 route 的 ETA，並寫入 SQLite。

```python
    def start_poll_eta_multi(
        self,
        *,
        settings,
        store,
        city: str,
        route_ids: list[str],
        cycle_interval_seconds: int,
        between_routes_seconds: int,
    ) -> _Job:
        # Deduplicate and sort routes so polling order is deterministic (helps debugging).
        route_ids = sorted({r for r in route_ids if r})
        if not route_ids:
            # Guard against empty inputs; the router also validates, but defense-in-depth is good.
            raise ValueError("No routes provided.")

        with self._lock:
            # Only allow one polling job because it already runs continuously.
            if self._poll_eta_job and self._poll_eta_job.status == "running":
                return self._poll_eta_job
            # Create a job record with initial progress counters.
            job = _Job(id=str(uuid.uuid4()), kind="poll_eta_multi", status="running", started_at=_utc_now_iso())
            job.progress.update(
                {
                    "city": city,
                    "routes": route_ids,
                    "route_count": len(route_ids),
                    "cycle_interval_seconds": int(cycle_interval_seconds),
                    "between_routes_seconds": int(between_routes_seconds),
                    "inserted_total": 0,
                    "cycles": 0,
                }
            )
            self._poll_eta_job = job

        def _run() -> None:
            # Worker: repeatedly collect ETA snapshots for multiple routes and store into SQLite.
            try:
                # Reuse one client across routes; connection pooling reduces overhead.
                client = TdxBusClient(settings)
                try:
                    # Keep polling until cancelled.
                    while not job.stop.is_set():
                        # Track cycle start to maintain a stable polling interval.
                        cycle_start = datetime.now(timezone.utc)
                        inserted_cycle = 0
                        # Collect a snapshot per route (one call per route per cycle).
                        for route_uid in route_ids:
                            if job.stop.is_set():
                                break
                            # collect_eta_snapshot stores observations and prunes old rows (retention).
                            inserted = collect_eta_snapshot(
                                settings=settings,
                                store=store,
                                client=client,
                                route_uid=route_uid,
                                city=city,
                            )
                            inserted_cycle += inserted
                            # Update cumulative counters so the UI can show growth over time.
                            job.progress.update(
                                {
                                    "last_route_uid": route_uid,
                                    "inserted_total": int(job.progress.get("inserted_total") or 0) + int(inserted),
                                }
                            )
                            # Sleep between routes to reduce upstream pressure.
                            if between_routes_seconds:
                                time.sleep(max(0.0, float(between_routes_seconds)))

                        # Record per-cycle summary (handy when diagnosing why data is sparse).
                        job.progress.update(
                            {
                                "cycles": int(job.progress.get("cycles") or 0) + 1,
                                "last_cycle_inserted": inserted_cycle,
                                "last_cycle_at": _utc_now_iso(),
                            }
                        )

                        if job.stop.is_set():
                            break

                        # Sleep to maintain cycle interval (subtract the time spent inside this cycle).
                        elapsed = (datetime.now(timezone.utc) - cycle_start).total_seconds()
                        sleep_s = max(0.0, float(cycle_interval_seconds) - elapsed)
                        if sleep_s:
                            time.sleep(sleep_s)

                finally:
                    # Always close client to release sockets (avoids leaks on exceptions or stop).
                    client.close()

                # Mark job as stopped when cancelled; otherwise it is done (rare for polling jobs).
                job.status = "stopped" if job.stop.is_set() else "done"
                job.finished_at = _utc_now_iso()
            except Exception as e:  # pragma: no cover
                # Capture error state for UI and log stack trace for debugging.
                job.status = "error"
                job.error = str(e)
                job.finished_at = _utc_now_iso()
                logger.exception("poll_eta_multi failed")

        # Run polling in a daemon thread to avoid blocking web server request handling.
        t = threading.Thread(target=_run, name="poll_eta_multi", daemon=True)
        job.thread = t
        t.start()
        return job
```

初學者要理解的 5 個重點：

1) **Deduplicate + sort**  
`sorted({r for r in route_ids if r})` 是為了：
- 去重（避免同一條 route 被打兩次）
- 讓順序固定（方便 debug）

2) **Single-flight**  
`if self._poll_eta_job and ...: return ...`  
避免你不小心點兩次「Start」就跑兩個 loop。

3) **Stop flag**  
`while not job.stop.is_set():` + `if job.stop.is_set(): break`  
這就是 cooperative cancellation。

4) **固定週期的技巧**  
cycle 的 sleep 是用：`cycle_interval - elapsed`  
這樣可以盡量維持「每 cycle 約固定秒數」，而不是每圈都再加一段固定 sleep。

5) **finally close**  
無論正常結束或例外，都要 `client.close()`，避免資源 leak。

---

## 6) 常見錯誤與排查（非常實用）

### 6.1 `Missing TDX credentials` / 503

症狀：
- 你按了 cache 或 polling，job 立刻 error
- API 回傳 503

原因：
- `.env` 沒有設定 `TDX_CLIENT_ID` / `TDX_CLIENT_SECRET`

處理：
- 確認 `.env` 內容
- 重啟 `uvicorn`（確保 `dotenv` 重新載入）

### 6.2 `No routes provided` / 400

症狀：
- 呼叫 `POST /ops/poll_eta_multi/start` 回傳 400

原因：
- 你沒有輸入 `route_ids`，也沒有勾 `from_commute_plans`

處理：
- 在 dashboard 的 Poll routes 輸入 RouteUID
- 或先存一些 commute plans 再勾 `from_commute_plans`

### 6.3 Stop 不是立刻停

原因：
- worker 可能正在 sleep（between routes / cycle sleep）
- 或正在等待 upstream API 回應

這是 thread 的正常行為。你可以在 `ops.status` 看到：
- `stop_requested: true`
- `thread_alive: true`（直到 worker 收尾完成）

---

## 7) 本階段驗收方式（中文 + 英文命令）

### 7.1 自動化檢查（建議先跑）

```bash
PYTHONPATH=src python -m compileall -q src
```

預期結果：
- 沒有輸出（代表 compile 成功）

快速 API smoke test（不需要 TDX 憑證也能測）：

```bash
PYTHONPATH=src python - <<'PY'
import asyncio

import httpx

from commute_reliability.api.main import create_app

app = create_app()


async def main() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res1 = await asyncio.wait_for(client.get("/settings"), timeout=5.0)
        res2 = await asyncio.wait_for(client.get("/ops/status"), timeout=5.0)
        print("GET /settings ->", res1.status_code)
        print("GET /ops/status ->", res2.status_code)


asyncio.run(main())
PY
```

預期結果：
- 都回 `200`

### 7.2 手動驗收（從 dashboard）

1) 啟動：

```bash
uvicorn commute_reliability.api.main:app --reload
```

2) 打開 `http://127.0.0.1:8000/`

3) 在 Control Center：
- 點「Refresh status」應該會看到 `/cache/status` 與 `/ops/status` 的資訊
- 點「Load current」應該能讀到 `/settings`

4) 有 TDX 憑證時，你可以再驗收：
- Cache bus city（應該開始增加 bus_route_stops rows）
- Start ETA polling（應該在 SQLite 看到 bus_eta_observations 增長）
