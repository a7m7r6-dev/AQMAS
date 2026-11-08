import sqlite3

conn = sqlite3.connect("aqmas_2/db.sqlite3")
cur = conn.cursor()
tables = [
    r[0]
    for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND (name LIKE 'app1_%' OR name LIKE 'app2_%')"
    )
]
found = False
for t in tables:
    count = cur.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
    if count > 0:
        print(f"{t}: {count}")
        found = True

if not found:
    print("All app1 and app2 tables are empty.")

