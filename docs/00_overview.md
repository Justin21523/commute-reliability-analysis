# CommuteReliability 教學總覽（給初學者）

> 注意：  
> - **程式碼與程式內註解：一律英文（English）**  
> - **教學文件（本資料夾 `docs/`）：一律中文（繁體中文優先）**  
> - 你可以只看教學文件也能一路照著操作把系統跑起來，但我仍建議你同步打開程式碼對照。

---

## 1) 這個專案在做什麼？

CommuteReliability 是一個「多運具通勤可靠度」分析工具，核心目標不是找最短路徑，而是找**最穩定、最不容易遲到**的通勤方案。  

目前專案採用 **Baseline（可解釋的統計/規則）優先** 的路線：  
- 先做清楚、可追溯、可解釋的統計/規則模型  
- 等到資料管線、指標與產品體驗成熟後，再考慮 ML

---

## 2) 你會在這個 Repo 看到哪些東西？

### A. 後端（FastAPI）

提供 API 給前端 dashboard 使用，包含：
- 公車路線、站牌（TDX）
- ETA 觀測值寫入 SQLite
- ETA 準確度指標（bias / MAE / RMSE / percentiles）
- 轉乘風險分數（baseline：由歷史誤差分佈推 miss probability）
- 通勤方案（多段 legs）產生與評分
- **Control Center（控制台）**：從 UI 操作 cache / polling / runtime settings

### B. 資料層（SQLite）

本 MVP 用 SQLite 做「可落地、可重現」的資料儲存，包含：
- `bus_routes` / `bus_route_stops`：參考資料 cache（可設 TTL）
- `bus_eta_observations`：ETA 快照觀測（用於後續分析）
- `metro_stations`：捷運站資訊 cache（用於 bus→metro 候選路線）

### C. 前端（純靜態 dashboard）

目前 `web/` 是不需要 build 的純靜態頁面（HTML/CSS/JS），由 FastAPI 直接 serve：
- 選路線/站牌 → 看 ETA 指標與時間序列  
- 產生候選通勤方案（origin/dest 좌標）→ 評分 → 存成 plans  
- **Control Center**：狀態/操作/設定/快捷鍵/command palette

---

## 3) 架構分層（非常重要）

我們把專案拆成清楚的層級，避免日後變成「一堆腳本打架」：

1. `ingestion/`：抓資料（TDX client、polling、cache）
2. `preprocessing/`：清理/事件推論（例如從 ETA 快照推「到站事件」）
3. `analytics/`：指標與評分（baseline 統計/規則）
4. `api/`：對外介面（FastAPI routers）
5. `web/`：產品介面（dashboard）

這樣拆的好處是：
- 你要換資料來源或快取方式，不會牽動 analytics 公式
- 你要換 UI，不會逼你重寫 ingestion
- 你能用同一套 analytics 同時支持 CLI / API / Web

---

## 4) 快速開始（一步一步照做）

### Step 1：建立 Python 虛擬環境並安裝

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Step 2：準備 TDX 憑證

```bash
cp .env.example .env
```

編輯 `.env`，填入：
- `TDX_CLIENT_ID`
- `TDX_CLIENT_SECRET`

### Step 3：啟動後端 + dashboard

```bash
uvicorn commute_reliability.api.main:app --reload
```

打開：
- Dashboard：`http://127.0.0.1:8000/`
- OpenAPI：`http://127.0.0.1:8000/docs`

---

## 5) 文件閱讀順序（建議）

- `docs/00_overview.md`：先看這份，理解整體架構與運作方式  
- `docs/01_phase1_bootstrap.md`：從 Control Center 後端開始，理解「設定」與「背景工作」怎麼做  
- `docs/02_phase2_api_bootstrap.md`：理解 FastAPI app 怎麼被組裝（app factory）與依賴怎麼注入（`app.state` / `deps.py`）  
- `docs/03_phase3_ingestion_bus_repository.md`：理解 ingestion cache-first 設計（BusRepository、TTL、offline fallback）  
- 後續每一份 `docs/0X_phaseY_*.md` 都會對應一個模組/階段，逐步把系統建完整

---

## 6) 常見問題（先幫你踩雷）

1) **沒有 TDX 憑證會怎樣？**  
你仍可打開 dashboard，但任何需要 TDX 的操作（cache / polling / 讀 routes）會失敗或只能用 SQLite 現有資料。

2) **為什麼不用 ML？**  
因為在資料品質與指標定義還沒穩定前，上 ML 只會把問題「藏起來」，反而更難 debug、更難解釋。

3) **為什麼不用 Celery/Queue？**  
MVP 先用 thread 做背景工作最省事、也最好教。等需求更明確、運行更重，再逐步升級。
