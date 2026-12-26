import duckdb
import pandas as pd
import numpy as np

from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "db" / "outlet_assets.duckdb"
EXCEL_PATH = BASE_DIR / "data" / "raw" / "FA 29 06 26 (00A).XLSX"

def parse_currency(series: pd.Series) -> pd.Series:
    return (
        series.astype(str)
        .str.replace(",", "", regex=False)
        .str.strip()
        .replace({"nan": np.nan, "None": np.nan, "": np.nan})
        .astype(float)
    )

def load_excel_to_duckdb(file_path: str = EXCEL_PATH, db_path: str = DB_PATH):
    print(f"Reading {file_path}...")
    # fastexcel / calamine is much faster than openpyxl for large files
    try:
        df = pd.read_excel(file_path, sheet_name="Sheet1", engine="calamine")
    except Exception:
        df = pd.read_excel(file_path, sheet_name="Sheet1")

    # Normalize key identifiers
    df["customer_code"] = df["Customer No."].dropna().astype(int).astype(str).reindex(df.index)
    df["mrn_no"] = df["MRN No."].dropna().astype(int).astype(str).reindex(df.index)
    df["is_410_outlet"] = df["customer_code"].fillna("").str.startswith("410")

    # Parse dates & financials
    df["cap_date"] = pd.to_datetime(df["Capitalized On"], errors="coerce")
    df["deactivation_date"] = pd.to_datetime(df["Date of Deactivation"], errors="coerce")
    for col in ["Gross Block", "Depreciation Reserve", "Net Book Value", "Original Value"]:
        if col in df.columns:
            df[col] = parse_currency(df[col])

    # Compute age & lifecycle rules
    today = pd.Timestamp.today().normalize()
    df["useful_life_yrs"] = pd.to_numeric(df["Useful Life (YRS)"], errors="coerce").fillna(0)
    df["age_years"] = ((today - df["cap_date"]).dt.days / 365.25).round(1)
    df["zero_val_date"] = df.apply(
        lambda r: r["cap_date"] + pd.DateOffset(years=int(r["useful_life_yrs"]))
        if pd.notna(r["cap_date"]) and r["useful_life_yrs"] > 0
        else pd.NaT,
        axis=1,
    )

    def classify_status(row):
        if pd.notna(row["deactivation_date"]):
            return "DEACTIVATED"
        desc = str(row.get("Asset Class Description", "")).lower()
        age = row["age_years"] if pd.notna(row["age_years"]) else 0
        nbv = row["Net Book Value"] if pd.notna(row["Net Book Value"]) else 0
        # 20-year rule for Storage Tanks
        if "tank" in desc and age >= 20:
            return "CRITICAL: REPLACE TANK (20+ YRS)"
        if pd.notna(row["zero_val_date"]) and today >= row["zero_val_date"]:
            return "EXPIRED / ZERO VALUE"
        if nbv <= 1 and row["useful_life_yrs"] > 0:
            return "FULLY DEPRECIATED"
        if pd.notna(row["zero_val_date"]) and (row["zero_val_date"] - today).days <= 730:
            return "DUE SOON (< 2 YRS)"
        return "ACTIVE"

    df["asset_status"] = df.apply(classify_status, axis=1)

    # Save to DuckDB
    con = duckdb.connect(db_path)
    con.execute("DROP TABLE IF EXISTS assets")
    con.execute("CREATE TABLE assets AS SELECT * FROM df")
    con.execute("CREATE INDEX IF NOT EXISTS idx_customer ON assets(customer_code)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_mrn ON assets(mrn_no)")
    con.close()
    print(f"Done! Saved {len(df):,} rows into {db_path}")

if __name__ == "__main__":
    load_excel_to_duckdb()