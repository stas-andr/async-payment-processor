class IdempotencyConflict(Exception):
    pass


class PaymentNotFound(Exception):
    pass


class WebhookDeliveryError(Exception):
    pass
