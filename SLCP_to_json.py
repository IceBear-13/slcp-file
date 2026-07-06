import json
import re
from pathlib import Path

import pandas as pd
import pdfplumber
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile


PDF_PATH = "docs\\CHANGZHOU YUYUANG TEXTILE LTD._SLCP audit report 11.04.24.pdf"
OUTPUT_JSON = "verification_summary_pages_1_16.json"
DEFAULT_PAGE_COUNT = 16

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
    if value is None:
        return ""

    text = str(value)
    text = text.replace("\uFFFE", " ")
    text = text.replace("\uFFFD", " ")
    text = text.replace("\x0c", " ")
    text = text.replace("\u0000", " ")
    text = text.replace("\u0009", " ")
    text = text.replace("\u000A", "")
    text = re.sub(r"\s+", " ", text).strip()

    replacements = {
        "Sub Section": "SubSection",
        "Sub- Section": "SubSection",
        "Non Comp liance": "Non Compliance",
        "Non-Comp liance": "Non Compliance",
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


def is_question_code(value):
    value = clean_text(value)
    return bool(
        re.match(r"^[A-Z]{2,4}-[A-Z]{2,4}-?\d*(?:-\d+)?(?:\.\d+)?$", value)
    )


app = FastAPI(title="SLCP to JSON Gateway", version="1.0.0")


@app.get("/health")
def health_check():
    return {"status": "ok"}


def extract_tables_pdfplumber(pdf_source=PDF_PATH, page_count=DEFAULT_PAGE_COUNT):
    rows = []
    if page_count < 1:
        raise ValueError("page_count must be at least 1")

    if isinstance(pdf_source, (str, Path)):
        pdf_file = Path(pdf_source)

        if not pdf_file.exists():
            raise FileNotFoundError(f"PDF not found: {pdf_file}")

        pdf_handle = pdf_file
    else:
        pdf_handle = pdf_source
        if hasattr(pdf_handle, "seek"):
            pdf_handle.seek(0)

    table_settings = {
        "vertical_strategy": "lines",
        "horizontal_strategy": "lines",
        "snap_tolerance": 3,
        "join_tolerance": 3,
        "edge_min_length": 3,
        "min_words_vertical": 1,
        "min_words_horizontal": 1,
        "text_tolerance": 3,
    }

    with pdfplumber.open(pdf_handle) as pdf:
        for page_num in range(0, min(page_count, len(pdf.pages))):
            page = pdf.pages[page_num]
            tables = page.extract_tables(table_settings=table_settings)

            for table in tables:
                for raw_row in table:
                    cleaned_row = [clean_text(cell) for cell in raw_row]

                    # Pad/truncate to target columns
                    if len(cleaned_row) < len(TARGET_COLUMNS):
                        cleaned_row += [""] * (len(TARGET_COLUMNS) - len(cleaned_row))
                    elif len(cleaned_row) > len(TARGET_COLUMNS):
                        cleaned_row = cleaned_row[:len(TARGET_COLUMNS)]

                    rows.append(cleaned_row)

    df = pd.DataFrame(rows, columns=TARGET_COLUMNS)
    return df


def merge_continuation_rows(df):
    records = []

    for _, row in df.iterrows():
        item = {col: clean_text(row[col]) for col in TARGET_COLUMNS}

        if is_question_code(item["Number"]) or not records:
            records.append(item)
        else:
            prev = records[-1]
            for col in TARGET_COLUMNS:
                if item[col]:
                    if prev[col]:
                        prev[col] = clean_text(prev[col] + " " + item[col])
                    else:
                        prev[col] = item[col]

    return records


def filter_records(records):
    result = []

    for r in records:
        if not is_question_code(r["Number"]):
            continue

        combined = clean_text(" ".join(r.values())).lower()

        if "table of contents" in combined:
            continue

        result.append(r)

    return result


def run_pipeline(pdf_source=PDF_PATH, output_json=OUTPUT_JSON, page_count=DEFAULT_PAGE_COUNT):
    df = extract_tables_pdfplumber(pdf_source=pdf_source, page_count=page_count)
    records = merge_continuation_rows(df)
    records = filter_records(records)

    if output_json:
        output_path = Path(output_json)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with output_path.open("w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)

    return records


@app.post("/extract")
async def extract(
    pdf_file: UploadFile = File(...),
    output_json: str = Form(OUTPUT_JSON),
    page_count: int = Form(DEFAULT_PAGE_COUNT),
):
    try:
        records = run_pipeline(
            pdf_source=pdf_file.file,
            output_json=output_json,
            page_count=page_count,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return records


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)