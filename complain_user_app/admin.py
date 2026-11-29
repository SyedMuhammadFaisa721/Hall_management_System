from django.contrib import admin

from .models import complain_box


@admin.register(complain_box)
class ComplainBoxAdmin(admin.ModelAdmin):
    list_display = ('complain_id', 'customer_name', 'subject', 'status', 'created_at')
    list_filter = ('status', 'complainant_type', 'happened_closest_match', 'created_at')
    search_fields = ('complain_id', 'customer_name', 'customer_email', 'subject', 'booking_reference')
    readonly_fields = ('complain_id', 'created_at')
