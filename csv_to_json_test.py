import pandas as pd
import json

audit_path = "docs\\Compliance Audit Factory Profile View.csv"

df = pd.read_csv(audit_path)
print(df.head())

data_list = df.to_dict(orient="records")
json_preview = df.to_json(orient="records") # JSON format makes it cleaner for the LLM to read and understand the data structure

data_list = json.loads(json_preview)

for item in data_list[:5]:
    print(item)