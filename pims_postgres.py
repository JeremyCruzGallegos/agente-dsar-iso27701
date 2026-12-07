"""Shared PostgreSQL client environment. Inside an agent image only."""
import os
import re
import subprocess
from urllib.parse import urlsplit,unquote

def environment():
    u=urlsplit(os.environ['DATABASE_URL'])
    if not u.hostname or not u.username or not u.path:raise ValueError('DATABASE_URL incompleto')
    own=os.environ.get('DB_SCHEMA','')
    if not re.fullmatch(r'[a-z_][a-z0-9_]*',own) or own in ('public','pg_catalog','information_schema'):
        raise ValueError('DB_SCHEMA debe identificar el esquema privado del agente')
    env=os.environ.copy()
    env.update(PGHOST=u.hostname,PGPORT=str(u.port or 5432),PGDATABASE=u.path.lstrip('/'),PGUSER=unquote(u.username),PGPASSWORD=unquote(u.password or ''))
    env['PGCONNECT_TIMEOUT']='10'
    env['PGOPTIONS']='-c search_path='+own
    return env

def schema(env):
    value=subprocess.check_output(['psql','--no-psqlrc','-At','-c','SELECT current_schema()'],env=env,text=True).strip()
    if value!=env['DB_SCHEMA']:
        raise ValueError('Configurar search_path exclusivamente al esquema del agente')
    return value
