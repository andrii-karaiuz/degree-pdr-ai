from pathlib import Path
from pydantic import Field,SecretStr,field_validator
from pydantic_settings import BaseSettings,SettingsConfigDict
from psycopg.conninfo import conninfo_to_dict
from typing import Literal

PROJECT_ROOT=Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config=SettingsConfigDict(env_file=PROJECT_ROOT/'backend/.env',env_file_encoding='utf-8',extra='ignore',populate_by_name=True)
    database_url:SecretStr|None=Field(default=None,validation_alias='DATABASE_URL')
    host:str=Field(default='127.0.0.1',validation_alias='PGHOST')
    port:int=Field(default=55432,ge=1,le=65535,validation_alias='PGPORT')
    database:str=Field(default='degree_pdr_ai',validation_alias='PGDATABASE')
    user:str=Field(default='degree_pdr_owner',validation_alias='PGUSER')
    password:SecretStr|None=Field(default=None,validation_alias='PGPASSWORD')
    passfile:Path|None=Field(default=None,validation_alias='PGPASSFILE')
    edition:str=Field(default='2025-10-29-225-qa1',validation_alias='PDR_BANK_EDITION')
    media_root:Path=Field(default=PROJECT_ROOT/'database/generated',validation_alias='PDR_MEDIA_ROOT')
    pool_size:int=Field(default=4,ge=1,le=10,validation_alias='PDR_DB_POOL_SIZE')
    cookie_secure:bool=Field(default=False,validation_alias='PDR_COOKIE_SECURE')
    analytics_origin:Literal['unclassified','learner','test']=Field(default='unclassified',validation_alias='PDR_ANALYTICS_ORIGIN')
    allowed_origins:list[str]=Field(default=['http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:8000','http://localhost:8000'],validation_alias='PDR_ALLOWED_ORIGINS')

    @field_validator('passfile','media_root')
    @classmethod
    def resolve_project_path(cls,value):
        if value is None:return value
        return (value if value.is_absolute() else PROJECT_ROOT/value).resolve()

    def connection_kwargs(self,write=False):
        values=(conninfo_to_dict(self.database_url.get_secret_value()) if self.database_url else
                dict(host=self.host,port=self.port,dbname=self.database,user=self.user))
        if self.password is not None and 'password' not in values:values['password']=self.password.get_secret_value()
        if self.passfile is not None and 'passfile' not in values:values['passfile']=str(self.passfile.resolve())
        # Bank reads remain read-only. Learning data uses a separate pool.
        values.update(connect_timeout=3,application_name='degree-pdr-api',
                      options=f'-c default_transaction_read_only={"off" if write else "on"} -c statement_timeout=5000 -c search_path=public,pg_catalog')
        return values
