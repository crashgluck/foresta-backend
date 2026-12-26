from django.urls import path
from apps.iot.views import GateDetailView, GateHistoryView, GateListView, GatePulseView, UnsupportedRelayView

urlpatterns = []
for suffix in ['/', '']:
    urlpatterns += [
        path(f'components{suffix}', GateListView.as_view()),
        path(f'components/<int:component_id>{suffix}', GateDetailView.as_view()),
        path(f'components/<int:component_id>/pulse{suffix}', GatePulseView.as_view()),
        path(f'components/<int:component_id>/commands{suffix}', GateHistoryView.as_view()),
        path(f'components/<int:component_id>/on{suffix}', UnsupportedRelayView.as_view()),
        path(f'components/<int:component_id>/off{suffix}', UnsupportedRelayView.as_view()),
    ]
