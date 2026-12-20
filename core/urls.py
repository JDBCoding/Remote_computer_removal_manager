from django.urls import path
from . import views, updates, feedback


urlpatterns = [
    path('software-updates/', updates.update_status, name='software_updates'),
    path('contact/', feedback.contact, name='contact'),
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

