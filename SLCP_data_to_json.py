import camelot
import pandas as pd
import json
import re


PDF_PATH = "docs\\CHANGZHOU YUYUANG TEXTILE LTD._SLCP audit report 11.04.24.pdf"
OUTPUT_JSON = "verification_summary_pages_1_16.json"

TARGET_COLUMNS = [
    "Section",
    "SubSection",
    "Category",
    "Number",
    "Question",
    "Facility Response",
    "Verification Selection",
    "Verification Data",
    "Final Verified Response",
    "Non Compliance",
    "Legal Reference",
]


def clean_text(value):
    """
    Clean broken PDF text:
    - remove control characters
    - collapse whitespace
    - repair common broken words
    """
    if pd.isna(value):
        return ""

    text = str(value)

    # Remove odd PDF control chars, including the replacement-looking separator
    text = text.replace("\uFFFE", " ")
    text = text.replace("\uFFFD", " ")
    text = text.replace("\x0c", " ")

    # Normalize line breaks and whitespace
    text = re.sub(r"\s+", " ", text).strip()

    # Fix common broken labels from this PDF
    replacements = {
        "Sub Section": "SubSection",
        "Sub- Section": "SubSection",
        "Sub￾Section": "SubSection",
        "Non Comp liance": "Non Compliance",
        "Non-Comp liance": "Non Compliance",
        "Non￾Comp liance": "Non Compliance",
        "FACILIT Y PROFI LE": "FACILITY PROFILE",
        "RECRUI TMENT & HIRIN G": "RECRUITMENT & HIRING",
        "WORKI NG HO URS": "WORKING HOURS",
        "WAGES & BENE FITS": "WAGES & BENEFITS",
        "WORKE R TREA TMENT": "WORKER TREATMENT",
        "WORKE R INVO LVEME NT": "WORKER INVOLVEMENT",
        "HEALTH & SAFE TY": "HEALTH & SAFETY",
        "MANA GEMEN T SYST EMS": "MANAGEMENT SYSTEMS",
    }

    for bad, good in replacements.items():
        text = text.replace(bad, good)

    return text


def normalize_header(col):
    col = clean_text(col).lower()

    mapping = {
        "section": "Section",
        "subsection": "SubSection",
        "sub-section": "SubSection",
        "category": "Category",
        "number": "Number",
        "question": "Question",
        "facility response": "Facility Response",
        "verification selection": "Verification Selection",
        "verification data": "Verification Data",
        "final verified response": "Final Verified Response",
        "non compliance": "Non Compliance",
        "non-compliance": "Non Compliance",
        "legal reference": "Legal Reference",
    }

    col = col.replace("￾", " ")
    col = re.sub(r"\s+", " ", col).strip()

    return mapping.get(col, col.title())


def clean_cells(df):
    """
    Safely apply `clean_text` to every cell of `df`.
    Some table objects may not expose `applymap`, so handle generically.
    """
    # If it's a pandas DataFrame with applymap, use it (fastest)
    if hasattr(df, "applymap"):
        try:
            return df.applymap(clean_text)
        except Exception:
            pass

    # Fallback: coerce to DataFrame and apply per-column mapping
    try:
        df = pd.DataFrame(df)
    except Exception:
        return df

    return df.apply(lambda col: col.map(lambda v: clean_text(v) if not pd.isna(v) else ""))


def table_looks_like_verification_summary(df):
    joined = " ".join(df.astype(str).fillna("").values.flatten())
    joined = clean_text(joined).lower()

    return (
        "verification summary" in joined
        or (
            "verification selection" in joined
            and "verification data" in joined
            and "legal reference" in joined
        )
    )


def promote_header_row(df):
    """
    Find the row containing headers like Section, Number, Question, etc.
    and promote it to dataframe headers.
    """
    for i in range(min(len(df), 10)):
        row_text = " ".join(df.iloc[i].astype(str).tolist())
        row_text_clean = clean_text(row_text).lower()

        if (
            "section" in row_text_clean
            and "number" in row_text_clean
            and "question" in row_text_clean
        ):
            headers = [normalize_header(x) for x in df.iloc[i].tolist()]
            new_df = df.iloc[i + 1:].copy()
            new_df.columns = headers
            return new_df

    return df


def force_target_columns(df):
    """
    Camelot sometimes extracts duplicate/blank columns.
    This attempts to align by expected 11 columns.
    """
    df = df.copy()

    # Drop completely empty columns
    df = df.dropna(axis=1, how="all")
    df = df.loc[:, ~(df.astype(str).apply(lambda col: col.str.strip().eq("").all()))]

    # If Camelot extracted exactly 11 columns, assign known headers
    if df.shape[1] == len(TARGET_COLUMNS):
        df.columns = TARGET_COLUMNS
        return df

    # If more than 11, keep first 11 for this table layout
    # You may need to adjust this if your PDF has extra split columns.
    if df.shape[1] > len(TARGET_COLUMNS):
        df = df.iloc[:, :len(TARGET_COLUMNS)]
        df.columns = TARGET_COLUMNS
        return df

    # If fewer than 11, pad missing columns
    while df.shape[1] < len(TARGET_COLUMNS):
        df[f"missing_{df.shape[1]}"] = ""

    df = df.iloc[:, :len(TARGET_COLUMNS)]
    df.columns = TARGET_COLUMNS
    return df


def merge_continuation_rows(df):
    """
    Some PDFs split one logical row into multiple extracted rows.
    Rule:
    - A real row normally has a Number like FP-BAS-1, WH-WOR-11, MS-CHE-3.14.
    - If a row has no Number, append its text to the previous row.
    """
    records = []

    question_code_pattern = re.compile(
        r"^[A-Z]{2,4}-[A-Z]{2,4}-?\d*(?:-\d+)?(?:\.\d+)?$"
    )

    for _, row in df.iterrows():
        item = {col: clean_text(row.get(col, "")) for col in TARGET_COLUMNS}
        number = item["Number"]

        is_new_record = bool(question_code_pattern.match(number))

        if is_new_record or not records:
            records.append(item)
        else:
            # Continuation row: append non-empty fields to previous record
            prev = records[-1]
            for col in TARGET_COLUMNS:
                if item[col]:
                    if prev[col]:
                        prev[col] = clean_text(prev[col] + " " + item[col])
                    else:
                        prev[col] = item[col]

    return records


def remove_non_summary_rows(records):
    """
    Remove page footer/header noise and table-of-contents rows.
    """
    cleaned = []

    for r in records:
        combined = clean_text(" ".join(r.values())).lower()

        if not combined:
            continue

        skip_phrases = [
            "assessment information",
            "table of contents",
            "facility name changzhou",
            "verification summary",
            "completion 99.7",
            "accuracy index",
        ]

        if any(p in combined for p in skip_phrases):
            continue

        # Keep only rows that have a Number like FP-BAS-1 / WH-WOR-11 etc.
        if not re.match(r"^[A-Z]{2,4}-[A-Z]{2,4}-?\d*(?:-\d+)?(?:\.\d+)?$", r["Number"]):
            continue

        cleaned.append(r)

    return cleaned


def filter_non_compliance(records):
    """
    Keep only records where the `Non Compliance` field is non-empty after cleaning.
    """
    filtered = []
    for r in records:
        val = r.get("Non Compliance", "")
        if val and str(val).strip():
            filtered.append(r)
    return filtered


def extract_verification_summary():
    tables = camelot.read_pdf(
        PDF_PATH,
        pages="1-16",
        flavor="lattice",
        strip_text="\n",
        line_scale=40,
        split_text=True,
    )

    all_frames = []

    for table in tables:
        df = table.df

        # Clean every cell
        df = clean_cells(df)

        if not table_looks_like_verification_summary(df):
            # Some pages after page 1 may only continue the same table
            # without repeating title, so keep tables that look like the
            # same 11-column structure.
            if df.shape[1] < 8:
                continue

        df = promote_header_row(df)
        df = force_target_columns(df)

        all_frames.append(df)

    if not all_frames:
        raise RuntimeError("No verification summary table found on pages 1-16.")

    combined = pd.concat(all_frames, ignore_index=True)

    # Clean again
    combined = clean_cells(combined)

    records = merge_continuation_rows(combined)
    records = remove_non_summary_rows(records)
    records = filter_non_compliance(records)

    return records


if __name__ == "__main__":
    records = extract_verification_summary()

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)

    print(f"Exported {len(records)} records to {OUTPUT_JSON}")