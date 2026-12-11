from instancer.core.config import config
from instancer.core.instancer.const import ContainerLabels
from instancer.protocol import types as protocol
from instancer.util.logger import logger


SEPARATOR = ';'
KIND_TO_PORT = {
    protocol.ExposeKind.HTTP: config.TRAEFIK_HTTP_PORT,
    protocol.ExposeKind.HTTPS: config.TRAEFIK_HTTPS_PORT,
    protocol.ExposeKind.TCP: config.TRAEFIK_TCP_PORT,
    protocol.ExposeKind.TCP_SSL: config.TRAEFIK_TCP_PORT,
}


# a plain tcp endpoint's port until the proxy's published port is known
UNPUBLISHED_PORT = 0
# exposes the tcplog proxy carries, when there is one
PROXIED_KINDS = frozenset({protocol.ExposeKind.TCP, protocol.ExposeKind.TCP_SSL})
# exposes it carries in HTTP mode, logging request bodies (HTTPLOG_ENABLED)
HTTP_KINDS = frozenset({protocol.ExposeKind.HTTP, protocol.ExposeKind.HTTPS})


def coerce_tcp_exposes(exposes: list[protocol.InstancerExpose]) -> None:
    """Serve tcp exposes as tcp-ssl, unless plain TCP is set up (TCP_PORT_RANGE)."""
    if config.plain_tcp_enabled:
        return
    for exp in exposes:
        if exp.kind != protocol.ExposeKind.TCP:
            continue
        exp.kind = protocol.ExposeKind.TCP_SSL


def endpoint_port(kind: protocol.ExposeKind) -> int:
    if kind == protocol.ExposeKind.TCP and config.plain_tcp_enabled:
        return UNPUBLISHED_PORT
    return KIND_TO_PORT[kind]


def expose_host(expose: protocol.InstancerExpose, instance_id: str) -> str:
    return f'{expose.host_prefix}-{instance_id}.{config.INSTANCES_HOST}'.replace(SEPARATOR, '')


def build_exposed_hostnames(exposes: list[protocol.InstancerExpose], instance_id: str) -> list[dict]:
    coerce_tcp_exposes(exposes)

    result: list[dict] = []
    for expose in exposes:
        entry: dict = {
            'kind': str(expose.kind),
            'hostPrefix': expose.host_prefix,
            'host': expose_host(expose, instance_id),
            # plain tcp ports are picked by Docker when the instance starts
            'port': endpoint_port(expose.kind) or None,
            'containerName': expose.container_name,
            'containerPort': expose.container_port,
        }
        if expose.title is not None:
            entry['title'] = expose.title
        result.append(entry)
    return result


def expose_ports(  # noqa: PLR0913
    labels: dict[str, str],
    svc_name: str,
    exposes: dict[str, list[protocol.InstancerExpose]],  # container: exposes
    instance_id: str,
    routing_network: str | None,
    global_indices: list[int],
    *,
    tcp_via_proxy: bool = False,
    http_via_proxy: bool = False,
) -> tuple[list[str], list[protocol.RCTFInstanceDetails.Endpoint]]:
    """Traefik labels for a container's exposes, and the endpoints players get.

    With `tcp_via_proxy`, tcp-ssl exposes get no Traefik labels here: Traefik
    routes them to the container's tcplog proxy instead (`tcplog_proxy`); so do
    http and https exposes with `http_via_proxy`. The endpoints and the
    exposed-* labels are the same either way. Plain tcp
    exposes never get Traefik labels: the proxy publishes a host port for them,
    and their endpoints carry UNPUBLISHED_PORT until `apply_published_ports`.
    """
    to_expose = exposes.get(svc_name, [])
    coerce_tcp_exposes(to_expose)

    labels[ContainerLabels.EXPOSED_KINDS] = SEPARATOR.join(k.kind for k in to_expose)
    labels[ContainerLabels.EXPOSED_INDICES] = SEPARATOR.join(str(i) for i in global_indices)
    if not to_expose or not routing_network:
        labels[ContainerLabels.EXPOSED_HOSTNAMES] = ''
        return [], []

    hosts: list[str] = []
    exposed: list[protocol.RCTFInstanceDetails.Endpoint] = []

    # with nothing for Traefik to route here, leave the container out of
    # Traefik altogether, or it would get a default HTTP router
    routed_elsewhere = set(PROXIED_KINDS if tcp_via_proxy else {protocol.ExposeKind.TCP})
    if http_via_proxy:
        routed_elsewhere |= HTTP_KINDS
    if any(expose.kind not in routed_elsewhere for expose in to_expose):
        labels['traefik.enable'] = 'true'
        labels['traefik.docker.network'] = routing_network

    for i, expose in enumerate(to_expose):
        router_name = f'{config.PREFIX}-{instance_id}-{svc_name}-{i}'
        host = expose_host(expose, instance_id)

        hosts.append(host)
        exposed.append(
            protocol.RCTFInstanceDetails.Endpoint(
                kind=expose.kind,
                host=host,
                port=endpoint_port(expose.kind),
            )
        )

        match expose.kind:
            # plain tcp: published by the tcplog proxy (`tcplog_proxy`)
            case protocol.ExposeKind.TCP:
                pass

            case protocol.ExposeKind.TCP_SSL if tcp_via_proxy:
                pass

            case protocol.ExposeKind.TCP_SSL:
                labels[f'traefik.tcp.routers.{router_name}.rule'] = f'HostSNI(`{host}`)'
                labels[f'traefik.tcp.routers.{router_name}.entrypoints'] = config.TRAEFIK_TCP_ENTRYPOINT
                labels[f'traefik.tcp.routers.{router_name}.service'] = router_name
                labels[f'traefik.tcp.routers.{router_name}.tls'] = 'true'
                labels[f'traefik.tcp.services.{router_name}.loadbalancer.server.port'] = str(expose.container_port)

            case protocol.ExposeKind.HTTP | protocol.ExposeKind.HTTPS if http_via_proxy:
                pass

            case protocol.ExposeKind.HTTP | protocol.ExposeKind.HTTPS:
                http_labels(labels, router_name, host, expose, exposes, expose.container_port)

    labels[ContainerLabels.EXPOSED_HOSTNAMES] = SEPARATOR.join(hosts)
    return hosts, exposed


def http_labels(
    labels: dict[str, str],
    router_name: str,
    host: str,
    expose: protocol.InstancerExpose,
    exposes: dict[str, list[protocol.InstancerExpose]],
    port: int,
) -> None:
    """Traefik's router and service labels for an http or https expose, served from `port`."""
    https = expose.kind == protocol.ExposeKind.HTTPS
    labels[f'traefik.http.routers.{router_name}.rule'] = f'Host(`{host}`)'
    labels[f'traefik.http.routers.{router_name}.entrypoints'] = (
        config.TRAEFIK_HTTPS_ENTRYPOINT if https else config.TRAEFIK_HTTP_ENTRYPOINT
    )
    if https:
        labels[f'traefik.http.routers.{router_name}.tls'] = 'true'
    labels[f'traefik.http.routers.{router_name}.service'] = router_name
    labels[f'traefik.http.services.{router_name}.loadbalancer.server.port'] = str(port)
    if not https:
        return

    has_http_expose = any(
        any(exp.kind == protocol.ExposeKind.HTTP and exp.host_prefix == expose.host_prefix for exp in k)
        for k in exposes.values()
    )
    if not has_http_expose:
        redirect_router_name = f'{router_name}-redirect'
        labels[f'traefik.http.routers.{redirect_router_name}.rule'] = f'Host(`{host}`)'
        labels[f'traefik.http.routers.{redirect_router_name}.entrypoints'] = config.TRAEFIK_HTTP_ENTRYPOINT
        labels[f'traefik.http.routers.{redirect_router_name}.middlewares'] = (
            config.TRAEFIK_PERMANENT_REDIRECT_MIDDLEWARE_NAME
        )


TCPLOG_FIRST_PORT = 10000


def tcplog_proxy(  # noqa: PLR0913
    svc_name: str,
    exposes: dict[str, list[protocol.InstancerExpose]],
    instance_id: str,
    routing_network: str,
    target_host: str,
    *,
    tcp_via_proxy: bool = True,
    http_via_proxy: bool = False,
) -> tuple[dict[str, str], list[dict]]:
    """Traefik labels and routes for the tcplog proxy in front of a container.

    Each tcp-ssl expose keeps its router name and hostname, but Traefik sends
    it to the proxy, with a PROXY v2 header carrying the player's address
    (through the TCPLOG_SERVERS_TRANSPORT serversTransport); the
    proxy listens on its own port per expose and forwards to the container.

    Plain tcp exposes get a route too, with `proxyProtocol: false` since players
    connect straight to it, and no Traefik labels: the caller publishes their
    listen ports on the host (`plain_tcp_listen_ports`).

    With `http_via_proxy`, http and https exposes get an HTTP-mode route: Traefik's
    HTTP router sends them to the proxy, which logs request bodies on the way.
    Returns no routes when the container has nothing for the proxy to carry.
    """
    labels: dict[str, str] = {}
    routes: list[dict] = []
    for i, expose in enumerate(exposes.get(svc_name, [])):
        host = expose_host(expose, instance_id)
        listen = TCPLOG_FIRST_PORT + i
        target = f'{target_host}:{expose.container_port}'

        router_name = f'{config.PREFIX}-{instance_id}-{svc_name}-{i}'

        if expose.kind in HTTP_KINDS:
            if http_via_proxy:
                http_labels(labels, router_name, host, expose, exposes, listen)
                routes.append({'listen': listen, 'target': target, 'host': host, 'mode': 'http'})
            continue
        if not tcp_via_proxy:
            continue
        if expose.kind == protocol.ExposeKind.TCP and config.plain_tcp_enabled:
            routes.append({'listen': listen, 'target': target, 'host': host, 'proxyProtocol': False})
            continue
        if expose.kind not in PROXIED_KINDS:
            continue

        labels[f'traefik.tcp.routers.{router_name}.rule'] = f'HostSNI(`{host}`)'
        labels[f'traefik.tcp.routers.{router_name}.entrypoints'] = config.TRAEFIK_TCP_ENTRYPOINT
        labels[f'traefik.tcp.routers.{router_name}.service'] = router_name
        labels[f'traefik.tcp.routers.{router_name}.tls'] = 'true'
        labels[f'traefik.tcp.services.{router_name}.loadbalancer.server.port'] = str(listen)
        if config.TCPLOG_SERVERS_TRANSPORT:
            labels[f'traefik.tcp.services.{router_name}.loadbalancer.serversTransport'] = (
                config.TCPLOG_SERVERS_TRANSPORT
            )
        else:
            # deprecated in Traefik 3, for setups without the serversTransport file
            labels[f'traefik.tcp.services.{router_name}.loadbalancer.proxyProtocol.version'] = '2'
        routes.append({'listen': listen, 'target': target, 'host': host})

    if labels:
        labels['traefik.enable'] = 'true'
        labels['traefik.docker.network'] = routing_network
    return labels, routes


def plain_tcp_listen_ports(routes: list[dict]) -> dict[str, int]:
    """Public host -> proxy listen port, for the plain tcp routes of `tcplog_proxy`."""
    return {route['host']: route['listen'] for route in routes if route.get('proxyProtocol') is False}


def encode_published(listen_ports: dict[str, int]) -> str:
    return SEPARATOR.join(f'{host}={port}' for host, port in listen_ports.items())


def published_ports(details: list[dict]) -> dict[str, int]:
    """Public host -> the host port Docker published it on, from containers' inspect data.

    Reads the tcplog proxies' TCP_PUBLISHED label and their port bindings. A
    route that isn't bound (yet) is left out.
    """
    result: dict[str, int] = {}
    for detail in details:
        raw = (detail.get('Config', {}).get('Labels') or {}).get(ContainerLabels.TCP_PUBLISHED, '')
        if not raw:
            continue
        bindings = (detail.get('NetworkSettings') or {}).get('Ports') or {}
        for item in raw.split(SEPARATOR):
            host, _, listen = item.rpartition('=')
            bound = bindings.get(f'{listen}/tcp') or []
            if host and bound and str(bound[0].get('HostPort', '')).isdigit():
                result[host] = int(bound[0]['HostPort'])
    return result


def apply_published_ports(
    endpoints: list[protocol.RCTFInstanceDetails.Endpoint], ports: dict[str, int]
) -> list[protocol.RCTFInstanceDetails.Endpoint]:
    """Plain tcp endpoints with their published host port filled in."""
    return [
        endpoint.model_copy(update={'port': ports[endpoint.host]})
        if endpoint.kind == protocol.ExposeKind.TCP and endpoint.host in ports
        else endpoint
        for endpoint in endpoints
    ]


def extract_exposes(labels: dict[str, str]) -> list[tuple[int, protocol.RCTFInstanceDetails.Endpoint]]:
    raw_exposed_kinds = labels.get(ContainerLabels.EXPOSED_KINDS, '')
    raw_exposed_hosts = labels.get(ContainerLabels.EXPOSED_HOSTNAMES, '')
    if not raw_exposed_kinds or not raw_exposed_hosts:
        return []

    exposed_kinds = raw_exposed_kinds.split(SEPARATOR)
    exposed_hosts = raw_exposed_hosts.split(SEPARATOR)
    if len(exposed_hosts) != len(exposed_kinds):
        logger.warning(f'Exposed hosts and kinds count mismatch: {len(exposed_hosts)=} {len(exposed_kinds)=}')
        return []

    raw_indices = labels.get(ContainerLabels.EXPOSED_INDICES, '')
    indices = [int(i) for i in raw_indices.split(SEPARATOR)] if raw_indices else []
    if len(indices) != len(exposed_hosts):
        indices = list(range(len(exposed_hosts)))

    result: list[tuple[int, protocol.RCTFInstanceDetails.Endpoint]] = []
    for index, kind, host in zip(indices, exposed_kinds, exposed_hosts, strict=True):
        kind_mapped = protocol.ExposeKind(kind)
        result.append(
            (
                index,
                protocol.RCTFInstanceDetails.Endpoint(
                    kind=kind_mapped,
                    host=host,
                    port=endpoint_port(kind_mapped),
                ),
            )
        )

    return result
