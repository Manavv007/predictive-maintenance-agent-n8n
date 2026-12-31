"""Runtime configuration. Keep credentials out of object representations."""
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    host: str = 'mysql'
    password: str = field(default='', repr=False)
    ingest_key: str = field(default='', repr=False)
    admin_key: str = field(default='', repr=False)
    max_bytes: int = 65536
    max_sensors: int = 64
    history: int = 100
    warmup: int = 10
    future_minutes: int = 5

    @classmethod
    def from_env(cls):
        return cls(os.getenv('MYSQL_HOST', 'mysql'), os.getenv('MYSQL_PASSWORD', ''),
                   os.getenv('INGEST_KEY', ''), os.getenv('ADMIN_KEY', ''))

    def check_server(self, demo: bool, port: int):
        if not 0 <= port <= 65535:
            raise ValueError('Invalid server port')
        if not demo and (min(len(self.ingest_key), len(self.admin_key)) < 24
                         or self.ingest_key == self.admin_key):
            raise RuntimeError('Set distinct INGEST_KEY and ADMIN_KEY of at least 24 characters')


DEFAULTS = Settings()
