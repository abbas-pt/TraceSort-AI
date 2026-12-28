import sqlite3
import os
import json

db_path = r'D:\Machine learning\TraceSort\Main project\backend\tracesort.db'
print(f"Database path: {db_path}")
print(f"Exists: {os.path.exists(db_path)}")

conn = sqlite3.connect(db_path)
c = conn.cursor()

# Get all table names
c.execute("SELECT name FROM sqlite_master WHERE type='table'")
tables = c.fetchall()
print("\nTables that exist:")
table_names = [t[0] for t in tables]
for t in tables:
    print(f"  - {t[0]}")

# Check if sort_events exists
print(f"\n'sort_events' exists: {'sort_events' in table_names}")

# Row counts for relevant tables
relevant_tables = ['trials', 'trial_events', 'oee_metrics', 'batch_evaluations', 'force_telemetry']
print("\nRow counts:")
for table in relevant_tables:
    if table in table_names:
        c.execute(f"SELECT COUNT(*) FROM {table}")
        count = c.fetchone()[0]
        print(f"  {table}: {count} rows")
    else:
        print(f"  {table}: NOT FOUND")

# Full trials row(s)
print("\nTrials full rows:")
c.execute("SELECT * FROM trials")
trials_rows = c.fetchall()
for row in trials_rows:
    print(f"  {row}")

# trial_id and config_json from trials
print("\nTrials trial_id and config_json:")
c.execute("SELECT trial_id, config_json FROM trials")
for row in c.fetchall():
    tid, cj = row
    try:
        data = json.loads(cj)
        print(f"  {tid}: belt_speed={data.get('belt_speed')}, item_count={data.get('item_count')}")
    except:
        print(f"  {tid}: (not valid JSON)")

# Distinct trial_id values in trial_events
print("\ntrial_events distinct trial_id values:")
c.execute("SELECT DISTINCT trial_id FROM trial_events")
trial_ids = c.fetchall()
print(f"  Distinct trial_ids: {[t[0] for t in trial_ids]}")

# Distinct belt_speed values found anywhere (trials.config_json, batch_evaluations)
print("\nDistinct belt_speed values anywhere:")

# From trials config_json
c.execute("SELECT config_json FROM trials")
for row in c.fetchall():
    try:
        data = json.loads(row[0])
        if 'belt_speed' in data:
            print(f"  From trials: belt_speed={data['belt_speed']}")
    except:
        pass

# From batch_evaluations belt_speed column (direct column exists)
c.execute("SELECT DISTINCT belt_speed FROM batch_evaluations")
batch_belts = c.fetchall()
print(f"  From batch_evaluations direct belt_speed: {[b[0] for b in batch_belts]}")

# Check if any trial has belt_speed 0.40
print("\nChecking for belt_speed 0.40:")
c.execute("SELECT trial_id, config_json FROM trials WHERE config_json LIKE '%0.40%' OR config_json LIKE '%\"belt_speed\": 0.40%'")
json_rows = c.fetchall()
found_040 = False
for row in json_rows:
    try:
        data = json.loads(row[1])
        if data.get('belt_speed') == 0.40:
            print(f"  Found: {row[0]} with belt_speed=0.40")
            found_040 = True
    except:
        pass

if not found_040:
    print("  No trial with belt_speed 0.40 found")

conn.close()