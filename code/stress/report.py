"""Writes the stress test results: CSV files, an Excel workbook with a 'How to read' sheet, and a short summary."""
import csv
import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

FILL = {"PASS": "C6EFCE", "NOTE": "FFEB9C", "FAIL": "FFC7CE", "ERROR": "E6A1A1", "ok": "C6EFCE"}
RANK = {"ERROR": 0, "FAIL": 1, "NOTE": 2, "PASS": 3}

HOW_TO_READ = [
    ("What this is", "A stress test of the AlgoTrade website. It ran on this PC against a PRETEND Zerodha. Nothing was sent to the real Zerodha and the live server was not touched."),
    ("PASS", "The website did what it should in this scenario."),
    ("NOTE", "Nothing broke, but you should know. A limit of the design, or something to decide."),
    ("FAIL", "Something that should not happen, happened. Each one is a problem to look at. They are ranked on the 'Findings' sheet."),
    ("ERROR", "The website (or the test) crashed in this scenario."),
    ("Virtual seconds", "Time inside the test. The test clock moves forward by itself whenever the website waits for Zerodha, so '2.9 s' means the exit would take 2.9 real seconds. Scenarios marked REAL ran at normal speed."),
    ("Freeze limit", "The biggest single order Zerodha accepts. The test assumes 30 lots (1,950 units of 65). The real number differs by instrument, so the slicing numbers show how the website behaves, not what Zerodha will do."),
    ("Chaos runs", "Each row is one random run: random size, hedge or not, random freeze limit and daily limit, and random Zerodha problems at random moments. Any row marked FAIL shows its seed. To replay it exactly: python -m stress.run_stress --replay SEED"),
    ("Sheets", "Summary (counts) | Findings (what to look at, worst first) | Scenarios (every scenario) | Lot sizes (what each size did) | Load and speed | Full day | Strange requests | Chaos runs."),
]


def stamp():
    return datetime.now().strftime("%Y-%m-%d_%H%M")


def write_csv(path, rows):
    if not rows:
        return
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def sheet(workbook, title, rows, widths=None, status_column=None):
    ws = workbook.create_sheet(title[:31])
    if not rows:
        ws.append(["Nothing to show"])
        return ws
    columns = list(dict.fromkeys(key for row in rows for key in row))
    ws.append(columns)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3864")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in rows:
        ws.append([row.get(column) if not isinstance(row.get(column), (dict, list)) else json.dumps(row.get(column)) for column in columns])
    for index, column in enumerate(columns, start=1):
        longest = max(len(str(column)), *(len(str(row.get(column, ""))) for row in rows))
        ws.column_dimensions[get_column_letter(index)].width = min((widths or {}).get(column, max(12, min(longest + 2, 70))), 90)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "A2"
    for column_name in ([status_column] if status_column else [c for c in ("Result", "result") if c in columns]):
        if column_name in columns:
            position = columns.index(column_name) + 1
            for row in ws.iter_rows(min_row=2, min_col=position, max_col=position):
                for cell in row:
                    if str(cell.value) in FILL:
                        cell.fill = PatternFill("solid", fgColor=FILL[str(cell.value)])
    return ws


def lots_of(result):
    quantity = result.metrics.get("quantity (units)")
    return quantity // 65 if quantity else None


def build(results, advice, folder, seconds):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    scenarios = [{"Group": r.group, "Scenario": r.name, "What we check": r.what, "Result": r.status,
                  "Seconds": r.seconds, "What happened": r.detail,
                  "Key numbers": "; ".join(f"{k}: {v}" for k, v in r.metrics.items())} for r in results]
    findings = []
    for r in sorted(results, key=lambda r: RANK[r.status]):
        if r.status == "PASS":
            continue
        tip = next((text for key, text in advice.items() if key in r.name), {})
        findings.append({"Rank": len(findings) + 1, "Result": r.status, "Scenario": r.name,
                         "What happened": r.detail,
                         "Why it matters": tip.get("why", ""), "Suggested fix": tip.get("fix", "")})
    lot_rows = []
    for r in results:
        if r.group.startswith("B.") and r.metrics.get("quantity (units)"):
            lot_rows.append({"Scenario": r.name, "Lots": lots_of(r), "Units": r.metrics.get("quantity (units)"),
                             "Freeze limit (units)": r.metrics.get("freeze limit (units)"),
                             "Requests to Zerodha for orders": r.metrics.get("order requests"),
                             "Refused first (too big)": r.metrics.get("refused first (too big)"),
                             "Sliced requests": r.metrics.get("sliced requests"),
                             "Orders Zerodha made": r.metrics.get("orders Zerodha made"),
                             "Virtual seconds to close": r.metrics.get("virtual seconds to close"),
                             "Result": r.status})
    load_rows = [{"Scenario": r.name, "Result": r.status, **{k: v for k, v in r.metrics.items()}}
                 for r in results if r.group.startswith(("D.", "E."))]
    full_day = [row for r in results if r.group.startswith("E.") for rows in r.tables.values() for row in rows]
    strange = [row for r in results for name, rows in r.tables.items() if name == "strange requests" for row in rows]
    chaos = [row for r in results for name, rows in r.tables.items() if name == "chaos runs" for row in rows]
    counts = {s: sum(1 for r in results if r.status == s) for s in ("PASS", "NOTE", "FAIL", "ERROR")}

    write_csv(folder / "scenarios.csv", scenarios)
    write_csv(folder / "findings.csv", findings)
    write_csv(folder / "lot_sizes.csv", lot_rows)
    write_csv(folder / "load_and_speed.csv", load_rows)
    write_csv(folder / "chaos_runs.csv", chaos)

    workbook = Workbook()
    workbook.remove(workbook.active)
    how = workbook.create_sheet("How to read")
    for key, text in HOW_TO_READ:
        how.append([key, text])
    how.column_dimensions["A"].width = 18
    how.column_dimensions["B"].width = 120
    for row in how.iter_rows():
        row[0].font = Font(bold=True)
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    summary = [{"Item": "Scenarios run", "Value": len(results)}, {"Item": "PASS", "Value": counts["PASS"]},
               {"Item": "NOTE (to know)", "Value": counts["NOTE"]}, {"Item": "FAIL (a problem)", "Value": counts["FAIL"]},
               {"Item": "ERROR (a crash)", "Value": counts["ERROR"]},
               {"Item": "Chaos runs", "Value": len(chaos)},
               {"Item": "Chaos runs that broke a rule", "Value": sum(1 for row in chaos if row["result"] == "FAIL")},
               {"Item": "Test took (seconds)", "Value": round(seconds)}]
    sheet(workbook, "Summary", summary)
    sheet(workbook, "Findings", findings, widths={"What happened": 70, "Why it matters": 60, "Suggested fix": 60}, status_column="Result")
    sheet(workbook, "Scenarios", scenarios, widths={"What happened": 70, "Key numbers": 60, "What we check": 50})
    sheet(workbook, "Lot sizes", lot_rows)
    sheet(workbook, "Load and speed", load_rows)
    sheet(workbook, "Full day", full_day)
    sheet(workbook, "Strange requests", strange)
    sheet(workbook, "Chaos runs", chaos, widths={"events": 60, "problems": 80})
    path = folder / "stress_report.xlsx"
    workbook.save(path)

    lines = [f"# AlgoTrade stress test, {datetime.now():%Y-%m-%d %H:%M}", "",
             f"{len(results)} scenarios in {round(seconds)} s on a pretend Zerodha. PASS {counts['PASS']}, NOTE {counts['NOTE']}, "
             f"FAIL {counts['FAIL']}, ERROR {counts['ERROR']}.", ""]
    for f in findings:
        lines.append(f"{f['Rank']}. **{f['Result']}**: {f['Scenario']}. {f['What happened']}")
        if f["Why it matters"]:
            lines.append(f"   - Why it matters: {f['Why it matters']}")
        if f["Suggested fix"]:
            lines.append(f"   - Suggested fix: {f['Suggested fix']}")
    (folder / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path, counts, findings
