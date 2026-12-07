"""Automatic SELECT/INSERT/UPDATE benchmark for public.lineitem.
Install: python -m pip install psycopg2-binary matplotlib
Run: python automatic_workload_test.py

Uses disposable logged tables, with no inherited constraints/indexes.
Tests bulk INSERT into empty tables and UPDATE of every row's quantity.
SELECT uses the approved GROUP BY + ORDER BY aggregate, before UPDATE.
NESTED_SELECT uses customer, orders and lineitem; one warm-up then five runs
without an additional shipment-date index and with a single-column B-tree.
SELECT timing includes fetching all results, but not displaying/saving them.
Timings are Python client elapsed time including statement completion/commit,
not pgAdmin timings or EXPLAIN server-only execution times.
"""

import csv
import getpass
import json
from datetime import datetime
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

import psycopg2
from psycopg2 import sql
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROUNDS = 3
CASES = ["baseline", "single_btree", "composite_btree"]
LABELS = ["Without index", "Single B-tree", "Composite B-tree"]
WORKLOADS = ["SELECT", "INSERT", "UPDATE", "NESTED_SELECT"]
NESTED_RUNS = 5


def write_csv(path, rows):
    if rows:
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def make_report(rows, folder):
    summary = []
    for workload in WORKLOADS:
        destination = folder / workload.lower()
        destination.mkdir(exist_ok=True)
        summary = []
        baseline = median(r["elapsed_ms"] for r in rows
                          if r["workload"] == workload and r["index"] == "baseline")
        cases = CASES[:2] if workload == "NESTED_SELECT" else CASES
        labels = LABELS[:2] if workload == "NESTED_SELECT" else LABELS
        runs = NESTED_RUNS if workload == "NESTED_SELECT" else ROUNDS
        for case in cases:
            samples = [r for r in rows if r["workload"] == workload and r["index"] == case]
            elapsed = median(r["elapsed_ms"] for r in samples)
            summary.append({"workload": workload, "index": case,
                            "median_ms": round(elapsed, 3),
                            "extra_time_vs_baseline_ms": round(elapsed - baseline, 3),
                            "median_index_kb_after_operation": median(r["index_bytes"] for r in samples) / 1024})
        write_csv(destination / "summary.csv", summary)
        fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
        values = [r for r in summary if r["workload"] == workload]
        for j, (key, label) in enumerate([
            ("median_ms", "Median client elapsed time (ms)"),
            ("median_index_kb_after_operation", "Median index storage after operation (kB)")]):
            ax = axes[j]
            heights = [r[key] for r in values]
            bars = ax.bar(labels, heights, color=["#8996a2", "#2878b5", "#e18b35"][:len(cases)])
            ax.bar_label(bars, fmt="%.1f", padding=3)
            ax.set_ylim(0, max(max(heights) * 1.2, 1))
            ax.set_title(workload)
            ax.set_ylabel(label)
        fig.suptitle(f"{workload} comparison — median of {runs} runs")
        fig.tight_layout(rect=(0, 0, 1, .95))
        fig.savefig(destination / "comparison.png", dpi=250)
        plt.close(fig)
        print("\nWorkload | Index | Median ms | Index kB after operation")
        for row in summary:
            print(f"{row['workload']:8} | {row['index']:16} | {row['median_ms']:10.3f} | "
                  f"{row['median_index_kb_after_operation']:.1f}")


def test_nested(cursor, connection, schema, folder, records):
    """Isolated copies prevent earlier public-table test indexes affecting this test."""
    destination = folder / "nested_select"
    for name, source in [("nested_lineitem", sql.Identifier(schema, "source_copy")),
                         ("nested_orders", sql.Identifier("public", "orders")),
                         ("nested_customer", sql.Identifier("public", "customer"))]:
        table = sql.Identifier(schema, name)
        cursor.execute(sql.SQL("CREATE TABLE {} AS SELECT * FROM {}").format(table, source))
        cursor.execute(sql.SQL("ALTER TABLE {} SET (autovacuum_enabled = false)").format(table))
        keys = {"nested_lineitem": ["l_orderkey", "l_linenumber"],
                "nested_orders": ["o_orderkey"], "nested_customer": ["c_custkey"]}[name]
        cursor.execute(sql.SQL("ALTER TABLE {} ADD PRIMARY KEY ({})").format(
            table, sql.SQL(", ").join(map(sql.Identifier, keys))))
        cursor.execute(sql.SQL("ANALYZE {}").format(table))
    query = sql.SQL("""SELECT c.c_custkey AS customer_id,
        c.c_name AS customer_name, c.c_nationkey AS nation_id,
        c.c_acctbal AS account_balance
        FROM {} AS c WHERE c.c_custkey IN (
            SELECT o.o_custkey FROM {} AS o WHERE o.o_orderkey IN (
                SELECT l.l_orderkey FROM {} AS l
                WHERE l.l_shipdate >= DATE '1995-01-01'
                  AND l.l_shipdate < DATE '1995-02-01'))
        ORDER BY c.c_custkey""").format(
            sql.Identifier(schema, "nested_customer"),
            sql.Identifier(schema, "nested_orders"),
            sql.Identifier(schema, "nested_lineitem")).as_string(connection)
    (destination / "query.sql").write_text(query + ";\n", encoding="utf-8")
    expected = None
    for case in CASES[:2]:
        size = 0
        if case == "single_btree":
            cursor.execute(sql.SQL("CREATE INDEX nested_shipdate_idx ON {} USING btree (l_shipdate)")
                           .format(sql.Identifier(schema, "nested_lineitem")))
            cursor.execute("SELECT pg_relation_size(%s::regclass)", (schema + ".nested_shipdate_idx",))
            size = cursor.fetchone()[0]
        print(f"\nNested query: {case} — warm-up (not recorded)")
        cursor.execute(query)
        warmup = cursor.fetchall()
        if expected is None:
            expected = warmup
            with (destination / "query_output.csv").open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow([c.name for c in cursor.description])
                writer.writerows(warmup)
        elif warmup != expected:
            raise RuntimeError("Nested query output changed between index configurations.")
        for run in range(1, NESTED_RUNS + 1):
            start = perf_counter()
            cursor.execute(query)
            result = cursor.fetchall()
            elapsed = (perf_counter() - start) * 1000
            if result != expected:
                raise RuntimeError("Nested query returned different results.")
            records.append({"round": run, "workload": "NESTED_SELECT", "index": case,
                            "elapsed_ms": round(elapsed, 3), "rows_returned_or_affected": len(result),
                            "index_bytes": size, "index_kb": size / 1024})
            write_csv(destination / "raw_results.csv", [r for r in records if r["workload"] == "NESTED_SELECT"])
            print(f"Nested run {run}: {case:16} | {elapsed:.3f} ms | {size / 1024:g} kB | {len(result)} customers")
        # A separate diagnostic execution, excluded from the timed samples.
        cursor.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query)
        plan = cursor.fetchone()[0]
        (destination / f"{case}_plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")


def main():
    print("Automatic SELECT, INSERT and UPDATE tests; original public.lineitem is read only.")
    print("Keep other database activity quiet during the test.")
    host = input("Host [localhost]: ").strip() or "localhost"
    port = input("Port [5432]: ").strip() or "5432"
    database = input("Database [tpch_index_lab]: ").strip() or "tpch_index_lab"
    user = input("User [postgres]: ").strip() or "postgres"
    password = getpass.getpass("PostgreSQL password (hidden): ")
    folder = Path(__file__).resolve().parent / "workload_results" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    folder.mkdir(parents=True)
    for workload in WORKLOADS:
        (folder / workload.lower()).mkdir()
    schema = "index_write_demo_" + uuid4().hex[:12]
    connection = None
    created = False
    records = []
    try:
        connection = psycopg2.connect(host=host, port=port, dbname=database,
                                      user=user, password=password, connect_timeout=10,
                                      application_name="automatic_workload_test")
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = '10min'")
            cursor.execute("SET lock_timeout = '10s'")
            cursor.execute("SET synchronous_commit = on")
            cursor.execute("SELECT version()")
            version = cursor.fetchone()[0]
            cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            created = True
            # One stable snapshot for all tests; no writes to the original table.
            cursor.execute(sql.SQL("CREATE TABLE {} AS SELECT * FROM public.lineitem").format(
                sql.Identifier(schema, "source_copy")))
            cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, "source_copy")))
            row_count = cursor.fetchone()[0]
            if row_count == 0:
                raise ValueError("public.lineitem is empty; no meaningful benchmark can run.")
            print(f"Source: {row_count:,} rows, {ROUNDS} rounds. SELECT returns one row per order.")
            (folder / "test_details.json").write_text(json.dumps({
                "database": database, "postgresql_version": version, "source_rows": row_count,
                "rounds": ROUNDS, "test_schema": schema,
                "nested_select": {
                    "tables": ["customer", "orders", "lineitem"],
                    "copies": "Disposable copies with primary keys retained in both configurations",
                    "additional_index": "Single-column B-tree on l_shipdate; no composite index",
                    "runs_per_configuration": NESTED_RUNS,
                    "warmups_per_configuration": 1,
                    "conditions": "Baseline measured first, then index created; no cache clearing",
                    "storage": "Additional shipment-date index only; excludes retained primary keys",
                    "plans": "Separate EXPLAIN ANALYZE execution after each configuration's timed runs"
                },
                "measurement": "Python client elapsed ms including autocommit completion",
                "baseline": "No indexes or constraints on disposable test copies",
                "single_index_columns": ["l_orderkey"],
                "composite_index_columns": ["l_orderkey", "l_quantity", "l_extendedprice", "l_discount"],
                "insert": "All source rows into initially empty logged tables",
                "select": "GROUP BY l_orderkey ORDER BY l_orderkey; COUNT, SUM(quantity), SUM(discounted price); fetch all results",
                "update": "l_quantity = l_quantity + 1 on all rows",
                "conditions": "Stable source snapshot; rotated case order; INSERT then ANALYZE then SELECT then UPDATE; no cache flush or VACUUM; SELECT tested on freshly inserted data",
                "limitations": "Small repeated experiment; no guarantee of significance. Not pgAdmin timings."
            }, indent=2), encoding="utf-8")

            for case in CASES:
                table = sql.Identifier(schema, case)
                cursor.execute(sql.SQL("CREATE TABLE {} AS SELECT * FROM {} WITH NO DATA").format(
                    table, sql.Identifier(schema, "source_copy")))
                # Avoid automatic maintenance during this short isolated experiment.
                cursor.execute(sql.SQL("ALTER TABLE {} SET (autovacuum_enabled = false)").format(table))
                if case != "baseline":
                    columns = ["l_orderkey"] if case == "single_btree" else [
                        "l_orderkey", "l_quantity", "l_extendedprice", "l_discount"]
                    cursor.execute(sql.SQL("CREATE INDEX {} ON {} USING btree ({})").format(
                        sql.Identifier(case + "_idx"), table,
                        sql.SQL(", ").join(map(sql.Identifier, columns))))

            for round_number in range(1, ROUNDS + 1):
                order = CASES[(round_number - 1) % 3:] + CASES[:(round_number - 1) % 3]
                for case in CASES:
                    cursor.execute(sql.SQL("TRUNCATE TABLE {}").format(sql.Identifier(schema, case)))
                expected_select_rows = None
                for workload in ["INSERT", "SELECT", "UPDATE"]:
                    for case in order:
                        table = sql.Identifier(schema, case)
                        if workload == "INSERT":
                            query = sql.SQL("INSERT INTO {} SELECT * FROM {}").format(
                                table, sql.Identifier(schema, "source_copy"))
                        elif workload == "SELECT":
                            cursor.execute(sql.SQL("ANALYZE {}").format(table))
                            query = sql.SQL("""SELECT l_orderkey AS order_id,
                                COUNT(*) AS line_item_count,
                                SUM(l_quantity) AS total_units,
                                ROUND(SUM(l_extendedprice * (1 - l_discount)), 2)
                                    AS total_after_discount
                                FROM {} GROUP BY l_orderkey ORDER BY l_orderkey""").format(table)
                        else:
                            query = sql.SQL("UPDATE {} SET l_quantity = l_quantity + 1").format(table)
                        query_text = query.as_string(connection)
                        start = perf_counter()
                        cursor.execute(query_text)
                        if workload == "SELECT":
                            result_rows = cursor.fetchall()
                        elapsed = (perf_counter() - start) * 1000
                        affected = cursor.rowcount
                        if workload != "SELECT" and affected != row_count:
                            raise RuntimeError(f"Unexpected affected row count: {affected}")
                        if workload == "SELECT":
                            if expected_select_rows is None:
                                expected_select_rows = result_rows
                            elif result_rows != expected_select_rows:
                                raise RuntimeError("SELECT results differ between index configurations.")
                            # Save one full result set for the demo, outside the timer.
                            if round_number == 1 and case == "baseline":
                                with (folder / "select" / "query_output.csv").open(
                                        "w", newline="", encoding="utf-8") as file:
                                    writer = csv.writer(file)
                                    writer.writerow([c.name for c in cursor.description])
                                    writer.writerows(result_rows)
                        size = 0
                        if case != "baseline":
                            cursor.execute("SELECT pg_relation_size(%s::regclass)",
                                           (schema + "." + case + "_idx",))
                            size = cursor.fetchone()[0]
                        records.append({"round": round_number, "workload": workload,
                                        "index": case, "elapsed_ms": round(elapsed, 3),
                                        "rows_returned_or_affected": affected, "index_bytes": size,
                                        "index_kb": size / 1024})
                        write_csv(folder / workload.lower() / "raw_results.csv",
                                  [r for r in records if r["workload"] == workload])
                        print(f"Round {round_number}: {workload:6} | {case:16} | {elapsed:.3f} ms | {size / 1024:g} kB")
            test_nested(cursor, connection, schema, folder, records)
            make_report(records, folder)
            print("\nFinished. Results saved to:", folder)
    except (Exception, KeyboardInterrupt) as error:
        print("\nTest stopped:", error)
        print("Any completed measurements are saved in:", folder)
    finally:
        if connection is not None:
            if created:
                try:
                    with connection.cursor() as cursor:
                        cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
                    print("Disposable benchmark tables removed. Original tables unchanged.")
                except Exception:
                    print("Cleanup could not finish. Disposable schema remaining:", schema)
            connection.close()


if __name__ == "__main__":
    main()
