"""Append-only, restartable migrations. MySQL DDL may commit implicitly."""
import re
from pathlib import Path


def initial(query, sqlite):
    ddl = (Path(__file__).resolve().parents[1] / 'sql/schema.sql').read_text()
    for statement in filter(None, map(str.strip, ddl.split(';'))):
        if sqlite:
            statement = statement.replace("ON DUPLICATE KEY UPDATE id=1", "ON CONFLICT DO NOTHING")
            statement = re.sub(r',\s*INDEX [^\n]+', '', statement.replace(' AUTO_INCREMENT', ''))
        elif statement.startswith('CREATE'):
            statement += ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin'
        query(statement)
    if sqlite:
        query('CREATE INDEX IF NOT EXISTS sample_stream ON pm_samples(machine,sensor,id)')
        query('CREATE INDEX IF NOT EXISTS incident_stream ON pm_incidents(machine,sensor,status)')


VERSIONS = (initial,)


def migrate(query, sqlite):
    query('CREATE TABLE IF NOT EXISTS pm_migrations (version INT PRIMARY KEY)')
    versions = [row['version'] for row in query(
        'SELECT version FROM pm_migrations ORDER BY version').fetchall()]
    if versions != list(range(1, len(versions) + 1)) or len(versions) > len(VERSIONS):
        raise RuntimeError('Unsupported migration history')
    for version, apply in enumerate(VERSIONS, 1):
        if version > len(versions):
            apply(query, sqlite)
            suffix = 'ON CONFLICT DO NOTHING' if sqlite else 'ON DUPLICATE KEY UPDATE version=version'
            query('INSERT INTO pm_migrations (version) VALUES (?) ' + suffix, version)
