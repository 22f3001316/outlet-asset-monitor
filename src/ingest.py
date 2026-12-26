from pathlib import Path
import shutil
import duckdb
import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
DB_DIR = BASE_DIR / "data" / "db"
DB_PATH = DB_DIR / "outlet_assets.duckdb"
TEMP_DB_PATH = DB_DIR / "outlet_assets_tmp.duckdb"
EXCEL_PATH = BASE_DIR / "data" / "raw" / "FA 29 06 26 (00A).XLSX"


def parse_currency(series: pd.Series) -> pd.Series:
    return pd.to_numeric(
        series.astype(str)
        .str.replace(",", "", regex=False)
        .str.strip()
        .replace({"nan": np.nan, "None": np.nan, "": np.nan}),
        errors="coerce",
    )


def read_source_file(file_path: Path) -> pd.DataFrame:
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(file_path, low_memory=False)

    engines = ["calamine", "openpyxl"] if suffix != ".xls" else ["calamine", "xlrd", "openpyxl"]
    last_err = None
    for engine in engines:
        try:
            return pd.read_excel(file_path, engine=engine)
        except Exception as exc:
            last_err = exc

    raise RuntimeError(
        f"Unable to read Excel file '{file_path.name}' with engines {engines}. "
        f"Last error: {last_err}"
    )


def load_excel_to_duckdb(file_path: str | Path = EXCEL_PATH, db_path: str | Path = DB_PATH) -> int:
    file_path = Path(file_path)
    db_path = Path(db_path)
    if not file_path.exists():
        raise FileNotFoundError(f"Source file not found: {file_path}")
    db_path.parent.mkdir(parents=True, exist_ok=True)

    df = read_source_file(file_path)

    # Normalize key identifiers
    df["customer_code"] = (
        pd.to_numeric(df["Customer No."], errors="coerce")
        .dropna()
        .astype("Int64")
        .astype(str)
        .reindex(df.index)
    )
    df["mrn_no"] = (
        pd.to_numeric(df["MRN No."], errors="coerce")
        .dropna()
        .astype("Int64")
        .astype(str)
        .reindex(df.index)
    )
    df["is_410_outlet"] = df["customer_code"].fillna("").str.startswith("410")

    # Parse dates & financials
    df["cap_date"] = pd.to_datetime(df["Capitalized On"], errors="coerce")
    df["deactivation_date"] = pd.to_datetime(df["Date of Deactivation"], errors="coerce")
    for col in ["Gross Block", "Depreciation Reserve", "Net Book Value", "Original Value"]:
        if col in df.columns:
            df[col] = parse_currency(df[col])

    # Compute age & zero-valuation date
    today = pd.Timestamp.today().normalize()
    df["useful_life_yrs"] = pd.to_numeric(df["Useful Life (YRS)"], errors="coerce").fillna(0)
    df["age_years"] = ((today - df["cap_date"]).dt.days / 365.25).round(1)

    def calc_zero_val(row):
        if pd.notna(row["cap_date"]) and row["useful_life_yrs"] > 0:
            return row["cap_date"] + pd.DateOffset(years=int(row["useful_life_yrs"]))
        return pd.NaT

    df["zero_val_date"] = df.apply(calc_zero_val, axis=1)

    def classify_status(row):
        if pd.notna(row["deactivation_date"]):
            return "DEACTIVATED"
        fa_class = str(row.get("FA CLASS", "")).strip().upper()
        desc = str(row.get("Asset Class Description", "")).lower()
        if fa_class == "LAND" or "land" in desc or row["useful_life_yrs"] <= 0:
            return "NON-DEPRECIABLE / LAND"
        age = row["age_years"] if pd.notna(row["age_years"]) else 0
        nbv = row["Net Book Value"] if pd.notna(row["Net Book Value"]) else 0
        if "tank" in desc and age >= 20:
            return "CRITICAL: REPLACE TANK (20+ YRS)"
        if pd.notna(row["zero_val_date"]) and today >= row["zero_val_date"]:
            return "EXPIRED / ZERO VALUE"
        if nbv <= 1:
            return "FULLY DEPRECIATED"
        if pd.notna(row["zero_val_date"]) and (row["zero_val_date"] - today).days <= 730:
            return "DUE SOON (< 2 YRS)"
        return "ACTIVE"

    df["asset_status"] = df.apply(classify_status, axis=1)

    # Write to a temporary DuckDB file first (atomic swap prevents corruption)
    if TEMP_DB_PATH.exists():
        TEMP_DB_PATH.unlink()

    con = duckdb.connect(str(TEMP_DB_PATH))
    con.execute("DROP TABLE IF EXISTS assets")
    con.execute("CREATE TABLE assets AS SELECT * FROM df")
    con.execute("CREATE INDEX IF NOT EXISTS idx_customer ON assets(customer_code)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_mrn ON assets(mrn_no)")
    con.close()

    # Replace target DB atomically
    shutil.move(str(TEMP_DB_PATH), str(db_path))
    print(f"Successfully ingested {len(df):,} rows into {db_path}")
    return len(df)


if __name__ == "__main__":
    load_excel_to_duckdb()