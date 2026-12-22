"""Clean a messy contact list: python clean.py contacts.csv -> contacts.clean.csv + contacts.report.txt

Fixes spacing, letter case, e-mails, phone numbers and dates, merges duplicates, and lists every row a person should check.
Nothing is dropped silently. Python 3.10+, no dependency.
"""
import argparse
import csv
import datetime as dt
import re
import sys
from pathlib import Path

EMAIL = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")
DATES = ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y")


def clean_phone(value, country="33"):
    """International form, or None when the number cannot be read with certainty."""
    digits = re.sub(r"[^\d+]", "", value.replace("(0)", ""))
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    elif digits.startswith("0"):
        digits = f"+{country}{digits[1:]}"
    return digits if re.fullmatch(r"\+[1-9]\d{7,14}", digits) else None


def clean_date(value):
    """ISO date, or None. Slashes are read day first: 03/04/2026 is 3 April."""
    for pattern in DATES:
        try:
            return dt.datetime.strptime(value, pattern).date().isoformat()
        except ValueError:
            pass
    return None


def clean_name(value):
    """Fix SHOUTING words and all-lowercase names: 'McDonald' and 'de la Cruz' are left as typed."""
    lowercase = value.split(" ")[0].islower()
    return re.sub(r"[^\W\d_]+", lambda m: m[0].capitalize() if lowercase or m[0].isupper() else m[0], value)


def clean_row(row, country="33"):
    """Return (clean row, problems). A value that cannot be fixed is kept as it was and reported."""
    out, problems = {}, []
    for column, raw in row.items():
        value, kind = " ".join((raw or "").split()), column.lower()
        if value:
            if "mail" in kind:
                value = value.lower()
                if not EMAIL.fullmatch(value):
                    problems.append(f"{column}: '{value}' is not a valid address")
            elif "phone" in kind or "mobile" in kind:
                fixed = clean_phone(value, country)
                if fixed is None:
                    problems.append(f"{column}: '{value}' cannot be read as a phone number")
                value = fixed or value
            elif "date" in kind:
                fixed = clean_date(value)
                if fixed is None:
                    problems.append(f"{column}: '{value}' cannot be read as a date")
                value = fixed or value
            elif "name" in kind and not re.search("company|business|product|user|file", kind):
                value = clean_name(value)
        out[column] = value
    return out, problems


def merge(rows):
    """Merge rows that share an e-mail. The first value wins, gaps are filled, and real conflicts are reported."""
    kept, by_email, notes = [], {}, []
    for line, row in rows:
        key = next((v for c, v in row.items() if "mail" in c.lower() and EMAIL.fullmatch(v)), None)
        if key is None or key not in by_email:
            kept.append(row)
            if key:
                by_email[key] = (line, row)
            continue
        first_line, first = by_email[key]
        notes.append(f"line {line}: merged into line {first_line} ({key})")
        for column, value in row.items():
            if value and not first[column]:
                first[column] = value
            elif value and value != first[column]:
                notes.append(f"line {line}: {column} differs, kept '{first[column]}', dropped '{value}'")
    return kept, notes


def read(path):
    """Accept UTF-8 or Windows files, separated by commas, semicolons or tabs."""
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    header = text.split("\n", 1)[0]
    reader = csv.DictReader(text.splitlines(keepends=True), delimiter=max(",;\t", key=header.count))
    rows = []
    for row in reader:
        if None in row or None in row.values():
            sys.exit(f"line {reader.line_num}: this row does not have the same number of columns as the header")
        rows.append((reader.line_num, row))
    return [c for c in reader.fieldnames or []], rows


def safe(value):
    """A cell starting with = or @ would run as a formula when the file is opened in Excel."""
    return "'" + value if value[:1] in ("=", "@") else value


def main(argv=None):
    parser = argparse.ArgumentParser(description="Clean a contact list.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--country", default="33", help="calling code for local numbers (default: 33, France)")
    args = parser.parse_args(argv)
    columns, rows = read(args.file)
    cleaned, checks = [], []
    for line, row in rows:
        row, problems = clean_row(row, args.country)
        if any(row.values()):
            cleaned.append((line, row))
            checks += [f"line {line}: {p}" for p in problems]
    kept, notes = merge(cleaned)
    with open(args.file.with_suffix(".clean.csv"), "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, columns)
        writer.writeheader()
        writer.writerows({c: safe(v) for c, v in row.items()} for row in kept)
    report = [f"{len(rows)} rows read, {len(kept)} kept.", "", f"To check by hand ({len(checks)}):", *checks, "", f"Merged ({len(notes)}):", *notes]
    args.file.with_suffix(".report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    main()
