
from django.urls import path
from tracker.views import (
    RegisterView, DashboardView,
    TransactionCreateView, TransactionEditView, TransactionDeleteView, TransactionListView,
    GoalCreateView, GoalDeleteView,
    CategoryListView, CategoryDeleteView,
    export_transactions, report_form, chat_view, health_check,
)
from django.contrib.auth.views import LoginView, LogoutView

urlpatterns = [
    #Home Page
    path('', LoginView.as_view(
        template_name='tracker/login.html',
        redirect_authenticated_user=True   # 🔥 important
    ), name='home'),
    
    # Auth
    path('register/', RegisterView.as_view(), name='register'),
    path('login/', LoginView.as_view(template_name='tracker/login.html'), name='login'),
    path('logout/', LogoutView.as_view(next_page='login'), name='logout'),

    # Dashboard
    path('dashboard/', DashboardView.as_view(), name='dashboard'),

    # Transactions
    path('transaction/add/', TransactionCreateView.as_view(), name='transaction_add'),
    path('transaction/<int:pk>/edit/', TransactionEditView.as_view(), name='transaction_edit'),
    path('transaction/<int:pk>/delete/', TransactionDeleteView.as_view(), name='transaction_delete'),
    path('transactions/', TransactionListView.as_view(), name='transaction_list'),

    # Goals
    path('goal/add/', GoalCreateView.as_view(), name='goal_add'),
    path('goal/<int:pk>/delete/', GoalDeleteView.as_view(), name='goal_delete'),

    # Categories
    path('categories/', CategoryListView.as_view(), name='category_list'),
    path('category/<int:pk>/delete/', CategoryDeleteView.as_view(), name='category_delete'),

    # Reports
    path('report/',           report_form,          name='report_form'),
    path('generate-report/', export_transactions, name='export_transactions'),
    path('chat/', chat_view, name='chat'),
    path('health/', health_check, name='health'),
]