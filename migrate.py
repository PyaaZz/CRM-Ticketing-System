import sqlite3
import os

DB_PATH = "tickets.db"

if not os.path.exists(DB_PATH):
    print("No DB found locally. Skipping migration.")
    exit(0)

conn = sqlite3.connect(DB_PATH)
cursor = conn.cursor()

try:
    cursor.execute("ALTER TABLE tickets ADD COLUMN priority VARCHAR(20) DEFAULT 'Low' NOT NULL;")
    print("Added 'priority' column.")
except sqlite3.OperationalError as e:
    print(f"Priority column already exists or error: {e}")

try:
    cursor.execute("ALTER TABLE tickets ADD COLUMN assigned_to VARCHAR(255);")
    print("Added 'assigned_to' column.")
except sqlite3.OperationalError as e:
    print(f"Assigned_to column already exists or error: {e}")

conn.commit()
conn.close()
print("Migration complete.")
