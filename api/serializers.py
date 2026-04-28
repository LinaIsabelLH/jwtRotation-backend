from django.utils import timezone
from django.conf import settings
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

class CustomTokenSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token= super().get_token(user)
        token["email"] = user.email
        token["account_tier"] = user.account_tier
        token["is_staff"] = user.is_staff

        # Expiration absolue de la session : 30 jours après le login
        token["session_exp"] = int(
            (timezone.now() + settings.MAX_SESSION_LIFETIME).timestamp()
        )
        return token