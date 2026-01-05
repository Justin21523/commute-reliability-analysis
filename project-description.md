# CommuteReliability: Multi-Modal On-Time & Transfer Risk Analytics

## 1. Project Overview

CommuteReliability evaluates the stability of daily travel routes by combining multi-modal public transport data:
- Bus real-time status and arrival predictions
- Rail/metro schedule and service disruptions (when available)
- Optional road traffic proxies for bus reliability context

The system provides:
- ETA accuracy evaluation for bus routes/stops
- Transfer risk scoring (probability of missing a connection)
- Route stability ranking (not just fastest route, but most reliable)
- A web app that explains "why this route is reliable"

---

## 2. Core Use Cases

1. "Which commute route is most reliable at 08:00 on weekdays?"
2. "How often does bus ETA over/under-estimate during peak hours?"
3. "What is the transfer-miss risk from bus → metro at a given time?"
4. "Which stops/routes consistently have unstable service?"

---

## 3. Data Sources

### 3.1 TDX Public Transport Data (Primary)
- Bus routes, stops, shapes (metadata)
- Real-time bus vehicle positions (if available)
- Estimated arrival times at stops (ETA)
- Service alerts/disruptions (where supported)
- Rail/metro schedule metadata (optional integration)

### 3.2 Supporting Data (Optional)
- Road traffic observations (for bus delays correlation)
- Weather data (rain impacts)

---

## 4. Analytics

### 4.1 ETA Accuracy Evaluation
- Compare ETA predictions against observed arrival events (proxy approach if ground truth is limited)
- Evaluate bias and error by:
  - route, stop, time-of-day, weekday/weekend

### 4.2 Transfer Risk
- Model transfer buffer time distribution
- Compute probability of missing a connection given:
  - bus ETA uncertainty
  - service headway/schedule windows

### 4.3 Reliability Ranking
- Rank routes by stability:
  - typical travel time
  - variance
  - transfer risk score
  - disruption frequency

---

## 5. Web App Features

- Route selection (origin/destination or pre-defined commute corridors)
- Reliability view:
  - Stability score
  - Transfer risk
  - Expected travel time range
- Explanation module:
  - "This route is stable because..."
  - "Risk increases during peak hours because..."

---

## 6. Architecture

commute-reliability/
├─ data/
├─ src/
│ ├─ ingestion/
│ │ ├─ tdx_bus_client.py
│ │ └─ tdx_rail_client.py
│ ├─ preprocessing/
│ │ ├─ gtfs_like_models.py
│ │ └─ unify.py
│ ├─ analytics/
│ │ ├─ eta_accuracy.py
│ │ ├─ transfer_risk.py
│ │ └─ ranking.py
│ ├─ api/
│ └─ utils/
├─ web/
├─ configs/
└─ PROJECT_DESCRIPTION.md


---

## 7. Deliverables

- Bus ETA evaluation report + dashboards
- Transfer risk module and route scoring
- A minimal web UI that ranks routes by reliability

---

## 8. Roadmap

Phase 1:
- Ingest bus routes/stops + ETA
- Build ETA error proxies + baseline stats
- Expose API + basic dashboard

Phase 2:
- Add transfer risk modeling
- Add route ranking and explanation

Phase 3:
- Add disruption signals + advanced modeling
- User personalization (walking tolerance, transfer tolerance)
