"""
URL configuration for Hall_managemnet project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from django.shortcuts import render
from hall_management.views import dashboard, log_in, log_out, forgot_password, tester, user_create, users_page, delete_user, unlock_user, delete_record, New_booking , Expense_form , New_staff , New_inventory , New_inventory_category , Inventory_view , booking_view , Availability_view , Availability_events , Customers_view, Packages_view,Payments_view, Payment_form, Invoices_view, invoice_detail, Reports_view, Booking_history_view, Expenses_view, Staff_view, complain_box_view, Settings_view, export_booking_data ,download_payments_records,expense_data_download,export_reports_csv, verify_manager_email ,editbookingform ,view_booking ,edit_expenseform , view_expenseform , edit_inventory , view_inventory, edit_staff, view_staff, booking_change_history
from complain_user_app.views import complaint_upload, user_complain_interface


def handler403(request, exception=None):
    message = str(exception) if exception and str(exception) else (
        "You do not have permission to access this page.\n"
        "Only Hall Owner can access this page."
    )
    return render(request, '403.html', {'message': message}, status=403)

urlpatterns = [
    path('admin/', admin.site.urls),
        path('login/', log_in, name='login'),
        path('forgot-password/', forgot_password, name='forgot_password'),
        path('logout/', log_out, name='logout'),
        path('' , dashboard , name ="dashboard"),
        path('inventory/' , Inventory_view , name ="inventory"),
        path('inventory/<int:id>/edit/', edit_inventory, name='edit_inventory'),
        path('inventory/<int:id>/view/', view_inventory, name='view_inventory'),
        path('availability/' , Availability_view , name ="availability"),
        path('availability/events/', Availability_events, name='availability_events'),
        path('customers/' , Customers_view , name ="customers"),
        path('packages/' , Packages_view , name ="packages"),
        path('payments/' , Payments_view , name ="payments"),
        path('payments/add/' , Payment_form , name ="paymentform"),
        path('payments/export/' , download_payments_records , name ="download_payments_records"),
        path('invoices/' , Invoices_view , name ="invoices"),
        # START: Invoice detail backend route
        path('invoices/<str:invoice_id>/', invoice_detail, name='invoice_detail'),
        # END: Invoice detail backend route
        path('reports/' , Reports_view , name ="reports"),
        path('reports/booking-history/', Booking_history_view, name='booking_history'),
        path('reports/export/csv/', export_reports_csv, name='export_reports_csv'),
        path('expenses/' , Expenses_view , name ="expenses"),
        path('expenses/export/' , expense_data_download , name ="expense_data_download"),
        path('expenses/<str:expense_id>/edit/', edit_expenseform, name='edit_expense'),
        path('expenses/<str:expense_id>/view/', view_expenseform, name='view_expense'),

        path('staff/' , Staff_view , name ="staff"),
        path('staff/<str:staff_id>/edit/', edit_staff, name='edit_staff'),
        path('staff/<str:staff_id>/view/', view_staff, name='view_staff'),
        path('records/<str:record_type>/<str:record_id>/delete/', delete_record, name='delete_record'),
        path('bookings/<str:booking_id>/view/', view_booking, name='view_booking'),
        path('bookings/<str:booking_id>/edit/', editbookingform, name='edit_booking'),
        path('bookings/<str:booking_id>/history/', booking_change_history, name='booking_change_history'),
        path('users/', users_page, name='users'),
        path('users/<str:user_id>/delete/', delete_user, name='delete_user'),
        path('users/<str:user_id>/unlock/', unlock_user, name='unlock_user'),
        path('adduser/', user_create, name='user_create'),
        path('complain-box/' , complain_box_view , name ="complain_box"),
        path('settings/' , Settings_view , name ="settings"),
        path('bookings/' , booking_view , name ="bookings"),
        path('bookings/export/' , export_booking_data , name ="export_booking"),
        path('bookingform/' , New_booking , name = "bookingform"),
        path('addexpense/', Expense_form , name = "expensesform"),
        path('addstaff/' , New_staff , name = "staffform"),
        path('staff/verify-manager/<str:staff_id>/<str:token>/', verify_manager_email, name='verify_manager_email'),
        path('addinventory/' , New_inventory , name = "inventoryform"),
        path('addinventorycategory/' , New_inventory_category , name = "inventorycategoryform"),

        path('user-complain/', user_complain_interface, name='user_complain_interface'),
        path('user-complain/<str:complain_id>/file/<str:file_kind>/', complaint_upload, name='complaint_upload'),


        path('tester/', tester, name='tester'),

]
