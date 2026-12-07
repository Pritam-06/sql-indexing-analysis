"""
Install: python -m pip install psycopg2-binary matplotlib
Run: python automatic_query_recorder.py
Saves six PNG images: separate execution-time and storage charts for each query. "Multiple" means one multi-column B-tree index.
Baseline retains primary keys. Single-run results are affected by cache and noise.
"""
import getpass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import psycopg2
from psycopg2 import sql
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

QUERIES = {
    'group_order': '''SELECT l_orderkey AS order_id,
    COUNT(*) AS line_item_count, SUM(l_quantity) AS total_units,
    ROUND(SUM(l_extendedprice * (1 - l_discount)), 2) AS total_after_discount
    FROM {lineitem} GROUP BY l_orderkey ORDER BY l_orderkey''',
    'where_join': '''SELECT o.o_orderkey AS order_id, o.o_custkey AS customer_id,
    l.l_linenumber AS line_number, l.l_shipdate AS ship_date,
    l.l_quantity AS quantity,
    ROUND(l.l_extendedprice * (1 - l.l_discount), 2) AS price_after_discount
    FROM {orders} AS o JOIN {lineitem} AS l ON l.l_orderkey = o.o_orderkey
    WHERE l.l_shipdate >= DATE '1995-01-01'
      AND l.l_shipdate < DATE '1995-02-01' ''',
    'nested': '''SELECT c.c_custkey AS customer_id, c.c_name AS customer_name,
    c.c_nationkey AS nation_id, c.c_acctbal AS account_balance
    FROM {customer} AS c WHERE c.c_custkey IN (
        SELECT o.o_custkey FROM {orders} AS o WHERE o.o_orderkey IN (
            SELECT l.l_orderkey FROM {lineitem} AS l
            WHERE l.l_shipdate >= DATE '1995-01-01'
              AND l.l_shipdate < DATE '1995-02-01'))
    ORDER BY c.c_custkey'''
}
CANDIDATES = {
    'group_order': [('baseline', []), ('single_btree', ['l_orderkey']),
                    ('multiple', ['l_orderkey', 'l_quantity', 'l_extendedprice', 'l_discount'])],
    'where_join': [('baseline', []), ('single_btree', ['l_shipdate']),
                   ('multiple', ['l_shipdate', 'l_orderkey'])],
    'nested': [('baseline', []), ('single_btree', ['l_shipdate'])]
}


LABELS = {'baseline': 'Without index', 'single_btree': 'Single', 'multiple': 'Multiple'}
TITLES = {'group_order': 'GROUP BY + ORDER BY', 'where_join': 'WHERE + JOIN', 'nested': 'Nested query'}


def report_query(name, rows, folder):
    """Save separate execution-time and index-storage images for this query."""
    for field, suffix, title, ylabel, note in [
        ('client_elapsed_ms', 'execution_time', 'Execution time', 'Client elapsed time (ms)',
         'One SELECT execution per case, including fetching results; no averages.'),
        ('index_kb', 'index_storage', 'Index storage', 'Additional index storage (kB)',
         'Additional test index only; excludes table data and retained primary-key indexes.')]:
        fig, ax = plt.subplots(figsize=(8, 5))
        bars = ax.bar([LABELS[r['index']] for r in rows], [r[field] for r in rows],
                      color=['#8795a1', '#2878b5', '#e18b35'][:len(rows)], width=.6)
        ax.bar_label(bars, fmt='%.3f' if field == 'client_elapsed_ms' else '%g', padding=4)
        ax.set_ylim(0, max(1, max(r[field] for r in rows) * 1.2))
        ax.set_ylabel(ylabel)
        ax.set_title(TITLES[name] + ' — ' + title, pad=16)
        ax.spines[['top', 'right']].set_visible(False)
        fig.text(.5, .02, note, ha='center', fontsize=8)
        fig.tight_layout(rect=(0, .06, 1, 1))
        fig.savefig(folder / (name + '_' + suffix + '.png'), dpi=200)
        plt.close(fig)


def main():
    print('Automatic SELECT recorder: GROUP/ORDER, WHERE/JOIN, and nested query.')
    print('One timed SELECT per case; six images with time and storage shown separately.')
    print('No manual timing entry. Original tables and indexes remain unchanged.')
    print('Keep other database activity quiet. Times include fetching results, not rendering them.')
    host = input('Host [localhost]: ').strip() or 'localhost'
    port = input('Port [5432]: ').strip() or '5432'
    database = input('Database [tpch_index_lab]: ').strip() or 'tpch_index_lab'
    user = input('User [postgres]: ').strip() or 'postgres'
    password = getpass.getpass('PostgreSQL password (hidden): ')
    folder = Path(__file__).resolve().parent / 'automatic_recorded_results' / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    folder.mkdir(parents=True)
    schema = 'query_recorder_' + uuid4().hex[:12]
    conn = None
    created = False
    try:
        conn = psycopg2.connect(host=host, port=port, dbname=database, user=user,
                                password=password, connect_timeout=10,
                                application_name='automatic_query_recorder')
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout = '10min'")
            cur.execute("SET lock_timeout = '10s'")
            cur.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            created = True
            tables = {name: sql.Identifier(schema, name) for name in ['lineitem', 'orders', 'customer']}
            # Read all three sources in a consistent snapshot. Never modify public tables.
            cur.execute('BEGIN ISOLATION LEVEL REPEATABLE READ')
            for name, keys in [('lineitem', ['l_orderkey', 'l_linenumber']),
                               ('orders', ['o_orderkey']), ('customer', ['c_custkey'])]:
                cur.execute(sql.SQL('CREATE TABLE {} AS SELECT * FROM {}').format(
                    tables[name], sql.Identifier('public', name)))
                cur.execute(sql.SQL('ALTER TABLE {} ADD PRIMARY KEY ({})').format(
                    tables[name], sql.SQL(', ').join(map(sql.Identifier, keys))))
            cur.execute('COMMIT')
            for table in tables.values():
                cur.execute(sql.SQL('ANALYZE {}').format(table))
            for name, template in QUERIES.items():
                query = sql.SQL(template).format(**tables).as_string(conn)
                rows = []
                expected = None
                for case, columns in CANDIDATES[name]:
                    cur.execute(sql.SQL('DROP INDEX IF EXISTS {}').format(sql.Identifier(schema, 'candidate_idx')))
                    size = 0
                    if columns:
                        cur.execute(sql.SQL('CREATE INDEX candidate_idx ON {} USING btree ({})').format(
                            tables['lineitem'], sql.SQL(', ').join(map(sql.Identifier, columns))))
                        cur.execute('SELECT pg_relation_size(%s::regclass)', (schema + '.candidate_idx',))
                        size = cur.fetchone()[0]
                    # Exactly one timed SELECT per configuration.
                    start = perf_counter()
                    cur.execute(query)
                    result = cur.fetchall()
                    elapsed = (perf_counter() - start) * 1000
                    # Compare unordered WHERE/JOIN results outside the timer.
                    canonical = sorted(result)
                    if expected is None:
                        expected = canonical
                    elif canonical != expected:
                        raise RuntimeError(f'Results changed for {name}/{case}')
                    rows.append(dict(index=case, client_elapsed_ms=elapsed, index_kb=size / 1024))
                    print(f'{TITLES[name]} | {LABELS[case]} | {elapsed:.3f} ms | {size / 1024:g} kB')
                report_query(name, rows, folder)
                cur.execute(sql.SQL('DROP INDEX IF EXISTS {}').format(sql.Identifier(schema, 'candidate_idx')))
            print('\nFinished. Results saved to:', folder)
    except (Exception, KeyboardInterrupt) as error:
        print('\nStopped:', error)
        print('Any completed comparison images remain in:', folder)
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute('ROLLBACK')
                    if created:
                        cur.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                        print('Disposable test copies removed.')
            except Exception as error:
                print('Cleanup failed for', schema, ':', error)
            conn.close()


if __name__ == '__main__':
    main()
