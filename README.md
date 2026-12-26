# Offline Petrol Pump Asset Monitor

An offline-first **Python + DuckDB + Streamlit** desktop dashboard for tracking fixed assets across 300+ retail petrol pump outlets (`410`-series Customer Codes and MRN numbers). Built to ingest large SAP/Excel or CSV asset registers (from 5 MB up to 2 GB+) locally without cloud dependencies or browser memory limits.

## Key Features

- **Offline-First & Zero File Locks:** Uses DuckDB with atomic temp-file writes and a read-only snapshot (`_read_snapshot.duckdb`), allowing data re-ingestion while the dashboard stays open on Windows.
- **Fleet Overview (`410`-Series Outlets):** Ranks outlets by critical 20+ year underground storage tanks and expired/zero-value items, with total fleet Net Book Value (₹) and a Top-10 risk chart.
- **Dual-Key Outlet Lookup:** Search instantly by **Customer No. (`410` series)** or **MRN No.**
- **Pre-Installation Conflict Check:** Select an asset class (e.g., *Storage Tanks & inst*) to flag existing 20+ year or fully depreciated units that should be removed/replaced before installing a new unit.
- **Lifecycle Status Classification:** Automatically separates `NON-DEPRECIABLE / LAND`, `CRITICAL: REPLACE TANK (20+ YRS)`, `EXPIRED / ZERO VALUE`, `FULLY DEPRECIATED`, `DUE SOON (< 2 YRS)`, `DEACTIVATED`, and `ACTIVE`.
- **Flexible Data Ingestion:** Supports `.xlsx`, `.xls`, and `.csv` uploads in the sidebar, plus a direct **local file path** ingester for 200 MB–2 GB+ files.
- **Field-Ready Exports:** One-click CSV downloads for both the **Filtered Asset Register** and the **Action / Replacement Checklist**.

## Screenshots

### Fleet Overview (311 Active `410` Outlets)
![Fleet Overview](docs/screenshots/fleet-overview.png)

### Single Outlet Lookup & Pre-Installation Check
![Outlet Lookup](docs/screenshots/outlet-lookup.png)

### Outlet Asset Register & Replacement Checklist Export
![Asset Register](docs/screenshots/asset-register.png)

## Tech Stack

- **Data Engine:** [DuckDB](https://duckdb.org/) (indexed columnar local database)
- **ETL & Parsing:** Python 3.13, `pandas`, `python-calamine` / `fastexcel` / `openpyxl`
- **Frontend UI:** [Streamlit](https://streamlit.io/)

## Project Structure

```text
outlet-asset-monitor/
├── .gitignore
├── README.md
├── requirements.txt
├── docs/
│   └── screenshots/
├── data/
│   ├── raw/              # Local Excel/CSV files (gitignored)
│   └── db/               # Generated DuckDB files & snapshots (gitignored)
├── src/
│   ├── ingest.py         # Atomic CSV/Excel ingestion & lifecycle rules
│   └── app.py            # Offline Streamlit dashboard
└── scripts/
    └── run_offline.bat   # One-click Windows launcher

Quick Start (Windows)
Option A: One-Click Launch
Place your fixed assets workbook (.xlsx or .csv) inside data\raw\.

Double-click scripts\run_offline.bat — it activates .venv, builds the DuckDB database if missing, and opens the dashboard locally at http://localhost:8501.

Option B: Manual Setup
PowerShell
git clone [https://github.com/22f3001316/outlet-asset-monitor.git](https://github.com/22f3001316/outlet-asset-monitor.git)
cd outlet-asset-monitor

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt python-calamine

# Place your Excel/CSV inside data\raw\ then run:
python .\src\ingest.py
python -m streamlit run .\src\app.py
Handling Large Files (200 MB – 2 GB+)
Browser uploads are capped for stability. For very large files:

Save the .xlsx or .csv directly to disk (e.g., data\raw\).

Paste the full file path into Or local file path (for 200MB–2GB+ files) in the sidebar and click Ingest Local Path.


---

### 3. `scripts\run_offline.bat` (With Launch Checks)
Replace `scripts\run_offline.bat` with this version so it validates `.venv`, creates folders if missing, runs ingestion on first launch, and pauses with a clear message if anything fails:

```bat
@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found at .venv\Scripts\python.exe
    echo Run: py -3.13 -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt python-calamine
    pause
    exit /b 1
)

if not exist "data\raw" mkdir "data\raw"
if not exist "data\db" mkdir "data\db"

if not exist "data\db\outlet_assets.duckdb" (
    echo [INFO] No DuckDB database found. Running initial ingestion...
    ".venv\Scripts\python.exe" "src\ingest.py"
    if errorlevel 1 (
        echo [ERROR] Ingestion failed. Ensure your .xlsx or .csv file is inside data\raw\
        pause
        exit /b 1
    )
)

echo [INFO] Starting Offline Petrol Pump Asset Monitor...
".venv\Scripts\python.exe" -m streamlit run "src\app.py"
pause