@echo off
cd /d "%~dp0.."
call .venv\Scripts\activate.bat
if not exist "data\db\outlet_assets.duckdb" (
    python src\ingest.py
)
streamlit run src\app.py