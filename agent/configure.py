import os
import secrets


def configure():
    keys = ['MYSQL_ROOT_PASSWORD', 'MYSQL_PASSWORD', 'INGEST_KEY', 'ADMIN_KEY', 'N8N_ENCRYPTION_KEY']
    try:
        fd = os.open('.env', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise SystemExit('Existing .env left unchanged. See Readme.md for required keys.')
    with os.fdopen(fd, 'w') as out:
        for key in keys:
            print(f'{key}={secrets.token_hex(32)}', file=out)


if __name__ == '__main__':
    configure()
