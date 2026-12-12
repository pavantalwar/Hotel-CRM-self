#django
from django.db.models import Max
from django.db import transaction
from django.conf import settings
import requests

#restframework
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

#local imports

class CustomPageNumberPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = 'page_size'  
    max_page_size = 100

    def get_paginated_response(self, data):
        return Response({
            'page': self.page.number,
            'next_page': self.get_next_link(),
            'prev_page': self.get_previous_link(),
            'count': self.page.paginator.count,
            'rows_per_page':self.page_size,
            'results': data
        })



def success_response(data=None, message="Success"):
    """
    Returns standardized success response dict.
    """
    return {
        "success": True,
        "message": message,
        "data": data
    }

def error_response(errors=None, message="Error"):
    """
    Returns standardized error response dict.
    """
    return {
        "success": False,
        "message": message,
        "errors": errors
    }





def extract_indexed_objects(prefix, data, files=None):
    import re
    from collections import defaultdict
    files = files or {}
    pattern = re.compile(rf'^{prefix}\[(\d+)\]\[(\w+)\]$')
    objects = defaultdict(dict)

    for key in list(data.keys()) + list(files.keys()):
        match = pattern.match(key)
        if match:
            idx, field = match.groups()
            value = data.get(key) if key in data else files.get(key)
            objects[int(idx)][field] = value
    return [v for k, v in sorted(objects.items())]



def flatten_errors(err):
    """
    Converts nested error dicts/lists into a human-readable string with field names.
    Example output:
    "name: This field is required., email: Enter a valid email address."
    """
    if isinstance(err, dict):
        messages = []
        for field, issues in err.items():
            if isinstance(issues, list):
                for issue in issues:
                    messages.append(f"{field}: {issue}")
            else:
                messages.append(f"{field}: {issues}")
        return ', '.join(messages)

    elif isinstance(err, list):
        return ', '.join(str(e) for e in err)

    elif isinstance(err, str):
        return err

    return str(err)  # Fallback


def send_otp_via_msg91(mobile,name=None):
    url = "https://control.msg91.com/api/v5/otp"
    payload = {
        "mobile": f"91{mobile}",
        "template_id": settings.OTP_TEMPLATE_ID,
        "authkey": settings.OTP_AUTH_KEY,
        "name":name
    }

    try:
        response = requests.post(url, json=payload)
        result = response.json()

        if result.get("type") == "error":
            raise Exception(result.get("message", "Failed to send OTP. Please try again later."))

        return True

    except requests.exceptions.RequestException as e:
        raise Exception(f"Network error while sending OTP: {str(e)}")


def verify_otp_via_msg91(mobile, otp):
    url = "https://control.msg91.com/api/v5/otp/verify"
    params = {
        "otp": otp,
        "mobile": f"91{mobile}"
    }
    headers = {
        "authkey": settings.OTP_AUTH_KEY
    }

    response = requests.get(url, headers=headers, params=params)
    result = response.json()

    if result.get("type") == "error":
        raise Exception(result.get("message", "Invalid OTP"))

    return True