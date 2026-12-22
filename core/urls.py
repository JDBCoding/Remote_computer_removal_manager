from django.urls import path
from . import views, updates, feedback, packages, workspace, connectors


urlpatterns = [
    path("connectors/", connectors.connector_home, name="connector_home"),
    path("connectors/hirf-preview/", connectors.connector_hirf_preview, name="connector_hirf_preview"),
    path("connectors/add/", connectors.connector_edit, name="connector_add"),
    path("connectors/<uuid:pk>/edit/", connectors.connector_edit, name="connector_edit"),
    path("connectors/<uuid:pk>/flag/", connectors.connector_flag, name="connector_flag"),
    path('software-updates/', updates.update_status, name='software_updates'),
    path('contact/', feedback.contact, name='contact'),
    path('workspace/', workspace.workspace, name='workspace'),
    path('packages/<int:package_id>/workspace/', workspace.workspace, name='package_workspace'),
    path('packages/', packages.package_list, name='package_list'),
    path('packages/new/', packages.package_edit, name='package_create'),
    path('packages/<int:pk>/', packages.package_detail, name='package_detail'),
    path('packages/<int:pk>/edit/', packages.package_edit, name='package_edit'),
    path('packages/<int:pk>/history/', packages.package_history, name='package_history'),
    path('packages/<int:package_id>/plan/', views.planning_request_create, name='package_plan'),
    path('', views.home, name='home'),
    path("how-to-use/", views.how_to_use, name="how_to_use"),
    path("part/<str:pk>/flag/", views.flag_part, name="flag_part"),
    path('add/', views.add_part, name='add_part'),
    path('edit/<str:pk>/', views.edit_part, name='edit_part'),
    path("edit/<str:pk>/add-location/", views.add_install_location, name="add_install_location"),
    path('requirement/<int:pk>/edit/', views.requirement_edit, name='requirement_edit'),
    path('part/<str:part_number>/requirements/', views.edit_requirements, name='edit_requirements'),
    path('part/<str:pk>/requirements/add/', views.add_requirement, name='add_requirement'),
    path('planning/create/', views.planning_request_create, name='planning_request_create'),
   
    
]


