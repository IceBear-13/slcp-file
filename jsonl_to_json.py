import json

with open('slcp_rows.jsonl', 'r', encoding='utf-8') as infile:
    # Read each line, parse it as a JSON object, and store in a list
    data = [json.loads(line) for line in infile]

with open('slcp_rows_output.json', 'w', encoding='utf-8') as outfile:
    # Write the entire list as a formatted JSON array
    json.dump(data, outfile, indent=4)
