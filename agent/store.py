import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class Store:
    """Serialize small ingestion batches across workers, including first-sample races."""

    def __init__(self, path=None):
        self.sqlite = path
        with self.transaction(setup=True) as query:
            ddl = (Path(__file__).resolve().parents[1] / 'sql/schema.sql').read_text()
            for statement in ddl.split(';'):
                statement = statement.strip()
                if not statement:
                    continue
                if path:
                    statement = statement.replace("ON DUPLICATE KEY UPDATE id=1", "ON CONFLICT DO NOTHING")
                    statement = re.sub(r',\s*INDEX [^\n]+', '', statement.replace(' AUTO_INCREMENT', ''))
                elif statement.startswith('CREATE'):
                    statement += ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin'
                query(statement)
            if path:
                query('CREATE INDEX IF NOT EXISTS sample_stream ON pm_samples(machine,sensor,id)')
                query('CREATE INDEX IF NOT EXISTS incident_stream ON pm_incidents(machine,sensor,status)')

    @contextmanager
    def transaction(self, setup=False, read=False):
        if self.sqlite:
            db = sqlite3.connect(self.sqlite, timeout=10)
            db.row_factory = sqlite3.Row
        else:
            import pymysql
            db = pymysql.connect(host=os.getenv('MYSQL_HOST', 'mysql'), user='pm',
                                 password=os.environ['MYSQL_PASSWORD'], database='pm_agent',
                                 cursorclass=pymysql.cursors.DictCursor, connect_timeout=5,
                                 read_timeout=15, write_timeout=15)
        try:
            def query(sql, *args):
                cur = db.cursor()
                cur.execute(sql if self.sqlite else sql.replace('?', '%s'), args)
                return cur

            if self.sqlite:
                query('BEGIN' if read else 'BEGIN IMMEDIATE')
            elif not setup and not read:
                query('SELECT id FROM pm_writer WHERE id=1 FOR UPDATE').fetchone()
            yield query
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def overview(query):
    streams = query('''SELECT machine,sensor,MAX(id) AS newest FROM pm_samples
                       GROUP BY machine,sensor ORDER BY newest DESC LIMIT 100''').fetchall()
    data = []
    for stream in streams:
        rows = query('''SELECT metric,unit,ts,reason,severity,baseline,z FROM pm_samples
                        WHERE machine=? AND sensor=? ORDER BY id DESC LIMIT 40''',
                     stream['machine'], stream['sensor']).fetchall()
        data.append(dict(stream, points=[dict(r) for r in reversed(rows)]))
    tickets = query("""SELECT i.*,s.metric,s.unit,s.z,s.reason,s.baseline FROM pm_incidents i
                       JOIN pm_samples s ON s.id=i.sample_id
                       ORDER BY (i.status='resolved'),i.id DESC LIMIT 100""").fetchall()
    pending = query("""SELECT COUNT(*) AS n FROM pm_alerts a JOIN pm_incidents i
                       ON a.incident_id=i.id WHERE a.sent IS NULL AND i.status!='resolved'""").fetchone()
    return dict(streams=data, tickets=[dict(r) for r in tickets], pending=pending['n'])
