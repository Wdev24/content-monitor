"""
Custom DRF exception handler.

Wraps the default handler so all error responses share a consistent shape:

    {
        "error": true,
        "detail": "...",        # or a dict/list for validation errors
        "status_code": 400
    }

This makes client-side error handling predictable.
"""

from rest_framework.response import Response
from rest_framework.views import exception_handler


def custom_exception_handler(exc, context):
    response = exception_handler(exc, context)

    if response is not None:
        response.data = {
            "error": True,
            "detail": response.data,
            "status_code": response.status_code,
        }

    return response
