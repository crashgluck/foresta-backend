from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (ManifestView, LayerView, PreferenceView, WeatherView, SatelliteView,
    TerrainTileView, ProfileView, JobViewSet, ScenarioViewSet, SatelliteImageView, VectorDatasetView, FireContextView)
from .imports import UploadView
from .vector_views import VectorLayerView, VectorLayerCreateView, VectorFeatureCreateView, VectorFeatureView
from .administration import TerritorialAdminView, TerritorialAdminAction, DatasetAdminAction
from .interactive_views import InteractiveSceneView
from .interactive_business import InteractiveSearchView, InteractiveParcelView, InteractiveBuildingView

router = DefaultRouter()
router.register('jobs', JobViewSet, basename='territorial-jobs')
router.register('scenarios', ScenarioViewSet, basename='territorial-scenarios')
urlpatterns = [
    path('interactive/search/', InteractiveSearchView.as_view()),
    path('interactive/parcels/<int:parcel_id>/', InteractiveParcelView.as_view()),
    path('interactive/buildings/<str:feature_id>/', InteractiveBuildingView.as_view()),
    path('interactive/manifest/', InteractiveSceneView.as_view(), name='interactive-forest-manifest'),
    path('interactive/resources/<str:resource>/', InteractiveSceneView.as_view(), name='interactive-forest-resource'),
    path('admin/', TerritorialAdminView.as_view()),
    path('admin/datasets/<uuid:dataset_id>/', DatasetAdminAction.as_view()),
    path('admin/<str:action>/', TerritorialAdminAction.as_view()),
    path('manifest/', ManifestView.as_view()),
    path('layers/<str:layer>/', LayerView.as_view()),
    path('preferences/', PreferenceView.as_view()),
    path('weather/', WeatherView.as_view()),
    path('satellite/', SatelliteView.as_view()),
    path('terrain/<uuid:dataset_id>/<int:z>/<int:x>/<int:y>/', TerrainTileView.as_view()),
    path('profile/', ProfileView.as_view()),
    path('fire-context/', FireContextView.as_view()),
    path('uploads/', UploadView.as_view()),
    path('vectors/', VectorLayerCreateView.as_view()),
    path('vectors/<uuid:dataset_id>/', VectorLayerView.as_view()),
    path('vectors/<uuid:dataset_id>/features/', VectorFeatureCreateView.as_view()),
    path('vectors/<uuid:dataset_id>/features/<str:feature_id>/', VectorFeatureView.as_view()),
    path('imagery/<uuid:dataset_id>/<str:product>/', SatelliteImageView.as_view()),
    path('', include(router.urls)),
]
