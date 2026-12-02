from django.urls import path
from . import views

urlpatterns = [
    path(
        "health/",
        views.health_check,
        name="health_check"
    ),
    path(
        "endpoints/",
        views.WebhookEndpointListCreateView.as_view(),
        name="endpoint-list-create"
    ),
    path(
        "endpoints/<int:pk>/",
        views.WebhookEndpointDetailView.as_view(),
        name="endpoint-detail"
    ),
    path(
        "endpoints/<int:pk>/deactivate/",
        views.WebhookEndpointDeactivateView.as_view(),
        name="endpoint-deactivate"
    ),
    path("events/", views.EventPublishView.as_view(), name="event-publish"),
    path(
    "deliveries/<int:pk>/replay/",
    views.DeliveryReplayView.as_view(),
    name="delivery-replay",
    ),
    path(
    "deliveries/",
    views.DeliveryListView.as_view(),
    name="delivery-list",
    ),
    path(
        "deliveries/<int:pk>/",
        views.DeliveryDetailView.as_view(),
        name="delivery-detail",
    ),
    path(
        "stats/",
        views.DeliveryStatsView.as_view(),
        name="delivery-stats",
    ),
]