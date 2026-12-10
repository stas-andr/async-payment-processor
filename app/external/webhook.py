import ipaddress
import socket
from asyncio import sleep
from uuid import UUID

import aiohttp
from aiohappyeyeballs import AddrInfoType
from yarl import URL

from app.core.entities.payment import PaymentDetails
from app.core.exceptions import WebhookDeliveryError


def public_socket(address_info: AddrInfoType) -> socket.socket:
    family, kind, protocol, _, address = address_info
    ip = ipaddress.ip_address(address[0])
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise WebhookDeliveryError("Webhook address is restricted")
    return socket.socket(family, kind, protocol)


class HttpWebhookSender:
    def __init__(self, client: aiohttp.ClientSession) -> None:
        self.client = client

    async def send(self, event_id: UUID, payment: PaymentDetails) -> None:
        for attempt in range(3):
            try:
                await self._send_once(event_id, payment)
                return
            except WebhookDeliveryError:
                if attempt == 2:
                    raise
                await sleep(2**attempt)

    async def _send_once(self, event_id: UUID, payment: PaymentDetails) -> None:
        url = URL(payment.webhook_url)
        if url.scheme not in {"http", "https"} or not url.host or url.user is not None:
            raise WebhookDeliveryError("Invalid webhook URL")
        payload = {
            "event_id": str(event_id),
            "payment_id": str(payment.payment_id),
            "status": payment.status.value,
            "processed_at": payment.processed_at.isoformat()
            if payment.processed_at
            else None,
        }
        try:
            async with self.client.post(
                url, json=payload, allow_redirects=False
            ) as response:
                if not 200 <= response.status < 300:
                    raise WebhookDeliveryError(
                        f"Webhook returned HTTP {response.status}"
                    )
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise WebhookDeliveryError("Webhook request failed") from exc
