"""Trust only configured ingress peers. Configure the WSGI server to ignore
untrusted forwarded scheme headers too. The edge must overwrite X-Forwarded-Proto
with one scheme and replace X-Forwarded-For or append the observed peer address.
Use only infrastructure-owned addresses in PSL_TRUSTED_PROXIES. Verify the last
hop, HTTPS redirect and client address through the real proxy before deployment.
"""
from ipaddress import ip_address

from django.conf import settings


def _address(raw):
    try:
        value = ip_address(raw.strip())
        return getattr(value, 'ipv4_mapped', None) or value
    except (AttributeError, ValueError):
        return None


def _trusted(peer):
    return peer is not None and any(peer in net for net in settings.PSL_TRUSTED_PROXIES)


def client_ip(request):
    peer = _address(request.META.get('REMOTE_ADDR'))
    if peer is None:
        return 'unknown'
    chain = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if _trusted(peer) and chain and len(chain) <= 2048:
        for raw in reversed(chain.split(',')):
            if not _trusted(peer):
                break
            previous = _address(raw)
            if previous is None:
                break
            peer = previous
    return str(peer)


class TrustedIngressMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        meta = request.META
        if not _trusted(_address(meta.get('REMOTE_ADDR'))):
            meta.pop('HTTP_X_FORWARDED_FOR', None)
            meta.pop('HTTP_X_FORWARDED_PROTO', None)
        elif meta.get('HTTP_X_FORWARDED_PROTO') not in ('http', 'https'):
            meta.pop('HTTP_X_FORWARDED_PROTO', None)
        return self.get_response(request)
