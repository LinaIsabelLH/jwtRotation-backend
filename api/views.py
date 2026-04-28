from django.conf import settings
from django.utils import timezone

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework.exceptions import ValidationError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from . import permissions
from . import serializers

# =========================
# UTILITAIRES
# =========================

def set_refresh_token_cookie(response, refresh_token):
    """
    Stocke le refresh token dans un cookie HttpOnly.
    Ce cookie sera automatiquement envoyé au backend par le navigateur
    si le frontend appelle l'API avec credentials: "include".
    """
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=False,   # True en production avec HTTPS
        samesite="Lax",
        path="/api/auth/",  # cookie envoyé uniquement sur ces routes
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        # durée de vie du cookie = durée du refresh token
    )


def delete_refresh_token_cookie(response):
    """
    Supprime le cookie côté navigateur.
    Important : Le path DOIT être le même que celui utilisé lors du set_cookie
    """
    response.delete_cookie(
        key="refresh_token",
        path="/api/auth/",
    )

# =========================
# VUES
# =========================

class CustomTokenView(TokenObtainPairView):
    """
    Vue de connexion.

    Rôle :
    - vérifie l'email et le mot de passe
    - génère un access token + un refresh token
    - met le refresh token dans un cookie HttpOnly
    - renvoie seulement l'access token dans le body JSON
    """
    serializer_class = serializers.CustomTokenSerializer
    permission_classes = [AllowAny]  # tout le monde peut se connecter
    authentication_classes = []      # pas besoin d'être déjà authentifié

    def post(self, request, *args, **kwargs):
        # Appelle la logique de login de SimpleJWT
        response = super().post(request, *args, **kwargs)

        # On récupère le refresh token généré
        refresh_token = response.data.get("refresh")

        if refresh_token:
            set_refresh_token_cookie(response, refresh_token)
            del response.data["refresh"] # On le supprime du JSON pour ne pas l'exposer au JS

        return response   # Le frontend reçoit uniquement l'access token


class CookieRefreshView(APIView):
    """
    Vue de refresh.

    Rôle :
    - lit le refresh token depuis le cookie HttpOnly
    - demande à Simple JWT de valider ce refresh token
    - renvoie un nouvel access token
    - si la rotation est activée, récupère aussi un nouveau refresh token
      et remplace le cookie
    """
    permission_classes = [AllowAny]  
    authentication_classes = []   

    def post(self, request):
        # 1. On récupère le refresh token depuis le cookie
        refresh_token = request.COOKIES.get("refresh_token")

        # 2. S’il n’y a pas de cookie, impossible de refresh 
        if not refresh_token:
            return Response(
                {"detail": "No refresh token"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        
        # 3. Vérification de la session maximale absolue
        try:
            # On transforme la chaîne refresh_token en objet RefreshToken (fourni par SimpleJWT)
            token = RefreshToken(refresh_token)
            # On récupère la date d’expiration globale de session
            session_exp = token.get("session_exp")

            # Si la session est non conforme
            if session_exp is None:
                response = Response(
                    {"detail": "Session expirée, veuillez vous reconnecter"},
                    status = status.HTTP_401_UNAUTHORIZED,
                )
                # On supprime le cookie côté navigateur
                delete_refresh_token_cookie(response)
                return response
            
            # On récupère l’heure actuelle en timestamp
            now_timestamp= int(timezone.now().timestamp())

            # Si maintenant est plus grand → la session est expirée
            if now_timestamp >= int(session_exp):
                try:
                    # On essaie de mettre le refresh token en liste noire.
                    token.blacklist()
                except TokenError:
                    pass  # Si le token est déjà blacklisté, on ignore l’erreur

                response= Response(
                    {"detail": "Session expirée, veuillez vous reconnecter"},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
                # On supprime le cookie côté navigateur
                delete_refresh_token_cookie(response)
                return response
        
        except TokenError:
            response = Response(
                {"detail": "Refresh token invalide ou expiré"},
                status = status.HTTP_401_UNAUTHORIZED,
            )
            delete_refresh_token_cookie(response)
            return response


        # 4. On donne l’ancien refresh token à SimpleJWT
        serializer = TokenRefreshSerializer(data={"refresh": refresh_token})

        try:
            # 1) Il vérifie le refresh token reçu (sa validité et son expiration)
            # 2) Il génère le nouvel access token
            # 3) SI rotation activée : il génère un nouveau refresh token aussi
            serializer.is_valid(raise_exception=True)

        except (TokenError, ValidationError):
            # Si token invalide, expiré, blacklisté ou données invalides
            response = Response(
                {"detail": "Refresh token invalide ou expiré"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
            # On supprime le cookie côté navigateur
            delete_refresh_token_cookie(response)
            return response

        # si tout est ok, on stocke les données validées par SimpleJWT 
        data = serializer.validated_data
 
        # On renvoie un NOUVEL access token
        response = Response(
            {"access": data["access"]},
            status=status.HTTP_200_OK,
        )

        # On récupère le nouveau refresh
        new_refresh_token = data.get("refresh")
        if new_refresh_token:
            # On remplace l'ancien cookie par le nouveau
            set_refresh_token_cookie(response, new_refresh_token)

        return response


class LogoutView(APIView):
    """
    Vue de déconnexion.

    Rôle :
    - récupère le refresh token depuis le cookie
    - le blacklist si possible
    - supprime le cookie côté navigateur
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        refresh_token = request.COOKIES.get("refresh_token")

        if refresh_token:
            try:
                token = RefreshToken(refresh_token)
                token.blacklist()
            except TokenError:
                # Le token est déjà invalide, expiré ou mal formé
                pass
            except AttributeError:
                # Cas où l'app blacklist n'est pas installée
                pass

        response = Response(
            {"message": "Déconnexion réussie"},
            status=status.HTTP_200_OK,
        )
        delete_refresh_token_cookie(response)
        return response


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def me_view(request):
    """
    Exemple de route protégée.
    Accessible uniquement avec un access token valide.
    """
    return Response({"message": "Bienvenu(e) dans votre profil."})


@api_view(["GET"])
@permission_classes([permissions.IsAdminUserCustom])
def admin_panel(request):
    """
    Réservé aux admins.
    """
    return Response({"message": "Bienvenu(e) dans le panneau d'administration."})


@api_view(["GET"])
@permission_classes([permissions.IsPremiumUser])
def premium_data(request):
    """
    Réservé aux utilisateurs PREMIUM et UNLIMITED.
    """
    return Response({"message": "Voici les données réservées aux membres Premium et Unlimited."})
