from django.conf import settings
from rest_framework.permissions import BasePermission


class HasAPIKey(BasePermission):

    def has_permission(self, request, view):
        provided_key = request.headers.get("X-API-Key")

        configured_key = settings.API_KEY

        return bool(
            configured_key
            and provided_key
            and secrets_compare(provided_key, configured_key)
        )


def secrets_compare(provided, configured):
    import hmac

    return hmac.compare_digest(provided, configured)