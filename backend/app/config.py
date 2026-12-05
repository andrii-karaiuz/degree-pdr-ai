from pathlib import Path
from pydantic import Field,SecretStr,field_validator
from pydantic_settings import BaseSettings,SettingsConfigDict
from psycopg.conninfo import conninfo_to_dict
from typing import Literal
from uuid import UUID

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
    analytics_policy_version:str=Field(default='',max_length=40,validation_alias='PDR_ANALYTICS_POLICY_VERSION')
    analytics_controller:str=Field(default='',max_length=200,validation_alias='PDR_ANALYTICS_CONTROLLER')
    analytics_privacy_email:str=Field(default='',max_length=254,validation_alias='PDR_ANALYTICS_PRIVACY_EMAIL')
    analytics_retention_days:int|None=Field(default=None,gt=0,validation_alias='PDR_ANALYTICS_RETENTION_DAYS')
    adaptive_review_timing_enabled:bool=Field(default=False,validation_alias='PDR_ADAPTIVE_REVIEW_TIMING_ENABLED')
    behavior_review_enabled:bool=Field(default=False,validation_alias='PDR_BEHAVIOR_REVIEW_ENABLED')
    learning_analytics_version:str=Field(default='',max_length=40,validation_alias='PDR_LEARNING_ANALYTICS_POLICY_VERSION')
    learning_research_version:str=Field(default='',max_length=40,validation_alias='PDR_LEARNING_RESEARCH_POLICY_VERSION')
    learning_research_description:str=Field(default='',max_length=1000,validation_alias='PDR_LEARNING_RESEARCH_DESCRIPTION')
    learning_research_secret:SecretStr|None=Field(default=None,validation_alias='PDR_LEARNING_RESEARCH_SECRET')
    research_account_ids:frozenset[UUID]=Field(default_factory=frozenset,validation_alias='PDR_RESEARCH_ACCOUNT_IDS')
    pilot_controller:str=Field(default='',max_length=200,validation_alias='PDR_PILOT_CONTROLLER')
    pilot_contact:str=Field(default='',max_length=254,validation_alias='PDR_PILOT_CONTACT')
    pilot_retention_days:int|None=Field(default=None,gt=0,validation_alias='PDR_PILOT_RETENTION_DAYS')
    pilot_terms_version:str=Field(default='pilot-18-consent-v2',pattern=r'^[A-Za-z0-9._-]{1,40}$',validation_alias='PDR_PILOT_TERMS_VERSION')
    pilot_terms_document:str=Field(default='',max_length=16000,validation_alias='PDR_PILOT_TERMS_DOCUMENT')
    pilot_behavior_document:str=Field(default='',max_length=16000,validation_alias='PDR_PILOT_BEHAVIOR_DOCUMENT')
    pilot_behavior_version:str=Field(default='',pattern=r'^[A-Za-z0-9._-]{0,40}$',validation_alias='PDR_PILOT_BEHAVIOR_VERSION')
    terms_version:str=Field(default='local-v1',pattern=r'^[A-Za-z0-9._-]{1,40}$',validation_alias='PDR_TERMS_VERSION')
    terms_controller:str=Field(default='',max_length=200,validation_alias='PDR_TERMS_CONTROLLER')
    terms_privacy_contact:str=Field(default='',max_length=254,validation_alias='PDR_TERMS_PRIVACY_CONTACT')
    terms_retention:str=Field(default='',max_length=600,validation_alias='PDR_TERMS_RETENTION')
    accounts_enabled:bool=Field(default=False,validation_alias='PDR_ACCOUNTS_ENABLED')
    email_auth_mode:Literal['off','public']=Field(default='off',validation_alias='PDR_EMAIL_AUTH_MODE')
    resend_api_key:SecretStr|None=Field(default=None,validation_alias='RESEND_API_KEY')
    resend_from_email:str=Field(default='',validation_alias='RESEND_FROM_EMAIL')
    public_base_url:str=Field(default='',validation_alias='PDR_PUBLIC_BASE_URL')
    resend_tracking_disabled:bool=Field(default=False,validation_alias='PDR_RESEND_TRACKING_DISABLED')
    resend_daily_limit:int=Field(default=80,ge=1,le=100,validation_alias='PDR_RESEND_DAILY_LIMIT')
    resend_monthly_limit:int=Field(default=2400,ge=1,le=3000,validation_alias='PDR_RESEND_MONTHLY_LIMIT')
    liqpay_mode:Literal['off','sandbox','live']=Field(default='off',validation_alias='PDR_LIQPAY_MODE')
    liqpay_checkout_enabled:bool=Field(default=False,validation_alias='PDR_LIQPAY_CHECKOUT_ENABLED')
    liqpay_public_key:str=Field(default='',validation_alias='PDR_LIQPAY_PUBLIC_KEY')
    liqpay_private_key:SecretStr|None=Field(default=None,validation_alias='PDR_LIQPAY_PRIVATE_KEY')
    school_code_secret:SecretStr|None=Field(default=None,validation_alias='PDR_SCHOOL_CODE_SECRET')
    school_code_encryption_key:SecretStr|None=Field(default=None,validation_alias='PDR_SCHOOL_CODE_ENCRYPTION_KEY')
    public_mode:bool=Field(default=False,validation_alias='PDR_PUBLIC_MODE')
    android_offline_enabled:bool=Field(default=False,validation_alias='PDR_ANDROID_OFFLINE_ENABLED')
    android_offline_account_allowlist:frozenset[UUID]=Field(default_factory=frozenset,validation_alias='PDR_ANDROID_OFFLINE_ACCOUNT_ALLOWLIST')
    android_offline_public_rollout:Literal['allowlist','all']=Field(default='allowlist',validation_alias='PDR_ANDROID_OFFLINE_PUBLIC_ROLLOUT')
    public_origin:str=Field(default='http://127.0.0.1:5173',validation_alias='PDR_PUBLIC_ORIGIN')
    auth_secret:SecretStr|None=Field(default=None,validation_alias='PDR_AUTH_SECRET')
    google_client_id:str=Field(default='',validation_alias='PDR_GOOGLE_CLIENT_ID')
    google_client_secret:SecretStr|None=Field(default=None,validation_alias='PDR_GOOGLE_CLIENT_SECRET')
    smtp_host:str=Field(default='',validation_alias='PDR_SMTP_HOST')
    smtp_port:int=Field(default=587,ge=1,le=65535,validation_alias='PDR_SMTP_PORT')
    smtp_implicit_tls:bool=Field(default=False,validation_alias='PDR_SMTP_IMPLICIT_TLS')
    smtp_local_test:bool=Field(default=False,validation_alias='PDR_SMTP_LOCAL_TEST')
    smtp_user:str=Field(default='',validation_alias='PDR_SMTP_USER')
    smtp_password:SecretStr|None=Field(default=None,validation_alias='PDR_SMTP_PASSWORD')
    smtp_from:str=Field(default='',validation_alias='PDR_SMTP_FROM')
    admin_alert_email:str=Field(default='',validation_alias='PDR_ADMIN_ALERT_EMAIL')
    sms_sid:str=Field(default='',validation_alias='PDR_TWILIO_ACCOUNT_SID')
    sms_token:SecretStr|None=Field(default=None,validation_alias='PDR_TWILIO_AUTH_TOKEN')
    sms_from:str=Field(default='',validation_alias='PDR_TWILIO_FROM')
    allowed_origins:list[str]=Field(default=['http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:8000','http://localhost:8000'],validation_alias='PDR_ALLOWED_ORIGINS')

    @field_validator('email_auth_mode',mode='before')
    @classmethod
    def migrate_email_auth_mode(cls,value):
        # Azure can still supply the old setting during a rolling deployment.
        return 'public' if value=='pilot' else value

    @property
    def email_registration_open(self):
        return self.email_auth_mode=='public' and all(value.strip() for value in
            (self.terms_controller,self.terms_privacy_contact,self.terms_retention))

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
