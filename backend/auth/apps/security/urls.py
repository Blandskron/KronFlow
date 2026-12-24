from rest_framework.routers import DefaultRouter

from .views import SigningKeyViewSet

router = DefaultRouter()
router.register("signing-keys", SigningKeyViewSet, basename="signing-key")

urlpatterns = router.urls
