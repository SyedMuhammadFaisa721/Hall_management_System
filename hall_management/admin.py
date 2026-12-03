from django.contrib import admin
from .models import (
    Hall_portion,
    Inventory,
    InventoryCategory,
    IpLoginLockout,
    expense,
    newbooking,
    payment,
    staff,
)


class complain_boxAdmin(admin.ModelAdmin):
    list_display = ('complain_id', 'customer_name', 'subject','created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('complain_id', 'customer_name', 'customer_email', 'subject')
class bookingAdmin(admin.ModelAdmin):
    list_display = ('booking_id', 'customer_name', 'event_date', 'status')
    list_filter = ('status', 'event_date')
    search_fields = ('booking_id', 'customer_name', 'customer_email')

admin.site.register(newbooking, bookingAdmin)
admin.site.register(staff)
admin.site.register(expense)
admin.site.register(InventoryCategory)
admin.site.register(Inventory)
admin.site.register(payment)
admin.site.register(Hall_portion)

@admin.register(IpLoginLockout)
class IpLoginLockoutAdmin(admin.ModelAdmin):
    list_display = ('ip_address', 'get_block_stage_display', 'blocked_until', 'updated_at')
    list_filter = ('block_stage',)
    search_fields = ('ip_address',)
    readonly_fields = ('ip_address', 'failed_attempts', 'block_stage', 'blocked_until', 'updated_at')


# Register your models here.
