"""Run the public ASGI application behind explicitly trusted App Service proxies."""

from ipaddress import ip_network
import os

import uvicorn


def proxy_allowlist(value):
    entries = [item.strip() for item in value.split(",") if item.strip()]
    networks = [ip_network(item, strict=True) for item in entries]
    if not networks or any(network.prefixlen == 0 for network in networks):
        raise ValueError("Configure explicit trusted proxy addresses or networks")
    return ",".join(entries)


def main():
    proxies = proxy_allowlist(os.environ.get("FORWARDED_ALLOW_IPS", ""))
    uvicorn.run(
        "deploy.app_service:create_app",
        factory=True,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips=proxies,
        access_log=False,
    )


if __name__ == "__main__":
    main()
