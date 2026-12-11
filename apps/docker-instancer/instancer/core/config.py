from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from instancer.util.fs import ROOT_DIR


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / '.env',
        env_file_encoding='utf-8',
        extra='ignore',
    )

    DEV_ENV: bool = False

    BIND_HOST: str = '0.0.0.0'
    BIND_PORT: int = 1337
    WEB_WORKERS: int = 2
    USE_PROXY_HEADERS: bool = False

    AUTH_TOKEN: SecretStr

    TRAEFIK_CONTAINER_NAME: str = 'ti-traefik'
    TRAEFIK_HTTP_ENTRYPOINT: str = 'web'
    TRAEFIK_HTTP_PORT: int = 80
    TRAEFIK_HTTPS_ENTRYPOINT: str = 'websecure'
    TRAEFIK_HTTPS_PORT: int = 443
    TRAEFIK_TCP_ENTRYPOINT: str = 'tcp'
    TRAEFIK_TCP_PORT: int = 1337
    TRAEFIK_PERMANENT_REDIRECT_MIDDLEWARE_NAME: str = 'permanent-https-redirect@file'

    DOCKER_MANAGER_NAME: str = 'tiny-instancer'
    PREFIX: str = 'ti'

    INSTANCES_HOST: str

    REDIS_HOST: str = 'localhost'
    REDIS_PORT_NUMBER: int = 6379
    REDIS_PASSWORD: SecretStr
    REDIS_LOCK_TIMEOUT_SECONDS: int = 60
    REDIS_LOCK_BLOCKING_TIMEOUT_SECONDS: int = 30

    DOCKER_STOP_TIMEOUT_SECONDS: int = 5

    PRUNNER_INTERVAL_SECONDS: int = 3

    # tcp and tcp-ssl exposes go through a small logging proxy (apps/docker-instancer/tcplog)
    # that records each connection for rCTF's Admin -> Instances. If the image is
    # missing, instances are routed directly as if this were off.
    TCPLOG_ENABLED: bool = True
    TCPLOG_IMAGE: str = 'tiny-instancer-tcplog:latest'
    TCPLOG_MAX_BYTES: int = 16384
    TCPLOG_FLUSH_SECONDS: int = 30
    TCPLOG_MEM_LIMIT: str = '32m'
    # Traefik TCP serversTransport that sends the proxy a PROXY v2 header
    # (conf/tcplog-transport.yml); empty uses Traefik's deprecated service label
    TCPLOG_SERVERS_TRANSPORT: str = 'tcplog@file'
    # http and https exposes go through the same proxy too, which logs the first
    # HTTPLOG_MAX_BODY_BYTES of each request body (Traefik's access log has the
    # rest of the request). Needs TCPLOG_IMAGE; off when TCPLOG_ENABLED is off.
    HTTPLOG_ENABLED: bool = True
    HTTPLOG_MAX_BODY_BYTES: int = 16384

    # Plain TCP exposes ("tcp"), for challenge clients that can't speak TLS. Empty
    # serves them as tcp-ssl, as before. Set to a host port range such as
    # "20000-20999": each tcp expose then gets a free port from it, published by the
    # instance's tcplog proxy (so the tcplog image is required), and players connect
    # with plain `nc <host> <port>`. Open the range in the host's firewall.
    TCP_PORT_RANGE: str = ''

    @property
    def plain_tcp_enabled(self) -> bool:
        return bool(self.TCP_PORT_RANGE.strip())

    @property
    def cache_connection_url(self) -> str:
        return f'redis://:{self.REDIS_PASSWORD.get_secret_value()}@{self.REDIS_HOST}:{self.REDIS_PORT_NUMBER}'


config = Settings()  # type: ignore[call-arg]
