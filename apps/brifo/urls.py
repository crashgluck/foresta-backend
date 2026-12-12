from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .views import SectorViewSet, ElementViewSet, IncidentViewSet, ConfigView, PreferenceView, TerritoryView, ExportView, PhotoView, DeploymentViewSet, MapPDFView
from .imports import ImportView

router=DefaultRouter()
router.register('sectors',SectorViewSet)
router.register('elements',ElementViewSet)
router.register('incidents',IncidentViewSet)
router.register('deployments',DeploymentViewSet)
urlpatterns=[path('',include(router.urls)),path('config/',ConfigView.as_view()),path('preferences/',PreferenceView.as_view()),
    path('territory/',TerritoryView.as_view()),path('export/',ExportView.as_view()),path('import/',ImportView.as_view()),path('photos/',PhotoView.as_view()),path('map-pdf/',MapPDFView.as_view())]
