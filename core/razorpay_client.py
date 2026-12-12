import hmac
import hashlib
import requests
from django.conf import settings


class RazorpayService:
    @staticmethod
    def get_client():
        try:
            import razorpay
            return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
        except ImportError:
            return None

    @classmethod
    def create_order(cls, amount_in_paise: int, receipt: str, notes: dict = None):
        client = cls.get_client()
        if client:
            return client.order.create({
                "amount": amount_in_paise,
                "currency": "INR",
                "receipt": receipt,
                "notes": notes or {}
            })

        # REST API fallback using requests
        url = "https://api.razorpay.com/v1/orders"
        payload = {
            "amount": amount_in_paise,
            "currency": "INR",
            "receipt": receipt,
            "notes": notes or {}
        }
        response = requests.post(
            url,
            json=payload,
            auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
        )
        if response.status_code not in (200, 201):
            raise Exception(f"Razorpay order creation failed: {response.text}")
        return response.json()

    @classmethod
    def verify_signature(cls, order_id: str, payment_id: str, signature: str) -> bool:
        client = cls.get_client()
        if client:
            try:
                client.utility.verify_payment_signature({
                    'razorpay_order_id': order_id,
                    'razorpay_payment_id': payment_id,
                    'razorpay_signature': signature
                })
                return True
            except Exception:
                return False

        message = f"{order_id}|{payment_id}"
        generated_signature = hmac.new(
            settings.RAZORPAY_KEY_SECRET.encode('utf-8'),
            message.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(generated_signature, signature)
