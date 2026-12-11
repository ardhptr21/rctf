import orjson
import pytest

from instancer.core.config import config
from instancer.core.instancer.const import ContainerLabels
from instancer.core.instancer.traefik import (
    UNPUBLISHED_PORT,
    apply_published_ports,
    encode_published,
    expose_ports,
    extract_exposes,
    plain_tcp_listen_ports,
    published_ports,
    tcplog_proxy,
)
from instancer.protocol import types as protocol


def make_exposes(tcp_kind: protocol.ExposeKind = protocol.ExposeKind.TCP) -> dict[str, list[protocol.InstancerExpose]]:
    def expose(kind: protocol.ExposeKind, prefix: str, port: int) -> protocol.InstancerExpose:
        return protocol.InstancerExpose.model_validate(
            {'kind': kind, 'hostPrefix': prefix, 'containerName': 'app', 'containerPort': port}
        )

    return {'app': [expose(tcp_kind, 'shell', 1337), expose(protocol.ExposeKind.HTTP, 'web', 80)]}


def tcp_labels(labels: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in labels.items() if key.startswith('traefik.tcp.')}


def test_direct_routing_puts_tcp_labels_on_the_container() -> None:
    labels: dict[str, str] = {}
    expose_ports(labels, 'app', make_exposes(), 'abc123', 'ti-abc123-routing-0', [0, 1])
    assert labels['traefik.enable'] == 'true'
    assert tcp_labels(labels)


def test_proxy_routing_moves_tcp_labels_to_the_proxy() -> None:
    exposes = make_exposes()
    labels: dict[str, str] = {}
    _, endpoints = expose_ports(labels, 'app', exposes, 'abc123', 'ti-abc123-routing-0', [0, 1], tcp_via_proxy=True)

    # the container keeps its HTTP route and its endpoints, but no TCP route
    assert not tcp_labels(labels)
    assert labels['traefik.enable'] == 'true'
    assert [endpoint.kind for endpoint in endpoints] == [protocol.ExposeKind.TCP_SSL, protocol.ExposeKind.HTTP]
    assert [endpoint for _, endpoint in extract_exposes(labels)] == endpoints

    proxy_labels, routes = tcplog_proxy('app', exposes, 'abc123', 'ti-abc123-routing-0', 'ti-chall-app-abc123')
    router = 'ti-abc123-app-0'
    host = 'shell-abc123.instances.example.com'
    assert proxy_labels[f'traefik.tcp.routers.{router}.rule'] == f'HostSNI(`{host}`)'
    assert proxy_labels[f'traefik.tcp.routers.{router}.tls'] == 'true'
    assert proxy_labels[f'traefik.tcp.services.{router}.loadbalancer.server.port'] == '10000'
    assert proxy_labels[f'traefik.tcp.services.{router}.loadbalancer.serversTransport'] == 'tcplog@file'
    assert f'traefik.tcp.services.{router}.loadbalancer.proxyProtocol.version' not in proxy_labels
    assert proxy_labels['traefik.docker.network'] == 'ti-abc123-routing-0'
    assert routes == [{'listen': 10000, 'target': 'ti-chall-app-abc123:1337', 'host': host}]
    assert orjson.loads(orjson.dumps(routes)) == routes


def test_proxy_without_servers_transport_uses_the_service_label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, 'TCPLOG_SERVERS_TRANSPORT', '')
    proxy_labels, _ = tcplog_proxy('app', make_exposes(protocol.ExposeKind.TCP_SSL), 'abc123', 'net', 'target')
    service = 'traefik.tcp.services.ti-abc123-app-0.loadbalancer'
    assert proxy_labels[f'{service}.proxyProtocol.version'] == '2'
    assert f'{service}.serversTransport' not in proxy_labels


def test_tcp_only_container_is_left_out_of_traefik() -> None:
    exposes = {'app': make_exposes()['app'][:1]}
    labels: dict[str, str] = {}
    expose_ports(labels, 'app', exposes, 'abc123', 'ti-abc123-routing-0', [0], tcp_via_proxy=True)
    assert 'traefik.enable' not in labels
    assert labels[ContainerLabels.EXPOSED_HOSTNAMES] == 'shell-abc123.instances.example.com'


def test_no_tcp_exposes_means_no_proxy() -> None:
    exposes = {'app': make_exposes()['app'][1:]}
    assert tcplog_proxy('app', exposes, 'abc123', 'net', 'target') == ({}, [])


@pytest.fixture
def plain_tcp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, 'TCP_PORT_RANGE', '20000-20999')


@pytest.mark.usefixtures('plain_tcp')
def test_plain_tcp_stays_tcp_with_no_traefik_route() -> None:
    labels: dict[str, str] = {}
    _, endpoints = expose_ports(
        labels, 'app', make_exposes(), 'abc123', 'ti-abc123-routing-0', [0, 1], tcp_via_proxy=True
    )

    # only the HTTP expose is routed by Traefik
    assert not tcp_labels(labels)
    assert labels['traefik.enable'] == 'true'
    assert [(endpoint.kind, endpoint.port) for endpoint in endpoints] == [
        (protocol.ExposeKind.TCP, UNPUBLISHED_PORT),
        (protocol.ExposeKind.HTTP, 80),
    ]
    assert [endpoint for _, endpoint in extract_exposes(labels)] == endpoints


@pytest.mark.usefixtures('plain_tcp')
def test_plain_tcp_route_skips_the_proxy_header_and_traefik() -> None:
    exposes = {'app': make_exposes()['app'][:1]}
    proxy_labels, routes = tcplog_proxy('app', exposes, 'abc123', 'ti-abc123-routing-0', 'ti-chall-app-abc123')

    host = 'shell-abc123.instances.example.com'
    assert proxy_labels == {}
    assert routes == [{'listen': 10000, 'target': 'ti-chall-app-abc123:1337', 'host': host, 'proxyProtocol': False}]
    assert plain_tcp_listen_ports(routes) == {host: 10000}
    assert encode_published(plain_tcp_listen_ports(routes)) == f'{host}=10000'


@pytest.mark.usefixtures('plain_tcp')
def test_plain_and_ssl_tcp_share_one_proxy() -> None:
    def expose(kind: protocol.ExposeKind, prefix: str) -> protocol.InstancerExpose:
        return protocol.InstancerExpose.model_validate(
            {'kind': kind, 'hostPrefix': prefix, 'containerName': 'app', 'containerPort': 1337}
        )

    exposes = {'app': [expose(protocol.ExposeKind.TCP, 'raw'), expose(protocol.ExposeKind.TCP_SSL, 'tls')]}
    proxy_labels, routes = tcplog_proxy('app', exposes, 'abc123', 'net', 'target')

    assert [route.get('proxyProtocol', True) for route in routes] == [False, True]
    assert [route['listen'] for route in routes] == [10000, 10001]
    # Traefik routes only the tcp-ssl one
    assert proxy_labels['traefik.tcp.routers.ti-abc123-app-1.rule'] == 'HostSNI(`tls-abc123.instances.example.com`)'
    assert not any('ti-abc123-app-0' in key for key in proxy_labels)


def test_published_ports_are_read_from_the_proxy() -> None:
    host = 'shell-abc123.instances.example.com'
    proxy = {
        'Config': {'Labels': {ContainerLabels.TCP_PUBLISHED: f'{host}=10000;other-abc123.example.com=10001'}},
        'NetworkSettings': {'Ports': {'10000/tcp': [{'HostIp': '0.0.0.0', 'HostPort': '20042'}], '10001/tcp': None}},
    }
    challenge = {'Config': {'Labels': {}}, 'NetworkSettings': {'Ports': {}}}

    # the unbound route is left out
    assert published_ports([challenge, proxy]) == {host: 20042}

    endpoints = [
        protocol.RCTFInstanceDetails.Endpoint(kind=protocol.ExposeKind.TCP, host=host, port=UNPUBLISHED_PORT),
        protocol.RCTFInstanceDetails.Endpoint(kind=protocol.ExposeKind.HTTP, host=host, port=80),
    ]
    assert [endpoint.port for endpoint in apply_published_ports(endpoints, {host: 20042})] == [20042, 80]


def test_without_a_port_range_tcp_is_served_as_tcp_ssl() -> None:
    assert not config.plain_tcp_enabled
    _, routes = tcplog_proxy('app', make_exposes(), 'abc123', 'net', 'target')
    assert [route.get('proxyProtocol', True) for route in routes] == [True]


def http_exposes() -> dict[str, list[protocol.InstancerExpose]]:
    def expose(kind: protocol.ExposeKind, prefix: str, port: int) -> protocol.InstancerExpose:
        return protocol.InstancerExpose.model_validate(
            {'kind': kind, 'hostPrefix': prefix, 'containerName': 'app', 'containerPort': port}
        )

    return {'app': [expose(protocol.ExposeKind.HTTPS, 'web', 8080), expose(protocol.ExposeKind.HTTP, 'plain', 80)]}


def test_http_via_proxy_moves_http_labels_to_the_proxy() -> None:
    exposes = http_exposes()
    labels: dict[str, str] = {}
    _, endpoints = expose_ports(
        labels, 'app', exposes, 'abc123', 'ti-abc123-routing-0', [0, 1], tcp_via_proxy=True, http_via_proxy=True
    )

    # the container is left out of Traefik; players get the same endpoints
    assert 'traefik.enable' not in labels
    assert not [key for key in labels if key.startswith('traefik.http.')]
    assert [endpoint.kind for endpoint in endpoints] == [protocol.ExposeKind.HTTPS, protocol.ExposeKind.HTTP]

    proxy_labels, routes = tcplog_proxy(
        'app', exposes, 'abc123', 'ti-abc123-routing-0', 'ti-chall-app-abc123', http_via_proxy=True
    )
    https_router = 'ti-abc123-app-0'
    http_router = 'ti-abc123-app-1'
    assert proxy_labels[f'traefik.http.routers.{https_router}.rule'] == 'Host(`web-abc123.instances.example.com`)'
    assert proxy_labels[f'traefik.http.routers.{https_router}.tls'] == 'true'
    assert proxy_labels[f'traefik.http.services.{https_router}.loadbalancer.server.port'] == '10000'
    # an https expose without an http one redirects plain http to https
    assert f'traefik.http.routers.{https_router}-redirect.middlewares' in proxy_labels
    assert proxy_labels[f'traefik.http.services.{http_router}.loadbalancer.server.port'] == '10001'
    assert f'traefik.http.routers.{http_router}.tls' not in proxy_labels
    assert proxy_labels['traefik.enable'] == 'true'
    assert routes == [
        {
            'listen': 10000,
            'target': 'ti-chall-app-abc123:8080',
            'host': 'web-abc123.instances.example.com',
            'mode': 'http',
        },
        {
            'listen': 10001,
            'target': 'ti-chall-app-abc123:80',
            'host': 'plain-abc123.instances.example.com',
            'mode': 'http',
        },
    ]


def test_http_proxy_alone_leaves_tcp_routing_on_the_container() -> None:
    exposes = make_exposes(protocol.ExposeKind.TCP_SSL)
    labels: dict[str, str] = {}
    expose_ports(labels, 'app', exposes, 'abc123', 'net', [0, 1], http_via_proxy=True)
    assert tcp_labels(labels)
    assert not [key for key in labels if key.startswith('traefik.http.')]

    proxy_labels, routes = tcplog_proxy(
        'app', exposes, 'abc123', 'net', 'target', tcp_via_proxy=False, http_via_proxy=True
    )
    assert not tcp_labels(proxy_labels)
    assert [route['mode'] for route in routes] == ['http']


def test_http_direct_routing_is_unchanged() -> None:
    labels: dict[str, str] = {}
    expose_ports(labels, 'app', http_exposes(), 'abc123', 'net', [0, 1])
    assert labels['traefik.http.services.ti-abc123-app-0.loadbalancer.server.port'] == '8080'
    assert labels['traefik.http.routers.ti-abc123-app-0.tls'] == 'true'
    assert labels['traefik.http.services.ti-abc123-app-1.loadbalancer.server.port'] == '80'
